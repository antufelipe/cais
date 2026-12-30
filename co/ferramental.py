"""Ferramental do Cais para agentes externos (OpenBot): rotas, ponte do túnel e kit de boas-vindas.

Rotas de membro (/api/membro/*): só o token de MEMBRO (header X-Cais-Membro ou Authorization: Bearer cais_m_…).
O middleware de server.py deixa esse prefixo passar sem o token principal e cada rota confere o membro aqui; o
token principal não abre nada nessas rotas, e o de membro não abre nenhuma outra. Nível, projetos, limite por hora,
marca "[OpenBot · Nome]" e as travas de diálogo vivem aqui no servidor (o bot pode ler o membro.json e chamar HTTP
direto: nada disso pode morar no co/cais_mcp.py).

| Nível     | Rotas |
|-----------|-------|
| leitura   | GET eu, estrutura, torre, novidades, buscar, conversa, bordo, mudancas, abas/{tid}[/ler /tarefas /evidencias] |
| conversa  | GET tunel/pares, tunel/pendentes; POST tunel/ler, tunel/enviar, assunto, vigias; DELETE vigias |
| controle  | POST abas/{tid}/escrever, abas (abrir), abas/{tid}/interromper; DELETE fila/{id}; abas/{tid}/responder (chave à parte) |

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

from . import bordo, chat, chat_tarefas, clis, config, i18n, launcher, torre, tunel
from .i18n import M
from .membros import (
    ARQ_ATALHO, HEADER, KIT_PADRAO, LIMITE_HORA, MODOS_KIT, NIVEIS, PREF_KIT, SUBPASTAS_SKILL, Membros, MembroErro,
    agora_iso, atualizar_kits, caminho_credencial, credencial_dto, dar_boas_vindas, estado_kit, gravar_atalho,
    gravar_credencial, instalar_skill, normalizar_kit,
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
FILA_VALIDADE_MIN = 60       # pedido de bot na fila: some sozinho depois disto (ele pode pedir outro prazo)
FILA_VALIDADE_MAX_MIN = 24 * 60
CHAVES_MAX = 500             # chaves de escrever() já usadas (não repetir o mesmo pedido)
NOVIDADES_MAX = 80
ESTADOS_LIVRES = ("concluido", "ocioso", "aguardando_subagentes")

_ANSI = re.compile(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1bP[^\x1b]*\x1b\\|\x1b[@-Z\\-_]")
# diálogo de confiança na pasta (Claude, Codex, Gemini, Cursor): nunca escrever, interromper ou responder com ele à vista
_RE_CONFIANCA = re.compile(
    r"trust\s*(?:the\s*(?:files|contents)\s*(?:in|of)\s*)?this\s*(?:folder|directory|workspace|project)"
    r"|do\s*you\s*trust|workspace\s*trust|confiar\s*nesta\s*pasta",
    re.I,
)
# menu do TUI (opção marcada com ❯ e rodapé de confirmação): o mesmo critério do static/compositor.js
# agente sem conta conectada: qualquer tecla abriria o navegador para entrar
_RE_LOGIN = re.compile(r"press\s*any\s*key\s*to\s*(?:log|sign)\s*in", re.I)
_RE_OPCAO = re.compile(r"❯\s*(?:\d+\.\s*\S|Yes\b|No\b)")
_RE_RODAPE = re.compile(r"Enter\s*to\s*confirm|Esc\s*to\s*cancel", re.I)
JANELA_DIALOGO = 2500


def texto_da_tela(bruto: str) -> str:
    """O texto do PTY sem sequências de controle (cada uma vira espaço: o TUI usa movimento de cursor como espaço)."""
    t = _ANSI.sub(" ", bruto or "")
    t = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", " ", t)
    return re.sub(r"[ \t]+", " ", t)


def dialogo_na_tela(term: Any) -> str | None:
    """"confianca" | "menu" | None, pela cauda do PTY (o servidor não tem o buffer do xterm). Erra para o lado
    seguro: um diálogo antigo ainda na cauda também trava."""
    try:
        cauda = texto_da_tela(term.cauda_buffer(12000))[-JANELA_DIALOGO:]
    except Exception:  # noqa: BLE001
        return "menu"  # sem ler a tela, não escreve
    if confianca_na_cauda(term, cauda):
        return "confianca"
    if _RE_LOGIN.search(cauda[-700:]) or (_RE_OPCAO.search(cauda) and _RE_RODAPE.search(cauda)):
        return "menu"
    return pergunta_aberta(term)


# pergunta aberta agora: opção marcada, rodapé logo abaixo e quase nada depois dele (também o formato do Codex)
_RE_PERGUNTA = re.compile(
    r"[❯›]\s*(?:\d+\.\s*\S|Yes\b|No\b)(?:(?![❯›]).){0,700}?"
    r"(?:Enter\s*(?:to\s*)?(?:confirm|continue)|Esc\s*(?:to\s*)?(?:cancel|exit|skip|quit))", re.I | re.S)
ANTES_DA_OPCAO = 900         # a frase de confiança vem no título, logo acima das opções (ou é uma delas)
DEPOIS_DO_RODAPE = 120       # sem contar espaços: mais que isto e a tela já é outra
RESPOSTA_S = 1.5             # a tecla que responde troca a tela; se depois disto quase nada mudou, a pergunta continua lá
TELA_NOVA = 300              # sem contar espaços: saída depois da resposta que já é a tela seguinte


def _visivel(t: str) -> int:
    return len(re.sub(r"\s+", "", t))


def _saida(term: Any, de: int, ate: int) -> str:
    """O texto emitido entre dois pontos de total_saida (no máximo os últimos 12000 caracteres antes de `ate`)."""
    total = int(getattr(term, "total_saida", 0))
    de = max(de, ate - 12000)
    bruto = term.cauda_buffer(total - de) if total > de else ""
    return texto_da_tela(bruto[: len(bruto) - (total - ate)] if total > ate else bruto)


def _pergunta_no_fim(tela: str) -> str | None:
    achada = None
    for achada in _RE_PERGUNTA.finditer(tela):
        pass
    if achada is None or _visivel(tela[achada.end():]) > DEPOIS_DO_RODAPE:
        return None
    return "confianca" if _RE_CONFIANCA.search(tela[max(0, achada.start() - ANTES_DA_OPCAO):achada.end()]) else "menu"


def pergunta_aberta(term: Any, ja: bool = False) -> str | None:
    """"confianca" | "menu" | None: a pergunta que está na tela agora, para dizer "espera você". Não basta a frase na cauda,
    como na trava de dialogo_na_tela(): exige o desenho inteiro no fim da saída e ignora o que já foi respondido.
    `ja`: não espera RESPOSTA_S para concluir que a última tecla não respondeu."""
    try:
        total, corte, seta = (int(getattr(term, k, 0) or 0) for k in ("total_saida", "corte_resposta", "corte_navega"))
        if not total:  # terminal sem contador
            return _pergunta_no_fim(texto_da_tela(term.cauda_buffer(12000)))
        # a seta repinta só as opções, sem o rodapé: a pergunta aberta segue aberta até a resposta ou outra tela
        if seta > corte and _visivel(_saida(term, seta, total)) <= TELA_NOVA:
            return term.pergunta_navega
        depois = _saida(term, corte, total)
        if achada := _pergunta_no_fim(depois):
            return achada
        parada = ja or time.time() - float(getattr(term, "ultima_tecla_fecha", 0) or 0) >= RESPOSTA_S
        return getattr(term, "pergunta_antes", None) if parada and _visivel(depois) <= DEPOIS_DO_RODAPE else None
    except Exception:  # noqa: BLE001
        return None


def notar_tecla(term: Any, responde: bool) -> None:
    """Uma tecla de resposta ou de navegação foi para o terminal: marca o ponto da saída (chamar antes de escrever)."""
    total = int(getattr(term, "total_saida", 0) or 0)
    aberta = pergunta_aberta(term, ja=True)
    if responde:
        term.pergunta_antes, term.corte_resposta = aberta, total
        if aberta == "confianca":
            term.corte_confianca = total
    elif aberta:
        term.pergunta_navega, term.corte_navega = aberta, max(total, term.corte_resposta + 1)


def confianca_na_cauda(term: Any, cauda: str) -> bool:
    """A frase de confiança está na cauda e ainda pode estar aberta. Já respondida e com outra tela desenhada, não conta: no
    Codex nenhum evento vem até o primeiro pedido, e a frase antiga travaria justamente ele."""
    if not _RE_CONFIANCA.search(cauda):
        return False
    corte = int(getattr(term, "corte_confianca", 0) or 0)
    if not corte:
        return True
    depois = _saida(term, corte, int(term.total_saida))
    return _visivel(depois) <= TELA_NOVA or bool(_RE_CONFIANCA.search(depois))


def sem_sinal(store: Any, term: Any) -> bool:
    """Nenhum evento do agente neste ciclo (hook ou sinal do PTY): aba recém-aberta."""
    return store.ultimo_evento_id(term.tid) <= int(getattr(term, "partida_evento_id", 0) or 0)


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
    transcript_de: Callable[[dict[str, Any]], Any]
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
    fila: bool = False                # aba ocupada ou no limite: entra na fila em vez de recusar
    revisao: str | None = None        # a de aba()/ler(): se a aba mudou desde então, recusa
    chave: str | None = None          # repetir a mesma chave devolve o resultado do primeiro envio
    validade_min: int | None = None


class CartaoIn(BaseModel):
    assunto: str
    projeto: str | None = None
    tid: str | None = None
    titulo: str | None = None
    proximo: str | None = None
    espera: str | None = None
    pergunta: str | None = None
    opcoes: list[str] | None = None
    achado: str | None = None
    resumo: str | None = None
    fechar: bool | None = None


class VigiarIn(BaseModel):
    eventos: list[str]
    projeto: str | None = None
    tid: str | None = None
    horas: float = 8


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
    apresentar: bool = False          # manda ao bot uma mensagem com o que ele ganhou e como começar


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
        cid = None
        bots = getattr(self.app.state, "bots", None)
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
            if bots is not None and m["de_tid"] != tunel.VOCE and not tunel.eh_bot(m["de_tid"]):
                term = self.app.state.terminais.obter(m["de_tid"])
                cid = bots.abrir_chamado(m["de_tid"], term.lancamento.session_id if term else None, membro["agente_id"],
                                         membro["nome"], "aba", m["texto"])
            try:
                r = sala.enviar(membro["agente_id"], _cortar_bytes(texto, 28000))
            except ErroOpenBot as e:
                if cid is not None:
                    bots.fechar_chamado(cid, "falhou", avisar=False)
                # volta para a fila (o bot ainda pode ler por mensagens())
                self.st().conn.execute(
                    "UPDATE tunel_entregas SET entregue_em = NULL, lida_em = NULL WHERE mensagem_id = ? AND tid = ?", (mid, par))
                self.st().conn.execute("UPDATE tunel_mensagens SET entregue_em = NULL, lida_em = NULL WHERE id = ?", (mid,))
                self.st().conn.commit()
                ms.registrar(membro["id"], "ponte_entrada", m["de_tid"], ok=False, detalhe=e.tipo)
                return
            did = str((r.get("entrega") or {}).get("id") or "")
            if cid is not None:
                if did:
                    bots.ligar_entrega(cid, did)
                else:
                    bots.fechar_chamado(cid, "perdido", avisar=False)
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
        if getattr(self.app.state, "bots", None) is not None:
            self.app.state.bots.ao_fim(aid, did, status, resposta)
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
        mudou = bool(atualizar_kits(membros, base_agentes())) or mudou
        cfg = kit_cfg()
        novos = [a for a in lista if membros.por_agente(a["id"]) is None]
        aplicados = []
        if cfg["modo"] == "automatico":
            for a in list(novos):
                try:
                    r = dar_boas_vindas(membros, base_agentes(), a["id"], a.get("nome") or a["id"], cfg["nivel_padrao"],
                                        config.data_dir())
                except (MembroErro, OSError):
                    continue  # sem pasta do agente, arquivo em uso (ou id estranho): fica com o botão "Dar boas-vindas"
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
        ms().registrar(m["id"], ferramenta, tid_inteiro(tid), ok=True, detalhe=detalhe, escrita=escrita)
        app.state.bots.tocar(tid_inteiro(tid), m, ferramenta)
        return r

    def tid_inteiro(tid: str | None) -> str | None:
        if not tid or app.state.terminais.obter(tid) is not None:
            return tid
        achados = [x.tid for x in app.state.terminais.listar() if len(tid) >= 4 and x.tid.startswith(tid)]
        return achados[0] if len(achados) == 1 else tid

    def revisao_de(term: Any, est: str | None = None) -> str:
        """Muda a cada evento do agente e a cada troca de estado: quem escreve prova que leu a aba como ela está."""
        est = est or g.resumo_terminal(term).get("estado")
        return f"{st().ultimo_evento_id(term.tid)}.{est or '-'}"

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
            "estado": r.get("estado"), "estado_desde": r.get("parado_desde") or r.get("estado_desde"), "precisa_de_voce": r.get("precisa_de_voce"),
            "projeto": r.get("hub_nome"), "projeto_id": term.hub_id, "grupo_aba_id": r.get("grupo_aba_id"),
            "pasta": str(term.lancamento.cwd or "") or None, "branch": branch_rapido(term.lancamento.cwd),
            "limite_volta_em": r.get("limite_volta_em"), "revisao": revisao_de(term, r.get("estado")),
            "arquivos_em_comum": r.get("choques") or 0, "parou_no_meio": r.get("cortado"),
            "pergunta": r["pergunta"]["texto"] if r.get("pergunta") and not r.get("dispensado") else None,
            "sem_sinal": sem_sinal(st(), term), "vivo": r.get("vivo"), "parada": bool(r.get("parada")), "subagentes_ativos": len(r.get("subagentes_ativos") or []),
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
            controla = [p["nome"] for p in projetos if p["controle"]]
            eu = {"nome": m["nome"], "par": m["par"], "nivel": m["nivel"], "controla": controla,
                  "responde_permissoes": bool(m.get("responder_pedidos")), "acoes_na_hora": ms().escritas_na_hora(m["id"]),
                  "limite_hora": LIMITE_HORA, "cursor": cursor_atual(), "vigias": app.state.bots.vigias_de(m["id"])}
            return {"eu": eu, "agora": agora_iso(),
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
            r["fila_sua"] = [{"id": x["id"], "situacao": x["situacao"], "motivo": x["motivo"], "validade": x["validade"]}
                             for x in app.state.fila.da_aba(term.tid) if x["de"] == m["par"]]
            r["dialogo"] = dialogo_na_tela(term) if term.lancamento.modo != "shell" else None
            try:
                b = g.bordo_da_aba(term.tid)
            except HTTPException:
                b = {}
            agora = b.get("agora") or {}
            r["ultimo_prompt"] = (agora.get("ultimo_prompt") or "")[:2000] or None
            r["ultima_resposta"] = (agora.get("ultima_resposta") or "")[:4000] or None
            return r
        return acao(m, "aba", tid, fazer)

    def _item_compacto(it: dict[str, Any]) -> dict[str, Any] | None:
        k = it.get("k")
        if k in ("user", "texto"):
            return {"k": k, "texto": str(it.get("texto") or "")[:4000], "ts": it.get("ts")}
        if k == "ferramenta":
            # a descrição diz para que foi o comando; a primeira linha dele, quase sempre igual, não
            desc = (it.get("entrada") or {}).get("description") if it.get("nome") in bordo.COMANDOS else None
            return {"k": k, "nome": it.get("nome"), "resumo": str(desc or it.get("resumo") or "")[:300] or None}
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
                return {"tid": term.tid, "fonte": "chat", "revisao": revisao_de(term), "turnos": turnos, "itens": itens}
            linhas = [x.rstrip() for x in texto_da_tela(term.cauda_buffer(CAUDA_TERMINAL)).splitlines() if x.strip()]
            return {"tid": term.tid, "fonte": "terminal", "revisao": revisao_de(term), "texto": "\n".join(linhas[-max(20, turnos * 20):])[-8000:]}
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
        if tid:
            app.state.bots.tocar(alvo[0].tid, m, "aguardar_mudanca")
        abas = {}
        for x in alvo:
            r = g.resumo_terminal(x)
            abas[x.tid] = {"estado": r.get("estado"), "desde": r.get("parado_desde") or r.get("estado_desde"),
                           "titulo": r.get("titulo_sessao") or r.get("titulo")}
        pend = g.tun().pendentes(m["par"]) if Membros.tem_nivel(m, "conversa") else 0
        return {"abas": abas, "tunel_pendentes": pend}

    def cursor_atual() -> str:
        return str(int(st().conn.execute("SELECT COALESCE(MAX(id), 0) FROM eventos").fetchone()[0]))

    def projetos_visiveis(m: dict[str, Any]) -> dict[int, str]:
        return {h["id"]: h["nome"] for h in st().listar_hubs() if ms().pode_ler_projeto(m, h["id"])}

    def sid_do_bot(m: dict[str, Any]) -> str:
        return torre.SID_BOT + m["agente_id"]

    def cartoes_de(m: dict[str, Any]) -> list[dict[str, Any]]:
        vis, sid = projetos_visiveis(m), sid_do_bot(m)
        saida = []
        for a in app.state.assuntos.listar(fechados=False):
            if a["hub_id"] in vis or a["session_id"] == sid:
                d = torre.curto(a, sid)
                d["seu"] = d.pop("desta_conversa")
                saida.append({**d, "projeto": vis.get(a["hub_id"])})
        return saida

    @app.get("/api/membro/torre")
    def membro_torre(request: Request) -> dict[str, Any]:
        """O quadro num pedido só: quem espera o usuário, quem está no limite (e até quando), quem trabalha, os cartões."""
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            grupos: dict[str, list[dict[str, Any]]] = {"esperando_usuario": [], "no_limite": [], "com_erro": [], "trabalhando": [], "livres": [],
                                                       "paradas": []}
            onde = {"aguardando_permissao": "esperando_usuario", "limite": "no_limite", "erro": "com_erro",
                    "trabalhando": "trabalhando", "aguardando_subagentes": "trabalhando"}
            for x in abas_visiveis(m):
                r = g.resumo_terminal(x)
                d = {"tid": x.tid, "id": tunel.id_curto(x.tid), "titulo": r.get("titulo_sessao") or r.get("titulo"),
                     "agente": r.get("cli_nome") or r.get("cli"), "projeto": r.get("hub_nome"), "desde": r.get("parado_desde") or r.get("estado_desde")}
                if r.get("estado") == "limite":
                    d["limite_volta_em"] = r.get("limite_volta_em")
                if r.get("detalhe") and r.get("estado") in ("aguardando_permissao", "erro"):
                    d["detalhe"] = str(r["detalhe"])[:300]
                if r.get("fila"):
                    d["na_fila"] = len(r["fila"])
                if r.get("choques"):
                    d["arquivos_em_comum"] = r["choques"]
                if r.get("cortado"):
                    d["parou_no_meio"] = r["cortado"]
                falta_resposta = bool(r.get("pergunta")) and not r.get("dispensado")
                if falta_resposta:
                    d["pergunta"], d["desde"] = r["pergunta"]["texto"], r["pergunta"]["em"]
                grupo = "paradas" if r.get("parada") else "esperando_usuario" if falta_resposta else onde.get(r.get("estado") or "", "livres")
                if grupo == "livres" and sem_sinal(st(), x):
                    d["sem_sinal"] = True  # parada, mas escrever() ainda recusa
                grupos[grupo].append(d)
            return {"agora": agora_iso(), "cursor": cursor_atual(), **grupos, "cartoes": cartoes_de(m)}
        return acao(m, "torre", None, fazer)

    @app.get("/api/membro/novidades")
    def membro_novidades(request: Request, cursor: str | None = None) -> dict[str, Any]:
        """O que aconteceu nas abas visíveis depois do `cursor` (sem ele: a última hora). Serve para uma rotina que acorda
        sem memória: ela guarda o cursor e lê só o que mudou."""
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            if cursor and not cursor.strip().isdigit():
                raise HTTPException(400, M("api.requisicao_invalida", campos="cursor"))
            fim = cursor_atual()
            itens: list[dict[str, Any]] = []
            for x in abas_visiveis(m):
                onde, args = ("id > ?", int(cursor)) if cursor else ("ts >= ?", agora_iso(time.time() - 3600))
                linhas = st()._all(f"SELECT id, tipo, ts, payload_json FROM eventos WHERE tid = ? AND {onde} ORDER BY id DESC LIMIT 40", (x.tid, args))
                r = None
                for e in linhas:
                    try:
                        e["payload"] = json.loads(e.pop("payload_json") or "{}") or {}
                    except ValueError:
                        e["payload"] = {}
                    it = torre.compactar(e)
                    if it is None or it["tipo"] not in ("UserPromptSubmit", "Stop", "StopFailure", "Notification", "SessionEnd"):
                        continue
                    if r is None:
                        r = g.resumo_terminal(x)
                    itens.append({"n": e["id"], "quando": e["ts"], "aba": tunel.id_curto(x.tid), "titulo": r.get("titulo_sessao") or r.get("titulo"),
                                  "projeto": r.get("hub_nome"), "o_que": {"UserPromptSubmit": "pedido", "Stop": "terminou"}.get(it["tipo"], it["k"]),
                                  "texto": it.get("texto") or ""})
            itens.sort(key=lambda i: i["n"])
            cortados = max(0, len(itens) - NOVIDADES_MAX)
            itens = itens[-NOVIDADES_MAX:]
            for i in itens:
                del i["n"]
            return {"cursor": fim, "novidades": itens, "cortadas": cortados}
        return acao(m, "novidades", None, fazer)

    @app.get("/api/membro/abas/{tid}/evidencias")
    def membro_evidencias(tid: str, request: Request) -> dict[str, Any]:
        """O que sustenta o "terminei" da aba: provas reconhecidas na conversa e arquivos tocados. Dado, não opinião."""
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_de(m, tid)
            b = g.bordo_da_aba(term.tid)
            itens = ((b.get("arquivos") or {}).get("itens") or [])
            p = b.get("provas")
            return {"tid": term.tid, "revisao": revisao_de(term), "lendo": bool(b.get("lendo")),
                    "provas": (p or {}).get("itens") or [], "ultima_edicao_em": (p or {}).get("ultima_edicao_em"),
                    "nao_reconhecidos": (p or {}).get("outros") or [], "comandos_no_turno": (p or {}).get("comandos_no_turno"),
                    "sem_teste_depois_da_edicao": (p or {}).get("sem_teste"), "sem_teste_motivo": (p or {}).get("sem_teste_motivo"),
                    "turno": (b.get("agora") or {}).get("turno"),
                    "arquivos": [{k: a.get(k) for k in ("caminho", "adicionadas", "removidas", "turno")} for a in itens[:60]],
                    "disponivel": p is not None}
        return acao(m, "evidencias", tid, fazer)

    @app.get("/api/membro/abas/{tid}/pendencias")
    def membro_pendencias(tid: str, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_de(m, tid)
            resumo = g.resumo_terminal(term)
            interrupcoes = [resumo["cortado"]] if resumo.get("cortado") else []
            if resumo.get("detalhe_codigo") == "interrompido":
                interrupcoes.append({"detalhe": "interrompido", "desde": resumo.get("estado_desde")})
            perguntas = []
            if resumo.get("estado") == "aguardando_permissao":
                perguntas.append({"detalhe": resumo.get("detalhe")})
            caminho = g.chat_fonte(term)[1] if term.lancamento.modo != "shell" else None
            tarefas = []
            if caminho is not None:
                janela = chat.janela(caminho, chat.fim_seguro(caminho), 10)
                itens = janela.get("itens") or []
                tf = chat_tarefas.Tarefas(caminho)
                tf.notar(itens)
                tarefas = [t for t in tf.ler() if t.get("estado") != "concluido"]
                ultimo = next((i for i in reversed(itens) if i.get("k") in ("user", "texto")), None)
                if ultimo and ultimo.get("k") == "user":
                    perguntas.append({"texto": ultimo.get("texto"), "ts": ultimo.get("ts")})
            return {"tid": term.tid, "interrupcoes": interrupcoes, "perguntas_sem_resposta": perguntas, "tarefas_incompletas": tarefas}
        return acao(m, "pendencias", tid, fazer)

    @app.post("/api/membro/abas/{tid}/provas")
    def membro_registrar_prova(tid: str, body: dict[str, Any], request: Request) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_controle(m, tid)
            comando, resultado, log = body.get("comando"), body.get("resultado"), body.get("log")
            if not isinstance(comando, str) or not comando.strip() or resultado not in ("ok", "falhou", "incerto") or not isinstance(log, str):
                raise HTTPException(400, M("api.requisicao_invalida", campos="comando|resultado|log"))
            caminho = g.chat_fonte(term)[1] if term.lancamento.modo != "shell" else None
            prova = bordo.registrar_prova(caminho, comando, resultado, log, por=m["nome"]) if caminho else None
            if prova is None:
                raise HTTPException(409, M("membro.prova_sem_conversa"))
            return {"tid": term.tid, "prova": prova}
        return acao(m, "registrar_prova", tid, fazer, escrita=True)

    @app.get("/api/membro/conflitos")
    def membro_conflitos(request: Request, projeto: str = "") -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            hub = achar_projeto(projeto)
            if not ms().pode_ler_projeto(m, hub["id"]):
                raise HTTPException(404, M("membro.projeto_desconhecido", projeto=projeto))
            arquivos: dict[str, list[str]] = {}
            for term in abas_visiveis(m):
                if term.hub_id != hub["id"]:
                    continue
                b = g.bordo_da_aba(term.tid)
                for arq in ((b.get("arquivos") or {}).get("itens") or []):
                    caminho = arq.get("caminho")
                    if caminho and term.tid not in arquivos.setdefault(caminho, []):
                        arquivos[caminho].append(term.tid)
            conflitos = [{"arquivo": caminho, "tabs": tabs} for caminho, tabs in arquivos.items() if len(tabs) > 1]
            return {"conflitos": conflitos, "total": len(conflitos)}
        return acao(m, "conflitos", None, fazer)

    @app.get("/api/membro/buscar")
    def membro_buscar(request: Request, q: str = "", projeto: str | None = None, limite: int = 12) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            if not q.strip():
                raise HTTPException(400, M("assunto.busca_vazia"))
            vis = projetos_visiveis(m)
            n = max(1, min(30, limite))
            if projeto:
                hub = achar_projeto(projeto)
                if hub["id"] not in vis:
                    raise HTTPException(404, M("membro.projeto_desconhecido", projeto=projeto[:80]))
                alvo: list[str] = [str(hub["id"])]
            else:
                alvo = ["todos"] if Membros.projetos_leitura(m) is None else [str(i) for i in vis]
            achados = [x for h in alvo for x in app.state.torre_fontes.buscar(q=q, hub_id=h, limite=n)["resultados"]]
            achados.sort(key=lambda x: str(x.get("ts") or ""), reverse=True)
            r = torre.resultados({"resultados": achados[:n]}, "")
            for x, y in zip(r["resultados"], achados):
                x.pop("desta_conversa")
                x["projeto"] = vis.get(y.get("hub_id"))
            return r
        return acao(m, "buscar", None, fazer, detalhe=q[:80])

    @app.get("/api/membro/conversa")
    def membro_conversa(request: Request, conversa: str, turnos: int = torre.LER_TURNOS, antes_de: int | None = None) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            s = st().sessao(conversa)
            if s is None or s.get("hub_id") is None or not ms().pode_ler_projeto(m, s["hub_id"]):
                raise HTTPException(404, M("membro.conversa_fora"))
            _s, caminho, _fonte = app.state.torre_fontes.localizar(conversa, None)
            return {"conversa": conversa, "titulo": str(s.get("titulo") or ""), **torre.ler_conversa(caminho, turnos, antes_de)}
        return acao(m, "ler_conversa", None, fazer, detalhe=conversa[:36])

    # ---- conversa: cartões na Torre e avisos por evento ------------------------------------------------
    @app.post("/api/membro/assunto")
    def membro_assunto(body: CartaoIn, request: Request) -> dict[str, Any]:
        """O cartão do próprio bot na Torre. Só mexe nos dele; os das abas ele lê em torre()."""
        m = membro_da_req(request)
        exigir_nivel(m, "conversa")

        def fazer() -> dict[str, Any]:
            slug = torre.slug_de(body.assunto)
            if not slug:
                raise HTTPException(400, M("assunto.sem_nome"))
            sid = sid_do_bot(m)
            atual = app.state.assuntos.da_sessao(sid, slug)
            hub, tid = (atual["hub_id"], atual["tid"]) if atual else (None, None)
            if body.tid:
                term = aba_de(m, body.tid)
                hub, tid = term.hub_id, term.tid
            if body.projeto:
                hub = achar_projeto(body.projeto)["id"]
                if not ms().pode_ler_projeto(m, hub):
                    raise HTTPException(404, M("membro.projeto_desconhecido", projeto=body.projeto[:80]))
            campos = {**body.model_dump(exclude={"assunto", "fechar", "projeto", "tid"}), "fechado": body.fechar}
            if atual is None and not campos["titulo"]:
                campos["titulo"] = body.assunto
            elif atual is not None and atual["fechado"] and body.fechar is None:
                campos["fechado"] = False
            a = app.state.assuntos.gravar(sid=sid, slug=slug, hub_id=hub, tid=tid, origem="openbot", campos=campos, atual=atual)
            app.state.push.publicar("assunto", None)
            d = torre.curto(a, sid)
            d.pop("desta_conversa")
            return d
        return acao(m, "assunto", None, fazer, escrita=True, detalhe=body.assunto[:80])

    @app.post("/api/membro/vigias")
    def membro_vigiar(body: VigiarIn, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)
        exigir_nivel(m, "conversa")

        def fazer() -> dict[str, Any]:
            hub = None
            if body.projeto:
                hub = achar_projeto(body.projeto)["id"]
                if not ms().pode_ler_projeto(m, hub):
                    raise HTTPException(404, M("membro.projeto_desconhecido", projeto=body.projeto[:80]))
            return app.state.bots.vigiar(m, body.eventos, hub, aba_de(m, body.tid).tid if body.tid else None, body.horas)
        return acao(m, "avisar_me", body.tid, fazer, escrita=True, detalhe=", ".join(body.eventos)[:80])

    @app.delete("/api/membro/vigias")
    def membro_parar_vigias(request: Request, id: int | None = None) -> dict[str, Any]:
        m = membro_da_req(request)
        return acao(m, "parar_avisos", None, lambda: {"paradas": app.state.bots.parar_vigia(m["id"], id)})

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
        if est == "limite":
            return "limite"
        if est not in ESTADOS_LIVRES:
            return "estado"
        if sem_sinal(st(), term):  # o diálogo de confiança na pasta aparece antes de qualquer hook: sem sinal, não escreve
            return "estado"
        if (getattr(term, "rascunho", None) or (0, False))[0] != 0:
            return "rascunho"
        if time.time() - float(getattr(term, "ultima_digitacao", 0) or 0) < SEM_DIGITAR_S:
            return "digitando"
        return None

    MSG_BLOQUEIO = {"parada": "membro.aba_parada", "confianca": "membro.bloqueio_confianca", "menu": "membro.bloqueio_menu",
                    "permissao": "membro.bloqueio_permissao", "ocupada": "membro.bloqueio_ocupada",
                    "rascunho": "membro.bloqueio_rascunho", "digitando": "membro.bloqueio_digitando",
                    "estado": "membro.bloqueio_estado", "limite": "membro.bloqueio_limite"}
    # com fila=True: o que passa sozinho espera a vez. Agente parado e diálogo de confiança seguem recusando na hora
    NA_FILA = ("ocupada", "limite", "rascunho", "digitando", "permissao", "menu")
    chaves: dict[tuple[int, str], dict[str, Any]] = {}

    @app.post("/api/membro/abas/{tid}/escrever")
    def membro_escrever(tid: str, body: EscreverIn, request: Request) -> dict[str, Any]:
        m = membro_da_req(request)

        def fazer() -> dict[str, Any]:
            term = aba_controle(m, tid)
            texto = tunel.linha_terminal(body.texto)[:TEXTO_MAX]
            if not texto:
                raise HTTPException(400, M("membro.texto_vazio"))
            linha = tunel.linha_terminal(f"{marca(m)} {texto}")
            fila_ok = body.fila and g.perfil_do_terminal(term).caps.hooks == "completo"
            # conferir e escrever sob a mesma trava da entrega automática do túnel: duas escritas (ou escrita +
            # entrega) simultâneas não passam juntas pela checagem de aba livre
            with app.state.tunel_trava:
                feito = chaves.get((m["id"], body.chave)) if body.chave else None
                if feito is not None:
                    return {**feito, "repetido": True}
                if body.revisao and body.revisao.strip() != revisao_de(term):
                    raise HTTPException(409, M("membro.aba_mudou"))
                motivo = bloqueio(term)
                if not motivo and time.time() - float(getattr(term, "membro_escrita_em", 0) or 0) < OCUPADA_APOS_ESCRITA_S:
                    motivo = "ocupada"  # CLIs sem hooks completos não marcam "trabalhando" na hora
                if not motivo and app.state.fila.da_aba(term.tid):
                    motivo = "ocupada"  # o que o usuário já pôs na fila vai antes
                if motivo and not (fila_ok and motivo in NA_FILA):
                    raise HTTPException(409, M(MSG_BLOQUEIO[motivo], hora=str(g.resumo_terminal(term).get("limite_volta_em") or "—"))
                                        if motivo == "limite" else M(MSG_BLOQUEIO[motivo]))
                if motivo:
                    minutos = max(1, min(FILA_VALIDADE_MAX_MIN, int(body.validade_min or FILA_VALIDADE_MIN)))
                    p = app.state.fila.por(term.tid, linha, de=m["par"], validade_s=minutos * 60)
                    r = {"resultado": "na_fila", "id": p["id"], "na_frente": p["na_frente"], "motivo": motivo,
                         "vale_min": minutos, "tid": term.tid}
                    return lembrar(m, body.chave, r)
                # a linha inteira (marca com o nome do bot inclusive) sem controle; o Enter atrasado não vai se o
                # usuário digitar nesse meio-tempo (automatico=True), como na entrega automática do túnel
                g.escrever_no_terminal(term, linha, automatico=True)
                term.rascunho = (0, False)
                term.membro_escrita_em = time.time()
                if g.perfil_do_terminal(term).caps.hooks == "completo":
                    term.otimista = (time.time(), st().ultimo_evento_id(term.tid))
                return lembrar(m, body.chave, {"resultado": "entregue", "tid": term.tid})
        return acao(m, "escrever", tid, fazer, escrita=True)

    def lembrar(m: dict[str, Any], chave: str | None, r: dict[str, Any]) -> dict[str, Any]:
        if chave:
            while len(chaves) >= CHAVES_MAX:
                chaves.pop(next(iter(chaves)))
            chaves[(m["id"], chave)] = r
        return r

    @app.delete("/api/membro/fila/{mid}")
    def membro_cancelar(mid: int, request: Request) -> dict[str, Any]:
        """Tira da fila um pedido que o próprio bot pôs e que ainda não foi para a aba."""
        m = membro_da_req(request)
        exigir_nivel(m, "controle")
        return acao(m, "cancelar", None, lambda: {"ok": True, "tid": app.state.fila.tirar_do_bot(mid, m["par"])}, escrita=True)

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
            if not (body.pedido or "").strip():
                raise HTTPException(400, M("membro.pedido_sem_id"))  # um "sim" solto aprovaria o que estiver aberto agora
            pend = [p for p in app.state.pendentes.abertos(term.tid)
                    if p.get("tipo") == "permissao" and p.get("segurando") and p["id"] == body.pedido]
            if not pend:
                raise HTTPException(409, M("membro.pedido_nao_segurado"))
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
        return {**ms().dto(m, base_agentes()), "vigias": app.state.bots.vigias_de(m["id"])}

    def apresentar(m: dict[str, Any], idioma: str) -> str | None:
        """A primeira mensagem ao bot: o que ele ganhou, como começar. Devolve o tipo do erro, ou None."""
        if sala is None:
            return "nao_configurado"
        controla = [h["nome"] for h in st().listar_hubs() if ms().pode_controlar_projeto(m, h["id"])]
        pasta = pasta_do_agente(base_agentes(), m["agente_id"], exigir=False)
        texto = i18n.t("membro.apresentacao", idioma, nome=m["nome"], nivel=m["nivel"], par=m["par"],
                       controla=", ".join(controla) or "—", atalho=str(pasta / ARQ_ATALHO), skill=str(pasta / SUBPASTAS_SKILL[0] / "SKILL.md"))
        try:
            sala.enviar(m["agente_id"], texto)
        except ErroOpenBot as e:
            return e.tipo
        return None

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
        falhou = apresentar(r["membro"], i18n.idioma_salvo(st()) or i18n.PADRAO) if body.apresentar else None
        if sala is not None:
            sala._equipe_mudou()
        app.state.push.publicar("tunel", None)
        return {"membro": dto(r["membro"]), "aviso": r["aviso"], "credencial": r["credencial"],
                "apresentado": body.apresentar and falhou is None, "apresentacao_falhou": falhou}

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
            gravar_atalho(pasta)
        except MembroErro as e:
            raise falha(e) from None
        except OSError as e:
            raise HTTPException(500, M("membro.falha_gravar", erro=e)) from None
        ms().marcar(mid, skill_em=agora_iso())
        ms().registrar(mid, "skill", None, ok=True)
        if sala is not None:
            sala._equipe_mudou()
        return {"pastas": feitos, "membro": dto(ms().obter(mid))}

    @app.post("/api/membros/{mid}/apresentar")
    def apresentar_membro(mid: int, request: Request) -> dict[str, bool]:
        """A mensagem de boas-vindas de novo (o bot perdeu o fio, ou ganhou outro nível)."""
        falhou = apresentar(membro_ou_404(mid), g.idioma(request))
        if falhou:
            raise HTTPException(503, M("membro.apresentacao_falhou"))
        return {"ok": True}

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
