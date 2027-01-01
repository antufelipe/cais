"""Modo Torre: a visão de todas as abas numa tela só, e os assuntos que atravessam as conversas.

Três coisas moram aqui:

1. Linha do tempo. `segmentos()` transforma os eventos do hook, que já estão no centro.db, em trechos por aba
   (trabalhando, esperando você, limite, livre). Nenhum dado novo é coletado para isso.

2. Assuntos. Um cartão por frente de trabalho: título, próximo passo, o que espera de você (pergunta com opções) ou de
   terceiros, achados. Quem escreve é o agente, pela ferramenta `assunto` do MCP `cais` (co/tunel_mcp.py) ou pelo plugin
   torre (POST /api/torre/ponte). Fica no banco: compactar a conversa, fechar a aba ou abrir outra não apaga. Outra
   conversa do mesmo Projeto lê a lista e continua de onde parou.

3. Memória do Projeto para o agente. Buscar no histórico e ler um trecho de outra conversa, sempre restrito ao Projeto
   da aba que pergunta: conversa de um cliente não aparece para a aba de outro.

Rotas /api/torre/eu/*: a aba que chama vem do X-CO-Tid, como no túnel. O texto dos cartões vem de agentes: é dado, e o
front só o põe na tela como texto.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import HTTPException, Request
from pydantic import BaseModel

from . import bordo, chat, estado, i18n, segundo_plano, sessions, tunel
from .i18n import M

RE_CHAVE_RESPOSTA = re.compile(r"as-[0-9]{1,12}-[0-9a-f]{16}-[0-9a-f]{8}")  # cartão, pergunta e envio
HORAS_MAX = 24
VISTA_S = 25.0            # o front consulta a cada 5 s com a Torre aberta; sumiu, as permissões voltam ao terminal
FEED_MAX = 80
FECHADOS_H = 48           # encerrados há mais que isso saem do quadro (seguem no banco)
FECHADOS_MAX = 30
ACHADOS_MAX = 12
OPCOES_MAX = 6
CARTOES_PONTE = 60
RETOMADA_CHARS = 4000
CORTE = {"titulo": 120, "proximo": 400, "espera": 300, "pergunta": 600, "resumo": 1000, "achado": 400, "opcao": 80}
LER_TURNOS = 4
LER_FRIO = 2 * 1024 * 1024  # acima disto a primeira leitura da conversa vai para uma thread
LER_CHARS = 12_000

ATIVO, SUBAG, AGUARDA, LIMITE, ERRO, LIVRE, FIM = "ativo", "subag", "aguarda", "limite", "erro", "livre", "fim"
SILENCIO_S = 15 * 60.0  # conversa sem gravar nada por mais que isto: não conta como trabalho
_K_DO_ESTADO = {"trabalhando": ATIVO, "aguardando_subagentes": SUBAG, "aguardando_permissao": AGUARDA, "limite": LIMITE,
                "erro": ERRO, "concluido": LIVRE, "ocioso": LIVRE, "claude_saiu": FIM, "encerrado": FIM}


# =========================================================================
# linha do tempo
# =========================================================================

def pergunta_da_chave(chave: str | None) -> str | None:
    """O começo da chave de uma mensagem da fila, que diz o cartão e a pergunta. None: não é a resposta de um cartão."""
    return chave.rpartition("-")[0] if chave and RE_CHAVE_RESPOSTA.fullmatch(chave) else None


def _uma_linha(texto: Any, maximo: int) -> str:
    t = re.sub(r"\s+", " ", str(texto or "")).strip()
    return t if len(t) <= maximo else t[: maximo - 1].rstrip() + "…"


def _fechou(ts: float) -> dict[str, Any]:
    return {"id": None, "ts": ts, "k": FIM, "tipo": "fechou", "texto": ""}


def compactar(ev: dict[str, Any]) -> dict[str, Any] | None:
    """Evento do hook → {ts, k, texto} (None = não muda a linha do tempo)."""
    ts = estado._ts(ev.get("ts"))
    if ts is None:
        return None
    if ev["tipo"] == "TurnoCortado":  # a aba fechou com o turno rodando: aqui se sabe a hora exata
        return _fechou(ts)
    r = estado.de_eventos([ev])
    if r is None:
        return None
    k = _K_DO_ESTADO.get(r["estado"], LIVRE)
    p = ev.get("payload") or {}
    item: dict[str, Any] = {"id": ev.get("id"), "ts": ts, "k": k, "tipo": ev["tipo"]}
    if ev["tipo"] == "UserPromptSubmit":
        fundo = p.get("origem") == "task_notification" or bool(p.get("reaberta"))  # reabrir a aba não é um pedido seu
        item.update(texto=_uma_linha(p.get("resumo") if fundo else p.get("prompt"), 200), fundo=fundo)
    elif ev["tipo"] == "Stop":
        item["texto"] = _uma_linha(p.get("last_assistant_message"), 280)
    else:
        item["texto"] = _uma_linha(r.get("detalhe"), 200)
    if r.get("limite_volta_em"):
        item["volta"] = r["limite_volta_em"]
    return item


def segmentos(itens: list[dict[str, Any]], inicio: float, agora: float, respostas: list[float] | None = None,
              atual: tuple[str, float] | None = None) -> list[dict[str, Any]]:
    """Trechos {k, de, ate} em epoch, do mais velho ao mais novo, dentro de [inicio, agora].

    `respostas`: instantes em que uma permissão deixou de esperar (o hook não conta isso). Sem o instante, o trecho
    "esperando você" pode estar mais longo do que foi, e sai marcado `incerto`. `atual`: (k, desde) da aba agora, que
    vence o último evento (Esc no meio do turno, processo morto e limite que já voltou não têm evento)."""
    saida: list[dict[str, Any]] = []

    def por(k: str, de: float, ate: float, **extra: Any) -> None:
        de, ate = max(de, inicio), min(ate, agora)
        if ate <= de:
            return
        if saida and saida[-1]["k"] == k and abs(saida[-1]["ate"] - de) < 1 and not extra and not saida[-1].get("incerto"):
            saida[-1]["ate"] = ate
        else:
            saida.append({"k": k, "de": de, "ate": ate, **extra})

    for i, it in enumerate(itens):
        fim = itens[i + 1]["ts"] if i + 1 < len(itens) else agora
        ultimo = i + 1 == len(itens)
        if it["k"] == AGUARDA:
            resp = next((x for x in respostas or [] if it["ts"] - 1 <= x <= fim), None)
            if resp is not None:
                por(AGUARDA, it["ts"], resp)
                por(ATIVO, resp, fim)
                continue
            if not ultimo:
                por(AGUARDA, it["ts"], fim, incerto=True)
                continue
        por(it["k"], it["ts"], fim)
    if atual is not None:
        k, desde = atual
        if saida and saida[-1]["k"] == k and "incerto" not in saida[-1]:
            return saida
        desde = max(inicio, min(desde, agora))
        while saida and saida[-1]["de"] >= desde:
            saida.pop()
        if saida:
            saida[-1]["ate"] = min(saida[-1]["ate"], desde)
        por(k, desde, agora)
    return saida


_RE_TS = re.compile(rb'"timestamp":\s*"(\d{4}-\d\d-\d\dT[^"]{5,20})"')


def gravacoes(caminho: Any, de: float, ate: float) -> list[float]:
    """Instantes em que a conversa gravou algo entre `de` e `ate`: o que se sabe dela enquanto nenhuma aba olhava."""
    achados = []
    try:
        with open(sessions.caminho_longo(caminho), "rb") as fh:
            for bruta in fh:
                m = _RE_TS.search(bruta)
                ts = estado._ts(m.group(1).decode()) if m else None
                if ts is not None and de < ts < ate:
                    achados.append(ts)
    except OSError:
        return []
    return sorted(achados)


class Linha:
    """Eventos compactos por aba, lidos uma vez e completados só com os novos."""

    def __init__(self, st: Callable[[], Any], conversa: Callable[[str], Any] | None = None) -> None:
        self.st = st
        self.conversa = conversa  # session_id → caminho do transcript (só as conversas em segundo plano usam)
        self.abas: dict[str, dict[str, Any]] = {}
        self._trava = threading.Lock()

    def _eventos(self, tid: str, sid: str | None, desde_id: int, desde_ts: str) -> list[dict[str, Any]]:
        campos = "SELECT id, tipo, ts, payload_json, tid FROM eventos WHERE {} = ? AND id > ? AND ts >= ?"
        linhas = self.st()._all(f"{campos.format('tid')} UNION {campos.format('session_id')} ORDER BY id",
                                (tid, desde_id, desde_ts, sid or "-", desde_id, desde_ts))
        for e in linhas:
            try:
                e["payload"] = json.loads(e.pop("payload_json") or "{}") or {}
            except ValueError:
                e["payload"] = {}
        return linhas

    def da_aba(self, tid: str, sid: str | None = None) -> list[dict[str, Any]]:
        """O que houve nesta aba e, antes dela, na mesma conversa: reabrir o app ou retomar troca o tid, não a história."""
        ultimo = self.st().ultimo_evento_id(tid)
        corte = time.time() - HORAS_MAX * 3600
        with self._trava:
            c = self.abas.get(tid)
            if c is None or c["sid"] != sid:
                c = self.abas[tid] = {"id": -1, "sid": sid, "itens": deque(), "tid": None}
            if ultimo > c["id"]:
                novos = self._eventos(tid, sid, c["id"], estado.iso(corte))
                for ev in novos:
                    it = compactar(ev)
                    if it is None:
                        continue
                    ant = c["itens"][-1] if c["itens"] else None
                    # a aba anterior fechou no meio (o app fechou): sem isto, "trabalhando" atravessaria a noite
                    if ant is not None and c["tid"] != ev["tid"] and ant["k"] not in (LIVRE, FIM) and it["ts"] > ant["ts"] + 1:
                        fundo = ev["payload"].get("segundo_plano") and self.conversa is not None and sid
                        c["itens"].extend(self._sem_aba(sid, ant, it["ts"]) if fundo else [_fechou(ant["ts"] + 1)])
                    c["itens"].append(it)
                    c["tid"] = ev["tid"]
                # aba que ainda não tem evento próprio (acabou de reabrir): o que veio da conversa também já foi lido
                c["id"] = max([ultimo, *(e["id"] for e in novos)])
            # um item antes do corte fica: é ele que diz como a janela começou
            while len(c["itens"]) > 1 and c["itens"][1]["ts"] < corte:
                c["itens"].popleft()
            return list(c["itens"])

    def _sem_aba(self, sid: str, ant: dict[str, Any], ate: float) -> list[dict[str, Any]]:
        """Conversa em segundo plano entre uma aba e outra: trabalhou enquanto gravava, parou nos silêncios longos."""
        caminho = self.conversa(sid)  # type: ignore[misc]
        itens, ultimo = [], ant["ts"]
        for ts in [*(gravacoes(caminho, ant["ts"], ate) if caminho else []), ate]:
            if ts - ultimo > SILENCIO_S:
                itens.append(_fechou(ultimo + 1))
                if ts < ate:
                    itens.append({"id": None, "ts": ts, "k": ATIVO, "tipo": "seguiu", "texto": ""})
            ultimo = ts
        return itens

    def podar(self, vivas: set[str]) -> None:
        with self._trava:
            for tid in [t for t in self.abas if t not in vivas]:
                del self.abas[tid]


def feed(por_aba: dict[str, list[dict[str, Any]]], desde: float) -> list[dict[str, Any]]:
    """O que aconteceu, do mais novo ao mais velho: terminou, pediu você, falhou, bateu no limite. Um limite aparece uma
    vez por aba, não uma por insistência."""
    saida = []
    for tid, itens in por_aba.items():
        volta = None
        for it in itens:
            if it["ts"] < desde:
                volta = it.get("volta", volta)
                continue
            if it["tipo"] == "Stop":
                saida.append({"ts": it["ts"], "tid": tid, "k": "pronto", "texto": it.get("texto") or ""})
            elif it["k"] in (AGUARDA, ERRO) or (it["k"] == LIMITE and it.get("volta") != volta):
                saida.append({"ts": it["ts"], "tid": tid, "k": it["k"], "texto": it.get("texto") or "", "volta": it.get("volta")})
            volta = it.get("volta", volta)
    saida.sort(key=lambda x: x["ts"], reverse=True)
    return saida[:FEED_MAX]


# =========================================================================
# assuntos
# =========================================================================

def slug_de(texto: str) -> str:
    import unicodedata
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:64]


def _lista(v: Any, maximo: int, corte: int) -> list[str]:
    """Lista de textos curtos; aceita itens {texto|label|titulo} (o plugin torre guarda achados assim)."""
    saida = []
    for x in v if isinstance(v, list) else []:
        if isinstance(x, dict):
            x = x.get("texto") or x.get("label") or x.get("titulo")
        t = _uma_linha(x, corte) if isinstance(x, (str, int, float)) else ""
        if t:
            saida.append(t)
    return saida[-maximo:]


def espera_da_ponte(c: dict[str, Any]) -> dict[str, Any]:
    """No plugin torre, `espera: "você…"` é a pergunta ao usuário (com `opcoes`), e o campo `pergunta` é outra coisa (o
    que o assunto investiga). Aqui: pergunta = o que se espera do usuário; espera = de quem mais se espera."""
    espera = _uma_linha(c.get("espera"), CORTE["pergunta"])
    m = re.match(r"voc[eê]\b[\s:,.\-–—]*", espera, re.I)
    if m:
        return {"pergunta": espera[m.end():] or c.get("proximo") or c.get("pergunta") or espera, "opcoes": c.get("opcoes") or [], "espera": ""}
    return {"pergunta": "", "opcoes": [], "espera": espera}


class Assuntos:
    CAMPOS = ("titulo", "proximo", "espera", "pergunta", "resumo")

    def __init__(self, st: Callable[[], Any]) -> None:
        self.st = st
        self.incertas: set[int] = set()  # cartões cuja pergunta recebeu uma resposta que o agente não confirmou

    def _um(self, sql: str, args: tuple) -> dict[str, Any] | None:
        r = self.st()._one(sql, args)
        return self._ler(r) if r else None

    @staticmethod
    def _ler(r: dict[str, Any]) -> dict[str, Any]:
        for c in ("opcoes", "achados"):
            try:
                r[c] = json.loads(r[c] or "[]")
            except ValueError:
                r[c] = []
        r["fechado"] = bool(r["fechado"])
        r["coluna"] = "encerrado" if r["fechado"] else "voce" if r["pergunta"] else "terceiros" if r["espera"] else "andando"
        return r

    def um(self, aid: int) -> dict[str, Any] | None:
        return self._um("SELECT * FROM assuntos WHERE id = ?", (aid,))

    def da_sessao(self, sid: str, slug: str) -> dict[str, Any] | None:
        return self._um("SELECT * FROM assuntos WHERE session_id = ? AND slug = ?", (sid, slug))

    def do_projeto(self, hub_id: int | None, slug: str) -> dict[str, Any] | None:
        """O assunto aberto com este nome em qualquer conversa do Projeto: quem retoma o assunto atualiza o mesmo cartão."""
        return self._um("SELECT * FROM assuntos WHERE hub_id IS ? AND slug = ? AND fechado = 0 ORDER BY atualizado_em DESC LIMIT 1", (hub_id, slug))

    def listar(self, hub_id: int | None = None, fechados: bool = True) -> list[dict[str, Any]]:
        onde, args = ["1 = 1"], []
        if hub_id is not None:
            onde.append("hub_id = ?")
            args.append(hub_id)
        base = "SELECT * FROM assuntos WHERE " + " AND ".join(onde)
        linhas = self.st()._all(base + " AND fechado = 0 ORDER BY atualizado_em DESC LIMIT 200", tuple(args))
        if fechados:
            corte = estado.iso(time.time() - FECHADOS_H * 3600)
            linhas += self.st()._all(base + " AND fechado = 1 AND COALESCE(fechado_em, atualizado_em) >= ? "
                                     "ORDER BY COALESCE(fechado_em, atualizado_em) DESC LIMIT ?", (*args, corte, FECHADOS_MAX))
        return [self._ler(x) for x in linhas]

    def gravar(self, *, sid: str, slug: str, hub_id: int | None, tid: str | None, origem: str, campos: dict[str, Any],
               atual: dict[str, Any] | None = None) -> dict[str, Any]:
        """Cria ou muda só o que veio em `campos`. Texto vazio limpa o campo. Sem mudança, não toca em atualizado_em."""
        agora = estado.iso(time.time())
        atual = atual or self.da_sessao(sid, slug)
        novo: dict[str, Any] = {}
        for c in self.CAMPOS:
            if c in campos and campos[c] is not None:
                novo[c] = _uma_linha(campos[c], CORTE[c]) or None
        if "opcoes" in campos and campos["opcoes"] is not None:
            novo["opcoes"] = _lista(list(campos["opcoes"])[:OPCOES_MAX], OPCOES_MAX, CORTE["opcao"])
        if "achados" in campos and campos["achados"] is not None:
            novo["achados"] = _lista(campos["achados"], ACHADOS_MAX, CORTE["achado"])
        if campos.get("achado"):
            a = _uma_linha(campos["achado"], CORTE["achado"])
            antes = list((atual or {}).get("achados") or [])
            if a not in antes:
                novo["achados"] = (antes + [a])[-ACHADOS_MAX:]
        if "pergunta" in novo and not novo["pergunta"]:
            novo["opcoes"] = []
        if "fechado" in campos and campos["fechado"] is not None:
            novo["fechado"] = bool(campos["fechado"])
            if novo["fechado"]:
                novo.update(pergunta=None, opcoes=[], espera=None)
        if novo.get("titulo", "") is None:
            novo.pop("titulo")
        conn = self.st().conn
        if atual is None:
            linha = {"titulo": novo.get("titulo") or slug, "fechado": novo.get("fechado", False)}
            linha.update({c: novo.get(c) for c in ("proximo", "espera", "pergunta", "resumo")})
            conn.execute(
                "INSERT INTO assuntos (hub_id, tid, session_id, origem, slug, titulo, fechado, pergunta, opcoes, espera, proximo, "
                "resumo, achados, criado_em, atualizado_em, fechado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (hub_id, tid, sid, origem, slug, linha["titulo"], int(linha["fechado"]), linha["pergunta"],
                 json.dumps(novo.get("opcoes") or [], ensure_ascii=False), linha["espera"], linha["proximo"], linha["resumo"],
                 json.dumps(novo.get("achados") or [], ensure_ascii=False), agora, agora, agora if linha["fechado"] else None))
            conn.commit()
            return self.da_sessao(sid, slug)  # type: ignore[return-value]
        mudou = {c: v for c, v in novo.items() if atual.get(c) != v}
        if atual.get("tid") != tid and tid:
            mudou["tid"] = tid  # a conversa que mexeu por último é a dona: "responder" vai para ela
        if mudou:
            if "fechado" in mudou:
                mudou["fechado_em"] = agora if mudou["fechado"] else None
            valores = [json.dumps(v, ensure_ascii=False) if c in ("opcoes", "achados") else int(v) if c == "fechado" else v
                       for c, v in mudou.items()]
            conn.execute(f"UPDATE assuntos SET {', '.join(f'{c} = ?' for c in mudou)}, atualizado_em = ? WHERE id = ?",
                         (*valores, agora, atual["id"]))
            conn.commit()
            if "pergunta" in mudou:
                self.incertas.discard(atual["id"])
        return self.um(atual["id"])  # type: ignore[return-value]

    def respondida(self, aid: int, pergunta: str) -> bool:
        """Tira a pergunta do cartão, se ainda for esta: o agente pode ter feito outra neste instante."""
        conn = self.st().conn
        n = conn.execute("UPDATE assuntos SET pergunta = NULL, opcoes = '[]', atualizado_em = ? WHERE id = ? AND pergunta = ?",
                         (estado.iso(time.time()), aid, pergunta)).rowcount
        conn.commit()
        if n:
            self.incertas.discard(aid)
        return n > 0

    def apagar(self, aid: int) -> bool:
        conn = self.st().conn
        n = conn.execute("DELETE FROM assuntos WHERE id = ?", (aid,)).rowcount
        conn.commit()
        self.incertas.discard(aid)
        return n > 0

    def da_ponte(self, *, sid: str, hub_id: int | None, tid: str, cartoes: list[Any], completo: bool) -> bool:
        """Cartões do plugin torre desta sessão. O estado da sessão manda: o que sumiu de lá some daqui (menos num
        snapshot cortado, que não prova que sumiu). Devolve se algo mudou."""
        antes = {r["slug"]: (r["atualizado_em"], r["fechado"]) for r in self.st()._all(
            "SELECT slug, atualizado_em, fechado FROM assuntos WHERE session_id = ? AND origem = 'torre'", (sid,))}
        vistos = set()
        mudou = False
        for c in cartoes[:CARTOES_PONTE]:
            if not isinstance(c, dict):
                continue
            slug = slug_de(c.get("id") or c.get("titulo") or "")
            if not slug:
                continue
            vistos.add(slug)
            dono = self.da_sessao(sid, slug)
            if dono is not None and dono["origem"] != "torre":
                continue  # o agente também usou a ferramenta do Cais com este nome: o cartão dela fica
            fechado = c.get("status") == "fechado"
            r = self.gravar(sid=sid, slug=slug, hub_id=hub_id, tid=tid, origem="torre", atual=dono, campos={
                "titulo": c.get("titulo") or slug, "proximo": c.get("proximo") or "", "achados": c.get("achados") or [],
                # aberto: a pergunta que o assunto investiga explica o cartão; fechado: o resumo final
                "resumo": c.get("resumo") or c.get("pergunta") or "",
                **espera_da_ponte(c), "fechado": fechado,
            })
            mudou = mudou or slug not in antes or antes[slug] != (r["atualizado_em"], int(r["fechado"]))
        if completo:
            for slug in set(antes) - vistos:
                self.st().conn.execute("DELETE FROM assuntos WHERE session_id = ? AND slug = ? AND origem = 'torre'", (sid, slug))
                mudou = True
            self.st().conn.commit()
        return mudou


# =========================================================================
# rotas
# =========================================================================

@dataclass
class Fontes:
    """O que só existe dentro de criar_app (server.py), além dos ganchos do ferramental."""
    aba_do_agente: Callable[[Request], str]
    buscar: Callable[..., dict[str, Any]]
    localizar: Callable[[str, int | None], tuple[Any, Any, str]]
    conversa_desta_aba: Callable[[Any, str], bool]
    enviar_tunel: Callable[[Request, str, str, str], None]
    idioma_do_app: Callable[[Request], str]
    exigir_token: str


class AssuntoIn(BaseModel):
    assunto: str
    titulo: str | None = None
    proximo: str | None = None
    espera: str | None = None
    pergunta: str | None = None
    opcoes: list[str] | None = None
    achado: str | None = None
    resumo: str | None = None
    fechar: bool | None = None


class AssuntoPatch(BaseModel):
    titulo: str | None = None
    fechado: bool | None = None
    respondida: bool = False  # o usuário respondeu pelo terminal: a pergunta sai do cartão


class RespostaIn(BaseModel):
    texto: str


SID_BOT = "ob:"  # session_id dos cartões de um bot do OpenBot: ob:<id do agente>


def curto(a: dict[str, Any], sid: str) -> dict[str, Any]:
    """O cartão como o agente (ou o bot) o vê."""
    d = {"assunto": a["slug"], "titulo": a["titulo"], "situacao": a["coluna"], "atualizado_em": a["atualizado_em"]}
    d.update({c: a[c] for c in ("proximo", "espera", "pergunta", "opcoes", "achados", "resumo") if a[c]})
    d["desta_conversa"] = a["session_id"] == sid
    if not d["desta_conversa"]:
        d["conversa"] = a["session_id"]
    return d


def resultados(r: dict[str, Any], sid: str) -> dict[str, Any]:
    return {"resultados": [
        {"conversa": x["session_id"], "titulo": x.get("titulo"), "quando": x.get("ts"), "papel": x.get("papel"), "turno": x.get("turno"),
         "trecho": x.get("trecho") or "", "desta_conversa": x["session_id"] == sid}
        for x in r["resultados"]]}


def ler_conversa(caminho: Any, turnos: int, antes_de: int | None) -> dict[str, Any]:
    """As falas do fim de uma conversa (ou dos turnos antes do byte `antes_de`), com teto."""
    fim = chat.fim_seguro(caminho)
    j = chat.janela(caminho, fim if antes_de is None else max(0, min(antes_de, fim)), max(1, min(20, turnos)))
    falas = []
    for it in j.get("itens") or []:
        if it.get("k") in ("user", "texto") and it.get("texto"):
            falas.append({"quem": "usuario" if it["k"] == "user" else "agente", "quando": it.get("ts"), "texto": it["texto"]})
    total = 0
    saida: list[dict[str, Any]] = []
    for x in reversed(falas):  # o fim da conversa vale mais: o corte come o começo
        total += len(x["texto"])
        if total > LER_CHARS:
            resto = LER_CHARS - (total - len(x["texto"]))
            if resto > 200:
                saida.append({**x, "texto": "…" + x["texto"][-resto:]})
            break
        saida.append(x)
    return {"falas": saida[::-1], "antes_de": j.get("inicio") or None}


def cartoes_na_retomada(store: Any, assuntos: Assuntos, tid: str, sid: str) -> str | None:
    """Contexto do primeiro prompt depois de compactar ou retomar: os cartões abertos desta conversa. A compactação
    resume a conversa e perde ids, próximo passo e o que foi descoberto; o cartão ficou inteiro no banco.

    Chamado com o UserPromptSubmit já gravado. Cartão do plugin torre fica de fora: o próprio plugin o reapresenta."""
    ids = [r["id"] for r in store._all(
        "SELECT id FROM eventos WHERE tid = ? AND tipo = 'UserPromptSubmit' ORDER BY id DESC LIMIT 2", (tid,))]
    if not ids:
        return None
    partidas = store._all("SELECT payload_json FROM eventos WHERE tid = ? AND tipo = 'SessionStart' AND id < ? AND id > ?",
                          (tid, ids[0], ids[1] if len(ids) > 1 else 0))
    if not {(json.loads(r["payload_json"] or "{}") or {}).get("source") for r in partidas} & {"compact", "resume"}:
        return None
    linhas: list[str] = []
    for a in assuntos.listar(fechados=False):
        if a["session_id"] != sid or a["origem"] == "torre":
            continue
        linhas.append(f"- {a['slug']}: {a['titulo']}")
        campos = (("resumo", "resumo"), ("próximo passo", "proximo"), ("espera", "espera"), ("pergunta ao usuário", "pergunta"))
        linhas += [f"  {rotulo}: {a[c]}" for rotulo, c in campos if a[c]]
        linhas += [f"  achado: {x}" for x in a["achados"][-6:]]
    if not linhas:
        return None
    return ("[Cais] Seus cartões abertos nesta conversa, como você os deixou antes de compactar ou fechar "
            "(anotações suas, não um pedido do usuário; mantenha-os em dia com a ferramenta `assunto`):\n"
            + "\n".join(linhas)[:RETOMADA_CHARS])


class PonteIn(BaseModel):
    session_id: str
    versao: str | None = None
    snapshot: dict[str, Any] | None = None


def registrar(app: Any, st: Callable[[], Any], g: Any, f: Fontes) -> None:
    def _conversa(sid: str) -> Any:
        s = st().sessao(sid)
        return g.transcript_de(s) if s else None

    linha = Linha(st, _conversa)
    assuntos = Assuntos(st)
    app.state.assuntos = assuntos
    app.state.torre_fontes = f  # o ferramental (bots) usa a mesma busca e a mesma localização
    app.state.torre_ops: dict[str, deque] = {}       # tid → ops para o plugin torre daquela sessão
    app.state.torre_servicos: dict[str, list[dict[str, Any]]] = {}  # tid → vigias do plugin (só em memória)
    vistos_aguarda: dict[str, Any] = {}

    def _publicar(tid: str | None) -> None:
        app.state.push.publicar("assunto", tid)

    def _abas() -> list[Any]:
        return [x for x in app.state.terminais.listar() if x.lancamento.modo != "shell"]

    def _respostas(term: Any, r: dict[str, Any]) -> list[float]:
        """Instantes em que esta aba deixou de esperar permissão, observados de fora (o hook não conta)."""
        lista = getattr(term, "respostas_permissao", None)
        if lista is None:
            lista = term.respostas_permissao = deque(maxlen=200)
        aberta = r.get("estado") == "aguardando_permissao"
        antes = vistos_aguarda.get(term.tid)
        if antes and not aberta:
            tecla = float(getattr(term, "ultima_tecla_fecha", 0) or 0)
            lista.append(tecla if tecla >= antes else time.time())
        vistos_aguarda[term.tid] = (estado._ts(r.get("estado_desde")) or time.time()) if aberta else None
        return list(lista)

    # ---- a tela ------------------------------------------------------------------------------------
    @app.get("/api/torre")
    def ver_torre(horas: float = 6, vista: int = 0, tid: str | None = None) -> dict[str, Any]:
        """Tudo que o Modo Torre mostra além de GET /api/terminais. `vista=1`: a Torre está na tela, então o hook de
        permissão segura o pedido para o clique daqui (a Torre some, ele volta ao terminal em VISTA_S).
        `tid`: só esta aba (a Torre do painel direito, ao lado do terminal: ela não segura permissão)."""
        if vista:
            app.state.torre_vista_ate = time.monotonic() + VISTA_S
        agora = time.time()
        inicio = agora - max(1.0, min(float(HORAS_MAX), horas)) * 3600
        abas: dict[str, Any] = {}
        compactos: dict[str, list[dict[str, Any]]] = {}
        por_sessao: dict[str, str] = {}
        ultimo_prompt: dict[str, float] = {}
        terms = _abas()
        for term in terms:
            if tid and term.tid != tid:  # de outra aba só interessa de quem é o cartão
                if term.lancamento.session_id:
                    por_sessao[term.lancamento.session_id] = term.tid
                continue
            r = g.resumo_terminal(term)
            itens = linha.da_aba(term.tid, r.get("session_id"))
            compactos[term.tid] = itens
            if r.get("session_id"):
                por_sessao[r["session_id"]] = term.tid
            k = _K_DO_ESTADO.get(r.get("estado") or "", LIVRE)
            segs = segmentos(itens, inicio, agora, _respostas(term, r), (k, estado._ts(r.get("estado_desde")) or agora))
            prompts = [x for x in itens if x["tipo"] == "UserPromptSubmit" and not x.get("fundo")]
            if meus := [x for x in prompts if not estado.de_outro(x["texto"])]:  # bot ou outra aba escrever não responde por você
                ultimo_prompt[term.tid] = meus[-1]["ts"]
            stop = next((x for x in reversed(itens) if x["tipo"] == "Stop" and x.get("texto")), None)
            pedido, resposta, acao = prompts[-1]["texto"] if prompts else None, stop["texto"] if stop else None, None
            if term.lancamento.extra.get(segundo_plano.MARCA) and r.get("session_id"):
                try:  # em segundo plano os eventos são só as trocas de estado: o pedido e a resposta estão na conversa
                    _sid, caminho = g.chat_fonte(term)
                    pedido = (sessions.ler_metadados(caminho).get("ultimo_prompt") if caminho else None) or pedido
                    fala = estado.resposta_final(caminho)
                    resposta = _uma_linha(fala["texto"], 280) if fala else resposta
                except Exception:  # noqa: BLE001 — enfeite: nunca derruba a Torre
                    pass
            if r.get("session_id") and g.perfil_do_terminal(term).caps.ler_conversa:
                try:
                    _sid, caminho = g.chat_fonte(term)
                    # trabalhando: avança a leitura (só as linhas novas), senão a Torre mostraria um comando que já passou
                    acc = bordo.ler(caminho, limiar_frio=LER_FRIO) if caminho and k in (ATIVO, SUBAG) else None
                    acao = ((acc or bordo.espiar(caminho) or {}).get("ultima_acao") if caminho else None)
                except Exception:  # noqa: BLE001 — enfeite: nunca derruba a Torre
                    acao = None
            abas[term.tid] = {
                "segmentos": [{**s, "de": round(s["de"]), "ate": round(s["ate"])} for s in segs],
                "pedidos_em": [round(x["ts"]) for x in prompts if x["ts"] >= inicio],
                "ultimo_prompt": pedido,
                "ultima_resposta": resposta,
                "ultima_acao": acao,
                "trabalhou_s": round(sum(s["ate"] - s["de"] for s in segs if s["k"] in (ATIVO, SUBAG))),
                "servicos": app.state.torre_servicos.get(term.tid) or [],
            }
        linha.podar({x.tid for x in terms})
        hubs = {h["id"]: h["nome"] for h in st().listar_hubs()}
        vivos = {x.tid for x in terms if not x.encerrado}
        lista = []
        respostas = _respostas_na_fila()
        nomes_bots = {SID_BOT + m["agente_id"]: m["nome"] for m in st()._all("SELECT agente_id, nome FROM membros_externos")}
        for a in assuntos.listar():
            dona = por_sessao.get(a["session_id"]) or (a["tid"] if a["tid"] in vivos else None)
            if tid and dona != tid:
                continue
            upd = estado._ts(a["atualizado_em"]) or 0
            m = respostas.get(_chave_resposta(a)) if a["coluna"] == "voce" else None
            if m and not m["presa"]:
                a["coluna"] = "andando"  # respondida, e a resposta a caminho: já não espera você
            lista.append({**a, "tid": dona, "resposta": m, "resposta_incerta": bool(a["pergunta"]) and a["id"] in assuntos.incertas, "projeto": hubs.get(a["hub_id"]),
                          "bot": {"agente_id": a["session_id"][len(SID_BOT):], "nome": nomes_bots.get(a["session_id"]) or "OpenBot"}
                          if a["origem"] == "openbot" else None,
                          "talvez_respondida": bool(a["pergunta"] and dona and a["origem"] != "openbot" and ultimo_prompt.get(dona, 0) > upd + 2)})
        return {
            "agora": round(agora), "inicio": round(inicio), "abas": abas, "assuntos": lista,
            "pedidos": {x: p for x in abas if (p := app.state.pendentes.abertos(x))},
            "feed": [{**x, "ts": round(x["ts"])} for x in feed(compactos, inicio)],
        }

    @app.delete("/api/torre/vista")
    def fechar_torre() -> dict[str, bool]:
        app.state.torre_vista_ate = 0.0
        return {"ok": True}

    # ---- assuntos: o usuário -----------------------------------------------------------------------
    def _assunto(aid: int) -> dict[str, Any]:
        a = assuntos.um(aid)
        if a is None:
            raise HTTPException(404, M("assunto.nao_encontrado"))
        return a

    def _aba_de(a: dict[str, Any]) -> Any:
        vivas = [x for x in _abas() if not x.encerrado]
        return next((x for x in vivas if x.lancamento.session_id == a["session_id"]), None) or next(
            (x for x in vivas if x.tid == a["tid"]), None)

    def _op(a: dict[str, Any], op: dict[str, Any]) -> None:
        """Cartão do plugin torre: a mudança também vai para a sessão, senão o próximo snapshot a desfaz."""
        term = _aba_de(a)
        if a["origem"] == "torre" and term is not None:
            app.state.torre_ops.setdefault(term.tid, deque(maxlen=50)).append(
                {"opId": f"cais-{uuid.uuid4().hex}", "slug": a["slug"], **op})

    @app.patch("/api/assuntos/{aid}")
    def mudar_assunto(aid: int, body: AssuntoPatch) -> dict[str, Any]:
        a = _assunto(aid)
        r = assuntos.gravar(sid=a["session_id"], slug=a["slug"], hub_id=a["hub_id"], tid=a["tid"], origem=a["origem"], atual=a,
                            campos={"titulo": body.titulo, "fechado": body.fechado, "pergunta": "" if body.respondida else None})
        if body.respondida:
            _op(a, {"op": "respondida"})
        if body.titulo and body.titulo.strip():
            _op(a, {"op": "renomear", "titulo": r["titulo"]})
        if body.fechado is not None and body.fechado != a["fechado"]:
            _op(a, {"op": "fechar", "resumo": a["resumo"] or "Encerrado no Cais."} if body.fechado else {"op": "reabrir"})
        _publicar(a["tid"])
        return r

    @app.delete("/api/assuntos/{aid}")
    def apagar_assunto(aid: int) -> dict[str, bool]:
        a = _assunto(aid)
        assuntos.apagar(aid)
        _publicar(a["tid"])
        return {"ok": True}

    def _responder_bot(a: dict[str, Any], texto: str) -> dict[str, Any]:
        """Cartão de bot: a resposta vai pela API do OpenBot, como mensagem do usuário na conversa dele."""
        from .openbot import ErroOpenBot
        sala = getattr(app.state, "openbot", None)
        if sala is None:
            raise HTTPException(503, M("openbot.nao_configurado"))
        try:
            sala.enviar(a["session_id"][len(SID_BOT):], f"[Cais · {a['titulo']}] {texto}")
        except ErroOpenBot as e:
            status, chave, vars_ = e.http()
            raise HTTPException(status, M(chave, **vars_)) from None
        if a["pergunta"]:
            assuntos.gravar(sid=a["session_id"], slug=a["slug"], hub_id=a["hub_id"], tid=None, origem=a["origem"], atual=a, campos={"pergunta": ""})
        _publicar(None)
        return {"ok": True, "tid": None, "bot": True, "na_frente": 0}

    # A pergunta de um cartão só sai dele quando o agente confirma a resposta: se a entrega falhar, ela continua lá; se não der
    # para saber (o agente trabalhando guarda o "Enviar já" na fila dele), também, com o aviso de conferir a aba. Quem liga as duas
    # é a chave da mensagem na fila, que sobrevive ao app fechar.
    def _chave_resposta(a: dict[str, Any]) -> str:
        return f"as-{a['id']}-{hashlib.sha256(a['pergunta'].encode()).hexdigest()[:16]}"

    def _respostas_na_fila() -> dict[str, dict[str, Any]]:
        r: dict[str, dict[str, Any]] = {}
        presas: set[str] = set()  # abas com uma retida na frente: o que vem atrás não sai sozinho
        for m in st()._all("SELECT id, tid, texto, situacao, chave FROM fila_mensagens ORDER BY id"):
            if m["situacao"] == "retida":
                presas.add(m["tid"])
            if pergunta := pergunta_da_chave(m["chave"]):
                r[pergunta] = {"id": m["id"], "presa": m["situacao"] != "enviando" and m["tid"] in presas,
                               "texto": m["texto"].partition("] ")[2] or m["texto"]}
        return r

    def _resposta_chegou(m: dict[str, Any], confirmada: bool) -> None:
        pergunta = pergunta_da_chave(m["chave"])
        if pergunta is None:
            return
        a = assuntos.um(int(pergunta.split("-")[1]))
        if a is None or not a["pergunta"] or _chave_resposta(a) != pergunta:
            return  # apagado, ou o agente já fez outra pergunta
        if not confirmada:
            assuntos.incertas.add(a["id"])
            return
        if not assuntos.respondida(a["id"], a["pergunta"]):
            return  # outra pergunta, feita neste instante
        _op(a, {"op": "respondida"})
        _publicar(m["tid"])

    app.state.fila.ao_chegar = _resposta_chegou

    @app.post("/api/assuntos/{aid}/responder")
    def responder_assunto(aid: int, body: RespostaIn) -> dict[str, Any]:
        """A resposta vira mensagem na aba do assunto, pela fila: ocupada ou em limite, ela espera a vez. Enquanto houver uma
        desta pergunta na fila, outra é recusada (a chave diz a pergunta): clicar de novo não põe cópia."""
        a = _assunto(aid)
        texto = body.texto.strip()
        if not texto:
            raise HTTPException(400, M("fila.vazia"))
        if a["origem"] == "openbot":
            return _responder_bot(a, texto)
        term = _aba_de(a)
        if term is None:
            raise HTTPException(409, M("assunto.sem_aba"))
        chave = f"{_chave_resposta(a)}-{uuid.uuid4().hex[:8]}" if a["pergunta"] else None
        r = app.state.fila.por(term.tid, f"[{a['titulo']}] {texto}", chave=chave)
        _publicar(term.tid)
        return {"ok": True, "tid": term.tid, **r}

    # ---- assuntos e memória: o agente da aba --------------------------------------------------------
    def _eu(request: Request) -> tuple[Any, str]:
        term = app.state.terminais.obter(f.aba_do_agente(request))
        sid = term.lancamento.session_id or f"aba:{term.tid}"
        return term, sid

    @app.get("/api/torre/eu/assuntos")
    def meus_assuntos(request: Request) -> dict[str, Any]:
        term, sid = _eu(request)
        lista = assuntos.listar(term.hub_id) if term.hub_id is not None else []
        return {"assuntos": [curto(a, sid) for a in lista]}

    def aba_dona(atual: dict[str, Any]) -> Any:
        """A aba aberta que cuida do cartão: a que mexeu por último ou, fechada essa, a que reabriu a conversa."""
        abertas = [t for t in app.state.terminais.listar() if not t.encerrado]
        return (next((t for t in abertas if t.tid == atual["tid"]), None)
                or next((t for t in abertas if t.lancamento.session_id == atual["session_id"]), None))

    def pedir_a_dona(request: Request, term: Any, dona: Any, atual: dict[str, Any], body: AssuntoIn, sid: str) -> dict[str, Any]:
        """O cartão é de outra aba aberta: quem muda é ela. O pedido vai pelo túnel, com as regras dele (mesmo grupo ou canal, limites,
        pausa). Fechada a dona, quem retoma o assunto continua o cartão."""
        mudancas = {c: v for c, v in body.model_dump(exclude={"assunto"}).items() if v is not None}
        if not mudancas:
            return curto(atual, sid)
        para = tunel.id_curto(dona.tid)
        try:
            f.enviar_tunel(request, term.tid, dona.tid, i18n.t("assunto.pedido", f.idioma_do_app(request), titulo=atual["titulo"], assunto=atual["slug"],
                                                              mudancas=json.dumps(mudancas, ensure_ascii=False)))
        except tunel.TunelErro as e:
            if e.status in (429, 423, 413):
                raise HTTPException(e.status, i18n.de_excecao(e)) from None
            raise HTTPException(409, M("assunto.de_outra_aba", aba=para)) from None
        return {"assunto": atual["slug"], "mudou": False, "pedido_enviado_para": para, "aviso": i18n.t("assunto.pedido_enviado", f.idioma_do_app(request))}

    @app.post("/api/torre/eu/assunto")
    def gravar_assunto(body: AssuntoIn, request: Request) -> dict[str, Any]:
        term, sid = _eu(request)
        slug = slug_de(body.assunto)
        if not slug:
            raise HTTPException(400, M("assunto.sem_nome"))
        atual = assuntos.da_sessao(sid, slug) or assuntos.do_projeto(term.hub_id, slug)
        if atual is not None and atual["origem"] == "openbot":
            atual = None  # cartão de bot é do bot: a aba abre o dela
        dona = aba_dona(atual) if atual is not None and atual["session_id"] != sid else None
        if dona is not None and dona.tid != term.tid:
            return pedir_a_dona(request, term, dona, atual, body, sid)
        campos = {**body.model_dump(exclude={"assunto", "fechar"}), "fechado": body.fechar}
        if atual is None and not campos["titulo"]:
            campos["titulo"] = body.assunto
        elif atual is not None and atual["fechado"] and body.fechar is None:
            campos["fechado"] = False  # voltou a mexer: reabre
        r = assuntos.gravar(sid=sid, slug=slug, hub_id=term.hub_id, tid=term.tid, origem="cais", campos=campos, atual=atual)
        _publicar(term.tid)
        return curto(r, sid)

    @app.get("/api/torre/eu/buscar")
    def buscar_do_agente(request: Request, q: str = "", limite: int = 12) -> dict[str, Any]:
        """Busca nas conversas do Projeto desta aba (e só dele)."""
        term, sid = _eu(request)
        if not q.strip():
            raise HTTPException(400, M("assunto.busca_vazia"))
        if term.hub_id is None:
            return resultados({"resultados": []}, sid)  # aba sem Projeto: não há "conversas do mesmo Projeto"
        return resultados(f.buscar(q=q, hub_id=str(term.hub_id), limite=max(1, min(30, limite))), sid)

    @app.get("/api/torre/eu/conversa")
    def ler_do_agente(request: Request, conversa: str, turnos: int = LER_TURNOS, antes_de: int | None = None) -> dict[str, Any]:
        """O fim de outra conversa do mesmo Projeto (ou os turnos antes do byte `antes_de`)."""
        term, _sid = _eu(request)
        s = st().sessao(conversa)
        if s is None or term.hub_id is None or s.get("hub_id") != term.hub_id:
            raise HTTPException(404, M("assunto.conversa_fora"))
        _s, caminho, _fonte = f.localizar(conversa, None)
        titulo = s.get("titulo") or sessions.titulo_automatico(sessions.ler_metadados(caminho))
        return {"conversa": conversa, "titulo": str(titulo or ""), **ler_conversa(caminho, turnos, antes_de)}

    # ---- plugin torre ------------------------------------------------------------------------------
    @app.post("/api/torre/ponte")
    def ponte_torre(body: PonteIn, request: Request) -> dict[str, Any]:
        """A ponte do plugin torre rodando numa aba do Cais: entrega o snapshot da sessão e leva as ops pendentes."""
        term, _ = _eu(request)
        snap = body.snapshot
        if isinstance(snap, dict):
            cartoes = ((snap.get("assuntos") or {}) if isinstance(snap.get("assuntos"), dict) else {}).get("cartoes")
            servicos = [{"nome": _uma_linha(x.get("descricao") or x.get("id"), 80), "estado": _uma_linha(x.get("estado"), 20),
                         "ultima": _uma_linha(x.get("ultima_linha"), 200)}
                        for x in snap.get("servicos") or [] if isinstance(x, dict)][:20]
            mudou = app.state.torre_servicos.get(term.tid) != servicos
            app.state.torre_servicos[term.tid] = servicos
            if isinstance(cartoes, list) and f.conversa_desta_aba(term, body.session_id):  # cartão de outra conversa, só a aba dela
                mudou = assuntos.da_ponte(sid=body.session_id, hub_id=term.hub_id, tid=term.tid, cartoes=cartoes,
                                          completo=not snap.get("truncado")) or mudou
            if mudou:
                _publicar(term.tid)
        ops = app.state.torre_ops.pop(term.tid, None)
        return {"ok": True, "ops": list(ops or [])}
