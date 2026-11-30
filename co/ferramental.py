"""Ferramental do Cais para agentes externos (OpenBot): rotas, ponte do túnel e kit de boas-vindas.

Rotas de membro (/api/membro/*): só o token de MEMBRO (header X-Cais-Membro ou Authorization: Bearer cais_m_…).
O middleware de server.py deixa esse prefixo passar sem o token principal e cada rota confere o membro aqui; o
token principal não abre nada nessas rotas, e o de membro não abre nenhuma outra. Nível, projetos, limite por hora,
marca "[OpenBot · Nome]" e as travas de diálogo vivem aqui no servidor (o bot pode ler o membro.json e chamar HTTP
direto: nada disso pode morar no co/cais_mcp.py).

| Nível     | Rotas |
|-----------|-------|
| leitura   | GET eu, estrutura, abas/{tid}, abas/{tid}/ler, abas/{tid}/tarefas, bordo, mudancas |
| conversa  | GET tunel/pares, tunel/pendentes; POST tunel/ler, tunel/enviar |
| controle  | POST abas/{tid}/escrever, abas (abrir), abas/{tid}/interromper; abas/{tid}/responder (chave à parte) |

Gestão (token principal): /api/membros/*, /api/preferencias/membros-kit.

Ponte do túnel: uma mensagem de aba para `ob:<Nome>` vira POST messages no OpenBot (co/openbot.py); a resposta
(entrega "completed") volta pelo túnel, do bot para a aba que perguntou, com as travas do túnel (limite, pausa,
saltos). Se a integração com o OpenBot está desligada, a mensagem fica na fila e o bot a lê por mensagens().
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException, Request
from pydantic import BaseModel

from . import chat, chat_tarefas, clis, config, i18n, launcher, tunel
from .i18n import M
from .membros import (
    HEADER, KIT_PADRAO, LIMITE_HORA, MODOS_KIT, NIVEIS, PREF_KIT, Membros, MembroErro, agora_iso, caminho_credencial,
    credencial_dto, dar_boas_vindas, estado_kit, gravar_credencial, instalar_skill, normalizar_kit,
    pasta_agentes_padrao, pasta_do_agente, revogar_kit, skill_instalada,
)
from .openbot import ErroOpenBot

TEXTO_MAX = 4000            # escrever(): uma linha digitada no terminal
TAREFA_MAX = 4000           # abrir_aba(tarefa=…)
LER_TURNOS_MAX = 30
CAUDA_TERMINAL = 16000
SEM_DIGITAR_S = 4.0         # escrever() espera o usuário parar de digitar na aba
OCUPADA_APOS_ESCRITA_S = 8.0  # depois de um escrever(), a aba conta como ocupada (CLIs sem hooks completos)
# escrever() só com a aba nestes estados (lista de permitidos, como a entrega automática do túnel): qualquer outro
# (sem eventos ainda, erro, encerrado, desconhecido) recusa
ESTADOS_LIVRES = ("concluido", "ocioso", "aguardando_subagentes")

_ANSI = re.compile(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1bP[^\x1b]*\x1b\\|\x1b[@-Z\\-_]")
# diálogo de confiança na pasta (Claude, Codex, Gemini, Cursor): nunca escrever, interromper ou responder com ele à vista
_RE_CONFIANCA = re.compile(
    r"trust\s*(?:the\s*(?:files|contents)\s*(?:in|of)\s*)?this\s*(?:folder|directory|workspace|project)"
    r"|do\s*you\s*trust|workspace\s*trust|confiar\s*nesta\s*pasta",
    re.I,
)
# menu do TUI (opção marcada com ❯ e rodapé de confirmação): o mesmo critério do static/compositor.js
_RE_OPCAO = re.compile(r"❯\s*(?:\d+\.\s*\S|Yes\b|No\b)")
_RE_RODAPE = re.compile(r"Enter\s*to\s*confirm|Esc\s*to\s*cancel", re.I)
JANELA_DIALOGO = 2500


def texto_da_tela(bruto: str) -> str:
    """O texto do PTY sem sequências de controle (cada uma vira espaço: o TUI usa movimento de cursor como espaço)."""
    t = _ANSI.sub(" ", bruto or "")
    t = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", t)
    return re.sub(r"[ \t]+", " ", t)


def dialogo_na_tela(term: Any) -> str | None:
    """"confianca" | "menu" | None, pela cauda do PTY (o servidor não tem o buffer do xterm). Erra para o lado
    seguro: um diálogo antigo ainda na cauda também trava."""
    try:
        cauda = texto_da_tela(term.cauda_buffer(12000))[-JANELA_DIALOGO:]
    except Exception:  # noqa: BLE001
        return "menu"  # sem ler a tela, não escreve
    if _RE_CONFIANCA.search(cauda):
        return "confianca"
    if _RE_OPCAO.search(cauda) and _RE_RODAPE.search(cauda):
        return "menu"
    return None


def branch_rapido(pasta: str | None) -> str | None:
    """Branch atual lendo .git/HEAD (sem subprocesso); None fora de um repositório."""
    if not pasta:
        return None
    p = Path(pasta)
    for d in [p, *p.parents][:12]:
        g = d / ".git"
        try:
            if g.is_file():
                linha = g.read_text(encoding="utf-8", errors="replace").strip()
                if linha.startswith("gitdir:"):
                    g = (d / linha[7:].strip()).resolve()
            head = (g / "HEAD").read_text(encoding="utf-8", errors="replace").strip() if g.is_dir() else None
        except OSError:
            head = None
        if head:
            return head[16:] if head.startswith("ref: refs/heads/") else head[:8]
    return None


@dataclass
class Ganchos:
    """O que o ferramental usa de dentro de criar_app (server.py)."""
    tun: Callable[[], Any]
    resumo_terminal: Callable[[Any], dict[str, Any]]
    pares_de: Callable[[str], dict[str, Any]]
    ler_de: Callable[[str, str], dict[str, Any]]
    distribuir: Callable[[dict[str, Any], str, str], None]
    rotulo_aba: Callable[[str, str], str]
    chat_fonte: Callable[[Any], tuple[Any, Any]]
    pode_digitar: Callable[[str], bool]
    escrever_no_terminal: Callable[..., None]
    perfil_do_terminal: Callable[[Any], Any]
    abrir: Callable[..., Any]
    hub_ou_404: Callable[[int], dict[str, Any]]
    eh_workspace: Callable[[Any], bool]
    pasta_por_alias: Callable[[dict[str, Any], str], str]
    bordo_da_aba: Callable[[str], dict[str, Any]]
    idioma_do_app: Callable[[Request], str]
    idioma: Callable[[Request], str]


# corpos (nível do módulo: o FastAPI resolve as anotações com `from __future__ import annotations`)
class EnviarIn(BaseModel):
    para: str
    texto: str
    canal: int | None = None


class EscreverIn(BaseModel):
    texto: str


class AbrirIn(BaseModel):
    projeto: str
    cli: str | None = None
    pasta: str | None = None
    tarefa: str | None = None


class ResponderIn(BaseModel):
    opcao: str
    pedido: str | None = None


class BoasVindasIn(BaseModel):
    agente_id: str
    nome: str | None = None
    nivel: str | None = None
    projetos_controle: list[int] | None = None
    instalar_skill: bool = True


class MembroPatch(BaseModel):
    nivel: str | None = None
    projetos_controle: list[int] | None = None
    projetos_leitura: list[int] | None = None
    leitura_todos: bool | None = None
    responder_pedidos: bool | None = None


class RevogarIn(BaseModel):
    remover_skill: bool = False


class KitPrefIn(BaseModel):
    modo: str | None = None
    nivel_padrao: str | None = None


def marca(m: dict[str, Any]) -> str:
    return f"[OpenBot · {tunel.linha_terminal(m['nome'])}]"


def _cortar_bytes(texto: str, limite: int) -> str:
    b = texto.encode("utf-8")
    if len(b) <= limite:
        return texto
    return b[: limite - 3].decode("utf-8", errors="ignore") + "…"


# =========================================================================
# ponte túnel ↔ OpenBot
# =========================================================================

class Ponte:
    def __init__(self, app: Any, st: Callable[[], Any], g: Ganchos) -> None:
        self.app = app
        self.st = st
        self.g = g
        self.pontes: dict[str, dict[str, Any]] = {}   # did → {mid, par, de, canal, membro_id}
        self.trava = threading.Lock()
        self.sincrono = False  # testes: encaminha na mesma thread

    def encaminhar_ao_bot(self, mid: int, par: str, idioma: str) -> None:
        if self.sincrono:
            self._encaminhar(mid, par, idioma)
            return
        threading.Thread(target=self._encaminhar, args=(mid, par, idioma), name="cais-ponte-ob", daemon=True).start()

    def _encaminhar(self, mid: int, par: str, idioma: str) -> None:
        try:
            sala = getattr(self.app.state, "openbot", None)
            if sala is None or not sala.cfg.get("ligado"):
                return  # fica na fila: o bot lê por mensagens()
            ms = Membros(self.st())
            membro = ms.por_par(par)
            if membro is None or membro["revogado_em"]:
                return
            t = self.g.tun()
            m = t.mensagem(mid)
            if m is None:
                return
            with self.app.state.tunel_trava:
                if not t.marcar_entregue(mid, par):
                    return  # o bot já leu por mensagens()
            texto = i18n.t("ferramental.ponte_entrada", idioma, de=self.g.rotulo_aba(m["de_tid"], idioma),
                           texto=m["texto"], par=par)
            try:
                r = sala.enviar(membro["agente_id"], _cortar_bytes(texto, 28000))
            except ErroOpenBot as e:
                # volta para a fila (o bot ainda pode ler por mensagens())
                self.st().conn.execute(
                    "UPDATE tunel_entregas SET entregue_em = NULL, lida_em = NULL WHERE mensagem_id = ? AND tid = ?", (mid, par))
                self.st().conn.execute("UPDATE tunel_mensagens SET entregue_em = NULL, lida_em = NULL WHERE id = ?", (mid,))
                self.st().conn.commit()
                ms.registrar(membro["id"], "ponte_entrada", m["de_tid"], ok=False, detalhe=e.tipo)
                return
            did = str((r.get("entrega") or {}).get("id") or "")
            if did:
                with self.trava:
                    self.pontes[did] = {"mid": mid, "par": par, "de": m["de_tid"], "canal": m["canal_id"],
                                        "membro_id": membro["id"]}
            ms.registrar(membro["id"], "ponte_entrada", m["de_tid"], ok=True)
            self.app.state.push.publicar("tunel", par, canal=m["canal_id"])
        except Exception:  # noqa: BLE001 — a ponte nunca derruba o túnel
            import logging
            logging.getLogger("cais.ferramental").exception("ponte: falha ao encaminhar ao OpenBot")
        finally:
            if not self.sincrono:
                try:
                    self.st().liberar_thread()
                except Exception:  # noqa: BLE001
                    pass

    def ao_fim(self, aid: str, did: str, status: str, resposta: str) -> None:
        """Do polling da sala: a entrega acabou. Resposta de uma pergunta do túnel volta pelo túnel."""
        with self.trava:
            info = self.pontes.pop(str(did), None)
        if info is None or status != "completed" or not (resposta or "").strip() or info["de"] == tunel.VOCE:
            return
        ms = Membros(self.st())
        membro = ms.obter(info["membro_id"])
        if membro is None or membro["revogado_em"]:
            return
        texto = _cortar_bytes(f"{marca(membro)} {resposta.strip()}", tunel.MAX_BYTES)
        t = self.g.tun()
        try:
            m = t.enviar(info["par"], texto, para=info["de"], canal_id=info["canal"])
        except tunel.TunelErro as e:
            ms.registrar(membro["id"], "ponte_resposta", info["de"], ok=False, detalhe=str(e)[:200])
            return
        ms.registrar(membro["id"], "ponte_resposta", info["de"], ok=True)
        self.g.distribuir(m, info["par"], i18n.idioma_salvo(self.st()) or i18n.PADRAO)


# =========================================================================
# rotas
# =========================================================================

def registrar(app: Any, st: Callable[[], Any], g: Ganchos) -> Ponte:
    ponte = Ponte(app, st, g)
    app.state.ferramental = ponte
    app.state.openbot_agentes_dir = None  # None = OPENBOT_AGENTS_DIR ou ~/OpenBot/Agents (testes trocam)
    app.state.membros_novos = 0

    def ms() -> Membros:
        return Membros(st())

    def base_agentes() -> Path:
        d = app.state.openbot_agentes_dir
        return Path(d) if d else pasta_agentes_padrao()

    def falha(e: MembroErro) -> HTTPException:
        return HTTPException(e.status, i18n.de_excecao(e))

    def kit_cfg() -> dict[str, Any]:
        return normalizar_kit(st().preferencia(PREF_KIT))

    # ---- ganchos da sala do OpenBot ------------------------------------------------------------------
    sala = getattr(app.state, "openbot", None)

    def info_kit(aid: str) -> dict[str, Any]:
        return estado_kit(ms(), aid)

    def ao_agentes(lista: list[dict[str, Any]]) -> bool:
        """Lista de agentes que deu certo (thread do polling): órfãos, agentes novos e o kit automático."""
        membros = ms()
        mudou = bool(membros.marcar_orfaos({a["id"] for a in lista}))
        cfg = kit_cfg()
        novos = [a for a in lista if membros.por_agente(a["id"]) is None]
        aplicados = []
        if cfg["modo"] == "automatico":
            for a in list(novos):
                try:
                    r = dar_boas_vindas(membros, base_agentes(), a["id"], a.get("nome") or a["id"], cfg["nivel_padrao"],
                                        config.data_dir())
                except MembroErro:
                    continue  # sem pasta do agente (ou id estranho): fica com o botão "Dar boas-vindas"
                membros.registrar(r["membro"]["id"], "kit_automatico", None, ok=True, detalhe=r["aviso"])
                aplicados.append({"nome": r["membro"]["nome"], "aviso": r["aviso"], "agente": a["id"]})
                novos.remove(a)
                mudou = True
        n = len(novos)
        if n != app.state.membros_novos or aplicados:
            app.state.membros_novos = n
            app.state.push.publicar("openbot", None, kit={"novos": n, "aplicados": aplicados})
        return mudou

    if sala is not None:
        sala.info_kit = info_kit
        sala.ao_agentes = ao_agentes
        sala.ao_fim_entrega = ponte.ao_fim

    # ---- autenticação de membro -----------------------------------------------------------------------
    def membro_da_req(request: Request) -> dict[str, Any]:
        token = request.headers.get(HEADER) or ""
        if not token:
            auth = request.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                token = auth[7:]
        m = ms().por_token(token)
        if m is None:
            raise HTTPException(401, M("membro.token_invalido"))
        return m

    def exigir_nivel(m: dict[str, Any], nivel: str) -> None:
        if not Membros.tem_nivel(m, nivel):
            raise HTTPException(403, M("membro.nivel_baixo", nivel=nivel))

    def acao(m: dict[str, Any], ferramenta: str, tid: str | None, fn: Callable[[], Any], escrita: bool = False,
             detalhe: str | None = None) -> Any:
        if escrita:
            try:
                ms().exigir_cota(m)
            except MembroErro as e:
                ms().registrar(m["id"], ferramenta, tid, ok=False, detalhe="limite", escrita=False)
                raise falha(e) from None
        try:
            r = fn()
        except HTTPException as e:
            ms().registrar(m["id"], ferramenta, tid, ok=False, detalhe=str(e.detail)[:200], escrita=False)
            raise
        except MembroErro as e:
            ms().registrar(m["id"], ferramenta, tid, ok=False, detalhe=str(e)[:200], escrita=False)
            raise falha(e) from None
        except tunel.TunelErro as e:
            ms().registrar(m["id"], ferramenta, tid, ok=False, detalhe=str(e)[:200], escrita=False)
            raise HTTPException(e.status, i18n.de_excecao(e)) from None
        ms().registrar(m["id"], ferramenta, tid, ok=True, detalhe=detalhe, escrita=escrita)
        return r

    def aba_de(m: dict[str, Any], tid: str) -> Any:
        term = app.state.terminais.obter(tid)
        if term is None:
            # id curto (6+) de uma aba visível ao membro
            achados = [x for x in app.state.terminais.listar() if len(tid) >= 4 and x.tid.startswith(tid)]
            term = achados[0] if len(achados) == 1 else None
        if term is None or term.lancamento.modo == "shell" or not ms().pode_ler_projeto(m, term.hub_id):
            raise HTTPException(404, M("aba.nao_encontrada"))
        return term

    def aba_controle(m: dict[str, Any], tid: str) -> Any:
        exigir_nivel(m, "controle")
        term = aba_de(m, tid)
        if not ms().pode_controlar_projeto(m, term.hub_id):
            raise HTTPException(403, M("membro.projeto_fora"))
        return term

    def resumo_aba(term: Any) -> dict[str, Any]:
        r = g.resumo_terminal(term)
        return {
            "tid": term.tid, "id": tunel.id_curto(term.tid), "titulo": r.get("titulo_sessao") or r.get("titulo"),
            "agente": r.get("cli_nome") or r.get("cli"), "cli": r.get("cli"), "modo": r.get("modo"),
            "estado": r.get("estado"), "estado_desde": r.get("estado_desde"), "precisa_de_voce": r.get("precisa_de_voce"),
            "projeto": r.get("hub_nome"), "projeto_id": term.hub_id, "grupo_aba_id": r.get("grupo_aba_id"),
            "pasta": str(term.lancamento.cwd or "") or None, "branch": branch_rapido(term.lancamento.cwd),
            "vivo": r.get("vivo"), "subagentes_ativos": len(r.get("subagentes_ativos") or []),
            "tunel_pendentes": r.get("tunel_pendentes"),
        }

    def abas_visiveis(m: dict[str, Any]) -> list[Any]:
        # abas de PowerShell puro ficam de fora (o que o usuário digita ali não é conversa de agente), como no túnel
        return [x for x in app.state.terminais.listar()
                if x.lancamento.modo != "shell" and ms().pode_ler_projeto(m, x.hub_id)]

    # ---- leitura --------------------------------------------------------------------------------------
    @app.get("/api/membro/eu")
    def membro_eu(request: Request) -> dict[str, Any]:
        m = membro_da_req(request)
        d = ms().dto(m)
        d["limite_hora"] = LIMITE_HORA
        d["escritas_na_hora"] = ms().escritas_na_hora(m["id"])
        return d

    @app.get("/api/membro/estrutura")
    def membro_estrutura(request: Request) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            projetos = [{"id": h["id"], "nome": h["nome"], "pasta": h["pasta"], "tipo": h.get("tipo") or "pasta",
                         "controle": ms().pode_controlar_projeto(m, h["id"])}
                        for h in st().listar_hubs() if ms().pode_ler_projeto(m, h["id"])]
            grupos = st()._all("SELECT id, nome FROM grupos_abas WHERE execucao = ? ORDER BY ordem, id", (app.state.execucao,))
            abas = [resumo_aba(x) for x in abas_visiveis(m)]
            ids = {a["grupo_aba_id"] for a in abas}
            ms().marcar(m["id"], estrutura_em=agora_iso())
            return {"eu": {"nome": m["nome"], "par": m["par"], "nivel": m["nivel"]}, "agora": agora_iso(),
                    "projetos": projetos, "grupos": [x for x in grupos if x["id"] in ids], "abas": abas}
        return acao(m, "estrutura", None, fazer)

    @app.get("/api/membro/abas/{tid}")
    def membro_aba(tid: str, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_de(m, tid)
            r = resumo_aba(term)
            pedidos = [{k: p.get(k) for k in ("id", "tipo", "ferramenta", "resumo", "segurando")}
                       for p in app.state.pendentes.abertos(term.tid)]
            r["pedidos"] = pedidos
            r["dialogo"] = dialogo_na_tela(term) if term.lancamento.modo != "shell" else None
            try:
                agora = g.bordo_da_aba(term.tid).get("agora") or {}
            except HTTPException:
                agora = {}
            r["ultimo_prompt"] = (agora.get("ultimo_prompt") or "")[:2000] or None
            r["ultima_resposta"] = (agora.get("ultima_resposta") or "")[:4000] or None
            return r
        return acao(m, "aba", tid, fazer)

    def _item_compacto(it: dict[str, Any]) -> dict[str, Any] | None:
        k = it.get("k")
        if k in ("user", "texto"):
            return {"k": k, "texto": str(it.get("texto") or "")[:4000], "ts": it.get("ts")}
        if k == "ferramenta":
            return {"k": k, "nome": it.get("nome"), "resumo": str(it.get("resumo") or "")[:300] or None}
        if k == "sistema":
            return {"k": k, "sub": it.get("sub"), "texto": str(it.get("texto") or "")[:500]}
        if k == "subagente":
            return {"k": k, "id": it.get("id"), "ultima": it.get("ultima")}
        return None

    @app.get("/api/membro/abas/{tid}/ler")
    def membro_ler(tid: str, request: Request, n: int = 5) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_de(m, tid)
            turnos = max(1, min(LER_TURNOS_MAX, int(n)))
            caminho = None
            if term.lancamento.modo != "shell":
                _sid, caminho = g.chat_fonte(term)
            if caminho is not None:
                j = chat.janela(caminho, chat.fim_seguro(caminho), turnos)
                itens = [x for x in (_item_compacto(i) for i in j.get("itens") or []) if x]
                return {"tid": term.tid, "fonte": "chat", "itens": itens}
            linhas = [x.rstrip() for x in texto_da_tela(term.cauda_buffer(CAUDA_TERMINAL)).splitlines() if x.strip()]
            return {"tid": term.tid, "fonte": "terminal", "texto": "\n".join(linhas[-max(20, turnos * 20):])[-8000:]}
        return acao(m, "ler", tid, fazer)

    @app.get("/api/membro/abas/{tid}/tarefas")
    def membro_tarefas(tid: str, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_de(m, tid)
            r = g.resumo_terminal(term)
            subs = r.get("subagentes_ativos") or []
            caminho = None
            if term.lancamento.modo != "shell":
                _sid, caminho = g.chat_fonte(term)
            itens: list[dict[str, Any]] = []
            if caminho is not None:
                tf = chat_tarefas.Tarefas(caminho)
                tf.notar(chat.janela(caminho, chat.fim_seguro(caminho), 10).get("itens") or [])
                itens = tf.ler()
            return {"tid": term.tid, "tarefas": itens,
                    "subagentes_ativos": [{"nome": s.get("nome"), "descricao": s.get("descricao"), "desde": s.get("desde")}
                                          for s in subs]}
        return acao(m, "tarefas", tid, fazer)

    @app.get("/api/membro/bordo")
    def membro_bordo(request: Request, tid: str | None = None, projeto: str | None = None) -> dict[str, Any]:
        m = membro_da_req(request)

        def resumo_bordo(term: Any) -> dict[str, Any]:
            try:
                b = g.bordo_da_aba(term.tid)
            except HTTPException:
                return {"tid": term.tid}
            arquivos = ((b.get("arquivos") or {}).get("itens") or [])[:40]
            return {
                "tid": term.tid, "agora": b.get("agora"), "recap": b.get("recap"),
                "arquivos": [{"caminho": a.get("caminho"), "acao": a.get("acao") or a.get("tipo")} for a in arquivos],
                "anexos": [{"nome": a.get("nome"), "caminho": a.get("caminho")} for a in b.get("anexos") or []],
                "tripulacao": [{"nome": x.get("nome"), "ativo": x.get("ativo")} for x in (b.get("tripulacao") or [])[:20]],
            }

        def fazer() -> dict[str, Any]:
            if tid:
                return resumo_bordo(aba_de(m, tid))
            if not projeto:
                raise HTTPException(400, M("api.requisicao_invalida", campos="tid|projeto"))
            hub = achar_projeto(projeto)
            if not ms().pode_ler_projeto(m, hub["id"]):
                raise HTTPException(404, M("membro.projeto_desconhecido", projeto=projeto))
            abas = [x for x in abas_visiveis(m) if x.hub_id == hub["id"]]
            return {"projeto": {"id": hub["id"], "nome": hub["nome"], "pasta": hub["pasta"]},
                    "abas": [resumo_bordo(x) for x in abas[:12]]}
        return acao(m, "bordo", tid, fazer)

    @app.get("/api/membro/mudancas")
    def membro_mudancas(request: Request, tid: str | None = None) -> dict[str, Any]:
        """Assinatura leve para aguardar_mudanca(): estado de cada aba visível (ou de uma) + o túnel do membro.
        Não entra na atividade (o MCP consulta a cada segundo)."""
        m = membro_da_req(request)
        alvo = [aba_de(m, tid)] if tid else abas_visiveis(m)
        abas = {}
        for x in alvo:
            r = g.resumo_terminal(x)
            abas[x.tid] = {"estado": r.get("estado"), "desde": r.get("estado_desde"),
                           "titulo": r.get("titulo_sessao") or r.get("titulo")}
        pend = g.tun().pendentes(m["par"]) if Membros.tem_nivel(m, "conversa") else 0
        return {"abas": abas, "tunel_pendentes": pend}

    # ---- conversa (túnel) -----------------------------------------------------------------------------
    @app.get("/api/membro/tunel/pares")
    def membro_pares(request: Request) -> dict[str, Any]:
        m = membro_da_req(request)
        exigir_nivel(m, "conversa")
        return acao(m, "pares", None, lambda: g.pares_de(m["par"]))

    @app.get("/api/membro/tunel/pendentes")
    def membro_pendentes(request: Request) -> dict[str, int]:
        m = membro_da_req(request)
        exigir_nivel(m, "conversa")
        return {"pendentes": g.tun().pendentes(m["par"])}

    @app.post("/api/membro/tunel/ler")
    def membro_ler_tunel(request: Request) -> dict[str, Any]:
        m = membro_da_req(request)
        exigir_nivel(m, "conversa")
        return acao(m, "mensagens", None, lambda: g.ler_de(m["par"], g.idioma(request)))

    @app.post("/api/membro/tunel/enviar")
    def membro_enviar(body: EnviarIn, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)
        exigir_nivel(m, "conversa")

        def fazer() -> dict[str, Any]:
            texto = (body.texto or "").strip()
            if not texto:
                raise HTTPException(400, M("tunel.texto_vazio"))
            msg = g.tun().enviar(m["par"], f"{marca(m)} {texto}", para=body.para, canal_id=body.canal)
            g.distribuir(msg, m["par"], g.idioma_do_app(request))
            return {"id": msg["id"], "canal": msg["canal_id"],
                    "para": tunel.TODOS if not msg["para_tid"] else tunel.id_curto(msg["para_tid"])}
        return acao(m, "enviar", body.para, fazer, escrita=True)

    # ---- controle -------------------------------------------------------------------------------------
    def bloqueio(term: Any) -> str | None:
        """Por que não dá para digitar na aba agora (None = pode). Mesmas guardas do compositor, da voz e da
        entrega automática do túnel, mais o diálogo de confiança lido da tela."""
        if not g.pode_digitar(term.tid):
            return "parada"
        dlg = dialogo_na_tela(term)
        if dlg:
            return dlg
        est = g.resumo_terminal(term).get("estado")
        if est == "aguardando_permissao":
            return "permissao"
        if est == "trabalhando":
            return "ocupada"
        if est not in ESTADOS_LIVRES:
            return "estado"
        if st().ultimo_evento_id(term.tid) <= int(getattr(term, "partida_evento_id", 0) or 0):
            # nenhum evento do agente neste ciclo (hook ou sinal do PTY): aba recém-aberta, e o diálogo de confiança
            # na pasta aparece antes de qualquer hook. Sem sinal, não escreve.
            return "estado"
        if (getattr(term, "rascunho", None) or (0, False))[0] != 0:
            return "rascunho"
        if time.time() - float(getattr(term, "ultima_digitacao", 0) or 0) < SEM_DIGITAR_S:
            return "digitando"
        return None

    MSG_BLOQUEIO = {"parada": "membro.aba_parada", "confianca": "membro.bloqueio_confianca", "menu": "membro.bloqueio_menu",
                    "permissao": "membro.bloqueio_permissao", "ocupada": "membro.bloqueio_ocupada",
                    "rascunho": "membro.bloqueio_rascunho", "digitando": "membro.bloqueio_digitando",
                    "estado": "membro.bloqueio_estado"}

    @app.post("/api/membro/abas/{tid}/escrever")
    def membro_escrever(tid: str, body: EscreverIn, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_controle(m, tid)
            texto = tunel.linha_terminal(body.texto)[:TEXTO_MAX]
            if not texto:
                raise HTTPException(400, M("membro.texto_vazio"))
            # conferir e escrever sob a mesma trava da entrega automática do túnel: duas escritas (ou escrita +
            # entrega) simultâneas não passam juntas pela checagem de aba livre
            with app.state.tunel_trava:
                motivo = bloqueio(term)
                if not motivo and time.time() - float(getattr(term, "membro_escrita_em", 0) or 0) < OCUPADA_APOS_ESCRITA_S:
                    motivo = "ocupada"  # CLIs sem hooks completos não marcam "trabalhando" na hora
                if motivo:
                    raise HTTPException(409, M(MSG_BLOQUEIO[motivo]))
                # a linha inteira (marca com o nome do bot inclusive) sem controle; o Enter atrasado não vai se o
                # usuário digitar nesse meio-tempo (automatico=True), como na entrega automática do túnel
                g.escrever_no_terminal(term, tunel.linha_terminal(f"{marca(m)} {texto}"), automatico=True)
                term.rascunho = (0, False)
                term.membro_escrita_em = time.time()
                if g.perfil_do_terminal(term).caps.hooks == "completo":
                    term.otimista = (time.time(), st().ultimo_evento_id(term.tid))
            return {"ok": True, "tid": term.tid}
        return acao(m, "escrever", tid, fazer, escrita=True)

    def achar_projeto(projeto: str) -> dict[str, Any]:
        alvo = str(projeto or "").strip()
        if alvo.isdigit():
            try:
                return g.hub_ou_404(int(alvo))
            except HTTPException:
                pass
        for h in st().listar_hubs():
            if h["nome"].casefold() == alvo.casefold():
                return g.hub_ou_404(h["id"])
        raise HTTPException(404, M("membro.projeto_desconhecido", projeto=alvo[:80]))

    @app.post("/api/membro/abas")
    def membro_abrir(body: AbrirIn, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)
        exigir_nivel(m, "controle")

        def fazer() -> dict[str, Any]:
            hub = achar_projeto(body.projeto)
            if not ms().pode_controlar_projeto(m, hub["id"]):
                raise HTTPException(403, M("membro.projeto_fora"))
            cli = (body.cli or hub.get("cli_padrao") or clis.PADRAO).strip()
            if cli not in clis.PREDEFINIDOS:  # só os agentes conhecidos: nada de comando avulso nem personalizado
                raise HTTPException(400, M("membro.cli_invalido", cli=cli[:40]))
            pasta = (body.pasta or "").strip() or None
            if pasta:
                if not g.eh_workspace(hub):
                    raise HTTPException(400, M("ws.nao_eh_workspace"))
                g.pasta_por_alias(hub, pasta)  # só alias do workspace (400 se não for)
            # uma linha sem controle; o launcher ainda tira aspas duplas, '-' inicial e '\' final (prompt_seguro)
            tarefa = tunel.linha_terminal(body.tarefa or "")[:TAREFA_MAX]
            prompt = tunel.linha_terminal(f"{marca(m)} {tarefa}") if tarefa else None
            term = g.abrir(hub, "novo", None, 120, 30, prompt=prompt, perfil=clis.PREDEFINIDOS[cli],
                           idioma=g.idioma(request), pasta_principal=pasta)
            return resumo_aba(term)
        return acao(m, "abrir_aba", None, fazer, escrita=True, detalhe=body.projeto[:80])

    @app.post("/api/membro/abas/{tid}/interromper")
    def membro_interromper(tid: str, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_controle(m, tid)
            if not g.pode_digitar(term.tid):
                raise HTTPException(409, M("membro.aba_parada"))
            dlg = dialogo_na_tela(term)
            if dlg:  # Esc responderia o diálogo
                raise HTTPException(409, M(MSG_BLOQUEIO[dlg]))
            est = g.resumo_terminal(term).get("estado")
            if est == "aguardando_permissao":
                raise HTTPException(409, M("membro.bloqueio_permissao"))
            if est != "trabalhando":
                raise HTTPException(409, M("membro.nao_trabalhando"))
            term.escrever("\x1b")
            return {"ok": True, "tid": term.tid}
        return acao(m, "interromper", tid, fazer, escrita=True)

    @app.post("/api/membro/abas/{tid}/responder")
    def membro_responder(tid: str, body: ResponderIn, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_controle(m, tid)
            if not m.get("responder_pedidos"):
                raise HTTPException(403, M("membro.sem_chave_pedidos"))
            if body.opcao not in ("permitir", "negar"):
                raise HTTPException(400, M("membro.opcao_invalida"))
            if dialogo_na_tela(term) == "confianca":
                raise HTTPException(409, M("membro.bloqueio_confianca"))  # nunca, em nível nenhum
            pend = [p for p in app.state.pendentes.abertos(term.tid) if p.get("tipo") == "permissao" and p.get("segurando")]
            if body.pedido:
                pend = [p for p in pend if p["id"] == body.pedido]
            if not pend:
                raise HTTPException(409, M("membro.pedido_nao_segurado"))
            if len(pend) > 1:
                raise HTTPException(409, M("membro.pedido_ambiguo"))
            ok = app.state.pendentes.decidir(term.tid, pend[0]["id"], "allow" if body.opcao == "permitir" else "deny")
            if not ok:
                raise HTTPException(409, M("membro.pedido_nao_segurado"))
            return {"ok": True, "tid": term.tid, "pedido": pend[0]["id"], "opcao": body.opcao}
        return acao(m, "responder_pedido", tid, fazer, escrita=True, detalhe=body.opcao)

    # ---- gestão (token principal) ---------------------------------------------------------------------
    def config_mcp() -> dict[str, Any]:
        entrada = {"command": launcher.python_tunel(), "args": [str(config.PACOTE / "cais_mcp.py")]}
        return {"nome": "cais", "transporte": "stdio", "command": entrada["command"], "args": entrada["args"],
                "env": {}, "working_directory": "", "json": {"mcpServers": {"cais": entrada}},
                "data_dir": str(config.data_dir())}

    def dto(m: dict[str, Any]) -> dict[str, Any]:
        return ms().dto(m, base_agentes())

    @app.get("/api/membros")
    def listar_membros() -> dict[str, Any]:
        return {"membros": [dto(m) for m in ms().listar()], "kit": kit_cfg(), "novos": app.state.membros_novos,
                "agentes_dir": str(base_agentes()), "niveis": list(NIVEIS), "limite_hora": LIMITE_HORA}

    @app.get("/api/membros/config-mcp")
    def membros_config_mcp() -> dict[str, Any]:
        return config_mcp()

    @app.get("/api/membros/agente/{aid}")
    def membro_do_agente(aid: str) -> dict[str, Any]:
        m = ms().por_agente(aid)
        try:
            pasta = pasta_do_agente(base_agentes(), aid, exigir=False)
            existe = pasta.is_dir()
        except MembroErro:
            pasta, existe = None, False
        return {"agente_id": aid, "membro": dto(m) if m else None, "kit": estado_kit(ms(), aid),
                "pasta": str(pasta) if pasta else None, "pasta_existe": existe,
                "skill_instalada": bool(pasta and existe and skill_instalada(pasta)), "config": config_mcp(),
                "padrao": kit_cfg()}

    @app.get("/api/preferencias/membros-kit")
    def obter_kit_pref() -> dict[str, Any]:
        return kit_cfg()

    @app.put("/api/preferencias/membros-kit")
    def definir_kit_pref(body: KitPrefIn) -> dict[str, Any]:
        cfg = kit_cfg()
        if body.modo is not None:
            if body.modo not in MODOS_KIT:
                raise HTTPException(400, M("api.requisicao_invalida", campos="modo"))
            cfg["modo"] = body.modo
        if body.nivel_padrao is not None:
            if body.nivel_padrao not in NIVEIS:
                raise HTTPException(400, M("membro.nivel_invalido", nivel=body.nivel_padrao))
            cfg["nivel_padrao"] = body.nivel_padrao
        st().definir_preferencia(PREF_KIT, json.dumps(cfg))
        if sala is not None and cfg["modo"] == "automatico":
            with sala.trava:
                sala._prox.pop("agentes", None)  # aplica já nos agentes que estão sem o kit
            sala.acordar()
        return cfg

    def nome_do_agente(aid: str) -> str:
        if sala is not None:
            with sala.trava:
                a = sala.agentes.get(aid)
            if a:
                return a.get("nome") or aid
        return aid

    @app.post("/api/membros/boas-vindas")
    def boas_vindas(body: BoasVindasIn) -> dict[str, Any]:
        nivel = body.nivel or kit_cfg()["nivel_padrao"]
        try:
            r = dar_boas_vindas(ms(), base_agentes(), body.agente_id, body.nome or nome_do_agente(body.agente_id),
                                nivel, config.data_dir(), body.projetos_controle, instalar=body.instalar_skill)
        except MembroErro as e:
            raise falha(e) from None
        except OSError as e:
            raise HTTPException(500, M("membro.falha_gravar", erro=e)) from None
        ms().registrar(r["membro"]["id"], "kit", None, ok=True, detalhe=r["aviso"])
        if sala is not None:
            sala._equipe_mudou()
        app.state.push.publicar("tunel", None)
        return {"membro": dto(r["membro"]), "aviso": r["aviso"], "credencial": r["credencial"]}

    def membro_ou_404(mid: int) -> dict[str, Any]:
        m = ms().obter(mid)
        if m is None:
            raise HTTPException(404, M("membro.nao_encontrado"))
        return m

    @app.put("/api/membros/{mid}")
    def editar_membro(mid: int, body: MembroPatch) -> dict[str, Any]:
        membro_ou_404(mid)
        campos = {k: getattr(body, k) for k in body.model_fields_set if k != "leitura_todos"}
        if body.leitura_todos:
            campos["projetos_leitura"] = None
        for k in ("nivel", "responder_pedidos"):
            if k in campos and campos[k] is None:
                raise HTTPException(400, M("campo.nao_nulo", campo=k))
        try:
            m = ms().atualizar(mid, campos)
        except MembroErro as e:
            raise falha(e) from None
        if sala is not None:
            sala._equipe_mudou()
        app.state.push.publicar("tunel", None)
        return dto(m)

    @app.post("/api/membros/{mid}/token")
    def novo_token_membro(mid: int) -> dict[str, Any]:
        """Token novo (o antigo deixa de valer). Mostrado só nesta resposta; o membro.json do agente é regravado."""
        m = membro_ou_404(mid)
        try:
            token = ms().trocar_token(mid)
        except MembroErro as e:
            raise falha(e) from None
        try:
            pasta = pasta_do_agente(base_agentes(), m["agente_id"], exigir=False)
            if pasta.is_dir():
                gravar_credencial(pasta, credencial_dto(ms().obter(mid), token, config.data_dir()))
        except (MembroErro, OSError):
            pass
        ms().registrar(mid, "token_novo", None, ok=True)
        return {"token": token, "membro": dto(ms().obter(mid))}

    @app.post("/api/membros/{mid}/skill")
    def instalar_skill_membro(mid: int) -> dict[str, Any]:
        m = membro_ou_404(mid)
        try:
            pasta = pasta_do_agente(base_agentes(), m["agente_id"], exigir=True)
            feitos = instalar_skill(pasta)
        except MembroErro as e:
            raise falha(e) from None
        except OSError as e:
            raise HTTPException(500, M("membro.falha_gravar", erro=e)) from None
        ms().marcar(mid, skill_em=agora_iso())
        ms().registrar(mid, "skill", None, ok=True)
        return {"pastas": feitos, "membro": dto(ms().obter(mid))}

    @app.post("/api/membros/{mid}/revogar")
    def revogar_membro(mid: int, body: RevogarIn | None = None) -> dict[str, Any]:
        membro_ou_404(mid)
        try:
            r = revogar_kit(ms(), base_agentes(), mid, bool(body and body.remover_skill))
        except OSError as e:
            raise HTTPException(500, M("membro.falha_gravar", erro=e)) from None
        ms().registrar(mid, "revogar", None, ok=True)
        if sala is not None:
            sala._equipe_mudou()
        app.state.push.publicar("tunel", None)
        return {**r, "membro": dto(r["membro"])}

    @app.get("/api/membros/{mid}/atividade")
    def atividade_membro(mid: int, limite: int = 50) -> dict[str, Any]:
        membro_ou_404(mid)
        return {"atividade": ms().atividade(mid, limite)}

    @app.get("/api/membros/{mid}/teste")
    def testar_membro(mid: int) -> dict[str, Any]:
        m = membro_ou_404(mid)
        pasta = None
        try:
            pasta = pasta_do_agente(base_agentes(), m["agente_id"], exigir=False)
        except MembroErro:
            pass
        return {"chamou_estrutura": bool(m["estrutura_em"]), "estrutura_em": m["estrutura_em"],
                "ultimo_uso_em": m["ultimo_uso_em"], "ativo": m["revogado_em"] is None and bool(m["token_hash"]),
                "credencial": bool(pasta and caminho_credencial(pasta).is_file()),
                "skill_instalada": bool(pasta and skill_instalada(pasta))}

    return ponte


__all__ = ["Ganchos", "Ponte", "branch_rapido", "dialogo_na_tela", "registrar", "texto_da_tela", "KIT_PADRAO"]
