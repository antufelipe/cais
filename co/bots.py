"""Bots do OpenBot em contato com as abas: quem está olhando ou mexendo em qual aba, quem chamou quem e o que voltou.

O ferramental (co/ferramental.py) dá as ferramentas ao bot e o túnel leva os recados. Faltava o usuário VER isso
acontecer. Aqui moram:

1. Visitas (memória). Cada chamada de ferramenta de um bot sobre uma aba renova uma presença de VISITA_S segundos:
   "Ajudante está lendo esta aba". Não vai ao banco: a atividade do membro já guarda o histórico.

2. Chamados (tabela bot_chamados). Uma conversa entre uma aba e um bot, nos dois sentidos: `voce` = o usuário chamou o
   bot a partir da aba (Bordo › OpenBot); `aba` = o agente da aba mandou recado pelo túnel. Guarda pergunta, situação e
   resposta, para o Bordo mostrar sem abrir a sala do OpenBot.

3. Vigias (tabela bot_vigias). O bot pede para ser acordado quando algo acontece (`avisar_me`), em vez de gastar turnos
   perguntando. Tem validade, teto por hora e teto total: um bot que escreve na aba que o acorda não vira um laço.

Nada aqui chama modelo: o Cais só repassa texto à API local do OpenBot, dentro do limite por hora dela.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Callable

from fastapi import HTTPException
from pydantic import BaseModel

from . import estado, i18n, tunel
from .i18n import M
from .membros import Membros
from .openbot import ErroOpenBot

RASTRO_S = 30 * 60.0      # depois da visita, o nome do bot ainda fica na aba este tempo
VISITA_S = 45.0
CHAMADOS_POR_ABA = 8
CHAMADOS_GUARDA_DIAS = 30
TRECHO = 1500
TEXTO_MAX = 8000

ABERTAS = ("enviando", "fila", "trabalhando")

# avisar_me
EVENTOS = ("precisa_de_voce", "concluiu", "erro", "limite", "limite_voltou")
VIGIA_PASSO_S = 3.0
VIGIA_JUNTAR_S = 6.0        # o que acontece junto vai numa mensagem só
VIGIA_INTERVALO_S = 90.0    # entre dois avisos ao mesmo bot
VIGIA_POR_HORA = 10
VIGIA_TOTAL = 60
VIGIA_HORAS_MAX = 24
VIGIAS_POR_MEMBRO = 10

LIVRES = ("concluido", "ocioso")


class ChamarIn(BaseModel):
    agente_id: str
    texto: str


def _iso(t: float | None = None) -> str:
    return estado.iso(time.time() if t is None else t)


def _cortar(texto: Any, n: int) -> str:
    t = str(texto or "").strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def evento_da_mudanca(antes: str | None, depois: str | None) -> str | None:
    """Estado anterior → novo, no vocabulário de avisar_me (None = não interessa)."""
    if antes == depois or antes is None:
        return None
    if depois == "aguardando_permissao":
        return "precisa_de_voce"
    if depois == "erro":
        return "erro"
    if depois == "limite":
        return "limite"
    if antes == "limite" and depois in (*LIVRES, "trabalhando"):
        return "limite_voltou"
    if antes in ("trabalhando", "aguardando_subagentes") and depois in LIVRES:
        return "concluiu"
    return None


class Bots:
    def __init__(self, app: Any, st: Callable[[], Any], g: Any) -> None:
        self.app, self.st, self.g = app, st, g
        self.trava = threading.RLock()
        self.visitas: dict[str, dict[int, dict[str, Any]]] = {}   # tid → membro → {nome, agente_id, o_que, em, desde}
        self.abertos: dict[str, dict[int, dict[str, Any]]] = {}   # tid → id do chamado → resumo (só os sem resposta)
        self.rastros: dict[str, dict[str, dict[str, Any]]] = {}   # tid → agente → {nome, em}: quem passou pela aba
        self.cedo: dict[str, tuple[str, str]] = {}                # fim que chegou antes de ligar_entrega
        self.por_entrega: dict[str, int] = {}                     # entrega do OpenBot → chamado
        self.estados: dict[str, str | None] = {}                  # último estado visto por aba (vigias)
        self.juntando: dict[int, dict[str, Any]] = {}             # membro → {desde, linhas}
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None
        conn = st().conn
        # o app fechou com o bot pensando: a entrega não volta mais por aqui (a resposta fica na sala do OpenBot)
        conn.execute("UPDATE bot_chamados SET situacao = 'perdido', fim_em = ? WHERE situacao IN ('enviando', 'fila', 'trabalhando')", (_iso(),))
        conn.execute("DELETE FROM bot_chamados WHERE criado_em < ?", (_iso(time.time() - CHAMADOS_GUARDA_DIAS * 86400),))
        conn.execute("DELETE FROM bot_vigias WHERE ate < ?", (_iso(),))
        conn.commit()

    def ms(self) -> Membros:
        return Membros(self.st())

    @property
    def sala(self) -> Any:
        return getattr(self.app.state, "openbot", None)

    def _push(self, tid: str | None, **extra: Any) -> None:
        self.app.state.push.publicar("bots", tid, **extra)

    # ---- visitas -----------------------------------------------------------------------------------
    def tocar(self, tid: str | None, membro: dict[str, Any], o_que: str) -> None:
        """O bot usou uma ferramenta nesta aba. Publica quando chega ou muda o que faz, não a cada batida."""
        if not tid:
            return
        agora = time.time()
        with self.trava:
            daba = self.visitas.setdefault(tid, {})
            v = daba.get(membro["id"])
            viva = v is not None and agora - v["em"] < VISITA_S
            novo = not viva or v["o_que"] != o_que or agora - v["publicado"] > VISITA_S / 3
            daba[membro["id"]] = {"agente_id": membro["agente_id"], "nome": membro["nome"], "o_que": o_que, "em": agora,
                                  "desde": v["desde"] if viva else agora, "publicado": agora if novo else v["publicado"]}
            self.rastros.setdefault(tid, {})[membro["agente_id"]] = {"nome": membro["nome"], "em": agora}
        if novo:
            self._push(tid)

    def resumo(self, tid: str) -> list[dict[str, Any]]:
        """O que está vivo agora nesta aba, para GET /api/terminais (só memória: roda a cada consulta)."""
        agora = time.time()
        with self.trava:
            daba = self.visitas.get(tid)
            chamados = list((self.abertos.get(tid) or {}).values())
            vivas = []
            if daba:
                for mid in [k for k, v in daba.items() if agora - v["em"] >= VISITA_S]:
                    del daba[mid]
                if not daba:
                    self.visitas.pop(tid, None)
                vivas = [dict(v) for v in daba.values()]
        saida = [{"agente_id": c["agente_id"], "nome": c["nome"], "sentido": c["origem"], "o_que": "pensando", "desde": c["criado_em"]}
                 for c in chamados]
        pensando = {c["agente_id"] for c in chamados}
        saida += [{"agente_id": v["agente_id"], "nome": v["nome"], "sentido": "bot", "o_que": v["o_que"], "desde": _iso(v["desde"])}
                  for v in vivas if v["agente_id"] not in pensando]
        return saida

    def rastro(self, tid: str) -> list[dict[str, Any]]:
        """Quem passou pela aba há pouco e já não está: o mais recente primeiro."""
        agora = time.time()
        with self.trava:
            daba = self.rastros.get(tid)
            if not daba:
                return []
            for aid in [a for a, x in daba.items() if agora - x["em"] >= RASTRO_S]:
                del daba[aid]
            passou = sorted(daba.items(), key=lambda kv: -kv[1]["em"])
        aqui = {b["agente_id"] for b in self.resumo(tid)}
        return [{"agente_id": aid, "nome": x["nome"], "em": _iso(x["em"])} for aid, x in passou if aid not in aqui]

    def esquecer_aba(self, tid: str) -> None:
        with self.trava:
            self.rastros.pop(tid, None)
            self.visitas.pop(tid, None)
            self.estados.pop(tid, None)

    # ---- chamados ----------------------------------------------------------------------------------
    def abrir_chamado(self, tid: str, sid: str | None, agente_id: str, nome: str, origem: str, texto: str) -> int:
        agora = _iso()
        conn = self.st().conn
        cid = int(conn.execute(
            "INSERT INTO bot_chamados (tid, session_id, agente_id, nome, origem, texto, situacao, criado_em) VALUES (?,?,?,?,?,?,'enviando',?)",
            (tid, sid, agente_id, nome, origem, _cortar(texto, TEXTO_MAX), agora)).lastrowid)
        conn.commit()
        with self.trava:
            self.abertos.setdefault(tid, {})[cid] = {"agente_id": agente_id, "nome": nome, "origem": origem, "criado_em": agora}
        self._push(tid)
        return cid

    def ligar_entrega(self, cid: int, did: str) -> None:
        with self.trava:
            cedo = self.cedo.pop(str(did), None)
            if cedo is None:
                self.por_entrega[str(did)] = cid
        if cedo is not None:  # o polling da sala viu o fim antes de sabermos o id
            self._encerrar(cid, *cedo)
            return
        self.st().conn.execute("UPDATE bot_chamados SET situacao = 'trabalhando', entrega = ? WHERE id = ? AND situacao = 'enviando'", (did, cid))
        self.st().conn.commit()

    def fechar_chamado(self, cid: int, situacao: str, resposta: str = "", avisar: bool = True) -> None:
        conn = self.st().conn
        conn.execute("UPDATE bot_chamados SET situacao = ?, resposta = ?, fim_em = ? WHERE id = ?",
                     (situacao, _cortar(resposta, 60_000) or None, _iso(), cid))
        conn.commit()
        c = self.st()._one("SELECT * FROM bot_chamados WHERE id = ?", (cid,))
        if c is None:
            return
        with self.trava:
            daba = self.abertos.get(c["tid"])
            if daba:
                daba.pop(cid, None)
                if not daba:
                    self.abertos.pop(c["tid"], None)
            self.rastros.setdefault(c["tid"], {})[c["agente_id"]] = {"nome": c["nome"], "em": time.time()}
        self._push(c["tid"], chamado={"id": cid, "nome": c["nome"], "origem": c["origem"], "situacao": situacao} if avisar else None)

    def ao_fim(self, aid: str, did: str, status: str, resposta: str) -> None:
        """Do polling da sala do OpenBot: a entrega acabou."""
        with self.trava:
            cid = self.por_entrega.pop(str(did), None)
            if cid is None:  # conversa comum da sala, ou um chamado que ainda não ligou a entrega
                self.cedo[str(did)] = (status, resposta)
                while len(self.cedo) > 20:
                    self.cedo.pop(next(iter(self.cedo)))
                return
        self._encerrar(cid, status, resposta)

    def _encerrar(self, cid: int, status: str, resposta: str) -> None:
        ok = status == "completed"
        self.fechar_chamado(cid, "respondeu" if ok else "perdido" if status == "perdida" else "falhou", resposta if ok else "")

    def chamar(self, term: Any, agente_id: str, texto: str, idioma: str) -> dict[str, Any]:
        """O usuário chama um bot a partir da aba. Vai junto o mínimo para o bot saber de que aba se fala; com o kit, ele
        lê o resto sozinho. Um bot sem leitura deste Projeto não recebe trecho nenhum dele."""
        sala = self.sala
        texto = (texto or "").strip()
        if not texto:
            raise HTTPException(400, M("openbot.texto_vazio"))
        if len(texto) > TEXTO_MAX:
            raise HTTPException(400, M("openbot.texto_longo", kb=TEXTO_MAX // 1000))
        if sala is None or not sala.cfg.get("ligado"):
            raise HTTPException(503, M("openbot.nao_configurado"))
        with sala.trava:
            agente = dict(sala.agentes.get(agente_id) or {})
        if not agente:
            raise HTTPException(404, M("openbot.agente_sumiu"))
        ms = self.ms()
        membro = ms.por_agente(agente_id)
        membro = membro if membro and not membro["revogado_em"] else None
        if membro is not None and not ms.pode_ler_projeto(membro, term.hub_id):
            raise HTTPException(403, M("bots.sem_leitura", nome=agente["nome"]))
        r = self.g.resumo_terminal(term)
        try:
            agora = self.g.bordo_da_aba(term.tid).get("agora") or {}
        except HTTPException:
            agora = {}
        curto = tunel.id_curto(term.tid)
        linhas = [i18n.t("bots.chamado_cabeca", idioma, aba=curto, titulo=r.get("titulo_sessao") or r.get("titulo") or "—",
                         projeto=r.get("hub_nome") or "—", pasta=str(term.lancamento.cwd or "—"),
                         agente=r.get("cli_nome") or r.get("cli") or "—", estado=r.get("estado") or "—")]
        for chave, campo in (("bots.chamado_pedido", "ultimo_prompt"), ("bots.chamado_resposta", "ultima_resposta")):
            if agora.get(campo):
                linhas.append(i18n.t(chave, idioma, texto=_cortar(agora[campo], TRECHO)))
        if membro is not None:
            linhas.append(i18n.t("bots.chamado_kit", idioma, aba=curto))
        linhas.append(i18n.t("bots.chamado_texto", idioma, texto=texto))
        cid = self.abrir_chamado(term.tid, r.get("session_id"), agente_id, agente["nome"], "voce", texto)
        try:
            e = sala.enviar(agente_id, "\n\n".join(linhas))
        except ErroOpenBot as exc:
            self.fechar_chamado(cid, "falhou", avisar=False)
            status, chave, vars_ = exc.http()
            raise HTTPException(status, M(chave, **vars_)) from None
        did = str((e.get("entrega") or {}).get("id") or "")
        if did:
            self.ligar_entrega(cid, did)
        else:
            self.fechar_chamado(cid, "perdido", avisar=False)
        return {"ok": True, "id": cid}

    # ---- o que o Bordo mostra ----------------------------------------------------------------------
    def da_aba(self, tid: str) -> dict[str, Any] | None:
        """Seção OpenBot do Bordo. None com a integração desligada e nada no histórico desta aba."""
        sala = self.sala
        ligado = bool(sala is not None and sala.cfg.get("ligado"))
        term = self.app.state.terminais.obter(tid)
        sid = (term.lancamento.session_id if term is not None else None) or "-"  # o histórico segue a conversa: reabrir troca a aba
        chamados = self.st()._all(
            "SELECT id, agente_id, nome, origem, texto, situacao, resposta, criado_em, fim_em FROM bot_chamados WHERE tid = ? OR session_id = ? ORDER BY id DESC LIMIT ?",
            (tid, sid, CHAMADOS_POR_ABA))
        atividade = self.st()._all(
            "SELECT a.ts, a.ferramenta, a.ok, a.detalhe, m.nome, m.agente_id FROM membros_atividade a JOIN membros_externos m ON m.id = a.membro_id "
            "WHERE a.tid IN (SELECT ? UNION SELECT tid FROM (SELECT DISTINCT tid FROM eventos WHERE session_id = ?)) "
            "ORDER BY a.id DESC LIMIT 12", (tid, sid))
        if not ligado and not chamados and not atividade:
            return None
        agentes: list[dict[str, Any]] = []
        conectado = False
        if ligado:
            with sala.trava:
                conectado = bool(sala.estado.get("conectado"))
                conhecidos = [(a["id"], a["nome"], sala._estado_agente(a["id"])[0]) for a in sala.agentes.values()]
            com_kit = {m["agente_id"]: m for m in self.ms().listar(ativos=True) if m["kit_em"]}
            hub = term.hub_id if term is not None else None
            for aid, nome, est in conhecidos:
                m = com_kit.get(aid)
                agentes.append({"id": aid, "nome": nome, "estado": est, "kit": m is not None, "nivel": m["nivel"] if m else None,
                                "le_projeto": m is None or self.ms().pode_ler_projeto(m, hub)})
            agentes.sort(key=lambda a: (not a["kit"], a["nome"].casefold()))
        for x in atividade:
            x["ok"] = bool(x["ok"])
        return {"ligado": ligado, "conectado": conectado, "agentes": agentes, "vivos": self.resumo(tid),
                "chamados": chamados, "atividade": atividade}

    # ---- vigias (avisar_me) ------------------------------------------------------------------------
    def vigias_de(self, mid: int) -> list[dict[str, Any]]:
        linhas = self.st()._all("SELECT id, eventos, hub_id, tid, criado_em, ate, avisos FROM bot_vigias WHERE membro_id = ? AND ate > ? ORDER BY id",
                                (mid, _iso()))
        for v in linhas:
            v["eventos"] = json.loads(v["eventos"])
        return linhas

    def vigiar(self, m: dict[str, Any], eventos: list[str], hub_id: int | None, tid: str | None, horas: float) -> dict[str, Any]:
        ev = [e for e in EVENTOS if e in (eventos or [])]
        if not ev:
            raise HTTPException(400, M("bots.vigia_eventos", eventos=", ".join(EVENTOS)))
        if len(self.vigias_de(m["id"])) >= VIGIAS_POR_MEMBRO:
            raise HTTPException(409, M("bots.vigia_muitas", n=VIGIAS_POR_MEMBRO))
        ate = _iso(time.time() + max(0.25, min(float(VIGIA_HORAS_MAX), float(horas or 8))) * 3600)
        conn = self.st().conn
        vid = int(conn.execute("INSERT INTO bot_vigias (membro_id, eventos, hub_id, tid, criado_em, ate) VALUES (?,?,?,?,?,?)",
                               (m["id"], json.dumps(ev), hub_id, tid, _iso(), ate)).lastrowid)
        conn.commit()
        self.acordar()
        return {"id": vid, "eventos": ev, "ate": ate}

    def parar_vigia(self, mid: int, vid: int | None = None) -> int:
        conn = self.st().conn
        n = conn.execute("DELETE FROM bot_vigias WHERE membro_id = ?" + (" AND id = ?" if vid is not None else ""),
                         (mid,) if vid is None else (mid, vid)).rowcount
        conn.commit()
        return n

    def _ativas(self) -> list[dict[str, Any]]:
        linhas = self.st()._all("SELECT * FROM bot_vigias WHERE ate > ? AND avisos < ?", (_iso(), VIGIA_TOTAL))
        for v in linhas:
            v["eventos"] = json.loads(v["eventos"])
        return linhas

    def passo_vigias(self) -> int:
        """Uma rodada: compara estados, junta o que interessa a cada bot e manda o que já amadureceu. Devolve as ativas."""
        ativas = self._ativas()
        if not ativas:
            self.estados.clear()
            self.juntando.clear()
            return 0
        ms, agora = self.ms(), time.time()
        membros = {m["id"]: m for m in ms.listar(ativos=True)}
        idioma = i18n.idioma_salvo(self.st()) or i18n.PADRAO
        vistos = set()
        for term in self.app.state.terminais.listar():
            if term.lancamento.modo == "shell":
                continue
            vistos.add(term.tid)
            r = self.g.resumo_terminal(term)
            ev = evento_da_mudanca(self.estados.get(term.tid), r.get("estado"))
            self.estados[term.tid] = r.get("estado")
            if ev is None:
                continue
            for v in ativas:
                m = membros.get(v["membro_id"])
                if (m is None or ev not in v["eventos"] or (v["tid"] and v["tid"] != term.tid)
                        or (v["hub_id"] is not None and v["hub_id"] != term.hub_id)
                        or not ms.tem_nivel(m, "conversa") or not ms.pode_ler_projeto(m, term.hub_id)):
                    continue
                j = self.juntando.setdefault(m["id"], {"desde": agora, "linhas": {}, "vigias": set()})
                j["vigias"].add(v["id"])
                j["linhas"][term.tid] = i18n.t(f"bots.aviso_{ev}", idioma, aba=tunel.id_curto(term.tid),
                                              titulo=r.get("titulo_sessao") or r.get("titulo") or "—", projeto=r.get("hub_nome") or "—",
                                              detalhe=_cortar(r.get("detalhe"), 200) or "—")
        for tid in set(self.estados) - vistos:
            del self.estados[tid]
        for mid, j in list(self.juntando.items()):
            if agora - j["desde"] >= VIGIA_JUNTAR_S and self._pode_avisar(mid, agora):
                del self.juntando[mid]
                self._avisar(membros.get(mid), j, idioma)
        return len(ativas)

    def _pode_avisar(self, mid: int, agora: float) -> bool:
        linhas = self.st()._all("SELECT ts FROM membros_atividade WHERE membro_id = ? AND ferramenta = 'aviso' AND ts >= ? ORDER BY id DESC",
                                (mid, _iso(agora - 3600)))
        if len(linhas) >= VIGIA_POR_HORA:
            return False
        ultimo = estado._ts(linhas[0]["ts"]) if linhas else None
        return ultimo is None or agora - ultimo >= VIGIA_INTERVALO_S

    def _avisar(self, m: dict[str, Any] | None, j: dict[str, Any], idioma: str) -> None:
        sala = self.sala
        if m is None or sala is None or not sala.cfg.get("ligado"):
            return
        texto = i18n.t("bots.aviso_cabeca", idioma) + "\n" + "\n".join(j["linhas"].values()) + "\n\n" + i18n.t("bots.aviso_pe", idioma)
        ok, detalhe = True, None
        try:
            sala.enviar(m["agente_id"], texto)
        except ErroOpenBot as e:
            ok, detalhe = False, e.tipo
        marcas = ",".join("?" * len(j["vigias"]))
        self.st().conn.execute(f"UPDATE bot_vigias SET avisos = avisos + 1 WHERE id IN ({marcas})", tuple(j["vigias"]))
        self.st().conn.commit()
        for tid in j["linhas"]:
            self.ms().registrar(m["id"], "aviso", tid, ok=ok, detalhe=detalhe)
            self._push(tid)

    def acordar(self) -> None:
        if os.environ.get("CO_VIGIAS_AUTO", "1") == "0":
            return  # testes chamam passo_vigias()
        with self.trava:
            if self._thread is None or not self._thread.is_alive():
                self._parar.clear()
                self._thread = threading.Thread(target=self._rodar, daemon=True, name="bots-vigias")
                self._thread.start()

    def parar(self) -> None:
        self._parar.set()

    def _rodar(self) -> None:
        """Só existe enquanto há vigia ativa."""
        try:
            while not self._parar.is_set():
                try:
                    if not self.passo_vigias():
                        return
                except Exception:  # noqa: BLE001 — uma rodada ruim não cala as próximas
                    from . import hook
                    hook._log_excecao()
                self._parar.wait(VIGIA_PASSO_S)
        finally:
            try:
                self.st().liberar_thread()
            except Exception:  # noqa: BLE001
                pass


def registrar(app: Any, st: Callable[[], Any], g: Any) -> Bots:
    bots = Bots(app, st, g)
    app.state.bots = bots
    if bots._ativas():
        bots.acordar()

    def _term(tid: str) -> Any:
        term = app.state.terminais.obter(tid)
        if term is None:
            raise HTTPException(404, M("aba.nao_encontrada"))
        return term

    @app.get("/api/terminais/{tid}/bots")
    def bots_da_aba(tid: str) -> dict[str, Any]:
        _term(tid)
        return bots.da_aba(tid) or {"ligado": False, "conectado": False, "agentes": [], "vivos": [], "chamados": [], "atividade": []}

    @app.post("/api/terminais/{tid}/bots/chamar", status_code=202)
    def chamar_bot(tid: str, body: ChamarIn) -> dict[str, Any]:
        return bots.chamar(_term(tid), body.agente_id, body.texto, i18n.idioma_salvo(st()) or i18n.PADRAO)

    @app.delete("/api/terminais/{tid}/bots/chamados/{cid}")
    def tirar_chamado(tid: str, cid: int) -> dict[str, bool]:
        """Tira da lista do Bordo (a conversa segue na sala do OpenBot)."""
        c = st()._one("SELECT id, situacao FROM bot_chamados WHERE id = ? AND (tid = ? OR session_id = ?)", (cid, tid, _term(tid).lancamento.session_id or "-"))
        if c is None:
            raise HTTPException(404, M("bots.chamado_nao_encontrado"))
        if c["situacao"] in ABERTAS:
            bots.fechar_chamado(cid, "perdido", avisar=False)
        st().conn.execute("DELETE FROM bot_chamados WHERE id = ?", (cid,))
        st().conn.commit()
        bots._push(tid)
        return {"ok": True}

    @app.delete("/api/membros/{mid}/vigias/{vid}")
    def parar_vigia_do_painel(mid: int, vid: int) -> dict[str, Any]:
        n = bots.parar_vigia(mid, vid)
        if n:
            bots.ms().registrar(mid, "vigia_parada", None, ok=True, detalhe="usuario")
        return {"ok": True, "n": n}

    return bots
