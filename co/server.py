"""API local (127.0.0.1) + WebSocket dos terminais.

Toda chamada exige o token gerado na partida (header X-CO-Token ou ?token=);
o WebSocket também confere o Origin. Exceção: /api/membro/* aceita só o token de
membro externo (co/ferramental.py), nunca o principal. Sem isso, qualquer página aberta no
navegador poderia abrir um shell nesta máquina.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import queue
import re
import secrets
import socket
import stat
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlencode, urlparse

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__, anexos, area_transferencia, bordo, caminhos, chat, compositor, titulo, busca, chaves, clis, config, contexto, estado, git_leitura, hook, i18n, launcher, protocolo, push, repo, sessions, tunel, tunel_registro, voz, workspaces
from . import chat_tarefas
from . import distribuir, fila as fila_mod
from . import torre
from . import ferramental, membros as mbr
from . import bots as bots_mod
from . import segundo_plano
from . import openbot
from .i18n import M
from .pty_bridge import GerenciadorTerminais, ponte_async, sem_consultas
from .store import (
    FECHADO_DESCARTADO,
    FECHADO_REABERTO,
    CORES_PROJETO,
    LAYOUTS_GRUPO_ABA,
    CliInvalido,
    CorInvalida,
    GrupoAbaInvalido,
    GrupoInvalido,
    HubDuplicado,
    HubInvalido,
    NaoEncontrado,
    Store,
    agora,
    resolver_cor,
)

TOKEN_HEADER = "X-CO-Token"
PRAZO_INDEXACAO_S = 1.5  # por chamada de /api/busca
BORDO_LIMIAR_FRIO = 8 * 1024 * 1024  # bytes a ler sem estado guardado: acima disso o passe do Bordo vai para uma thread
PERGUNTA_VALE_S = 24 * 3600  # pergunta no fim da resposta: depois de um dia sem resposta ela não pede mais você
BORDO_SUBAGENTES = 50  # histórico de invocações no Bordo
MINIATURA_MAX_BYTES = 8 * 1024 * 1024  # acima disso o Bordo mostra ícone em vez de miniatura
TIPOS_IMAGEM = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
                ".webp": "image/webp", ".bmp": "image/bmp"}  # só raster: .svg/.html servidos na mesma origem rodariam script
OTIMISTA_TUNEL_S = 600.0  # Stop do túnel continuou o turno: "trabalhando" até o próximo evento (teto)
OTIMISTA_S = 15.0  # "trabalhando" otimista sem nenhum hook depois volta ao estado anterior
# Headers do hook HTTP (contrato C1) → campos do hook.Contexto.
HEADERS_CONTEXTO = {
    "tid": "X-CO-Tid",
    "hub_id": "X-CO-Hub",
    "origem": "X-CO-Origem",
    "alvo": "X-CO-Alvo",
    "cli": "X-CO-Cli",
}
EVENTOS_PESADOS = ("Stop", "SessionEnd")
HOOK_MAX_BYTES = 32 * 1024 * 1024  # folga enorme sobre um evento real (a última resposta do agente vai dentro)
# Push (GET /api/eventos/stream): heartbeat e intervalo da conferência de eventos novos no banco
# (os do hook exec — SessionStart, e Notification/StopFailure com CO_HOOK_ESTADO_EXEC=1 — não passam por /api/hook).
SSE_HEARTBEAT_S = 20.0
SSE_TICK_S = 1.0
# Janela destacada: carência entre o pagehide (beacon "fechada") e devolver o grupo; o F5 se reapresenta antes.
JANELA_GRACA_S = 4.0
JANELA_PRESENCA_FOLGA_S = 1.5  # "fechada" até este tempo depois de um "presente" é o beacon atrasado do F5
ABRINDO_S = 180.0  # aba nova sem hook: a tela confere mais vezes (a pergunta de confiança não gera evento)
ABRINDO_SEM_HOOK_S = 8.0
CUTUCAR = "_cutucar"  # item interno do barramento: "confira o banco já" (não vai para o front)


def valor_header(valor: str | None) -> str | None:
    """Header do hook HTTP: vazio ou `$VAR` não interpolado (variável ausente no ambiente) = ausente."""
    texto = (valor or "").strip()
    if not texto or texto.startswith("$"):
        return None
    return texto


def rascunho_da_tecla(term: Any, d: str) -> tuple[int, bool]:
    """Rascunho da aba depois de uma mensagem de digitação, ciente do diálogo de permissão.

    `term.permissao_aberta` (posto por _resumo_terminal) = o diálogo à vista; `term.permissao_respondida` = o
    diálogo que já recebeu a tecla que escolhe a opção. Depois dela, até o próximo diálogo, tudo volta a contar
    como rascunho (o diálogo fechou, inclusive por Esc/Ctrl+C; um "1" a seguir já é texto na caixa, mesmo que o estado ainda não
    tenha virado). Seta e Tab só navegam: o diálogo continua aberto."""
    atual = getattr(term, "rascunho", None) or (0, False)
    aberta = getattr(term, "permissao_aberta", None)
    em_permissao = bool(aberta) and aberta != getattr(term, "permissao_respondida", None)
    fecha = tecla_de_resposta(d) == "fecha" or d in ("\x1b", "\x03")  # Esc/Ctrl+C cancelam o diálogo
    if fecha:
        # o _resumo_terminal pode gravar o diálogo só depois desta tecla (push fora, polling lento): ele compara
        # este instante com o estado_desde para saber que o diálogo já foi respondido
        term.ultima_tecla_fecha = time.time()
    if fecha or tecla_de_resposta(d) == "navega":
        ferramental.notar_tecla(term, responde=fecha)
    if em_permissao and fecha:
        term.permissao_respondida = aberta
    return rascunho_apos(atual, d, em_permissao)


def contexto_dos_headers(headers: Any) -> "hook.Contexto":
    campos = {k: valor_header(headers.get(h)) for k, h in HEADERS_CONTEXTO.items()}
    return hook.Contexto(**campos)


# Respostas automáticas do terminal que o xterm manda pelo mesmo canal da digitação: foco (CSI I/O),
# posição do cursor (CSI n;m R), status (CSI 0 n) e atributos do dispositivo (CSI [?>] … c) — as mesmas
# de RE_RESPOSTA_TERMINAL no app.js, mais o foco. Também as que o Claude Code provoca ao abrir: modo
# (DECRPM, CSI ? n;m $ y, ex. sincronização 2026), teclado kitty (CSI ? n u), cor de fundo/frente (OSC 10/11
# … BEL ou ST), DCS (XTVERSION/DECRQSS … ST) e relatório de mouse SGR (CSI < b;x;y M/m). Sem isso a resposta
# à consulta de cor deixava a caixa "suja" desde a abertura e a entrega automática do túnel nunca vinha.
# Não são rascunho nem digitação.
_RESPOSTAS_TERMINAL = re.compile(
    r"\x1b\[(?:I|O|\d+;\d+R|0n|[?>]?[\d;]*c|\?[\d;]*\$y|\?\d*u|<\d+;\d+;\d+[Mm])"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1bP[^\x1b]*\x1b\\"
)
# Teclas que nunca põem texto na caixa: Shift+Tab (troca o modo de permissão, uso de toda hora no Claude), esquerda/
# direita, Home/End e PgUp/PgDn. Contadas como "desconhecido", prendiam a entrega do túnel e a fila até o próximo Enter.
_TECLA_SEM_TEXTO = re.compile(r"\x1b(?:\[(?:Z|(?:1;\d)?[CDHF]|[1-8](?:;\d)?~)|O[CDHF])")
_CSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|O.|.)?", re.S)


# Teclas curtas que respondem um diálogo de permissão do CLI (opção numerada, y/n, setas, Tab/Shift+Tab, Enter):
# as que fecham o diálogo (escolhem a opção) e as que só navegam nele.
_TECLA_FECHA_DIALOGO = re.compile(r"[1-9yYnN\r]")
_TECLA_NAVEGA_DIALOGO = re.compile(r"\t|\x1b\[[ABCDZ]|\x1bO[ABCD]")


def tecla_de_resposta(d: str) -> str | None:
    """"fecha" (escolhe a opção), "navega" (move no diálogo) ou None (não é tecla de resposta)."""
    d = _RESPOSTAS_TERMINAL.sub("", d)
    if _TECLA_FECHA_DIALOGO.fullmatch(d):
        return "fecha"
    if _TECLA_NAVEGA_DIALOGO.fullmatch(d):
        return "navega"
    return None


def rascunho_apos(estado_rascunho: tuple[int, bool], d: str, em_permissao: bool = False) -> tuple[int, bool]:
    """Acompanha a caixa de prompt pelo que o usuário digita (mensagens t="i" do websocket).

    `em_permissao`: a aba mostra um diálogo de permissão do CLI. A tecla curta que responde a ele (1-9, y/n,
    setas, Tab, Enter) vai para o diálogo, não para a caixa: o estado volta intacto (nem zera no Enter nem
    vira desconhecido na seta; um rascunho de antes do diálogo continua sujo).

    Estado (n, barra): n = caracteres digitados desde o último envio (Enter/Ctrl+C), -1 = desconhecido
    (seta, histórico, Esc: a caixa pode ter texto) até o próximo envio; barra = o último caractere foi "\\"
    (barra + Enter é nova linha no Claude Code, não envio). Rascunho sujo = n != 0. Conservador de propósito:
    na dúvida conta como sujo, e a entrega automática do túnel deixa a mensagem na fila.
    """
    n, barra = estado_rascunho
    if em_permissao and tecla_de_resposta(d):
        return n, barra
    d = _RESPOSTAS_TERMINAL.sub("", d)
    if d == "\x1b":  # Esc sozinho (interromper o turno, fechar menu): não põe texto na caixa
        return n, False
    i = 0
    while i < len(d):
        if d.startswith("\x1b[200~", i):  # colado (bracketed paste): o Enter de dentro não envia
            fim = d.find("\x1b[201~", i)
            i = len(d) if fim < 0 else fim + 6
            n, barra = (-1 if n < 0 else n + 1), False
            continue
        ch = d[i]
        if ch == "\x1b":
            if d.startswith("\x1b\r", i):  # Alt/Shift+Enter: nova linha
                n, barra, i = (-1 if n < 0 else n + 1), False, i + 2
                continue
            m = _CSI.match(d, i)
            seq = m.group(0) if m and m.end() > i else ch
            i += len(seq)
            if not _TECLA_SEM_TEXTO.fullmatch(seq):
                n, barra = -1, False
            continue
        i += 1
        if ch == "\r":
            if barra:
                n, barra = (-1 if n < 0 else n + 1), False
            else:
                n, barra = 0, False
        elif ch == "\x03":
            n, barra = 0, False
        elif ch in ("\x7f", "\b"):
            n, barra = (n - 1 if n > 0 else n), False
        elif ch >= " " or ch == "\n":
            n, barra = (-1 if n < 0 else n + 1), ch == "\\"
        else:  # Tab, Ctrl+U, Ctrl+R…: efeito desconhecido na caixa
            n, barra = (0 if n == 0 else -1), False
    return n, barra


class FilaPosHook:
    """Uma thread, FIFO: o trabalho pesado do Stop/SessionEnd (hook.pos_processar) na ordem dos eventos.

    A thread só nasce no primeiro evento (testes que não usam o hook não criam threads).
    """

    def __init__(self, store_de: Callable[[], Store], ao_fim: Callable[["hook.Contexto"], None] = lambda ctx: None) -> None:
        self._store_de = store_de
        self._ao_fim = ao_fim  # ponto, título e busca prontos: a tela já pode buscar
        self.fila: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._trava = threading.Lock()

    def enfileirar(self, evento: dict[str, Any], ctx: "hook.Contexto") -> None:
        with self._trava:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._rodar, daemon=True, name="pos-hook")
                self._thread.start()
        self.fila.put((evento, ctx))

    def _rodar(self) -> None:
        while True:
            evento, ctx = self.fila.get()
            try:
                hook.pos_processar(evento, self._store_de(), ctx)
                self._ao_fim(ctx)
            except Exception:  # noqa: BLE001 — pos_processar já não levanta; a thread não pode morrer
                pass
            finally:
                self.fila.task_done()

    def esperar(self, timeout: float | None = None) -> bool:
        """Espera a fila esvaziar (testes; fechamento do app). False se o prazo acabou antes."""
        if timeout is None:
            self.fila.join()
            return True
        limite = time.monotonic() + timeout
        while self.fila.unfinished_tasks:
            if time.monotonic() > limite:
                return False
            time.sleep(0.02)
        return True


class PastaWorkspaceIn(BaseModel):
    pasta: str
    alias: str | None = None  # ausente/vazio = slug do nome da pasta (com sufixo se colidir)
    principal: bool = False  # nenhuma marcada = a primeira
    cor: str | None = None  # chave da paleta de Projeto ou #rrggbb; null = padrão pela ordem


class ImportarWorkspaceIn(BaseModel):
    arquivo: str  # caminho absoluto de um .code-workspace


class HubIn(BaseModel):
    nome: str
    pasta: str = ""  # obrigatória no tipo "pasta"; no "workspace" é ignorada (vale a pasta principal)
    tipo: str | None = None  # "pasta" | "workspace"; ausente no POST = pasta, no PUT = não muda
    pastas: list[PastaWorkspaceIn] | None = None  # só workspace; ausente no PUT = mantém as gravadas
    subpasta: bool = False  # o hub mora em <pasta>/<nome do hub> (vários hubs na mesma pasta)
    cli_padrao: str | None = None  # agente padrão do Projeto (id do perfil); ausente = não muda
    cor: str | None = None  # chave da paleta de Projeto ou #rrggbb; ausente no PUT = não muda, null/"" = padrão


class MembroGrupoAbaIn(BaseModel):
    tid: str
    posicao: int = 0  # painel da grade (0-based); várias abas podem dividir o mesmo painel


class GrupoAbaIn(BaseModel):
    nome: str | None = None  # ausente/vazio = "Grupo N"
    layout: str = "1"
    membros: list[MembroGrupoAbaIn] | None = None


class GrupoAbaPatch(BaseModel):
    nome: str | None = None
    layout: str | None = None
    ordem: int | None = None


class JanelaIn(BaseModel):
    grupo_aba_id: int | None = None
    tid: str | None = None


class FocarProtocoloIn(BaseModel):
    tid: str


class GrupoIn(BaseModel):
    nome: str
    cor: str | None = None


class GrupoPatch(BaseModel):
    nome: str | None = None
    cor: str | None = None
    recolhido: bool | None = None
    ordem: int | None = None


class OrdemIn(BaseModel):
    ids: list[int]


class SessaoPatch(BaseModel):
    hub_id: int
    titulo: str | None = None
    grupo_id: int | None = None
    arquivada: bool | None = None
    ordem_grupo: int | None = None


class MoverIn(BaseModel):
    hub_id: int
    session_ids: list[str]
    grupo_id: int | None


class TerminalIn(BaseModel):
    modo: str = "novo"
    session_id: str | None = None
    cols: int = 120
    rows: int = 30
    grupo_id: int | None = None  # a sessão já nasce no grupo
    cli: str | None = None  # perfil do agente (co/clis); ausente = o padrão do Projeto, senão claude
    comando: str | None = None  # comando avulso (agente personalizado sem cadastro)
    pasta_principal: str | None = None  # workspace: alias da pasta que vira o cwd desta conversa
    prompt: str | None = None  # mensagem inicial (só modo novo, agente que aceita): vai como argumento do CLI


class VistoIn(BaseModel):
    estado_desde: str | None = None  # o estado_desde que o front viu; ausente = o atual da aba


class VistosIn(BaseModel):
    tids: list[str] | None = None  # None = todas as abas abertas ("marcar todas como vistas")


class ArquivarIn(BaseModel):
    hub_id: int
    session_ids: list[str]
    arquivada: bool = True


class BifurcarEmIn(BaseModel):
    hub_id: int
    turno: int
    cols: int = 120
    rows: int = 30


class EstadoIn(BaseModel):
    estado: str


class OrdemTerminaisIn(BaseModel):
    tids: list[str]


class ReabrirIn(BaseModel):
    session_ids: list[str]
    cols: int = 120
    rows: int = 30


class RestaurarIn(BaseModel):
    cols: int = 120
    rows: int = 30
    n: int | None = None  # quantas abas nesta leva (o servidor limita a RESTAURACAO_LOTE_MAX)


class AbrirParadaIn(BaseModel):
    cols: int = 120
    rows: int = 30


class RetomarIn(BaseModel):
    ligada: bool


class EstadoUiIn(BaseModel):
    valores: dict[str, str | None]


class DescartarIn(BaseModel):
    session_ids: list[str] | None = None  # None = todas


class ContinuarIn(BaseModel):
    cols: int = 120
    rows: int = 30
    instrucao: str | None = None


class AbrirExternoIn(BaseModel):
    tipo: str  # url | pasta | vscode | vscode_arquivo | arquivo | pasta_do_arquivo (os dois últimos: só anexos do terminal)
    alvo: str


class AbrirAnexoIn(BaseModel):
    confirmado: bool = False  # tipos fora da lista "direto" (html, svg, zip...) só abrem com a confirmação do usuário


class IdiomaIn(BaseModel):
    idioma: str


class DecisaoPermissaoIn(BaseModel):
    id: str
    decisao: str  # allow | deny
    orientacao: str | None = None  # com deny: o que fazer no lugar, nas palavras do usuário


# Restauração na partida: preferência (ligada por padrão), estado da interface que a janela nativa não guarda
# (modo privado + porta nova a cada início = localStorage vazio), e quais execuções ainda faltava restaurar.
PREF_RETOMAR = "retomar_ao_abrir"
PREF_ESTADO_UI = "estado_ui"
PREF_RESTAURACAO_PENDENTE = "restauracao_pendente"
# Chaves do localStorage da janela principal espelhadas no servidor, mais a aba ativa ("aba": tid desta execução
# ou "painel"; o grupo ativo é o da aba). A restauração devolve o mapa tid antigo → novo.
CHAVES_ESTADO_UI = (
    "co-hub", "co-bordo", "co-bordo-vista", "co-bordo-largura", "co-bordo-recolhidas", "co-bordo-arquivos", "aba",
)
ESTADO_UI_MAX = 2000  # caracteres por valor
RESTAURACAO_LOTE = 3  # abas por leva: N CLIs de uma vez sobrecarregam a máquina e a partida
RESTAURACAO_LOTE_MAX = 6
PREF_SOM = "som_avisos"
SOM_MODOS = ("desligado", "semFoco", "sempre")
SOM_VALIDOS = {"precisa": SOM_MODOS, "terminou": SOM_MODOS, "volume": ("baixo", "medio", "alto")}
SOM_PADRAO = {"precisa": "semFoco", "terminou": "desligado", "volume": "medio"}


class SomIn(BaseModel):
    precisa: str | None = None
    terminou: str | None = None
    volume: str | None = None


PREF_VOZ = "voz"
PREF_COMPOSITOR = "compositor"
VOZ_PADRAO = {"ligada": False, "tecla": voz.TECLA_PADRAO}


class CompositorPrefIn(BaseModel):
    valores: dict[str, Any]


class VozPrefIn(BaseModel):
    ligada: bool | None = None
    tecla: str | None = None


class VozVivosIn(BaseModel):
    """Os nomes que o usuário vê agora (o front manda): viram o prompt do Whisper e os alvos do parser."""
    projetos: list[dict[str, Any]] = []  # {id, nome}
    abas: list[dict[str, Any]] = []  # {tid, titulo, hub_id}
    grupos: list[dict[str, Any]] = []  # {id, nome}
    agentes: list[dict[str, Any]] = []  # {id, nome}
    aba_ativa: str | None = None


class VozTextoIn(VozVivosIn):
    texto: str


VOZ_TEXTO_MAX = 2000  # o mesmo teto do campo da prévia


class VozEnviarIn(BaseModel):
    tid: str
    texto: str
    enter: bool = False


class CliPersonalizadoIn(BaseModel):
    nome: str
    comando: str
    processos: str | None = ""


class CanalTunelIn(BaseModel):
    nome: str | None = None  # ausente/vazio = "Canal N"
    membros: list[str]  # tids (>= 2 abas abertas)


class CanalTunelPatch(BaseModel):
    nome: str | None = None
    membros: list[str] | None = None
    pausado: bool | None = None


class MensagemTunelIn(BaseModel):
    canal_id: int | None = None  # obrigatório para o humano; o agente pode omitir (único canal / pelo destino)
    para: str | None = None  # tid, id curto ou "todos"; ausente/null = todos
    texto: str


class EntregarTunelIn(BaseModel):
    tid: str | None = None  # ausente = todos os destinatários com a mensagem pendente
    mesmo_com_pergunta: bool = False  # a pessoa viu a aba e confirmou: a leitura da tela pode ver uma pergunta já respondida


def _origens_restauracao(store: Store, execucao: str) -> list[str]:
    """Execuções de onde a restauração tira as abas: a última, mais as que ela não terminou de restaurar
    (a partida anterior caiu no meio das levas). Calculado uma vez na partida."""
    anterior = store.execucao_anterior(execucao)
    if not anterior:
        return []
    try:
        pend = json.loads(store.preferencia(PREF_RESTAURACAO_PENDENTE) or "{}")
    except ValueError:
        pend = {}
    de = pend.get("de") if isinstance(pend, dict) and pend.get("exec") == anterior else None
    return list(dict.fromkeys([anterior, *[x for x in (de or []) if isinstance(x, str)]]))


def _politica_da_pagina(porta: int | None) -> str:
    """Content-Security-Policy da janela: só roda script do próprio Cais. Texto de agente nunca vira código, mesmo se um dia a
    montagem da tela errar. O script do tema, embutido no index.html, entra pelo resumo do texto; 'unsafe-eval' fica porque o
    pywebview monta a ponte com eval (não abre script de fora nem embutido)."""
    html = (config.STATIC / "index.html").read_text(encoding="utf-8")  # o navegador resume com \n, como o read_text devolve
    resumos = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(s.encode('utf-8')).digest()).decode('ascii')}'"
                       for s in re.findall(r"<script>(.*?)</script>", html, re.S))
    return ("default-src 'none'; " f"script-src 'self' 'unsafe-eval' {resumos}; " "style-src 'self' 'unsafe-inline'; "
            f"img-src 'self' data: blob:; font-src 'self'; connect-src 'self' ws://127.0.0.1:{porta or '*'} ws://localhost:{porta or '*'}; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def _outra_instancia_viva() -> bool:
    """Outro Cais de pé na mesma pasta de dados (instancia.json com pid vivo e porta aceitando conexão):
    as abas "abertas" dele não são de uma execução que caiu, e a partida não pode restaurá-las."""
    dados = protocolo.ler_instancia(config.data_dir())
    if dados is None or not protocolo.pid_vivo(dados["pid"]):
        return False
    try:
        with socket.create_connection(("127.0.0.1", dados["porta"]), timeout=0.3):
            return True
    except OSError:
        return False


def criar_app(
    token: str | None = None,
    store: Store | None = None,
    escolher_pasta: Callable[[], str | None] | None = None,
    iniciar_titulos: bool = False,
    porta: int | None = None,
    abrir_janela: Callable[..., Any] | None = None,
    focar_principal: Callable[[], Any] | None = None,
) -> FastAPI:
    """`porta`: a porta real do servidor, para o hook HTTP (CO_HOOK_MODO=http, padrão).

    Sem porta (testes, previews) o hook-settings.json sai no modo exec.

    `abrir_janela(titulo=, url=, ao_fechar=)`: abre uma janela nativa (snap-out) e devolve
    um objeto com `focar()`/`fechar()` (opcionais); `ao_fechar()` deve ser chamado quando a
    janela fechar. Sem ele (modo navegador, testes), POST /api/janelas devolve a URL para o
    front abrir com window.open.

    `focar_principal()`: traz a janela principal para a frente (restaura se minimizada); usado pelo
    clique no toast (cais://aba/<tid>, POST /api/protocolo/focar). Sem ele, só o push ativa a aba.
    """
    app = FastAPI(title=config.NOME_PRODUTO, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.token = token or secrets.token_urlsafe(24)
    app.state.store = store or Store()
    app.state.terminais = GerenciadorTerminais()
    app.state.escolher_pasta = escolher_pasta
    app.state.abrir_janela = abrir_janela
    app.state.focar_principal = focar_principal
    app.state.janelas: dict[str, dict[str, Any]] = {}  # id → janela destacada aberta (estado em memória)
    # "fechada" (beacon do pagehide) espera esta carência: o F5 da janela destacada também dispara o pagehide,
    # e a página recarregada se apresenta (POST .../presente) antes de o grupo voltar para a principal
    app.state.janela_graca_s = JANELA_GRACA_S
    app.state.janelas_fechando: dict[str, threading.Timer] = {}  # id → fechamento adiado (carência)
    # id → monotonic do último POST .../presente: o beacon "fechada" do F5 pode chegar DEPOIS do "presente" da
    # página nova (conexões e threads diferentes); um "fechada" logo após uma presença é desse F5 e é ignorado
    app.state.janelas_presenca: dict[str, float] = {}
    app.state.janela_presenca_folga_s = JANELA_PRESENCA_FOLGA_S
    app.state.janelas_handles: dict[str, Any] = {}  # id → objeto devolvido por abrir_janela
    app.state.janelas_trava = threading.Lock()
    # Cada partida do app é uma execução: o que ficou aberto numa anterior é oferecido para reabrir.
    app.state.execucao = f"{datetime.now(timezone.utc).isoformat(timespec='microseconds')}#{secrets.token_hex(3)}"
    app.state.store.limpar_terminais()
    # Grupos que estavam em janela destacada (crash, ou saída normal: `encerrando` não deixa o fechamento das
    # janelas na saída apagar a marca). A restauração os destaca de novo; o banco zera para esta execução.
    app.state.destacados_antes = set(app.state.store.grupos_destacados())
    app.state.store.limpar_destacados()
    app.state.encerrando = False
    # outro Cais vivo na mesma pasta de dados: nada de restaurar (fica a faixa de reabrir, como antes)
    app.state.outra_instancia = _outra_instancia_viva()
    # origens da partida (também as da faixa: "Agora não" descarta delas os Terminais e agentes); a restauração
    # só usa as origens com a preferência ligada na partida, senão um F5 depois de religá-la traria abas antigas
    app.state.origens_partida = [] if app.state.outra_instancia else _origens_restauracao(
        app.state.store, app.state.execucao)
    app.state.restauracao_origens = (
        list(app.state.origens_partida) if app.state.store.preferencia(PREF_RETOMAR, "1") != "0" else []
    )
    # linhas adiadas nesta execução (pasta ausente: disco não montado, OneDrive sincronizando): não abrem agora,
    # não são resolvidas e voltam na próxima partida
    app.state.restauracao_adiadas = set()
    app.state.restauracao_trava = threading.Lock()
    app.state.restauracao_lote = RESTAURACAO_LOTE
    app.state.reabrir_pausa = 0.35
    app.state.abridor = repo.abrir  # trocado nos testes: nada abre de verdade
    app.state.pdfs_gerados = set()  # só estes o abrir-externo aceita como "arquivo" (anexos do terminal)
    app.state.prazo_indexacao = PRAZO_INDEXACAO_S
    app.state.bordo_limiar_frio = BORDO_LIMIAR_FRIO  # testes: None = sempre síncrono
    app.state.inicio = agora()
    app.state.porta = porta
    # Hook HTTP: o agente manda X-CO-Token=$CO_HOOK_TOKEN; o launcher põe no ambiente a chave só daquela aba (co/chaves.py).
    app.state.chave_da_aba = lambda tid: chaves.da_aba(app.state.token, tid)
    launcher.definir_token_hook(app.state.chave_da_aba)
    app.state.hook_settings = launcher.escrever_hook_settings(config.data_dir(), porta=porta)
    # Nenhuma aba existe nesta partida: json MCP de túnel que sobrou (crash) leva um token morto.
    try:
        launcher.limpar_configs_tunel_orfas(set(), porta_propria=porta)
    except Exception:  # noqa: BLE001 — limpeza nunca impede o app de subir
        pass
    # Push para o front (SSE) e "visto"/"dispensado" por aba, em memória (tids morrem com o processo).
    app.state.push = push.Barramento()
    app.state.sse_heartbeat_s = SSE_HEARTBEAT_S
    app.state.sse_tick_s = SSE_TICK_S
    app.state.sse_limite = None  # testes: encerra o stream depois de N mensagens
    app.state.sse_prazo_s = None  # testes: encerra o stream depois de N s (nunca pendura a suíte)
    app.state.marcas: dict[str, dict[str, Any]] = {}  # tid → {visto_*, dispensado_*}
    app.state.marcas_trava = threading.Lock()
    app.state.cauda_cache: dict[str, tuple[tuple[int, int], float | bool]] = {}  # transcript → ((size, mtime_ns), Esc?)
    app.state.pos_hook = FilaPosHook(lambda: app.state.store, lambda ctx: app.state.push.publicar("fim_do_turno", ctx.tid))
    # Modo Chat (co/chat.py): barramento próprio (conteúdo da conversa não vai para o push de todas as janelas),
    # quantos WebSockets de chat cada aba tem abertos (o hook só segura a permissão com o chat à vista) e os
    # pedidos de permissão do hook HTTP PermissionRequest.
    app.state.push_chat = push.Barramento()
    app.state.chat_vistas: dict[str, int] = {}
    app.state.chat_tick_s = 0.35
    app.state.chat_turnos = chat.TURNOS_INICIAIS  # turnos da janela inicial do chat
    app.state.perm_prazo_s = chat.PRAZO_PERMISSAO_S
    app.state.pendentes = chat.Pendentes(ao_mudar=lambda tid: app.state.push_chat.publicar("pedidos", tid))
    app.state.perfis: dict[str, clis.PerfilCLI] = {}  # tid → perfil resolvido na abertura da aba
    # Título pelo assunto: a thread chama o modelo leve (só no app de verdade; testes e previews não).
    app.state.titulos = titulo.GeradorTitulos(app.state.store)
    if iniciar_titulos:
        app.state.titulos.iniciar()
    # Túnel entre abas: Stop bloqueados seguidos sem ler (tid → n), atraso do Enter na entrega
    # forçada (o TUI do agente trata texto+Enter num só write como colagem) e os arquivos de
    # registro global (trocados nos testes por caminhos temporários).
    app.state.tunel_bloqueios: dict[str, int] = {}
    app.state.tunel_atraso_enter = 0.25
    # Entrega automática para Claude ocioso: espera inicial, sem digitar há N s, intervalo entre tentativas.
    app.state.tunel_auto_atraso = 1.0
    app.state.tunel_auto_sem_digitar_s = 4.0
    app.state.tunel_auto_reintervalo = 3.0
    # Aba "trabalhando": o Stop entrega; se ele não vier (Esc no meio do turno, MAX_BLOQUEIOS_STOP), confere de novo.
    app.state.tunel_auto_reintervalo_trabalhando = 15.0
    # Uma trava para conferir-e-reservar a entrega: entrega automática x Stop do túnel x "Entregar agora".
    app.state.tunel_trava = threading.Lock()
    app.state.tunel_timers: set[threading.Timer] = set()  # canceláveis (testes; fechamento)
    # Voz: só o estado (nenhuma thread, nenhum import pesado) até o usuário ligar.
    app.state.voz = voz.Voz()
    app.state.bots = None  # co/bots.py, registrado no fim
    app.state.segundo_plano = segundo_plano.Vigia(app, lambda: st(), lambda: app.state.push.publicar(CUTUCAR))
    app.state.fila = None  # co/fila.py, registrada no fim (usa os ganchos do ferramental)
    app.state.torre_vista_ate = 0.0  # Modo Torre aberto até este instante (monotonic): segura permissões como o chat
    app.state.tunel_registros = {
        "cursor": Path.home() / ".cursor" / "mcp.json",
        "gemini": Path.home() / ".gemini" / "settings.json",
    }

    def st() -> Store:
        return app.state.store

    def _gravar_sinal(tid: str, tipo: str, payload: dict[str, Any]) -> None:
        """Evento de turno lido do PTY (Codex, co/sinais_pty.py): grava como o hook gravaria e cutuca o push.
        Roda na thread do vigia de sinais (nunca na leitora do PTY); a conexão SQLite é aberta e fechada aqui."""
        term = app.state.terminais.obter(tid)
        if term is None:
            return
        try:
            st().registrar_evento(term.lancamento.session_id or "", tipo, payload, tid=tid)
        finally:
            st().liberar_thread()
        app.state.push.publicar(CUTUCAR)

    app.state.gravar_sinal = _gravar_sinal  # testes trocam o gerenciador e religam por aqui
    app.state.terminais.ao_sinal = _gravar_sinal

    def _ao_fechar_aba(term) -> None:
        """Antes do Ctrl+C: a conversa vai registrar "interrompido", igual ao Esc do usuário. Esta anotação separa os dois
        e faz a aba reaberta dizer "Parou no meio"."""
        sid = term.lancamento.session_id
        if term.lancamento.modo == "shell" or not sid or segundo_plano.da_sessao(sid):
            return  # em segundo plano o turno segue sem a aba
        s = st().sessao(sid)
        rodando = _resumo_terminal(term).get("estado") in ("trabalhando", "aguardando_subagentes", "aguardando_permissao")
        if rodando and estado.turno_aberto(_transcript_de(s) if s else None):  # Esc ou fim que o hook ainda não contou: não
            st().registrar_evento(sid, "TurnoCortado", {}, term.tid)

    app.state.ao_fechar_aba = app.state.terminais.ao_fechar = _ao_fechar_aba

    protecao = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
                "Content-Security-Policy": _politica_da_pagina(porta)}

    def _host_local(host: str | None) -> bool:
        """Só o endereço local desta porta: uma página da internet cujo nome aponte para 127.0.0.1 chega com outro Host."""
        return not app.state.porta or host in (f"127.0.0.1:{app.state.porta}", f"localhost:{app.state.porta}")

    @app.middleware("http")
    async def exigir_token(request: Request, call_next):
        # Só pelo endereço local: um site que aponte o próprio domínio para 127.0.0.1 não lê nada.
        if not _host_local(request.headers.get("host")):
            return JSONResponse({"detail": "host"}, status_code=421)
        # /api/membro/* (ferramental, co/ferramental.py): só o token de MEMBRO, conferido em cada rota; o token
        # principal não abre nada lá. /api/membros/* (gestão) segue exigindo o principal, como o resto.
        if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/membro/"):
            enviado = request.headers.get(TOKEN_HEADER) or request.query_params.get("token")
            if not chaves.permite(app.state.token, enviado, request.method, request.url.path, valor_header(request.headers.get("X-CO-Tid"))):
                idioma = i18n.normalizar(request.headers.get(i18n.HEADER))
                return JSONResponse({"detail": i18n.t("api.token_invalido", idioma)}, status_code=401)
        # idioma de quem lê, para o que é montado longe da rota (títulos guardados como Mensagem: co/store.py)
        marca = i18n.definir_idioma_leitor(request.headers.get(i18n.HEADER))
        try:
            resposta = await call_next(request)
        finally:
            i18n._IDIOMA_LEITOR.reset(marca)
        for cabecalho, valor in protecao.items():
            resposta.headers.setdefault(cabecalho, valor)
        return resposta

    def _idioma(request: Request) -> str:
        """Idioma da requisição: X-CO-Lang > preferência salva > Accept-Language > pt-BR."""
        return i18n.idioma_da_requisicao(request, st())

    def _idioma_do_app(request: Request) -> str:
        """Preferência salva > Accept-Language > pt-BR (sem o X-CO-Lang da chamada)."""
        return i18n.idioma_salvo(st()) or i18n.idioma_do_navegador(request) or i18n.PADRAO

    @app.exception_handler(HTTPException)
    async def traduzir_http(request: Request, exc: HTTPException) -> JSONResponse:
        """Toda mensagem de erro sai no idioma da requisição (o detail nasce em pt-BR)."""
        detail = exc.detail
        if isinstance(detail, str):
            detail = str(i18n.traduzir(detail, _idioma(request)))
        return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def traduzir_validacao(request: Request, exc: RequestValidationError) -> JSONResponse:
        """422 do FastAPI: uma frase curta no idioma da requisição (os campos vão em `campos`)."""
        campos = []
        erros = exc.errors()
        if any(e.get("type") == "json_invalid" for e in erros):
            # corpo que nem é JSON: o loc traz a posição do erro ("body", 1), não um campo
            texto = i18n.t("api.json_invalido", _idioma(request))
            return JSONResponse({"detail": texto, "campos": ["body"]}, status_code=422)
        for e in erros[:8]:
            loc = [str(p) for p in (e.get("loc") or ())]
            if loc and loc[0] in ("body", "query", "path", "header", "cookie"):
                loc = loc[1:]  # só a origem sai: um campo que se chame "path" dentro do corpo fica
            nome = ".".join(loc) or "body"
            if nome not in campos:
                campos.append(nome)
        texto = i18n.t("api.requisicao_invalida", _idioma(request), campos=", ".join(campos) or "?")
        return JSONResponse({"detail": texto, "campos": campos}, status_code=422)

    @app.get("/api/saude")
    def saude(request: Request) -> dict[str, Any]:
        """O front consulta para saber se o servidor voltou (banner de desconexão).

        `idioma`: o idioma do app (preferência salva > Accept-Language > pt-BR), igual ao de
        GET /api/preferencias/idioma; o X-CO-Lang da própria chamada não conta aqui.
        """
        return {"ok": True, "inicio": app.state.inicio, "versao": __version__, "produto": config.NOME_PRODUTO,
                "idioma": _idioma_do_app(request)}

    # ---- idioma (preferência persistida) -------------------------------------

    def _idioma_dto(idioma: str, salvo: bool) -> dict[str, Any]:
        return {"idioma": idioma, "salvo": salvo, "disponiveis": i18n.disponiveis()}

    @app.get("/api/preferencias/idioma")
    def obter_idioma(request: Request) -> dict[str, Any]:
        """O salvo; sem preferência, o da requisição (Accept-Language) ou pt-BR."""
        return _idioma_dto(_idioma_do_app(request), i18n.idioma_salvo(st()) is not None)

    @app.put("/api/preferencias/idioma")
    def definir_idioma(body: IdiomaIn) -> dict[str, Any]:
        codigo = i18n.normalizar(body.idioma, None)
        if codigo is None:
            raise HTTPException(400, M("idioma.nao_suportado", codigo=body.idioma))
        st().definir_preferencia(i18n.PREF_IDIOMA, codigo)
        return _idioma_dto(codigo, True)

    # ---- som dos avisos (preferência persistida: a janela nativa roda em modo privado e muda de porta a
    #      cada início, então o localStorage do front não sobrevive a reabrir o app) ----------------------

    def _som_dto() -> dict[str, Any]:
        try:
            salvo = json.loads(st().preferencia(PREF_SOM) or "{}")
        except ValueError:
            salvo = {}
        salvo = salvo if isinstance(salvo, dict) else {}
        dto = dict(SOM_PADRAO)
        for campo, validos in SOM_VALIDOS.items():
            if salvo.get(campo) in validos:
                dto[campo] = salvo[campo]
        return dto

    @app.get("/api/preferencias/som")
    def obter_som() -> dict[str, Any]:
        """{precisa, terminou: desligado|semFoco|sempre, volume: baixo|medio|alto} (padrão: semFoco, desligado, medio)."""
        return _som_dto()

    @app.put("/api/preferencias/som")
    def definir_som(body: SomIn) -> dict[str, Any]:
        dto = _som_dto()
        for campo, valor in body.model_dump(exclude_none=True).items():
            if valor not in SOM_VALIDOS[campo]:
                raise HTTPException(400, M("api.requisicao_invalida", campos=campo))
            dto[campo] = valor
        st().definir_preferencia(PREF_SOM, json.dumps(dto))
        return dto

    # ---- voz (MVP): interruptor nas preferências, segurar uma tecla para falar -------------------------
    #   Desligada (padrão) não custa nada. Ligar instala sob demanda os pacotes opcionais e o modelo (com
    #   progresso e cancelamento), carrega o modelo e fica pronta. Sem LLM: co/voz_parser.py decide.

    def _voz_pref() -> dict[str, Any]:
        try:
            salvo = json.loads(st().preferencia(PREF_VOZ) or "{}")
        except ValueError:
            salvo = {}
        salvo = salvo if isinstance(salvo, dict) else {}
        dto = dict(VOZ_PADRAO)
        if isinstance(salvo.get("ligada"), bool):
            dto["ligada"] = salvo["ligada"]
        if salvo.get("tecla") in voz.TECLAS:
            dto["tecla"] = salvo["tecla"]
        return dto

    def _voz_gravar_pref(dto: dict[str, Any]) -> None:
        st().definir_preferencia(PREF_VOZ, json.dumps({"ligada": dto["ligada"], "tecla": dto["tecla"]}))

    def _voz_dto(request: Request) -> dict[str, Any]:
        dto = {**_voz_pref(), "teclas": list(voz.TECLAS), **app.state.voz.status()}
        if dto.get("erro"):
            e = dto["erro"]
            e["mensagem"] = i18n.t(e.get("chave", "voz.falhou"), _idioma(request), detalhe=e.get("detalhe", ""))
        return dto

    def _voz_http(e: voz.ErroVoz) -> HTTPException:
        return HTTPException(409, M(e.chave, detalhe=e.detalhe))

    @app.get("/api/voz")
    def obter_voz(request: Request) -> dict[str, Any]:
        """{ligada, tecla, teclas, fase, progresso, erro, ouvindo, instalada:{pacotes, modelo}, tamanhos_mb}."""
        return _voz_dto(request)

    @app.put("/api/preferencias/voz")
    def definir_voz(body: VozPrefIn, request: Request) -> dict[str, Any]:
        """Ligar começa a preparar (instalar/baixar/carregar, em thread); desligar solta modelo e microfone."""
        dto = _voz_pref()
        if body.tecla is not None:
            if body.tecla not in voz.TECLAS:
                raise HTTPException(400, M("voz.tecla_invalida", tecla=body.tecla))
            dto["tecla"] = body.tecla
        if body.ligada is not None:
            dto["ligada"] = body.ligada
        _voz_gravar_pref(dto)
        if body.ligada is True:
            app.state.voz.ligar()
        elif body.ligada is False:
            app.state.voz.desligar()
        return _voz_dto(request)

    @app.post("/api/voz/ligar")
    def ligar_voz(request: Request) -> dict[str, Any]:
        """Carrega a voz já instalada se a preferência estiver ligada (o front chama ao abrir). Nunca baixa nada
        daqui: instalação incompleta só recomeça pelo interruptor, que avisa o tamanho antes."""
        if _voz_pref()["ligada"] and all(app.state.voz.instalada().values()):
            app.state.voz.ligar()
        return _voz_dto(request)

    @app.post("/api/voz/cancelar")
    def cancelar_voz(request: Request) -> dict[str, Any]:
        """Cancela a instalação ou o download: a voz volta a desligada (e a preferência também)."""
        app.state.voz.cancelar()
        dto = _voz_pref()
        if app.state.voz.fase != "pronta" and dto["ligada"]:
            dto["ligada"] = False
            _voz_gravar_pref(dto)
        return _voz_dto(request)

    @app.post("/api/voz/ouvir")
    def ouvir_voz() -> dict[str, Any]:
        """Tecla pressionada: abre o microfone (16 kHz mono, em memória)."""
        try:
            app.state.voz.ouvir()
        except voz.ErroVoz as e:
            raise _voz_http(e) from e
        return {"ouvindo": True}

    @app.post("/api/voz/cancelar-escuta")
    def cancelar_escuta_voz() -> dict[str, Any]:
        """A janela perdeu o foco com a tecla segurada: descarta o que ouviu."""
        app.state.voz.cancelar_escuta()
        return {"ouvindo": False}

    def _vivos(body: VozVivosIn) -> dict[str, list[dict[str, Any]]]:
        return {"projetos": body.projetos[:200], "abas": body.abas[:200], "grupos": body.grupos[:100],
                "agentes": body.agentes[:20]}

    @app.post("/api/voz/parar")
    def parar_voz(body: VozVivosIn) -> dict[str, Any]:
        """Tecla solta: transcreve (def síncrona: roda no threadpool, fora do loop) e interpreta.

        {texto, duracao_s, latencia_s, comando: {intencao, alvo, alvo_id, alvos, texto, precisa_confirmar, …}}."""
        vivos = _vivos(body)
        prompt = voz.montar_prompt([a.get("titulo") for a in vivos["abas"]], [p.get("nome") for p in vivos["projetos"]],
                                   [g.get("nome") for g in vivos["grupos"]], [a.get("nome") for a in vivos["agentes"]])
        try:
            r = app.state.voz.parar(prompt)
        except voz.ErroVoz as e:
            raise _voz_http(e) from e
        r["comando"] = voz.interpretar_com_ids(r["texto"], vivos, body.aba_ativa)
        return r

    @app.post("/api/voz/interpretar")
    def interpretar_voz(body: VozTextoIn) -> dict[str, Any]:
        """Só o parser, sobre um texto (sem áudio): diagnóstico e testes. Não exige a voz ligada."""
        return voz.interpretar_com_ids(body.texto[:VOZ_TEXTO_MAX], _vivos(body), body.aba_ativa)

    @app.post("/api/voz/enviar")
    def enviar_voz(body: VozEnviarIn) -> dict[str, Any]:
        """Escreve o texto falado num terminal. `enter`: o envio confirmado na prévia (Enter atrasado, como o
        túnel); só com o agente vivo na aba, nunca num shell, onde viraria comando. Sem `enter` (ditado), só cola.

        Mesmas guardas da entrega automática do túnel: com um pedido de permissão na tela não escreve nada (o
        texto cairia no menu e o Enter aprovaria a opção destacada); com texto já digitado na caixa (rascunho
        sujo) cola sem Enter, para não mandar a fala junto com a frase do usuário. {ok, enter, motivo}."""
        term = app.state.terminais.obter(body.tid)
        if term is None or term.encerrado:
            raise HTTPException(404, M("voz.aba_nao_encontrada"))
        # uma linha só, sem caracteres de controle: o texto vem do Whisper ou da prévia editada
        texto = " ".join("".join(c if c.isprintable() else " " for c in body.texto[:VOZ_TEXTO_MAX]).split())
        if not texto:
            raise HTTPException(400, M("voz.texto_vazio"))
        # Enter só com o agente vivo na aba (como o túnel): no shell, ou com o agente já encerrado (a aba voltou
        # ao PowerShell), o texto com Enter viraria um comando; aí só cola
        agente = _pode_digitar(body.tid)
        if agente and _resumo_terminal(term).get("estado") == "aguardando_permissao":
            return {"ok": False, "enter": False, "motivo": "permissao"}
        if term.lancamento.modo != "shell":
            # nem só o texto: um "1" já escolhe a opção de um menu
            novo = ferramental.sem_sinal(st(), term)
            if ferramental.pergunta_aberta(term) or (novo and ferramental.dialogo_na_tela(term)):
                return {"ok": False, "enter": False, "motivo": "permissao"}
            # abrindo: a pergunta de confiança pode surgir a qualquer momento. Sem hook de abertura (Codex, Cursor), só os
            # primeiros segundos: o sinal deles vem depois do primeiro pedido, ou nunca
            prazo = ABRINDO_S if _perfil_do_terminal(term).caps.hooks == "completo" else ABRINDO_SEM_HOOK_S
            if agente and novo and time.time() - term.partida_em < prazo:
                return {"ok": False, "enter": False, "motivo": "abrindo"}
        prev = getattr(term, "rascunho", None) or (0, False)
        motivo = None
        enter = bool(body.enter) and agente
        if enter and prev[0] != 0:
            enter, motivo = False, "rascunho"
        term.ultima_digitacao = time.time()
        if enter:
            _escrever_no_terminal(term, texto)
            term.rascunho = (0, False)  # o Enter (atrasado) envia: a caixa volta a ficar vazia
        else:
            term.rascunho = rascunho_apos(prev, texto)
            term.escrever(texto)
        return {"ok": True, "enter": enter, "motivo": motivo}

    # ---- hook HTTP do agente (CO_HOOK_MODO=http) ------------------------------

    async def _corpo_do_hook(request: Request) -> dict[str, Any] | None:
        """O JSON do hook, contado enquanto chega: acima do limite, ou torto, o evento é ignorado (None)."""
        bruto = bytearray()
        async for parte in request.stream():
            bruto += parte
            if len(bruto) > HOOK_MAX_BYTES:
                hook._log_erro(f"evento de hook com mais de {HOOK_MAX_BYTES} bytes, ignorado")
                return None
        try:
            evento = json.loads(bruto.decode("utf-8", errors="replace")) if bruto.strip() else None
        except ValueError:
            return None
        return evento if isinstance(evento, dict) else None

    def _contexto_do_hook(request: Request, evento: dict[str, Any]) -> "hook.Contexto | None":
        """De quem é o evento. A chave da aba prova só o tid: projeto, agente e origem saem da aba aberta, e não do que a chamada diz.
        None = a aba fala de uma conversa que não é dela. Com a chave principal (testes, ferramentas do app), valem os cabeçalhos."""
        ctx = contexto_dos_headers(request.headers)
        if chaves.igual(valor_header(request.headers.get("X-CO-Token")), app.state.token):
            return ctx
        sid = evento.get("session_id")
        if not ctx.tid or not sessions.id_valido(sid):
            return None
        ja_dela = st()._one("SELECT 1 AS x FROM eventos WHERE tid = ? AND session_id = ? LIMIT 1", (ctx.tid, sid)) is not None
        term = app.state.terminais.obter(ctx.tid)
        em_outra = any(t.tid != ctx.tid and not t.encerrado and t.lancamento.session_id == sid for t in app.state.terminais.listar())
        s = st().sessao(sid)
        tipo = evento.get("hook_event_name")
        if term is None:  # aba fechada (a conversa pode seguir em segundo plano): só a que já era dela; reaberta em outra aba, só o fim
            if not ja_dela or s is None or tipo == "SessionStart" or (em_outra and tipo not in ("Stop", "SessionEnd")):
                return None
            _conferir_transcript(evento, s, [])
            return hook.Contexto(ctx.tid, s["hub_id"], None, None, s.get("cli") or clis.PADRAO)
        lanc = term.lancamento
        alvo = lanc.extra.get("alvo")
        # O /resume dentro da aba registra a conversa pelo SessionStart, que não passa por aqui (EVENTOS_SO_COMMAND do launcher).
        # Então, por HTTP: a conversa desta aba, uma que ela já registrou ou uma que o app não conhece (/clear, cópia).
        if not (ja_dela or sid in (lanc.session_id, alvo) or s is None):
            return None
        _conferir_transcript(evento, s, [lanc.cwd, (st().hub(term.hub_id) or {}).get("pasta")])
        return hook.Contexto(term.tid, term.hub_id, lanc.modo, alvo, getattr(lanc, "cli", None) or clis.PADRAO)

    def _conversa_desta_aba(term: Any, sid: str) -> bool:
        """A mesma regra do hook: a conversa da aba, ou uma que ela já registrou e que não esteja aberta em outra."""
        if sid and sid == term.lancamento.session_id:
            return True
        if any(t.tid != term.tid and not t.encerrado and t.lancamento.session_id == sid for t in app.state.terminais.listar()):
            return False
        return (sid == term.lancamento.extra.get("alvo")
                or st()._one("SELECT 1 AS x FROM eventos WHERE tid = ? AND session_id = ? LIMIT 1", (term.tid, sid)) is not None)

    def _conferir_transcript(evento: dict[str, Any], s: dict[str, Any] | None, pastas: list[str | None]) -> None:
        """O arquivo da conversa informado por HTTP só vale se for o já registrado, ou se estiver na pasta de conversas de uma das
        `pastas` da aba. Senão, sai do evento, que segue sem ele. O caminho é normalizado uma vez e é esse que fica: `.`, `..` e ponto
        no fim não mudam a resposta."""
        informado = evento.pop("transcript_path", None)
        if not informado or not sessions.transcript_confiavel(informado, evento["session_id"]):
            return
        caminho = os.path.abspath(informado)
        gravado = (s or {}).get("transcript_path")
        if gravado and caminhos.chave(os.path.abspath(gravado)) == caminhos.chave(caminho):
            evento["transcript_path"] = gravado
            return
        slugs = {caminhos.chave(sessions.slug_da_pasta(x)) for x in pastas if x}
        pasta = os.path.dirname(caminho)
        try:
            ligado = os.stat(sessions.caminho_longo(Path(caminho))).st_nlink > 1
        except FileNotFoundError:
            ligado = False  # a conversa nova só ganha arquivo na primeira resposta
        except OSError:
            return
        # a pasta de verdade também: um atalho para qualquer outra só vale se veio do SessionStart
        if not ligado and all(caminhos.chave(os.path.basename(x)) in slugs for x in (pasta, os.path.realpath(pasta))):
            evento["transcript_path"] = caminho

    @app.post("/api/hook")
    async def receber_hook(request: Request) -> dict[str, Any]:
        """Evento do hook do agente (JSON no corpo; aba/projeto/CLI nos headers X-CO-*).

        Registra dentro da requisição — o agente espera a resposta, então a ordem
        dos eventos é a de chegada — e devolve a saída do hook (sessionTitle) ou {}.
        O trabalho pesado do Stop/SessionEnd vai para uma fila de uma thread só.
        Nunca responde erro: um hook que falha não pode atrapalhar o agente.
        """
        evento = await _corpo_do_hook(request)
        if evento is None:
            return {}
        evento = hook.normalizar_evento(evento, valor_header(request.headers.get("X-CO-Cli")))
        ctx = await asyncio.to_thread(_contexto_do_hook, request, evento)
        if ctx is None:
            hook._log_erro(f"evento recusado: {str(evento.get('hook_event_name'))[:40]!r} da aba {valor_header(request.headers.get('X-CO-Tid'))!r} "
                            f"sobre a conversa {str(evento.get('session_id'))[:8]!r}, que não é dela")
            return {}
        try:
            saida = await asyncio.to_thread(hook.processar, evento, st(), ctx, True)
        except Exception:  # noqa: BLE001
            hook._log_excecao()
            return {}
        tipo = hook.normalizar_evento(evento, ctx.cli).get("hook_event_name")
        if tipo in EVENTOS_PESADOS:
            app.state.pos_hook.enfileirar(evento, ctx)
        tunel_no_hook = ctx.cli == hook.CLI_PADRAO and ctx.tid and tipo in ("Stop", "UserPromptSubmit") and launcher.tunel_ligado()
        extra = None
        if tunel_no_hook:
            try:
                extra = await asyncio.to_thread(_tunel_no_hook, tipo, ctx.tid, request)
            except Exception:  # noqa: BLE001 — o túnel nunca atrapalha o hook
                hook._log_excecao()
                extra = None
        if tunel_no_hook and tipo == "UserPromptSubmit":
            try:
                cartoes = await asyncio.to_thread(
                    torre.cartoes_na_retomada, st(), torre.Assuntos(st), ctx.tid, str(evento.get("session_id") or ""))
                extra = "\n\n".join(x for x in (extra, cartoes) if x) or None
            except Exception:  # noqa: BLE001 — cartão nunca atrapalha o hook
                hook._log_excecao()
        if ctx.tid and tipo in ("Stop", "StopFailure", "UserPromptSubmit", "SessionEnd"):
            # turno acabou ou prompt novo: nenhum diálogo segue aberto; o chat relê a cauda já (o Stop chega
            # antes da linha do transcript)
            app.state.pendentes.liberar_aba(ctx.tid, tipo)
            app.state.push_chat.publicar("hook", ctx.tid, evento=tipo)
        # Push depois do túnel: um Stop que o túnel continua já tem o otimista quando o front reconsultar.
        if tipo in hook.EVENTOS_SUBAGENTE:  # não entram em `eventos`: o push avisa direto (chips)
            app.state.push.publicar("subagente", ctx.tid, evento=tipo)
        else:  # gravado em `eventos`: o stream confere o banco já (o mesmo caminho dos eventos do hook exec)
            app.state.push.publicar(CUTUCAR)
        if tunel_no_hook:
            if tipo == "Stop" and extra:
                return extra
            if tipo == "UserPromptSubmit" and extra:
                saida = dict(saida or {})
                hso = dict(saida.get("hookSpecificOutput") or {"hookEventName": "UserPromptSubmit"})
                hso["additionalContext"] = extra
                saida["hookSpecificOutput"] = hso
        if saida and ctx.cli == hook.CLI_PADRAO:
            return saida
        return {}

    # ---- modo Chat: permissão pelo hook HTTP PermissionRequest (co/chat.py) ----------------

    @app.post("/api/hook/permissao")
    async def hook_permissao(request: Request) -> dict[str, Any]:
        """PermissionRequest do Claude Code (hook http com timeout longo, co/launcher.py).

        Só segura com o chat daquela aba aberto: aí o cartão do chat mostra o pedido e um clique em
        Permitir/Negar vira a decisão do hook. O menu do TUI aparece ao mesmo tempo e vence quem responde
        primeiro: uma tecla no terminal faz o Claude abortar esta requisição (verificado no 2.1.332) e o
        pedido fecha. Prazo, chat fechado, tecla, Stop/UserPromptSubmit devolvem {} (o menu decide).
        AskUserQuestion e ExitPlanMode nunca são respondidos aqui (só viram cartão; resposta por tecla).
        Não passa por hook.processar: o PermissionRequest do Codex continua no /api/hook."""
        evento = await _corpo_do_hook(request)
        if evento is None or evento.get("hook_event_name", "PermissionRequest") != "PermissionRequest":
            return {}
        ctx = contexto_dos_headers(request.headers)
        tid = ctx.tid
        term = app.state.terminais.obter(tid) if tid else None
        if term is None or (getattr(term.lancamento, "cli", None) or clis.PADRAO) != hook.CLI_PADRAO:
            return {}
        vistas = app.state.chat_vistas
        pend = app.state.pendentes

        def a_vista() -> bool:
            """Alguém pode responder daqui: o chat desta aba ou o Modo Torre está aberto."""
            return vistas.get(tid, 0) > 0 or app.state.torre_vista_ate > time.monotonic()

        p = pend.abrir(tid, evento, segurar=a_vista())
        app.state.push.publicar("permissao", tid)
        if not p.segurando:
            return {}
        saida = await chat.segurar(pend, p, request.is_disconnected,
                                   lambda: a_vista() and not app.state.encerrando,
                                   float(app.state.perm_prazo_s))
        if saida:
            # sem tecla, o diálogo fechou: o AGUARDA da Notification não pode segurar a caixa (como a tecla faz)
            term.ultima_tecla_fecha = time.time()
            ferramental.notar_tecla(term, responde=True)
            aberta = getattr(term, "permissao_aberta", None)
            if aberta:
                term.permissao_respondida = aberta
            app.state.push.publicar("permissao", tid)
        return saida

    @app.post("/api/terminais/{tid}/permissao")
    def decidir_permissao(tid: str, body: DecisaoPermissaoIn) -> dict[str, Any]:
        """Clique no cartão do chat. ok=False: o pedido já não está segurado (prazo, tecla): use a tecla."""
        if body.decisao not in ("allow", "deny"):
            raise HTTPException(400, M("api.requisicao_invalida", campos="decisao"))
        if app.state.terminais.obter(tid) is None:
            raise HTTPException(404, M("aba.nao_encontrada"))
        return {"ok": app.state.pendentes.decidir(tid, body.id, body.decisao, body.orientacao)}

    def _chat_fonte(term) -> tuple[str | None, Path | None]:
        """(sessão atual da aba, transcript) — None no transcript enquanto não existe (só nasce no 1º prompt)."""
        if term.lancamento.modo == "shell":
            return None, None
        _sincronizar_sessao(term)
        sid = term.lancamento.session_id
        if not sid or not _perfil_do_terminal(term).caps.ler_conversa:
            return sid, None
        try:
            _, caminho, _ = _localizar_conversa(sid, None)
        except HTTPException:
            return sid, None
        return sid, caminho

    @app.get("/api/terminais/{tid}/chat")
    def chat_da_aba(tid: str, antes_de: int | None = None, turnos: int = chat.TURNOS_ANTERIORES) -> dict[str, Any]:
        """Itens do chat dos `turnos` turnos antes do byte `antes_de` (o "carregar anteriores"); sem
        `antes_de`, os últimos. `inicio` é o próximo `antes_de` (0 = começo da conversa)."""
        term = app.state.terminais.obter(tid)
        if term is None:
            raise HTTPException(404, M("aba.nao_encontrada"))
        if not 1 <= turnos <= 100 or (antes_de is not None and antes_de < 0):
            raise HTTPException(400, M("conversa.paginacao"))
        sid, caminho = _chat_fonte(term)
        if caminho is None:
            return {"session_id": sid, "itens": [], "inicio": 0, "fim": 0}
        fim = chat.fim_seguro(caminho)
        return {"session_id": sid, **chat.janela(caminho, fim if antes_de is None else min(antes_de, fim), turnos)}

    @app.get("/api/terminais/{tid}/lista")
    def lista_da_aba(tid: str) -> dict[str, Any]:
        """O texto da última resposta, quando ela pode ter uma lista (`lista` no resumo da aba): o botão Distribuir do cabeçalho."""
        term = app.state.terminais.obter(tid)
        if term is None:
            raise HTTPException(404, M("aba.nao_encontrada"))
        _, em, texto = getattr(term, "lista_memo", None) or (None, None, None)
        return {"em": em if texto else None, "texto": texto}

    @app.get("/api/terminais/{tid}/chat/agente/{agente}")
    def chat_do_agente(tid: str, agente: str, wf: str | None = None, antes_de: int | None = None,
                       desde: int | None = None) -> dict[str, Any]:
        """Conversa (só leitura) de um subagente da sessão da aba — ou de um agente do workflow `wf` — nos
        itens do chat. Sem parâmetros: o fim (até 1 MB); `antes_de`: o "carregar anteriores"; `desde`: só as
        linhas novas (o rodapé avisa pelo WebSocket quando o agente mudou)."""
        term = app.state.terminais.obter(tid)
        if term is None:
            raise HTTPException(404, M("aba.nao_encontrada"))
        if (antes_de is not None and antes_de < 0) or (desde is not None and desde < 0):
            raise HTTPException(400, M("conversa.paginacao"))
        sid, caminho = _chat_fonte(term)
        arq = chat_tarefas.caminho_agente(caminho, agente, wf) if caminho is not None else None
        if arq is None:
            raise HTTPException(404, M("conversa.nao_encontrada", session_id=agente[:64]))
        if desde is not None:
            return {"session_id": sid, "agente": agente, **chat_tarefas.desde_agente(arq, desde)}
        return {"session_id": sid, "agente": agente, **chat_tarefas.janela_agente(arq, antes_de)}

    # ---- túnel entre abas (co/tunel.py, co/tunel_mcp.py) ---------------------------

    def _bots_do_tunel() -> list[dict[str, Any]]:
        """Membros externos ativos com nível de conversa (co/membros.py): os pares ob: do túnel."""
        ms = mbr.Membros(st())
        return [{"par": m["par"], "nome": m["nome"], "projetos": ms.projetos_leitura(m), "membro_id": m["id"],
                 "agente_id": m["agente_id"]} for m in ms.ativos_no_tunel()]

    def _tun() -> tunel.Tunel:
        return tunel.Tunel(st(), app.state.execucao, bots=_bots_do_tunel)

    def _rotulo_aba(tid: str, idioma: str, para_agente: bool = False) -> str:
        """"abc123 (título)" para quem lê: o agente (linha digitada, resumo do Stop) ou o front."""
        if tid == tunel.VOCE:
            return i18n.t("tunel.voce", idioma)
        if tunel.eh_bot(tid):
            m = mbr.Membros(st()).por_par(tid)
            return f"OpenBot · {m['nome']} ({tid})" if m else tid
        term = app.state.terminais.obter(tid)
        titulo_aba = None
        if term is not None:
            sid = term.lancamento.session_id
            with i18n.como_leitor(idioma):
                s = st().sessao(sid) if sid else None
            titulo_aba = (s or {}).get("titulo") or i18n.no_idioma(term.titulo, idioma)
            if para_agente:  # ele confia no começo da linha: um título com ")", "]" ou ":" imitaria outro remetente
                titulo_aba = " ".join(re.sub(r"[()\[\]:]", " ", str(titulo_aba or "")).split())
        return f"{tunel.id_curto(tid)} ({titulo_aba})" if titulo_aba else tunel.id_curto(tid)

    def _tunel_no_hook(tipo: str, tid: str, request: Request) -> Any:
        """Stop: additionalContext (continua o turno) se há mensagens não lidas (até MAX_BLOQUEIOS_STOP seguidos sem ler).
        UserPromptSubmit: zera o contador e devolve o additionalContext (ou None).
        Sob a trava do túnel: ou a entrega automática reservou antes (pendentes já não conta a mensagem), ou
        este Stop marca o otimista antes e ela vê "trabalhando" — nunca as duas coisas para a mesma mensagem."""
        with app.state.tunel_trava:
            return _tunel_no_hook_travado(tipo, tid, request)

    def _tunel_no_hook_travado(tipo: str, tid: str, request: Request) -> Any:
        t = _tun()
        n = t.pendentes(tid)
        if tipo == "UserPromptSubmit":
            app.state.tunel_bloqueios.pop(tid, None)
            if not n:
                return None
            idioma = _idioma_do_app(request)
            de = ", ".join(_rotulo_aba(x, idioma, True) for x in t.remetentes(t.nao_lidas(tid)))
            return i18n.t("tunel.contexto_prompt", idioma, n=n, de=de)
        if not n:
            app.state.tunel_bloqueios.pop(tid, None)
            return None
        feitos = app.state.tunel_bloqueios.get(tid, 0)
        if feitos >= tunel.MAX_BLOQUEIOS_STOP:
            return None  # o agente ignorou o túnel N vezes: o turno termina; a fila continua
        app.state.tunel_bloqueios[tid] = feitos + 1
        linhas = t.nao_lidas(tid)
        idioma = _idioma_do_app(request)
        de = ", ".join(_rotulo_aba(x, idioma, True) for x in t.remetentes(linhas))
        previa = tunel.resumo_texto(linhas[-1]["texto"]) if linhas else ""
        term = app.state.terminais.obter(tid)
        if term is not None:  # o Claude continua o turno: "trabalhando" até o próximo hook (ou OTIMISTA_S)
            # o turno continua SEM UserPromptSubmit: só o próximo Stop confirma — teto longo, não OTIMISTA_S
            term.otimista = (time.time(), st().ultimo_evento_id(tid), OTIMISTA_TUNEL_S)
        # additionalContext no Stop continua o turno igual a {"decision":"block"}, mas sem o aviso
        # "stop hook problem" que o Claude Code mostra para bloqueio (validado no 2.1.332).
        texto = i18n.t("tunel.bloqueio_stop", idioma, n=n, de=de, previa=previa)
        return {"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": texto}}

    def _tunel_erro(exc: tunel.TunelErro) -> HTTPException:
        return HTTPException(exc.status, i18n.de_excecao(exc))

    def _aba_do_agente(request: Request) -> str:
        """A aba que chama (servidor MCP do túnel): X-CO-Tid, e ela precisa estar aberta."""
        tid = valor_header(request.headers.get("X-CO-Tid"))
        if not tid:
            raise HTTPException(400, M("tunel.sem_aba"))
        if not _tun().aba_viva(tid):
            raise HTTPException(404, M("tunel.aba_desconhecida", tid=tid))
        return tid

    def _mensagem_dto(m: dict[str, Any], idioma: str) -> dict[str, Any]:
        return {
            **m,
            "de": tunel.VOCE if m["de_tid"] == tunel.VOCE else tunel.id_curto(m["de_tid"]),
            "de_rotulo": _rotulo_aba(m["de_tid"], idioma),
            "para": tunel.TODOS if not m["para_tid"] else tunel.id_curto(m["para_tid"]),
        }

    @app.get("/api/tunel/cores")
    def cores_tunel() -> list[dict[str, Any]]:
        return [{"chave": c[0], "hex": c[1], "hex_claro": c[2]} for c in tunel.CORES_TUNEL]

    @app.get("/api/tunel/canais")
    def listar_canais_tunel(tid: str | None = None) -> list[dict[str, Any]]:
        """Canais desta execução (grupos atuais + manuais com membro vivo), ou só os da aba `tid`."""
        return _tun().listar((tid or "").strip() or None)

    @app.post("/api/tunel/canais")
    def criar_canal_tunel(body: CanalTunelIn, request: Request) -> dict[str, Any]:
        t = _tun()
        padrao = i18n.t("tunel.nome_padrao", _idioma(request),
                        n=len([c for c in t.listar() if c["origem"] == tunel.ORIGEM_MANUAL]) + 1)
        try:
            return t.criar_manual(body.nome, body.membros, padrao)
        except tunel.TunelErro as exc:
            raise _tunel_erro(exc) from exc

    @app.put("/api/tunel/canais/{canal_id}")
    def editar_canal_tunel(canal_id: int, body: CanalTunelPatch) -> dict[str, Any]:
        """Parcial: só o que veio no corpo muda; null explícito = 400. Canal de grupo: só `pausado`."""
        try:
            return _tun().editar(canal_id, {k: getattr(body, k) for k in body.model_fields_set})
        except tunel.TunelErro as exc:
            raise _tunel_erro(exc) from exc

    @app.delete("/api/tunel/canais/{canal_id}")
    def remover_canal_tunel(canal_id: int) -> dict[str, bool]:
        try:
            _tun().remover(canal_id)
        except tunel.TunelErro as exc:
            raise _tunel_erro(exc) from exc
        return {"ok": True}

    @app.get("/api/tunel/canais/{canal_id}/mensagens")
    def mensagens_canal_tunel(canal_id: int, request: Request) -> list[dict[str, Any]]:
        idioma = _idioma(request)
        try:
            return [_mensagem_dto(m, idioma) for m in _tun().mensagens_do_canal(canal_id)]
        except tunel.TunelErro as exc:
            raise _tunel_erro(exc) from exc

    @app.post("/api/tunel/mensagens")
    def enviar_mensagem_tunel(body: MensagemTunelIn, request: Request) -> dict[str, Any]:
        """Do humano (sem X-CO-Tid: de = "voce") ou do servidor MCP de uma aba (X-CO-Tid)."""
        de = _aba_do_agente(request) if valor_header(request.headers.get("X-CO-Tid")) else tunel.VOCE
        try:
            m = _tun().enviar(de, body.texto, para=body.para, canal_id=body.canal_id)
        except tunel.TunelErro as exc:
            raise _tunel_erro(exc) from exc
        _distribuir_mensagem(m, de, _idioma_do_app(request))
        return _mensagem_dto(m, _idioma(request))

    def _enviar_de_aba_para_aba(request: Request, de: str, para: str, texto: str) -> None:
        _distribuir_mensagem(_tun().enviar(de, texto, para=para), de, _idioma_do_app(request))

    def _distribuir_mensagem(m: dict[str, Any], de: str, idioma_app: str) -> None:
        """Depois de gravar: entrega automática para abas, ponte para o OpenBot (ob:) e push."""
        for d in m.get("destinos") or []:
            if tunel.eh_bot(d["tid"]):
                ponte = getattr(app.state, "ferramental", None)
                if ponte is not None:
                    ponte.encaminhar_ao_bot(m["id"], d["tid"], idioma_app)
            elif not tunel.eh_bot(de) or _bot_pode_dirigir(de, d["tid"]):
                # mensagem de bot (ob:) só é digitada sozinha na aba quando o membro tem Controle naquele
                # projeto; fora disso fica na fila (a aba lê por mensagens() ou o usuário usa "Entregar agora")
                _agendar_auto_entrega(m["id"], d["tid"], idioma_app)
            app.state.push.publicar("tunel", d["tid"], canal=m.get("canal_id"))
        if de != tunel.VOCE:
            app.state.push.publicar("tunel", de, canal=m.get("canal_id"))

    def _bot_pode_dirigir(par: str, tid: str) -> bool:
        from .membros import Membros  # import tardio: membros não depende do servidor
        try:
            ms = Membros(st())
            membro = ms.por_par(par)
            term = app.state.terminais.obter(tid)
            return (membro is not None and not membro["revogado_em"] and term is not None
                    and ms.pode_controlar_projeto(membro, term.hub_id))
        except Exception:
            return False

    def _linha_entrega(m: dict[str, Any], idioma_app: str) -> str:
        return tunel.linha_terminal(i18n.t("tunel.linha_entrega", idioma_app, de=_rotulo_aba(m["de_tid"], idioma_app, True),
                                           texto=m["texto"]))

    def _agendar_auto_entrega(mid: int, tid: str, idioma_app: str, tentativa: int = 0, atraso: float | None = None) -> None:
        if not launcher.tunel_auto_entrega():
            return
        atraso = float(app.state.tunel_auto_atraso if atraso is None else atraso)
        tm: threading.Timer

        def rodar() -> None:
            app.state.tunel_timers.discard(tm)
            _auto_entregar(mid, tid, idioma_app, tentativa)

        tm = threading.Timer(atraso, rodar)
        tm.daemon = True
        app.state.tunel_timers.add(tm)
        tm.start()

    def cancelar_timers_tunel() -> None:
        for tm in list(app.state.tunel_timers):
            tm.cancel()
        app.state.tunel_timers.clear()

    app.state.cancelar_timers_tunel = cancelar_timers_tunel

    def _auto_entregar(mid: int, tid: str, idioma_app: str, tentativa: int) -> None:
        """Claude (hooks completos) OCIOSO não tem Stop para bloquear: a mensagem ficaria parada até o
        próximo prompt. Digita a linha de entrega + Enter, como o "Entregar agora", quando a aba está
        concluido/ocioso/aguardando_subagentes, a caixa de prompt está vazia (nada digitado desde o último
        Enter/Ctrl+C) e o usuário não digitou há AUTO_SEM_DIGITAR_S. Permissão pendente, rascunho ou usuário
        digitando: tenta de novo. Trabalhando: o Stop entrega; confere de novo com intervalo longo (turno
        interrompido com Esc não tem Stop). Até AUTO_TENTATIVAS.
        Roda numa thread de Timer: a conexão SQLite dela é fechada no fim (senão vaza até o app fechar)."""
        try:
            term = app.state.terminais.obter(tid)
            if term is None or term.encerrado or term.lancamento.modo == "shell":
                return
            if _perfil_do_terminal(term).caps.hooks != "completo":
                return  # outros CLIs: fila + "Entregar agora" (decisão do usuário)
            t = _tun()
            reagendar = None
            with app.state.tunel_trava:
                if not t.destinos_pendentes(mid, tid):
                    return  # já lida (mensagens()) ou entregue
                r = _resumo_terminal(term)
                if not r.get("claude_ativo"):
                    return
                est = r.get("estado")
                digitou = time.time() - float(getattr(term, "ultima_digitacao", 0) or 0)
                sujo = (getattr(term, "rascunho", None) or (0, False))[0] != 0
                if est == "trabalhando":
                    reagendar = app.state.tunel_auto_reintervalo_trabalhando
                elif (est not in ("concluido", "ocioso", "aguardando_subagentes") or sujo
                      or digitou < app.state.tunel_auto_sem_digitar_s or _pergunta_na_tela(term)
                      or ferramental.sem_sinal(st(), term)):  # sem hook ainda: pode ser a pergunta de confiança na pasta
                    reagendar = app.state.tunel_auto_reintervalo
                else:
                    m = t.mensagem(mid)
                    if m is None or not t.marcar_entregue(mid, tid):
                        return  # outro caminho entregou primeiro
                    term.otimista = (time.time(), st().ultimo_evento_id(tid))
            if reagendar is not None:
                if tentativa + 1 < tunel.AUTO_TENTATIVAS:
                    _agendar_auto_entrega(mid, tid, idioma_app, tentativa + 1, reagendar)
                return
            _escrever_no_terminal(term, _linha_entrega(m, idioma_app), automatico=True)
            app.state.push.publicar("tunel", tid)
        except Exception:  # noqa: BLE001 — a entrega automática nunca derruba nada
            hook._log_excecao()
        finally:
            try:
                st().liberar_thread()
            except Exception:  # noqa: BLE001
                pass

    def _escrever_no_terminal(term, linha: str, automatico: bool = False, forcar: bool = False) -> None:
        """Linha + Enter. O Enter vai atrasado (o TUI trata texto+Enter num write só como colagem). Na entrega
        automática, se o usuário digitou nesse meio-tempo, o Enter não vai: a linha fica na caixa, à vista,
        em vez de mandar o que ele digitou junto. Nas duas, se uma pergunta abriu na tela nesse meio-tempo, o Enter
        também não vai: ele responderia por quem usa."""
        atraso = float(app.state.tunel_atraso_enter or 0)
        marca = getattr(term, "ultima_digitacao", 0)
        term.escrever(linha)
        if atraso <= 0:
            term.escrever("\r")
            return

        def enter() -> None:
            if automatico and getattr(term, "ultima_digitacao", 0) != marca:
                return
            try:
                if forcar or not _pergunta_na_tela(term):
                    term.escrever("\r")
            finally:
                st().liberar_thread()  # thread de Timer: a conexão dela fecha aqui

        threading.Timer(atraso, enter).start()

    def _pergunta_na_tela(term) -> bool:
        """Confiança na pasta, menu ou pedido de permissão à vista: um Enter ali responderia no lugar da pessoa."""
        return ferramental.dialogo_na_tela(term) is not None or _resumo_terminal(term).get("estado") == "aguardando_permissao"

    def _pode_digitar(tid: str) -> bool:
        term = app.state.terminais.obter(tid)
        if term is None or term.encerrado or term.lancamento.modo == "shell":
            return False  # no PowerShell o texto viraria comando
        return bool(_resumo_terminal(term).get("claude_ativo"))

    @app.post("/api/tunel/mensagens/{mensagem_id}/entregar")
    def entregar_mensagem_tunel(mensagem_id: int, request: Request, body: EntregarTunelIn | None = None) -> Any:
        """"Entregar agora": digita "[Túnel] Mensagem de X: …" + Enter no terminal de cada destinatário pendente."""
        t = _tun()
        m = t.mensagem(mensagem_id)
        if m is None:
            raise HTTPException(404, M("tunel.mensagem_nao_encontrada"))
        alvo = ((body.tid if body else None) or "").strip() or None
        destinos = t.destinos_pendentes(mensagem_id, alvo)
        if not destinos:
            raise HTTPException(409, M("tunel.nada_a_entregar"))
        idioma_app = _idioma_do_app(request)
        linha = _linha_entrega(m, idioma_app)
        entregues, fila, pergunta = [], [], False
        forcar = bool(body and body.mesmo_com_pergunta)
        for tid in destinos:
            if not _pode_digitar(tid):
                fila.append(tid)
                continue
            if not forcar and _pergunta_na_tela(app.state.terminais.obter(tid)):
                pergunta = True
                fila.append(tid)
                continue
            with app.state.tunel_trava:
                ganhou = t.marcar_entregue(mensagem_id, tid)  # reserva antes de digitar: nunca duas vezes
            if ganhou:
                _escrever_no_terminal(app.state.terminais.obter(tid), linha, forcar=forcar)
                entregues.append(tid)
                app.state.push.publicar("tunel", tid)
        if not entregues:
            if pergunta:
                return JSONResponse({"detail": i18n.t("tunel.pergunta_na_tela", _idioma(request)), "pergunta": True}, status_code=409)
            raise HTTPException(409, M("tunel.agente_parado"))
        return {"entregues": entregues, "na_fila": fila, "mensagem": _mensagem_dto(t.mensagem(mensagem_id), _idioma(request))}

    # ---- túnel: chamadas do servidor MCP da aba (X-CO-Tid) ---------------------------

    def _par_dto(x: str, tid: str) -> dict[str, Any]:
        if tunel.eh_bot(x):
            m = mbr.Membros(st()).por_par(x)
            sala = getattr(app.state, "openbot", None)
            est = None
            if m is not None and sala is not None:
                with sala.trava:
                    conhecido = m["agente_id"] in sala.agentes
                est = sala.agente_dto(m["agente_id"]).get("estado") if conhecido else None
            return {"id": x, "tid": x, "eu": x == tid, "titulo": m["nome"] if m else x, "agente": "OpenBot",
                    "projeto": None, "estado": est}
        term = app.state.terminais.obter(x)
        r = _resumo_terminal(term) if term is not None else {}
        return {
            "id": tunel.id_curto(x), "tid": x, "eu": x == tid,
            "titulo": r.get("titulo_sessao") or r.get("titulo"),
            "agente": r.get("cli_nome") or r.get("cli"), "projeto": r.get("hub_nome"),
            "estado": "parada" if r.get("parada") else r.get("estado"),  # parada: ninguém lê a mensagem até a pessoa abrir a aba
        }

    def _pares_de(tid: str) -> dict[str, Any]:
        """pares() de uma aba ou de um membro externo (ob:): os canais e quem está em cada um."""
        t = _tun()
        canais = []
        for c in t.listar(tid):
            canais.append({"id": c["id"], "nome": c["nome"], "origem": c["origem"], "pausado": c["pausado"],
                           "membros": [_par_dto(x, tid) for x in c["membros"]]})
        return {"eu": {"id": tunel.id_curto(tid), "tid": tid}, "canais": canais}

    @app.get("/api/tunel/eu/pares")
    def pares_tunel(request: Request) -> dict[str, Any]:
        return _pares_de(_aba_do_agente(request))

    @app.get("/api/tunel/eu/pendentes")
    def pendentes_tunel(request: Request) -> dict[str, int]:
        return {"pendentes": _tun().pendentes(_aba_do_agente(request))}

    @app.post("/api/tunel/eu/ler")
    def ler_tunel(request: Request) -> dict[str, Any]:
        """mensagens(): as não lidas da aba, marcadas como lidas; zera o contador de Stop bloqueados."""
        return _ler_de(_aba_do_agente(request), _idioma(request))

    def _ler_de(tid: str, idioma: str) -> dict[str, Any]:
        t = _tun()
        linhas = t.ler(tid)
        app.state.tunel_bloqueios.pop(tid, None)
        if linhas:
            app.state.push.publicar("tunel", tid)
        nomes = {}
        saida = []
        for m in linhas:
            if m["canal_id"] not in nomes:
                c = t.canal(m["canal_id"])
                nomes[m["canal_id"]] = c["nome"] if c else None
            saida.append({
                "id": m["id"], "canal": m["canal_id"], "canal_nome": nomes[m["canal_id"]],
                "de": tunel.VOCE if m["de_tid"] == tunel.VOCE else tunel.id_curto(m["de_tid"]),
                "de_rotulo": _rotulo_aba(m["de_tid"], idioma),
                "para": tunel.TODOS if not m["para_tid"] else tunel.id_curto(m["para_tid"]),
                "texto": m["texto"], "criada_em": m["criada_em"],
            })
        return {"mensagens": saida}

    # ---- túnel: registro global no Cursor Agent / Gemini CLI -------------------------

    def _registro(cli_id: str) -> Path:
        caminho = app.state.tunel_registros.get(cli_id)
        if caminho is None:
            raise HTTPException(404, M("cli.desconhecido", cli=cli_id))
        return Path(caminho)

    def _registro_rota(cli_id: str, acao: str) -> dict[str, Any]:
        caminho = _registro(cli_id)
        esperada = launcher.entrada_mcp_tunel()
        try:
            if acao == "registrar":
                return tunel_registro.registrar(caminho, esperada)
            if acao == "remover":
                return tunel_registro.remover(caminho, esperada)
            return tunel_registro.estado(caminho, esperada)
        except tunel_registro.RegistroInvalido as exc:
            raise HTTPException(409, i18n.de_excecao(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, M("tunel.falha_gravar", caminho=str(caminho), erro=exc)) from exc

    @app.get("/api/tunel/{cli_id}")
    def estado_registro_tunel(cli_id: str) -> dict[str, Any]:
        """cli_id = cursor | gemini: a entrada "cais" está no mcpServers do arquivo global?"""
        return _registro_rota(cli_id, "estado")

    @app.post("/api/tunel/{cli_id}")
    def registrar_tunel(cli_id: str) -> dict[str, Any]:
        return _registro_rota(cli_id, "registrar")

    @app.delete("/api/tunel/{cli_id}")
    def remover_registro_tunel(cli_id: str) -> dict[str, Any]:
        return _registro_rota(cli_id, "remover")

    # ---- agentes (perfis de CLI) ----------------------------------------------

    def _cli_dto(linha: dict[str, Any]) -> dict[str, Any]:
        return {**linha, "perfil_id": clis.id_personalizado(linha["id"])}

    @app.get("/api/clis")
    def listar_clis() -> list[dict[str, Any]]:
        """Agentes que o app sabe abrir: predefinidos e personalizados, com disponibilidade e capacidades."""
        return clis.listar(st())

    @app.get("/api/clis/personalizados")
    def listar_clis_personalizados() -> list[dict[str, Any]]:
        return [_cli_dto(c) for c in st().clis_personalizados()]

    @app.post("/api/clis/personalizados")
    def criar_cli_personalizado(body: CliPersonalizadoIn) -> dict[str, Any]:
        try:
            return _cli_dto(st().salvar_cli_personalizado(body.nome, body.comando, body.processos or ""))
        except CliInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc

    @app.put("/api/clis/personalizados/{cli_id}")
    def editar_cli_personalizado(cli_id: int, body: CliPersonalizadoIn) -> dict[str, Any]:
        try:
            linha = st().salvar_cli_personalizado(body.nome, body.comando, body.processos or "", id=cli_id)
        except CliInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        except NaoEncontrado as exc:
            raise HTTPException(404, i18n.de_excecao(exc)) from exc
        return _cli_dto(linha)

    @app.delete("/api/clis/personalizados/{cli_id}")
    def remover_cli_personalizado(cli_id: int) -> dict[str, bool]:
        if not st().remover_cli_personalizado(cli_id):
            raise HTTPException(404, M("cli.personalizado_nao_encontrado"))
        return {"ok": True}

    @app.get("/api/area-de-transferencia")
    def ler_area_de_transferencia() -> dict[str, Any]:
        """Texto da área de transferência para o colar do terminal (só leitura)."""
        return area_transferencia.ler()

    # ---- hubs -------------------------------------------------------------

    def _pasta_duplicada(exc: HubDuplicado, idioma: str) -> JSONResponse:
        return JSONResponse({"detail": str(i18n.traduzir(i18n.de_excecao(exc), idioma)), "hub_existente": exc.hub_existente,
                             "sugestao_subpasta": exc.sugestao_subpasta}, status_code=409)

    def _pasta_dto(p: dict[str, Any]) -> dict[str, Any]:
        """Pasta de workspace com a cor resolvida (padrão pela ordem) e se ainda existe no disco."""
        return {
            "id": p.get("id"), "alias": p["alias"], "pasta": p["pasta"], "ordem": p.get("ordem", 0),
            "principal": bool(p.get("principal")),
            **resolver_cor({"id": int(p.get("ordem") or 0) + 1, "cor": p.get("cor")}),
            "existe": os.path.isdir(p["pasta"]),
        }

    def _eh_workspace(hub: dict[str, Any] | None) -> bool:
        return bool(hub) and (hub.get("tipo") or workspaces.TIPO_PASTA) == workspaces.TIPO_WORKSPACE

    def _hub_dto(hub: dict[str, Any]) -> dict[str, Any]:
        """Projeto com a cor resolvida: `cor` (hex tema escuro), `cor_claro`, `cor_chave`, `cor_definida`;
        `tipo` ("pasta" | "workspace") e `pastas` (vazia no tipo pasta)."""
        tipo = hub.get("tipo") or workspaces.TIPO_PASTA
        pastas = [_pasta_dto(p) for p in st().pastas_workspace(hub["id"])] if _eh_workspace(hub) else []
        return {**hub, **resolver_cor(hub), "tipo": tipo, "pastas": pastas}

    def _pastas_in(pastas: list[PastaWorkspaceIn] | None) -> list[dict[str, Any]] | None:
        return None if pastas is None else [p.model_dump() for p in pastas]

    @app.get("/api/hubs")
    def listar_hubs() -> list[dict[str, Any]]:
        abertos: dict[int, int] = {}
        for t in app.state.terminais.listar():
            if not t.encerrado:
                abertos[t.hub_id] = abertos.get(t.hub_id, 0) + 1
        hubs = [_hub_dto(h) for h in st().listar_hubs()]
        for h in hubs:
            h["terminais_abertos"] = abertos.get(h["id"], 0)
        return hubs

    @app.get("/api/cores-projeto")
    def cores_projeto(request: Request) -> list[dict[str, Any]]:
        """Paleta de cor de Projeto: `hex` no tema escuro, `hex_claro` no tema claro."""
        idioma = _idioma(request)
        return [
            {"chave": chave, "nome": i18n.t(f"cor_projeto.{chave}", idioma), "hex": escuro, "hex_claro": claro}
            for chave, escuro, claro in CORES_PROJETO
        ]

    def _cli_padrao_ou_400(valor: str | None) -> str | None:
        valor = (valor or "").strip()
        if not valor:
            return None
        try:
            return clis.obter(valor, st()).id
        except ValueError as exc:
            raise HTTPException(400, M("cli.desconhecido", cli=valor)) from exc

    @app.post("/api/hubs")
    def adicionar_hub(body: HubIn, request: Request) -> dict[str, Any]:
        cli_padrao = _cli_padrao_ou_400(body.cli_padrao)
        try:
            return _hub_dto(
                st().adicionar_hub(body.nome, body.pasta, subpasta=body.subpasta, cli_padrao=cli_padrao, cor=body.cor,
                                   tipo=body.tipo, pastas=_pastas_in(body.pastas))
            )
        except HubDuplicado as exc:
            return _pasta_duplicada(exc, _idioma(request))
        except (HubInvalido, CorInvalida) as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc

    @app.put("/api/hubs/{hub_id}")
    def editar_hub(hub_id: int, body: HubIn, request: Request) -> dict[str, Any]:
        """`cli_padrao` ausente no corpo = não muda; "" ou null = volta ao padrão (claude)."""
        extra: dict[str, Any] = {"subpasta": body.subpasta}
        if "cli_padrao" in body.model_fields_set:
            extra["cli_padrao"] = _cli_padrao_ou_400(body.cli_padrao)
        if "cor" in body.model_fields_set:
            extra["cor"] = body.cor
        if body.tipo is not None:
            extra["tipo"] = body.tipo
        if body.pastas is not None:
            extra["pastas"] = _pastas_in(body.pastas)
        try:
            return _hub_dto(st().editar_hub(hub_id, body.nome, body.pasta, **extra))
        except HubDuplicado as exc:
            return _pasta_duplicada(exc, _idioma(request))
        except (HubInvalido, CorInvalida) as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc

    @app.delete("/api/hubs/{hub_id}")
    def remover_hub(hub_id: int) -> dict[str, bool]:
        st().remover_hub(hub_id)
        workspaces.remover_dados(config.data_dir(), hub_id)  # plugins gerados do workspace (se houver)
        return {"ok": True}

    # ---- workspaces (Projeto com várias pastas) -------------------------------

    @app.post("/api/workspaces/importar")
    def importar_workspace(body: ImportarWorkspaceIn) -> dict[str, Any]:
        """Proposta {nome, arquivo, pastas[]} a partir de um .code-workspace. Não grava nada."""
        try:
            proposta = workspaces.importar_code_workspace(body.arquivo)
        except workspaces.WorkspaceInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        proposta["pastas"] = [{**_pasta_dto(p), "id": None} for p in proposta["pastas"]]
        return proposta

    @app.get("/api/hubs/{hub_id}/agentes")
    def agentes_do_hub(hub_id: int) -> list[dict[str, Any]]:
        """Por pasta: agentes (.claude/agents/*.md), skills, comandos e servidores MCP (.mcp.json).

        `invocacao`: como o Claude chama o item numa conversa aberta na pasta principal —
        `alias:Nome` nas demais pastas (plugin gerado), `Nome` na principal (carrega nativo)."""
        hub = _hub_ou_404(hub_id)
        ws = _eh_workspace(hub)
        if ws:
            pastas = [_pasta_dto(p) for p in st().pastas_workspace(hub_id)]
        else:
            pastas = [{"id": None, "alias": None, "pasta": hub["pasta"], "ordem": 0, "principal": True,
                       "cor": None, "cor_claro": None, "cor_chave": None, "cor_definida": False,
                       "existe": os.path.isdir(hub["pasta"])}]
        saida = []
        for p in pastas:
            vazio = {"agentes": [], "skills": [], "comandos": [], "mcp": []}
            cat = workspaces.catalogo_pasta(p["pasta"]) if p["existe"] else vazio
            prefixo = p["alias"] if ws and not p["principal"] else None
            for chave in ("agentes", "skills", "comandos"):
                for item in cat[chave]:
                    item["invocacao"] = f"{prefixo}:{item['nome']}" if prefixo else item["nome"]
            saida.append({**p, **cat})
        return saida

    @app.post("/api/escolher-pasta")
    def escolher() -> dict[str, str | None]:
        if not app.state.escolher_pasta:
            raise HTTPException(501, M("pasta.seletor_indisponivel"))
        return {"pasta": app.state.escolher_pasta()}

    @app.post("/api/abrir-externo")
    def abrir_externo(body: AbrirExternoIn) -> dict[str, Any]:
        """URL no navegador padrão, pasta no Explorer ou no VS Code — nunca dentro da janela."""
        alvo = (body.alvo or "").strip()
        if body.tipo == "url":
            u = urlparse(alvo)
            if u.scheme not in ("http", "https") or not u.netloc or any(c.isspace() or ord(c) < 32 for c in alvo):
                raise HTTPException(400, M("externo.so_http"))
        elif body.tipo in ("arquivo", "pasta_do_arquivo"):
            # Só arquivos que o próprio app gerou nesta execução: anexos do terminal. O registro
            # persistente de anexos (o "mostrar na pasta" do Bordo) vale só para abrir a pasta:
            # abrir o arquivo com o app padrão continua restrito ao que foi gerado nesta execução.
            if not os.path.isabs(alvo):
                raise HTTPException(400, M("externo.arquivo_absoluto"))
            alvo = os.path.abspath(alvo)
            registrado = body.tipo == "pasta_do_arquivo" and st().anexo_registrado(alvo)
            if caminhos.chave(alvo) not in app.state.pdfs_gerados and not registrado:
                raise HTTPException(403, M("externo.so_anexos"))
            if not os.path.isfile(alvo):
                raise HTTPException(404, M("externo.arquivo_sumiu", alvo=alvo))
            if body.tipo == "arquivo" and anexos.nivel_abrir(alvo) != "direto":
                # por caminho, só documento e imagem comuns; o resto passa por /api/anexos/{id}/abrir (com confirmação)
                raise HTTPException(403, M("anexo.tipo_recusado"))
        elif body.tipo == "vscode_arquivo":
            # Arquivo que o agente tocou: só dentro da pasta de um Projeto cadastrado (mesma regra das pastas).
            if not os.path.isabs(alvo):
                raise HTTPException(400, M("externo.arquivo_absoluto"))
            alvo = os.path.abspath(alvo)
            if not st().pasta_registrada(alvo):
                raise HTTPException(403, M("externo.so_arquivos_projeto"))
            if not os.path.isfile(alvo):
                raise HTTPException(404, M("externo.arquivo_sumiu", alvo=alvo))
            if repo.META_CMD & set(alvo):
                raise HTTPException(400, M("externo.caracteres_vscode"))
        elif body.tipo in ("pasta", "vscode"):
            if not os.path.isabs(alvo):
                raise HTTPException(400, M("externo.pasta_absoluta"))
            alvo = os.path.abspath(alvo)
            if not os.path.isdir(alvo):
                raise HTTPException(400, M("pasta.nao_encontrada", pasta=alvo))
            if not st().pasta_registrada(alvo):
                raise HTTPException(403, M("externo.so_pasta_projeto"))
            if body.tipo == "vscode" and repo.META_CMD & set(alvo):
                raise HTTPException(400, M("externo.caracteres_vscode"))
        else:
            raise HTTPException(400, M("externo.tipo_invalido"))
        try:
            app.state.abridor(body.tipo, alvo)
        except FileNotFoundError as exc:  # VS Code fora do PATH
            raise HTTPException(501, i18n.de_excecao(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, M("externo.falha_abrir", alvo=alvo, erro=exc.strerror or exc)) from exc
        return {"ok": True, "tipo": body.tipo, "alvo": alvo}

    # ---- sessões ----------------------------------------------------------

    def _hub_ou_404(hub_id: int) -> dict[str, Any]:
        hub = st().hub(hub_id)
        if not hub:
            raise HTTPException(404, M("projeto.nao_encontrado"))
        return hub

    def _alheio(caminho: Path | str, hub_id: int | None) -> bool:
        return sessions.arquivo_alheio(st(), sessions.caminho_longo(Path(caminho)), hub_id)

    def _transcript_de(s: dict[str, Any]) -> Path | None:
        return next(
            (
                sessions.caminho_longo(Path(c))
                for c in (s.get("transcript_path"), s.get("espelho_path"))
                if c and sessions.caminho_longo(Path(c)).exists()
                and not (c == s.get("transcript_path") and _alheio(c, s.get("hub_id")))
            ),
            None,
        )

    def _enriquecer(s: dict[str, Any], caminho: Path | None) -> dict[str, Any]:
        """Título e contexto do repositório (branch, modelo, PR, custo, linhas, prompts).

        Título: do usuário (PUT) > pelo assunto (co/titulo.py) > custom-title > ai-title > o que o hook gravou
        (primeiro prompt, "↳ pai" no fork) > primeiro prompt do transcript > nome.
        """
        meta = sessions.ler_metadados(caminho) if caminho is not None else None
        s.update(sessions.contexto(meta))
        s["cli"] = s.get("cli") or clis.PADRAO
        m = meta or {}
        if m.get("fim"):
            s["ultimo_evento_em"] = m["fim"]  # a última fala: o evento gravado também anda quando o Cais só reabre a aba
        # O `-n "<hub> <data>"` que o launcher passa vira custom-title no transcript;
        # esse nome automático não pode esconder o assunto real da sessão.
        custom = m.get("titulo_custom")
        if custom and custom == s.get("nome"):
            custom = None
        s["titulo"] = (
            (s.get("titulo") if s.get("titulo_manual") else None)
            or (s.get("titulo") if s.get("titulo_fonte") in titulo.FONTES_GERADAS else None)
            or custom
            or m.get("titulo_ai")
            or s.get("titulo")
            or m.get("primeiro_prompt")
            or s.get("nome")
        )
        return s

    @app.get("/api/hubs/{hub_id}/sessoes")
    def sessoes_do_hub(hub_id: int, externas: bool = True, arquivadas: bool = False) -> list[dict[str, Any]]:
        hub = _hub_ou_404(hub_id)
        registradas = st().sessoes_do_hub(hub_id, arquivadas=arquivadas)
        abertas = {t.lancamento.session_id for t in app.state.terminais.listar() if not t.encerrado}
        proprias = []
        for s in registradas:
            caminho = _transcript_de(s)
            # Aberta e fechada sem prompt: não há conversa para retomar.
            if caminho is None and s["session_id"] not in abertas:
                continue
            proprias.append(_enriquecer(s, caminho))
        proprias.sort(key=lambda s: s.get("ultimo_evento_em") or s.get("iniciada_em") or "", reverse=True)
        if not externas:
            return proprias
        # Arquivadas e agrupadas também contam: senão reapareceriam como externas.
        conhecidas = st().ids_sessoes_do_hub(hub_id)
        de_fora = sessions.sessoes_externas(hub["pasta"], conhecidas)
        for e in de_fora:
            e.setdefault("cli", clis.PADRAO)  # só o Claude Code grava conversa onde o app procura
        todas = proprias + de_fora
        todas.sort(key=lambda s: s.get("ultimo_evento_em") or s.get("iniciada_em") or "", reverse=True)
        return todas

    @app.get("/api/recentes")
    def conversas_recentes(limite: int = 12) -> list[dict[str, Any]]:
        """As últimas conversas de todos os Projetos, abertas ou não (o Início).

        A hora que vale é a da última linha da conversa: `ultimo_evento_em` anda quando o Cais só reabre a aba, e a data do
        arquivo, quando algo o regrava. As duas nunca são menores que a verdadeira, então servem de teto: lidas do teto mais
        novo para o mais velho, dá para parar assim que nenhuma das que faltam pode entrar (nada de ler todas as conversas)."""
        limite = max(1, min(50, limite))
        hubs = {h["id"]: h for h in st().listar_hubs()}
        abertas = {t.lancamento.session_id for t in app.state.terminais.listar() if not t.encerrado}
        fila: list[tuple[float, int, dict[str, Any] | None, Path | None]] = [
            (estado._ts(s.get("ultimo_evento_em") or s.get("iniciada_em")) or 0, s["hub_id"], s, None)
            for s in st().sessoes_recentes(limite * 5) if s["hub_id"] in hubs]
        vistas: set[str] = set()
        for h in hubs.values():
            conhecidas = st().ids_sessoes_do_hub(h["id"])
            for arq, mtime in sessions.arquivos_externos(h["pasta"], conhecidas | vistas):
                vistas.add(arq.stem)
                fila.append((mtime, h["id"], None, arq))
        saida: list[dict[str, Any]] = []
        for teto, hub_id, s, arq in sorted(fila, key=lambda x: x[0], reverse=True):
            if len(saida) >= limite and teto < saida[limite - 1]["_ts"]:
                break
            if s is None:
                s = sessions.sessao_externa(arq)
            else:
                arq = _transcript_de(s)
                s = _enriquecer(s, arq) if arq is not None or s["session_id"] in abertas else None
            if s is None:
                continue
            meta = sessions.ler_metadados(arq) if arq is not None else {}
            quando = meta.get("fim") or s.get("ultimo_evento_em") or s.get("iniciada_em")
            saida.append({
                "session_id": s["session_id"], "hub_id": hub_id, "hub_nome": hubs[hub_id]["nome"], "titulo": s.get("titulo"),
                "cli": s.get("cli") or clis.PADRAO, "quando": quando, "ultimo_prompt": meta.get("ultimo_prompt"), "_ts": estado._ts(quando) or 0,
                "_arq": arq,
            })
            saida.sort(key=lambda x: x["_ts"], reverse=True)
        for x in saida[:limite]:  # como terminou: a última resposta, ou que parou antes de terminar
            legivel = x["_arq"] is not None and x["cli"] == clis.PADRAO
            fala = estado.resposta_final(x["_arq"]) if legivel else None
            x["resposta"] = fala["texto"][:600] if fala else None  # com as quebras de linha: a tela limpa a marcação por linha
            x["parou"] = legivel and fala is None
        return [{k: v for k, v in x.items() if not k.startswith("_")} for x in saida[:limite]]

    def _transcript_externa(hub: dict[str, Any], session_id: str) -> Path | None:
        """Transcript da sessão externa; None se já registrada; 404 se não existe."""
        registrada = st().sessao(session_id)
        if registrada is not None:
            if registrada["hub_id"] not in (None, hub["id"]):
                raise HTTPException(400, M("conversa.de_outro_projeto", session_id=session_id))
            return None
        transcript = sessions.caminho_longo(sessions.transcript_esperado(hub["pasta"], session_id))
        if Path(session_id).name != session_id or not transcript.is_file() or _alheio(transcript, hub["id"]):
            raise HTTPException(404, M("conversa.nao_encontrada", session_id=session_id))
        return transcript

    def _registrar_se_externa(hub: dict[str, Any], session_id: str) -> None:
        """Sessão externa (só transcript) ganha linha em `sessoes` antes de ser editada."""
        transcript = _transcript_externa(hub, session_id)
        if transcript is None:
            return
        st().registrar_sessao(
            session_id, hub["id"], origem="externa",
            transcript_path=str(sessions.transcript_esperado(hub["pasta"], session_id)),  # sem o prefixo de caminho longo
        )
        meta = sessions.ler_metadados(transcript)
        # Mantém a posição na lista: datas do transcript, não a de agora.
        datas = {"iniciada_em": meta["inicio"], "ultimo_evento_em": meta["fim"]}
        st().atualizar_sessao(session_id, **{k: v for k, v in datas.items() if v})

    @app.put("/api/sessoes/{session_id}")
    def editar_sessao(session_id: str, body: SessaoPatch) -> dict[str, Any]:
        hub = _hub_ou_404(body.hub_id)
        campos = body.model_dump(exclude_unset=True)
        campos.pop("hub_id", None)
        try:
            if "grupo_id" in campos:
                st().validar_grupo(campos["grupo_id"], hub["id"])
            _registrar_se_externa(hub, session_id)
            s = st().editar_sessao(session_id, hub["id"], **campos)
        except GrupoInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        except NaoEncontrado as exc:
            raise HTTPException(404, i18n.de_excecao(exc)) from exc
        return _enriquecer(s, _transcript_de(s))

    @app.post("/api/sessoes/mover")
    def mover_sessoes(body: MoverIn) -> dict[str, Any]:
        hub = _hub_ou_404(body.hub_id)
        try:
            st().validar_grupo(body.grupo_id, hub["id"])
            for sid in body.session_ids:  # tudo ou nada: valida antes de registrar
                _transcript_externa(hub, sid)
            for sid in body.session_ids:
                _registrar_se_externa(hub, sid)
            movidas = st().mover_sessoes(hub["id"], body.session_ids, body.grupo_id)
        except GrupoInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        except NaoEncontrado as exc:
            raise HTTPException(404, i18n.de_excecao(exc)) from exc
        return {"ok": True, "movidas": movidas}

    @app.post("/api/sessoes/arquivar")
    def arquivar_sessoes(body: ArquivarIn) -> dict[str, Any]:
        hub = _hub_ou_404(body.hub_id)
        try:
            for sid in body.session_ids:  # tudo ou nada: valida antes de registrar
                _transcript_externa(hub, sid)
            for sid in body.session_ids:
                _registrar_se_externa(hub, sid)
            alteradas = st().arquivar_sessoes(hub["id"], body.session_ids, body.arquivada)
        except GrupoInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        except NaoEncontrado as exc:
            raise HTTPException(404, i18n.de_excecao(exc)) from exc
        return {"ok": True, "alteradas": alteradas}

    # ---- leitor de conversa e bifurcar num turno ----------------------------

    def _localizar_conversa(session_id: str, hub_id: int | None) -> tuple[dict[str, Any] | None, Path, str]:
        """(sessão registrada ou None, arquivo, fonte). Transcript original primeiro, espelho se sumiu."""
        if not session_id or Path(session_id).name != session_id:
            raise HTTPException(404, M("conversa.nao_encontrada", session_id=session_id))
        hub = _hub_ou_404(hub_id) if hub_id is not None else None
        s = st().sessao(session_id)
        candidatos: list[tuple[str | None, str]] = []
        if s is not None:
            if hub is not None and s["hub_id"] not in (None, hub["id"]):
                raise HTTPException(400, M("conversa.de_outro_projeto", session_id=session_id))
            gravado = s.get("transcript_path")
            do_projeto = s["hub_id"] or hub_id
            if gravado and sessions.caminho_longo(Path(gravado)).is_file() and not _alheio(gravado, do_projeto):
                return s, sessions.caminho_longo(Path(gravado)), "transcript"  # o caso comum, sem calcular o esperado (realpath)
            dono = hub or (st().hub(s["hub_id"]) if s["hub_id"] else None)
            esperado = str(sessions.transcript_esperado(dono["pasta"], session_id)) if dono else None
            candidatos = [
                (esperado, "transcript"),
                (s.get("espelho_path"), "espelho"),
            ]
        elif hub is not None:
            candidatos = [(str(sessions.transcript_esperado(hub["pasta"], session_id)), "transcript")]
        for caminho, fonte in candidatos:
            if (caminho and sessions.caminho_longo(Path(caminho)).is_file()
                    and not (fonte == "transcript" and _alheio(caminho, (s or {}).get("hub_id") or hub_id))):
                return s, sessions.caminho_longo(Path(caminho)), fonte
        raise HTTPException(404, M("conversa.nao_encontrada", session_id=session_id))

    def _titulo_de(s: dict[str, Any] | None, caminho: Path) -> str | None:
        if s is not None:
            return _enriquecer(dict(s), caminho)["titulo"]
        return sessions.titulo_automatico(sessions.ler_metadados(caminho))

    @app.get("/api/sessoes/{session_id}/conversa")
    def conversa(
        session_id: str,
        hub_id: int | None = None,
        desde_turno: int = 1,
        limite: int = 50,
        ate_turno: int | None = None,
    ) -> dict[str, Any]:
        """Prompts e respostas por turno, só leitura (não sobe o Claude)."""
        if desde_turno < 1 or not 1 <= limite <= 500 or (ate_turno is not None and ate_turno < 0):
            raise HTTPException(400, M("conversa.paginacao"))
        s, caminho, fonte = _localizar_conversa(session_id, hub_id)
        analise = sessions.analisar_conversa(caminho)
        return {
            "session_id": session_id,
            "titulo": _titulo_de(s, caminho),
            "fonte": fonte,
            "total_turnos": analise["total_turnos"],
            "turnos": sessions.pagina_conversa(analise, desde_turno, limite, ate_turno),
        }

    @app.get("/api/sessoes/{session_id}/arquivos")
    def arquivos_da_sessao(session_id: str, hub_id: int | None = None) -> dict[str, Any]:
        """Arquivos que o agente editou/criou na conversa + contexto (branch, modelo, custo) para o cartão da aba."""
        try:
            s, caminho, fonte = _localizar_conversa(session_id, hub_id)
        except HTTPException as exc:
            # Conversa recém-aberta, ainda sem transcript: vazia, não erro.
            if exc.status_code == 404 and session_id and Path(session_id).name == session_id and st().sessao(session_id):
                return {"session_id": session_id, "fonte": None, "base": None, "arquivos": [],
                        "contexto": sessions.contexto(None), "inicio": None}
            raise
        dono = st().hub(hub_id) if hub_id is not None else (st().hub(s["hub_id"]) if s and s.get("hub_id") else None)
        base = _pasta_da_sessao(dono, session_id) if dono else None
        meta = sessions.ler_metadados(caminho)
        return {
            "session_id": session_id,
            "fonte": fonte,
            "base": base,
            "arquivos": sessions.arquivos_tocados(caminho, base),
            "contexto": sessions.contexto(meta),
            "inicio": meta.get("inicio"),
        }

    @app.post("/api/sessoes/{session_id}/bifurcar-em")
    def bifurcar_em(session_id: str, body: BifurcarEmIn, request: Request) -> dict[str, Any]:
        """Sessão nova = prefixo da conversa até o fim do turno pedido, aberta com --resume."""
        hub = _hub_ou_404(body.hub_id)
        _exigir_pasta(hub)
        if not session_id or Path(session_id).name != session_id:
            raise HTTPException(404, M("conversa.nao_encontrada", session_id=session_id))
        _registrar_se_externa(hub, session_id)  # como no mover: o pai do fork precisa existir
        s, origem, _fonte = _localizar_conversa(session_id, hub["id"])
        novo = str(uuid.uuid4())
        cwd = _pasta_da_sessao(hub, session_id)  # workspace: o fork fica na pasta em que o pai nasceu
        destino = sessions.transcript_esperado(cwd, novo)
        try:
            sessions.bifurcar_no_turno(origem, destino, body.turno, novo)
        except ValueError as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, M("fork.falha_gravar", erro=exc)) from exc
        idioma = _idioma(request)
        titulo_pai = sessions.resumir(_titulo_de(s, origem) or session_id[:8], 60)
        rotulo = M("fork.rotulo", titulo=titulo_pai, turno=body.turno)  # Mensagem: re-renderiza no idioma de quem lê
        try:
            st().registrar_sessao(
                novo, hub["id"], origem="fork", pai_session_id=session_id, transcript_path=str(destino)
            )
            st().atualizar_sessao(novo, titulo=M("fork.titulo_sessao", rotulo=rotulo))
            if _eh_workspace(hub):
                st().atualizar_sessao(novo, pasta_cwd=cwd)
            grupo_pai = (s or {}).get("grupo_id")
            if grupo_pai is not None and (st().grupo(grupo_pai) or {}).get("hub_id") == hub["id"]:
                st().mover_sessoes(hub["id"], [novo], grupo_pai)  # o fork fica no assunto do pai
            term = _abrir(hub, "resume", novo, body.cols, body.rows,
                          rotulo=M("aba.duplicar", rotulo=rotulo), idioma=idioma)
        except Exception:
            # Não deixa fork órfão: nem transcript nem linha em `sessoes`.
            st().conn.rollback()
            st().remover_sessao(novo)
            sessions.caminho_longo(destino).unlink(missing_ok=True)
            raise
        return _resumo_terminal(term)

    # ---- busca ------------------------------------------------------------

    def _arquivos_do_hub(hub: dict[str, Any]):
        """(session_id, transcript) das sessões do app (arquivadas inclusive) e das externas."""
        for s in st().sessoes_do_hub(hub["id"], arquivadas=True):
            caminho = _transcript_de(s)
            if caminho is not None:
                yield s["session_id"], caminho
        conhecidas = st().ids_sessoes_do_hub(hub["id"])
        base = sessions.dir_projeto(hub["pasta"])
        if base.is_dir():
            for arquivo in base.glob("*.jsonl"):
                if arquivo.stem not in conhecidas:
                    yield arquivo.stem, arquivo

    def _indexar(hubs: list[dict[str, Any]]) -> int:
        """Atualiza o índice dentro do prazo; devolve quantas sessões ficaram pendentes.

        Arquivo sem mudança custa um stat. A primeira busca num histórico grande
        não trava: indexa até o prazo (sempre ao menos uma sessão) e o resto vai
        nas próximas chamadas — o front repete enquanto `pendentes > 0`.
        """
        limite, pendentes, feitas = time.monotonic() + app.state.prazo_indexacao, 0, 0
        for hub in hubs:
            for sid, caminho in _arquivos_do_hub(hub):
                if not busca.desatualizado(st(), sid, caminho):
                    busca.indexar(st(), sid, caminho, hub["id"])  # só acerta o hub_id, se mudou
                elif feitas and time.monotonic() > limite:
                    pendentes += 1
                else:
                    busca.indexar(st(), sid, caminho, hub["id"])
                    feitas += 1
        return pendentes

    @app.get("/api/busca")
    def buscar(q: str = "", hub_id: str | None = None, limite: int = busca.LIMITE) -> dict[str, Any]:
        if hub_id in (None, "", "todos"):
            hubs = st().listar_hubs()
        else:
            if not hub_id.isdigit():
                raise HTTPException(400, M("busca.hub_invalido"))
            hubs = [_hub_ou_404(int(hub_id))]
        pendentes = _indexar(hubs) if q.strip() else 0
        titulos: dict[str, tuple[str | None, str]] = {}
        resultados = []
        for r in busca.buscar(st(), q, [h["id"] for h in hubs], limite):
            caminho = r.pop("caminho")
            sid = r["session_id"]
            if sid not in titulos:
                s = st().sessao(sid)
                if s is not None:
                    titulos[sid] = (_enriquecer(s, _transcript_de(s))["titulo"], s["origem"])
                else:
                    longo = sessions.caminho_longo(Path(caminho)) if caminho else None
                    meta = sessions.ler_metadados(longo) if longo is not None and longo.exists() else {}
                    titulos[sid] = (sessions.titulo_automatico(meta), "externa")
            r["titulo"], r["origem"] = titulos[sid]
            resultados.append(r)
        return {"q": q, "modo": st().modo_busca, "pendentes": pendentes, "resultados": resultados}

    # ---- grupos -----------------------------------------------------------

    @app.get("/api/hubs/{hub_id}/grupos")
    def listar_grupos(hub_id: int) -> list[dict[str, Any]]:
        _hub_ou_404(hub_id)
        return st().listar_grupos(hub_id)

    @app.post("/api/hubs/{hub_id}/grupos")
    def criar_grupo(hub_id: int, body: GrupoIn) -> dict[str, Any]:
        _hub_ou_404(hub_id)
        try:
            return st().criar_grupo(hub_id, body.nome, body.cor)
        except GrupoInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc

    @app.put("/api/hubs/{hub_id}/grupos/ordem")
    def reordenar_grupos(hub_id: int, body: OrdemIn) -> dict[str, bool]:
        _hub_ou_404(hub_id)
        try:
            st().reordenar_grupos(hub_id, body.ids)
        except GrupoInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        return {"ok": True}

    @app.put("/api/grupos/{grupo_id}")
    def editar_grupo(grupo_id: int, body: GrupoPatch) -> dict[str, Any]:
        try:
            return st().editar_grupo(grupo_id, **body.model_dump(exclude_unset=True))
        except GrupoInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        except NaoEncontrado as exc:
            raise HTTPException(404, i18n.de_excecao(exc)) from exc

    @app.delete("/api/grupos/{grupo_id}")
    def remover_grupo(grupo_id: int) -> dict[str, bool]:
        try:
            st().remover_grupo(grupo_id)
        except NaoEncontrado as exc:
            raise HTTPException(404, i18n.de_excecao(exc)) from exc
        return {"ok": True}

    @app.post("/api/grupos/{grupo_id}/continuar")
    def continuar_assunto(grupo_id: int, body: ContinuarIn, request: Request) -> dict[str, Any]:
        """Sessão nova com um Markdown condensado das sessões do grupo; ela já entra no grupo."""
        grupo = st().grupo(grupo_id)
        if grupo is None:
            raise HTTPException(404, M("topico.nao_encontrado"))
        hub = _hub_ou_404(grupo["hub_id"])
        _exigir_pasta(hub)
        itens = []
        for s in st().sessoes_do_grupo(grupo_id):
            caminho = _transcript_de(s)
            if caminho is not None:
                itens.append((s, caminho, _enriquecer(dict(s), caminho)["titulo"]))
        idioma = _idioma(request)
        texto, stats = contexto.gerar(grupo, hub, itens, body.instrucao, idioma=idioma)
        if stats["n_sessoes"] == 0:
            raise HTTPException(400, M("topico.sem_conversas"))
        arquivo = contexto.salvar(grupo, texto)
        term = _abrir(
            hub, "novo", None, body.cols, body.rows,
            prompt=contexto.prompt_inicial(arquivo, grupo, idioma),
            rotulo=M("aba.continuar", nome=grupo["nome"]),
            titulo_sessao=M("aba.continuacao", nome=sessions.resumir(grupo["nome"], sessions.TITULO_MAX - 16)),
            idioma=idioma,
        )
        st().mover_sessoes(hub["id"], [term.lancamento.session_id or ""], grupo_id)
        return {**_resumo_terminal(term), "contexto_path": str(arquivo), **stats}

    @app.get("/api/sessoes/{session_id}/checkpoints")
    def checkpoints(session_id: str) -> list[dict[str, Any]]:
        """Cada checkpoint com `turno_conversa`: o turno da conversa ao fim dele (para `conversa?ate_turno=`)."""
        cks = st().checkpoints(session_id)
        s = st().sessao(session_id)
        caminho = _transcript_de(s) if s and cks else None
        analise = None
        if caminho is not None:
            try:
                analise = sessions.analisar_conversa(caminho)
            except OSError:
                analise = None
        for c in cks:
            c["turno_conversa"] = sessions.turno_ao_fim_da_linha(analise, c["linhas"]) if analise else None
        return cks

    # ---- terminais --------------------------------------------------------

    def _fork_pelo_pai(term) -> str | None:
        """Fallback sem CO_TID: o fork só descobre o ID novo quando o SessionStart chega."""
        if term.lancamento.modo != "fork" or term.lancamento.session_id:
            return None
        row = st().conn.execute(
            "SELECT session_id FROM sessoes WHERE pai_session_id = ? AND iniciada_em >= ? "
            "ORDER BY iniciada_em DESC LIMIT 1",
            (term.lancamento.extra.get("alvo"), term.lancamento.extra.get("inicio", "")),
        ).fetchone()
        return row[0] if row else None

    def _sincronizar_sessao(term) -> None:
        """A sessão da aba é a do último SessionStart com o tid dela (fork, /clear)."""
        if term.lancamento.modo == "shell":
            return
        atual = st().sessao_atual_do_terminal(term.tid) or _fork_pelo_pai(term)
        if atual and atual != term.lancamento.session_id:
            term.lancamento.session_id = atual
            st().atualizar_terminal(term.tid, session_id=atual)
            grupo_id = term.lancamento.extra.pop("grupo_id", None)
            if grupo_id is not None:  # fork aberto "no grupo": o ID só chega no SessionStart
                try:
                    st().mover_sessoes(term.hub_id, [atual], grupo_id)
                except (GrupoInvalido, NaoEncontrado):
                    pass  # grupo removido nesse meio-tempo: fica sem grupo

    def _perfil_do_terminal(term) -> clis.PerfilCLI:
        """Perfil guardado na abertura; resolvido pelo `cli` se a aba veio de fora (testes).

        Nunca levanta: um agente personalizado removido depois vira um perfil básico com o id antigo.
        """
        perfil = app.state.perfis.get(term.tid)
        if perfil is None:
            cli_id = getattr(term.lancamento, "cli", None) or clis.PADRAO
            try:
                perfil = clis.obter(cli_id, st())
            except ValueError:
                perfil = clis.Generico(cli_id, cli_id, "", processos=None)
            app.state.perfis[term.tid] = perfil
        return perfil

    def _eventos_da_aba(term) -> list[dict[str, Any]]:
        """Os últimos eventos da aba, relidos só quando chega um novo (`eventos` só cresce e ninguém altera os payloads)."""
        chave = (st().ultimo_evento_id(term.tid), term.partida_evento_id)
        memo = getattr(term, "eventos_memo", None)
        if memo is None or memo[0] != chave:
            memo = term.eventos_memo = (chave, st().eventos_do_terminal(term.tid, desde_id=term.partida_evento_id))
        return memo[1]

    def _resumo_terminal(term) -> dict[str, Any]:
        _sincronizar_sessao(term)
        r = term.resumo()
        r["titulo"] = i18n.no_idioma(term.titulo, i18n.idioma_leitor(st()))  # título do app: no idioma de quem lê
        perfil = _perfil_do_terminal(term)
        r.update(cli=perfil.id, cli_nome=perfil.nome, caps=perfil.caps.como_dict())
        hub = st().hub(term.hub_id)
        r["hub_nome"] = hub["nome"] if hub else None
        cor = resolver_cor(hub) if hub else {}
        r.update(hub_cor=cor.get("cor"), hub_cor_claro=cor.get("cor_claro"), hub_cor_chave=cor.get("cor_chave"))
        r["grupo_aba_id"], r["posicao"] = st().grupo_aba_do_terminal(term.tid)
        r["janela_id"] = _janela_da_aba(term.tid)
        r.update(_tun().resumo_da_aba(term.tid))
        r["fila"] = app.state.fila.resumo(term.tid) if app.state.fila is not None else []
        r["bots"] = app.state.bots.resumo(term.tid) if app.state.bots is not None else []
        r["bots_passaram"] = app.state.bots.rastro(term.tid) if app.state.bots is not None else []
        r["choques"] = app.state.choques().get(term.tid, 0) if term.lancamento.modo != "shell" else 0
        if term.lancamento.modo == "shell":
            r.update(
                estado="encerrado" if term.encerrado else None,
                estado_desde=estado.iso(term.encerrado_em) if term.encerrado_em else None,
                detalhe=None, detalhe_codigo=None, evento=None, precisa_de_voce=False, titulo_sessao=None,
                claude_ativo=None, saida=None, subagentes_ativos=[], limite_volta_em=None,
            )
            return _com_marcas(term.tid, r)
        sid = term.lancamento.session_id
        s = st().sessao(sid) if sid else None
        caminho = _transcript_de(s) if s else None
        try:
            mtime = os.stat(caminho).st_mtime if caminho else None
        except OSError:
            mtime = None
        otimista_lido = term.otimista  # zerado abaixo só se for a mesma marca (um POST /estado novo vale)
        r.update(
            estado.calcular(
                _eventos_da_aba(term),
                vivo=not term.encerrado,
                criado_em=term.partida_em,
                encerrado_em=term.encerrado_em,
                mtime_transcript=mtime,
                claude=term.estado_claude(),
                otimista_desde=_otimista_valido(term) if perfil.caps.hooks == "completo" else None,
                hooks=perfil.caps.hooks,
                subagentes_mtime=(lambda: estado.mtime_subagentes(caminho, sid)) if caminho else None,
                interrompido=(lambda: _cauda_interrompida(caminho)) if caminho else None,
                subagentes_confirmados=lambda ids: st().subagentes_confirmados(term.tid, ids) > 0,
                permissao_respondida=getattr(term, "permissao_respondida", None),
            )
        )
        # antes do primeiro hook o agente pode estar perguntando algo (confiança na pasta, menu): nenhum evento conta isso
        r["abrindo"] = r.get("estado") == "ocioso" and perfil.caps.hooks != "basico" and ferramental.sem_sinal(st(), term)
        if r["abrindo"]:
            _pergunta_ao_abrir(term, r)
        r["abrindo"] = r["abrindo"] and time.time() - term.partida_em < ABRINDO_S
        r["cortado"] = r["parado_desde"] = r["pergunta"] = r["respondendo"] = None
        le = bool(caminho and perfil.caps.ler_conversa)
        parada = le and r.get("estado") in ("concluido", "ocioso")
        r["lista"] = _lista_da_aba(term, sid, caminho if parada else None)
        minhas = [m["situacao"] for m in r["fila"] if not m.get("de")]
        if parada or (le and "enviando" in minhas):  # já no terminal e sem confirmação: ainda pode não ter chegado
            # a resposta acabou numa pergunta: a aba parece livre, mas é você que falta. Só as do último dia
            p = estado.pergunta_aberta(caminho)
            if p and time.time() - (estado._ts(p["em"]) or 0) < PERGUNTA_VALE_S and _perguntas_dispensadas().get(r.get("session_id")) != p["em"]:
                # com uma mensagem sua a caminho, ela está sendo respondida. A retida não está, nem o que espera atrás dela: a
                # pergunta segue aberta
                indo = "enviando" in minhas or (bool(minhas) and "retida" not in minhas)
                r["respondendo" if indo else "pergunta"] = p
        if r.get("estado") == "ocioso" and sid and term.lancamento.modo == "resume":
            # reabrir o Cais não é trabalho: "parada há" conta da última fala da conversa (ela pode ter terminado com o Cais
            # fechado, sem evento nenhum), não da abertura da aba
            memo = getattr(term, "parado_memo", None)
            marca = (sid, mtime, st().ultimo_evento_id(term.tid))
            if memo is None or memo[0] != marca:
                fim = sessions.ler_metadados(caminho).get("fim") if caminho else None
                memo = term.parado_memo = (marca, max((x for x in (st().ultimo_sinal(sid), fim) if x), key=lambda x: estado._ts(x) or 0, default=None))
            r["parado_desde"] = memo[1]
        if r.get("estado") in ("ocioso", "concluido") and not r.get("segundo_plano") and app.state.segundo_plano.com_comando(term.tid):
            r["segundo_plano"] = {"subagentes": 0, "shells": 1, "itens": []}
        if r.get("estado") == "ocioso" and caminho and term.lancamento.modo == "resume" and not term.lancamento.extra.get(segundo_plano.MARCA):
            memo = getattr(term, "cortado_memo", None)
            if memo is None or memo[0] != (sid, term.partida_em):  # uma vez por abertura: o próximo evento já tira a aba de "ocioso"
                pedido = st().pedido_sem_fim(sid)
                memo = term.cortado_memo = ((sid, term.partida_em), pedido if pedido and (pedido["pelo_cais"] or estado.turno_aberto(caminho)) else None)
            if memo[1]:
                r["cortado"] = {"em": memo[1]["ts"], "prompt": sessions.resumir(memo[1]["prompt"], 300)}
                r["detalhe"] = r["detalhe_codigo"] = estado.DET_TURNO_CORTADO
        if r.get("estado") == "limite":
            # estado_desde = o começo desta espera, mesmo que as falhas seguintes empurrem a primeira para fora dos
            # eventos lidos: senão "visto" e o aviso recomeçariam a cada insistência
            ep = getattr(term, "limite_ep", None)
            if ep is None or ep[0] != r["limite_volta_em"]:
                ep = term.limite_ep = (r["limite_volta_em"], r["estado_desde"])
            r["estado_desde"] = ep[1]
        if r.get("evento") == "interrompido":
            # Esc depois do otimista (o longo do túnel): ele não volta a valer se o transcript ganhar uma
            # gravação tardia (aí a regra do Esc espera de novo ESC_PARADO_S e o cartão piscaria ATIVO)
            if term.otimista is otimista_lido:
                term.otimista = None
        r["titulo_sessao"] = _enriquecer(s, caminho)["titulo"] if s else None
        # diálogo de permissão à vista, identificado pelo estado_desde (a Notification que o abriu): o
        # WebSocket da digitação consulta isto sem recalcular o estado a cada tecla
        aberta = r.get("estado_desde") if r.get("estado") == "aguardando_permissao" else None
        term.permissao_aberta = aberta
        if aberta and getattr(term, "permissao_respondida", None) != aberta:
            # uma tecla que fecha o diálogo depois da Notification já o respondeu, mesmo antes desta gravação
            # (senão a próxima tecla de texto seria engolida como resposta e a caixa ficaria "limpa" com texto).
            # O estado_desde tem precisão de segundo: só vale a tecla depois do fim desse segundo, para o Enter
            # que enviou o prompt um instante antes da Notification não passar por resposta.
            desde_ts = estado._ts(aberta)
            tecla_ts = getattr(term, "ultima_tecla_fecha", None)
            if desde_ts is not None and tecla_ts is not None and tecla_ts >= desde_ts + 1:
                term.permissao_respondida = aberta
        ativos = r.get("claude_ativo") and not term.encerrado and perfil.caps.hooks == "completo"
        linhas = st().subagentes_do_terminal(term.tid, ativos=True) if ativos else []
        if linhas and r.get("evento") == "subagentes_sem_atividade":
            # rede de segurança: os de fundo morreram sem SubagentStop; os chips não podem ficar "rodando"
            st().encerrar_subagentes_da_aba(term.tid, motivo="sem_atividade")
            linhas = []
        mapa = _mapa_pastas(hub) if linhas else {}
        r["subagentes_ativos"] = [_subagente_dto(x, mapa) for x in linhas]
        return _com_marcas(term.tid, r)

    def _pergunta_ao_abrir(term, r: dict[str, Any]) -> None:
        """A pergunta que o agente faz ao abrir vira "espera você", até a tecla que a responde ou o primeiro hook."""
        dlg = ferramental.pergunta_aberta(term)
        if dlg is None:
            return
        memo, chave = getattr(term, "abertura_memo", None), (term.partida_em, dlg, term.corte_resposta)
        if memo is None or memo[0] != chave:
            memo = term.abertura_memo = (chave, time.time())
        codigo = estado.DET_CONFIANCA if dlg == "confianca" else estado.DET_MENU_ABERTURA
        r.update(estado="aguardando_permissao", estado_desde=estado.iso(memo[1]), precisa_de_voce=True, detalhe=codigo, detalhe_codigo=codigo)

    def _cauda_interrompida(caminho: Path) -> float | bool:
        """estado.marca_interrupcao (False | True | instante da marca) com cache por (tamanho, mtime_ns): aba
        "trabalhando" parada é consultada a cada poll."""
        try:
            info = os.stat(caminho)
        except OSError:
            return False
        chave, cache = (info.st_size, info.st_mtime_ns), app.state.cauda_cache
        guardado = cache.get(str(caminho))
        if guardado is not None and guardado[0] == chave:
            return guardado[1]
        valor = estado.marca_interrupcao(caminho)
        if len(cache) > 256:
            cache.clear()
        cache[str(caminho)] = (chave, valor)
        return valor

    def _com_marcas(tid: str, r: dict[str, Any]) -> dict[str, Any]:
        """Campos de "visto" e "dispensado" (servidor, valem para todas as janelas).

        visto = o estado_desde atual é o que o front marcou como visto; erro_dispensado = o mesmo para o
        Dispensar do erro (só conta com estado "erro"). Estado novo (outro estado_desde) zera os dois."""
        with app.state.marcas_trava:
            m = dict(app.state.marcas.get(tid) or {})
        desde = r.get("estado_desde")
        r["visto_em"] = m.get("visto_em")
        r["visto_estado_desde"] = m.get("visto_estado_desde")
        r["visto"] = bool(desde) and m.get("visto_estado_desde") == desde
        r["dispensado_em"] = m.get("dispensado_em")
        r["dispensado_estado_desde"] = m.get("dispensado_estado_desde")
        # dispensado: vale para o estado atual qualquer que seja (o front também dispensa "saiu no meio do turno",
        # cujo estado_desde é saida.em); erro_dispensado: o mesmo, só com estado "erro".
        r["dispensado"] = bool(desde) and m.get("dispensado_estado_desde") == desde
        r["erro_dispensado"] = r.get("estado") == "erro" and r["dispensado"]
        return r

    def _gravar_marca(tid: str, tipo: str, desde: str | None) -> bool:
        """Grava a marca (visto|dispensado) só para a frente: um POST atrasado com estado_desde mais velho
        que a marca atual não desfaz a mais nova (janela B manda visto(W), atrasa; A manda visto(X>W); o de
        B chega depois). Devolve se gravou. Marca ou valor sem data legível: grava (como antes)."""
        with app.state.marcas_trava:
            m = app.state.marcas.setdefault(tid, {})
            atual_ts = estado._ts(m.get(f"{tipo}_estado_desde"))
            novo_ts = estado._ts(desde)
            if atual_ts is not None and novo_ts is not None and novo_ts < atual_ts:
                return False
            m[f"{tipo}_estado_desde"] = desde
            m[f"{tipo}_em"] = agora()
            return True

    def _perguntas_dispensadas() -> dict[str, str]:
        """{conversa: hora da pergunta} do que você dispensou. As marcas por aba morrem com o processo; a pergunta não pode voltar."""
        try:
            d = json.loads(st().preferencia("perguntas_dispensadas") or "{}")
        except ValueError:
            return {}
        return d if isinstance(d, dict) else {}

    def _marcar(tid: str, tipo: str, estado_desde: str | None) -> dict[str, Any]:
        """tipo = "visto" | "dispensado". Guarda o estado_desde que o front viu (não o atual: se o estado
        mudou entre o front ver e o POST chegar, o estado novo continua não visto)."""
        term = app.state.terminais.obter(tid)
        if term is None:
            raise HTTPException(404, M("aba.nao_encontrada"))
        r = _resumo_terminal(term)
        desde = (estado_desde or "").strip() or r.get("estado_desde")
        if tipo == "dispensado" and r.get("pergunta") and r.get("session_id") and desde == r.get("estado_desde"):
            todas = {**_perguntas_dispensadas(), r["session_id"]: r["pergunta"]["em"]}
            st().definir_preferencia("perguntas_dispensadas", json.dumps(dict(sorted(todas.items(), key=lambda x: str(x[1]))[-50:])))
        if _gravar_marca(tid, tipo, desde):
            app.state.push.publicar(tipo, tid)
        return _resumo_terminal(term)

    def _mapa_pastas(hub: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
        if not _eh_workspace(hub):
            return {}
        return {p["alias"]: p for p in st().pastas_workspace(hub["id"])}

    def _subagente_dto(linha: dict[str, Any], mapa: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """{alias, nome, cor, cor_claro, pasta, desde, …}: alias/cor da pasta do workspace pelo prefixo
        do subagent_type ("alias:Nome"); sem prefixo, alias null; prefixo fora do workspace
        (outro plugin), alias = o prefixo e cor null."""
        prefixo, nome = workspaces.separar_subagente(linha.get("subagent_type"))
        p = mapa.get(prefixo) if prefixo else None
        cor = _pasta_dto(p) if p else {}
        return {
            "alias": prefixo, "nome": nome, "subagent_type": linha.get("subagent_type"),
            "cor": cor.get("cor"), "cor_claro": cor.get("cor_claro"), "pasta": p["pasta"] if p else None,
            "desde": linha.get("inicio"), "tool_use_id": linha.get("tool_use_id"), "descricao": linha.get("descricao"),
            "agent_id": linha.get("agent_id"), "background": bool(linha.get("background")),
        }

    @app.get("/api/terminais/{tid}/subagentes")
    def historico_subagentes(tid: str) -> list[dict[str, Any]]:
        """Invocações de subagentes da aba, mais recentes primeiro (até 200)."""
        term = app.state.terminais.obter(tid)
        linhas = st().subagentes_do_terminal(tid)
        if term is not None:
            hub_id = term.hub_id
        else:
            reg = st()._one("SELECT hub_id FROM terminais_abertos WHERE tid = ?", (tid,))
            if reg is None and not linhas:
                raise HTTPException(404, M("aba.nao_encontrada"))
            hub_id = (reg or {}).get("hub_id")
        mapa = _mapa_pastas(st().hub(hub_id) if hub_id else None)
        return [
            {**_subagente_dto(x, mapa), "id": x["id"], "session_id": x["session_id"], "fim": x["fim"],
             "motivo_fim": x["motivo_fim"], "ativo": x["fim"] is None}
            for x in linhas
        ]

    # ---- Bordo: o painel à direita do terminal (uma chamada, um passe do transcript) --------------

    # memórias curtas do ciclo do Bordo (só para mostrar; abrir o anexo decide de novo, sem memória)
    nivel_por_anexo: dict[tuple[str, int, int], str] = {}  # (caminho, mtime_ns, bytes) -> nível de abrir
    conversa_vizinha: dict[str, tuple[float, Path | None]] = {}  # session_id -> (quando, transcript ou None)
    CONVERSA_VIZINHA_S = 10.0
    CHOQUES_S = 5.0
    CHOQUES_JANELA_S = 3 * 3600.0

    def _nivel_abrir_memo(caminho: str, info: os.stat_result) -> str:
        chave = (caminho, info.st_mtime_ns, info.st_size)
        nivel = nivel_por_anexo.get(chave)
        if nivel is None:
            if len(nivel_por_anexo) >= 512:
                nivel_por_anexo.clear()
            nivel = nivel_por_anexo[chave] = anexos.nivel_abrir(caminho)
        return nivel

    def _anexo_dto(a: dict[str, Any]) -> dict[str, Any]:
        caminho = a["caminho"]
        try:
            info = os.stat(caminho)
            existe = stat.S_ISREG(info.st_mode)
        except (OSError, ValueError):
            info, existe = None, False
        imagem = os.path.splitext(caminho)[1].lower() in TIPOS_IMAGEM
        return {
            "id": a["id"], "nome": a.get("nome") or os.path.basename(caminho), "caminho": caminho, "tipo": a.get("tipo"),
            "bytes": a.get("bytes"), "criado_em": a.get("criado_em"), "existe": existe, "imagem": imagem,
            "miniatura": existe and imagem and (a.get("bytes") or 0) <= MINIATURA_MAX_BYTES,
            "texto": anexos.texto_para_o_prompt([{"caminho": caminho}]),
            "abrir": _nivel_abrir_memo(caminho, info) if existe else "recusar",  # direto | confirmar | recusar
        }

    def _tocados_por_outras(term: Any, sid: str | None, proprio: Path) -> dict[str, list[dict[str, Any]]]:
        """{chave do arquivo: [{tid, titulo}]} das outras abas abertas do mesmo Projeto (ou da mesma pasta).

        Só o que os passes delas já têm (memória ou centro.db, via bordo.espiar): nenhum transcript é
        lido aqui, e a sessão das outras abas não é sincronizada (o ciclo dela faz isso). O transcript de
        cada vizinha fica memorizado por CONVERSA_VIZINHA_S (sem banco nem stat a cada ciclo).
        """
        saida: dict[str, list[dict[str, Any]]] = {}
        cwd = caminhos.chave(os.path.normpath(str(term.lancamento.cwd or ""))) if term.lancamento.cwd else None
        proprio_k = caminhos.chave(str(proprio))
        for o in app.state.terminais.listar():
            if o.tid == term.tid or o.lancamento.modo == "shell":
                continue
            mesmo_projeto = term.hub_id is not None and o.hub_id == term.hub_id
            o_cwd = caminhos.chave(os.path.normpath(str(o.lancamento.cwd))) if o.lancamento.cwd else None
            if not (mesmo_projeto or (cwd and o_cwd == cwd)):
                continue
            o_sid = o.lancamento.session_id
            if not o_sid or o_sid == sid or not _perfil_do_terminal(o).caps.ler_conversa:
                continue
            agora = time.monotonic()
            memo = conversa_vizinha.get(o_sid)
            if memo is not None and agora - memo[0] < CONVERSA_VIZINHA_S:
                caminho = memo[1]
            else:
                try:
                    _, caminho, _fonte = _localizar_conversa(o_sid, None)
                except HTTPException:
                    caminho = None
                if len(conversa_vizinha) >= 256:
                    conversa_vizinha.clear()
                conversa_vizinha[o_sid] = (agora, caminho)
            if caminho is None or caminhos.chave(str(caminho)) == proprio_k:
                continue
            acc = bordo.espiar(caminho)
            if not acc:
                continue
            for chave in acc.get("arquivos") or {}:
                lista = saida.setdefault(chave, [])
                if not any(x["tid"] == o.tid for x in lista):
                    lista.append({"tid": o.tid, "titulo": o.titulo})
        return saida

    memo_choques: dict[str, Any] = {"em": 0.0, "por_aba": {}}

    def _choques() -> dict[str, int]:
        """{tid: arquivos que outra aba do mesmo Projeto também editou há pouco}. Sai do que o Bordo já leu (nenhuma
        leitura de conversa aqui) e vale CHOQUES_S: roda a cada consulta das abas."""
        agora = time.monotonic()
        if agora - memo_choques["em"] < CHOQUES_S:
            return memo_choques["por_aba"]
        memo_choques["em"] = agora
        corte = estado.iso(time.time() - CHOQUES_JANELA_S)
        donos: dict[tuple[Any, str], set[str]] = {}
        for o in app.state.terminais.listar():
            sid = o.lancamento.session_id
            if o.lancamento.modo == "shell" or o.encerrado or not sid or not _perfil_do_terminal(o).caps.ler_conversa:
                continue
            memo = conversa_vizinha.get(sid)
            if memo is None or agora - memo[0] >= CONVERSA_VIZINHA_S:
                try:
                    _, caminho, _fonte = _localizar_conversa(sid, None)
                except HTTPException:
                    caminho = None
                if len(conversa_vizinha) >= 256:
                    conversa_vizinha.clear()
                memo = conversa_vizinha[sid] = (agora, caminho)
            acc = bordo.espiar(memo[1]) if memo[1] is not None else None
            for chave, a in list(((acc or {}).get("arquivos") or {}).items()):
                if str(a.get("ultimo_em") or "") >= corte:
                    donos.setdefault((o.hub_id, chave), set()).add(o.tid)
        por_aba: dict[str, int] = {}
        for tids in donos.values():
            if len(tids) > 1:
                for x in tids:
                    por_aba[x] = por_aba.get(x, 0) + 1
        memo_choques["por_aba"] = por_aba
        return por_aba
    app.state.choques = _choques

    @app.get("/api/terminais/{tid}/bordo")
    def bordo_da_aba(tid: str) -> dict[str, Any]:
        """Tudo que o Bordo mostra da aba numa resposta: agora (último prompt, última resposta, última ação),
        tripulação (histórico de subagentes), recap local, arquivos (com o turno), anexos e contexto/custo.

        Estado, subagentes ativos e 2º plano o front já tem de GET /api/terminais. Sem transcript (Codex,
        Cursor, Gemini, Terminal simples, conversa recém-aberta) as seções do transcript vêm vazias.
        """
        term = app.state.terminais.obter(tid)
        if term is None:
            raise HTTPException(404, M("aba.nao_encontrada"))
        shell = term.lancamento.modo == "shell"
        if not shell:
            _sincronizar_sessao(term)
        perfil = _perfil_do_terminal(term)
        sid = None if shell else term.lancamento.session_id
        r: dict[str, Any] = {
            "tid": tid, "session_id": sid, "modo": term.lancamento.modo, "cli": perfil.id,
            "transcript": False, "lendo": False,
            "agora": {"ultimo_prompt": None, "ultimo_prompt_em": None, "ultima_resposta": None, "ultima_resposta_em": None,
                      "ultima_acao": None, "turno": None},
            "tripulacao": [], "recap": None, "arquivos": None, "contexto": None,
            "anexos": [_anexo_dto(a) for a in st().anexos_da_aba(tid, sid)],
            "card": None, "provas": None, "bots": None,
        }
        if shell:
            return r
        r["bots"] = app.state.bots.da_aba(tid) if app.state.bots is not None else None
        desde = term.partida_evento_id
        p = st().ultimo_evento_do_tipo(tid, "UserPromptSubmit", desde)
        if p:
            pl = p["payload"]
            texto = pl.get("resumo") if pl.get("origem") == "task_notification" else pl.get("prompt")
            r["agora"].update(ultimo_prompt=texto or None, ultimo_prompt_em=p["ts"])
        em_fundo = bool(p and p["payload"].get(segundo_plano.MARCA))  # o vigia anota o pedido antes de a conversa gravá-lo: pode ser o anterior
        fim = st().ultimo_evento_do_tipo(tid, "Stop", desde)
        if fim and fim["payload"].get("last_assistant_message"):
            r["agora"].update(ultima_resposta=fim["payload"]["last_assistant_message"], ultima_resposta_em=fim["ts"])
        if perfil.caps.hooks == "completo":
            hub = st().hub(term.hub_id) if term.hub_id else None
            mapa = _mapa_pastas(hub)
            r["tripulacao"] = [
                {**_subagente_dto(x, mapa), "id": x["id"], "fim": x["fim"], "motivo_fim": x["motivo_fim"], "ativo": x["fim"] is None}
                for x in st().subagentes_do_terminal(tid, limite=BORDO_SUBAGENTES)
            ]
        s = st().sessao(sid) if sid else None
        caminho, fonte = None, None
        if s is not None and perfil.caps.ler_conversa:
            try:  # a mesma resolução do /arquivos (registrado, esperado na pasta do Projeto, espelho)
                _, caminho, fonte = _localizar_conversa(sid, None)
            except HTTPException:
                caminho = None
        if caminho is None:
            return r
        r["transcript"] = True
        acc = bordo.ler(caminho, app.state.bordo_limiar_frio)
        if acc is None:  # passe frio numa thread (ou arquivo que sumiu no meio): o painel diz "Lendo a conversa…"
            r["lendo"] = True
            return r
        dono = st().hub(s["hub_id"]) if s.get("hub_id") else None
        base = _pasta_da_sessao(dono, sid) if dono else None
        itens = sessions.formatar_arquivos(acc["arquivos"].values(), base)
        try:
            outras = _tocados_por_outras(term, sid, caminho) if itens else {}
        except Exception:  # noqa: BLE001 — marca acessória: nunca derruba o Bordo
            outras = {}
        for it in itens:
            it["outras"] = outras.get(sessions._chave_arquivo(it["caminho"]), [])
        r["agora"].update(ultima_acao=acc.get("ultima_acao"), turno=acc.get("turno"))
        # os eventos são desta aba e, em segundo plano, só das trocas de estado: a conversa pode saber de um pedido mais novo
        t = max((x for x in [acc.get("comando"), *(acc.get("turnos") or [])] if x and x.get("prompt")), default=None,
                key=lambda x: estado._ts(x.get("ts")) or 0)
        if t and (estado._ts(t.get("ts")) or 0) > (estado._ts(r["agora"]["ultimo_prompt_em"]) or 0) + (-60 if em_fundo else 5):
            r["agora"].update(ultimo_prompt=t["prompt"], ultimo_prompt_em=t["ts"])
            if (estado._ts(t.get("ts")) or 0) > (estado._ts(r["agora"]["ultima_resposta_em"]) or 0):
                r["agora"].update(ultima_resposta=t.get("resposta"), ultima_resposta_em=t["ts"] if t.get("resposta") else None)
        r["recap"] = bordo.recap(acc)
        r["provas"] = bordo.provas(acc)
        r["arquivos"] = {"turno": acc.get("turno"), "base": base, "itens": itens}
        inicio = st().ultimo_evento_do_tipo(tid, "SessionStart")
        modelo_sessao = (inicio or {}).get("payload", {}).get("model")
        r["contexto"] = bordo.contexto(acc, modelo_sessao if isinstance(modelo_sessao, str) else None)
        meta = sessions.ler_metadados(caminho)
        # o cartão da aba lê daqui enquanto o Bordo está aberto (uma requisição por ciclo, não duas)
        r["card"] = {"session_id": sid, "fonte": fonte, "base": base, "arquivos": itens,
                     "contexto": sessions.contexto(meta), "inicio": meta.get("inicio")}
        return r

    # ---- Conferir com o git (Bordo): só leitura, só quando o usuário pede ------------------------

    def _git_contexto(tid: str) -> tuple[Any, str]:
        """(aba, pasta). A pasta é a do lançamento da aba (servidor), nunca uma que o front mande."""
        term = app.state.terminais.obter(tid)
        if term is None:
            raise HTTPException(404, M("aba.nao_encontrada"))
        return term, str(term.lancamento.cwd or "")

    def _git_falha(exc: git_leitura.ErroGit) -> dict[str, Any]:
        return {"ok": False, "motivo": exc.motivo, "detalhe": exc.detalhe or None}

    @app.get("/api/terminais/{tid}/arquivos")
    def arquivos_da_aba(tid: str, q: str = "", limite: int = compositor.MAX_RESULTADOS) -> dict[str, Any]:
        """Autocompletar de @arquivo no compositor: arquivos da pasta da aba (git ls-files ou varredura curta)."""
        _term, pasta = _git_contexto(tid)
        return {"pasta": pasta, "arquivos": compositor.listar_arquivos(pasta, q, limite)}

    @app.get("/api/terminais/{tid}/git")
    def git_da_aba(tid: str) -> dict[str, Any]:
        """status + numstat + commits desde o início da conversa, cruzados com os "Arquivos tocados".

        Só o clique em "Conferir com o git" chama esta rota (nunca o ciclo do Bordo). Pasta sem git,
        git ausente ou lento voltam 200 com ok=false e o motivo (o front traduz).
        """
        term, pasta = _git_contexto(tid)
        tocados: list[str] | None = None
        sessao_desde = turno_desde = None
        shell = term.lancamento.modo == "shell"
        if not shell:
            _sincronizar_sessao(term)  # fork e /clear trocam a conversa da aba
        sid = None if shell else term.lancamento.session_id
        if not shell:
            p = st().ultimo_evento_do_tipo(tid, "UserPromptSubmit", term.partida_evento_id)
            turno_desde = git_leitura.instante(p["ts"]) if p else None
            ini = st().ultimo_evento_do_tipo(tid, "SessionStart")
            s = st().sessao(sid) if sid else None
            if s is not None and _perfil_do_terminal(term).caps.ler_conversa:
                try:
                    _, caminho, _fonte = _localizar_conversa(sid, None)
                except HTTPException:
                    caminho = None
                if caminho is not None:
                    acc = bordo.ler(caminho, esperar=True)
                    tocados = [v["caminho"] for v in acc["arquivos"].values()] if acc else None  # ilegível: não cruza
                    sessao_desde = git_leitura.instante(sessions.ler_metadados(caminho).get("inicio"))
            sessao_desde = sessao_desde or (git_leitura.instante(ini["ts"]) if ini else None)
        sessao_desde = sessao_desde or datetime.fromtimestamp(term.criado_em, timezone.utc)
        try:
            r = git_leitura.conferir(pasta, tocados, sessao_desde=sessao_desde, turno_desde=turno_desde)
        except git_leitura.ErroGit as exc:
            return {**_git_falha(exc), "tid": tid, "session_id": sid}
        return {**r, "tid": tid, "session_id": sid, "cruzado": tocados is not None,
                "conferido_em": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    @app.get("/api/terminais/{tid}/git/diff")
    def git_diff_da_aba(tid: str, caminho: str = "", arquivo: str = "") -> dict[str, Any]:
        """Diff de um arquivo da pasta da aba contra o HEAD (limitado a git_leitura.MAX_DIFF bytes).

        `caminho`: relativo à raiz do repositório (seção "Conferir com o git"). `arquivo`: absoluto, só um
        dos Arquivos que o agente desta aba editou (clique no arquivo do Bordo); o resto é igual.
        """
        term, pasta = _git_contexto(tid)
        if arquivo:
            if term.lancamento.modo == "shell":
                raise HTTPException(403, M("git.so_tocados"))
            _sincronizar_sessao(term)
            sid = term.lancamento.session_id
            acc = None
            if sid and st().sessao(sid) is not None and _perfil_do_terminal(term).caps.ler_conversa:
                try:
                    _, transcript, _fonte = _localizar_conversa(sid, None)
                    acc = bordo.ler(transcript, esperar=True)
                except HTTPException:
                    acc = None
            if not acc or sessions._chave_arquivo(arquivo.strip()) not in acc["arquivos"] or not os.path.isabs(arquivo.strip()):
                raise HTTPException(403, M("git.so_tocados"))
        try:
            return git_leitura.diff_absoluto(pasta, arquivo) if arquivo else git_leitura.diff_arquivo(pasta, caminho)
        except git_leitura.ErroGit as exc:
            if exc.motivo == "caminho_invalido":
                raise HTTPException(400, M("git.caminho_invalido")) from exc
            return _git_falha(exc)

    @app.get("/api/anexos/{anexo_id}/arquivo")
    def arquivo_do_anexo(anexo_id: int) -> FileResponse:
        """A miniatura do Bordo: o próprio arquivo, só para ids do registro e só imagem raster."""
        a = st().anexo(anexo_id)
        if a is None:
            raise HTTPException(404, M("anexo.nao_registrado"))
        caminho = a["caminho"]
        tipo = TIPOS_IMAGEM.get(os.path.splitext(caminho)[1].lower())
        if tipo is None:
            raise HTTPException(415, M("anexo.nao_e_imagem"))
        if not os.path.isfile(caminho):
            raise HTTPException(404, M("anexo.sumiu"))
        return FileResponse(caminho, media_type=tipo, headers={
            "Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        })

    @app.post("/api/anexos/{anexo_id}/abrir")
    def abrir_anexo(anexo_id: int, body: AbrirAnexoIn) -> dict[str, Any]:
        """Abre o anexo com o app padrão do Windows. Só ids do registro (o caminho vem da tabela, nunca do
        cliente); executável, script e atalho são recusados; tipo fora da lista "direto" exige `confirmado`."""
        a = st().anexo(anexo_id)
        if a is None:
            raise HTTPException(404, M("anexo.nao_registrado"))
        alvo = os.path.abspath(a["caminho"])
        if not os.path.isfile(alvo):
            raise HTTPException(404, M("anexo.sumiu"))
        nivel = anexos.nivel_abrir(alvo)
        if nivel == "recusar":
            raise HTTPException(403, M("anexo.tipo_recusado"))
        if nivel == "confirmar" and not body.confirmado:
            raise HTTPException(409, M("anexo.confirmar_tipo"))
        try:
            app.state.abridor("arquivo", alvo)
        except OSError as exc:
            raise HTTPException(500, M("externo.falha_abrir", alvo=alvo, erro=exc.strerror or exc)) from exc
        return {"ok": True, "id": anexo_id, "nivel": nivel, "nome": a.get("nome") or os.path.basename(alvo)}

    def _lista_da_aba(term, sid: str | None, caminho) -> str | None:
        """Quando a última resposta da aba foi dada, se ela pode ter uma lista para distribuir. `caminho` None (o agente está
        trabalhando): vale a resposta que já se conhecia, sem ler o arquivo que não para de crescer."""
        memo = getattr(term, "lista_memo", None)
        if memo is None or memo[0] != sid:
            memo = (sid, None, None)
        fala = estado.resposta_final(caminho) if caminho else None
        if fala and fala["ts"] != memo[1]:
            # o bloco de texto inteiro, cortado onde o Chat corta: a mesma lista lida daqui ou de lá tem de ser a mesma
            cortadas = (chat._cortar(x, chat.TEXTO_MAX) for x in reversed(fala["partes"]))
            memo = (sid, fala["ts"], next((x for x in cortadas if estado.pode_ter_lista(x)), None))
        term.lista_memo = memo
        return memo[1] if memo[2] else None

    def _otimista_valido(term) -> float | None:
        """Quando o front marcou "trabalhando" (POST /estado), se ainda vale.

        Cai no primeiro evento do hook depois da marca (o hook confirma ou
        corrige) ou em OTIMISTA_S sem nenhum — aí volta ao estado anterior.
        """
        marca = term.otimista  # uma leitura: o "retomar aqui" de outra requisição pode zerar no meio
        if marca is None:
            return None
        desde, ultimo_id = marca[0], marca[1]
        teto = marca[2] if len(marca) > 2 else OTIMISTA_S
        if time.time() - desde > teto or st().ultimo_evento_id(term.tid) > ultimo_id:
            term.otimista = None
            return None
        return desde

    def _aba_claude_ou_erro(tid: str):
        term = app.state.terminais.obter(tid)
        if term is None:
            raise HTTPException(404, M("aba.nao_encontrada"))
        if term.lancamento.modo == "shell":
            raise HTTPException(400, M("aba.eh_terminal"))
        if term.encerrado:
            raise HTTPException(409, M("aba.terminal_encerrado"))
        return term

    def _exigir_pasta(hub: dict[str, Any]) -> None:
        """A pasta do Projeto (no workspace: todas as pastas) precisa existir."""
        for pasta in [hub["pasta"]] + [p["pasta"] for p in hub.get("pastas") or []]:
            if not Path(pasta).is_dir():
                raise HTTPException(400, M("projeto.pasta_sumiu", pasta=pasta))

    def _hub_lancamento(hub: dict[str, Any], cwd: str | None = None) -> dict[str, Any]:
        """Hub como o launcher espera: no workspace, com `pastas` e `pasta` = o cwd desta conversa."""
        if not _eh_workspace(hub):
            return hub
        return {**hub, "tipo": workspaces.TIPO_WORKSPACE, "pasta": cwd or hub["pasta"],
                "pastas": st().pastas_workspace(hub["id"])}

    def _pasta_da_sessao(hub: dict[str, Any], session_id: str | None) -> str:
        """Workspace: a pasta em que a conversa nasceu (sessoes.pasta_cwd), se ainda é do workspace."""
        if not _eh_workspace(hub) or not session_id:
            return hub["pasta"]
        pc = (st().sessao(session_id) or {}).get("pasta_cwd")
        if pc:
            alvo = caminhos.chave(os.path.abspath(pc))
            for p in st().pastas_workspace(hub["id"]):
                if alvo in caminhos.chaves_da_pasta(os.path.abspath(p["pasta"])):
                    return p["pasta"]
        return hub["pasta"]

    def _pasta_por_alias(hub: dict[str, Any], alias: str) -> str:
        for p in st().pastas_workspace(hub["id"]):
            if p["alias"] == alias.strip():
                return p["pasta"]
        raise HTTPException(400, M("ws.alias_desconhecido", alias=alias))

    def _perfil_ou_400(cli: str | None, comando: str | None = None) -> clis.PerfilCLI:
        """Perfil pelo id (predefinido ou personalizado-<id>) ou por um comando avulso."""
        try:
            if comando and comando.strip():
                return launcher.perfil_de(cli or "personalizado", comando.strip())
            return launcher.perfil_de(cli or clis.PADRAO, st())
        except clis.CLIDesconhecido as exc:
            raise HTTPException(400, M("cli.desconhecido", cli=cli)) from exc
        except ValueError as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc

    def _abrir(
        hub: dict[str, Any],
        modo: str,
        session_id: str | None,
        cols: int,
        rows: int,
        prompt: str | None = None,
        rotulo: str | None = None,
        titulo_sessao: str | None = None,
        perfil: clis.PerfilCLI | None = None,
        idioma: str = i18n.PADRAO,
        pasta_principal: str | None = None,
        tid: str | None = None,  # aba parada que abre agora: a linha dela no banco (ordem, grupo) já existe
    ):
        hub_id = hub["id"]
        cwd = None
        if _eh_workspace(hub):
            if modo in ("resume", "fork"):
                cwd = _pasta_da_sessao(hub, session_id)  # o transcript está no slug do cwd original
            elif pasta_principal:
                cwd = _pasta_por_alias(hub, pasta_principal)
        projeto = hub  # o Projeto como está no banco (nome, id, cor)
        hub = _hub_lancamento(hub, cwd)  # daqui em diante hub["pasta"] = o cwd desta conversa
        _exigir_pasta(hub)
        perfil = perfil or clis.obter(clis.PADRAO)
        try:
            lanc = launcher.montar(
                hub, modo, session_id, prompt=prompt, cli=perfil,
                hook_porta=app.state.porta, hook_token=app.state.chave_da_aba, idioma=idioma, tid=tid,
            )
        except ValueError as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        except OSError as exc:  # geração do plugin do workspace
            raise HTTPException(500, M("terminal.falha_abrir", erro=exc)) from exc

        # Título montado pelo app = Mensagem (str pt-BR + chave): o DTO re-renderiza no idioma de quem lê.
        titulo: Any = perfil.nome if lanc.modo == "novo" else M(f"aba.titulo.{lanc.modo}")
        if lanc.modo in ("resume", "fork"):
            existente = st().sessao(session_id or "")
            sessions.restaurar_se_preciso(
                hub["pasta"], session_id or "", existente.get("espelho_path") if existente else None
            )
            if lanc.modo == "resume":
                st().registrar_sessao(
                    session_id or "",
                    hub_id,
                    origem="resume" if existente else "externa",
                    transcript_path=str(sessions.transcript_esperado(hub["pasta"], session_id or "")),
                    cli=lanc.cli,
                )
            lanc.extra["inicio"] = agora()
            titulo = M("aba.titulo_conversa", modo=titulo, nome=(existente or {}).get("titulo") or (session_id or "")[:8])
        elif lanc.modo == "novo" and lanc.session_id:
            # Agente básico (sem ID de conversa conhecido antes) não registra conversa: só a aba.
            st().registrar_sessao(
                lanc.session_id,
                hub_id,
                origem="novo",
                nome=lanc.nome,
                transcript_path=str(sessions.transcript_esperado(hub["pasta"], lanc.session_id)),
                cli=lanc.cli,
            )
            if titulo_sessao:  # o hook só grava título quando está vazio
                if not isinstance(titulo_sessao, i18n.Mensagem):
                    titulo_sessao = sessions.resumir(titulo_sessao)
                st().atualizar_sessao(lanc.session_id, titulo=titulo_sessao)
            if _eh_workspace(projeto):
                st().atualizar_sessao(lanc.session_id, pasta_cwd=hub["pasta"])
        titulo = M("aba.titulo_composto", projeto=hub["nome"], rotulo=rotulo or titulo)

        try:
            term = app.state.terminais.abrir(hub_id, titulo, lanc, cols=cols, rows=rows)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, M("terminal.falha_abrir", erro=exc)) from exc
        app.state.perfis[term.tid] = perfil
        if tid is None:
            st().registrar_terminal(
                term.tid, app.state.execucao, hub_id, lanc.modo, lanc.session_id, lanc.extra.get("alvo"), cli=lanc.cli,
                pasta=lanc.cwd,
            )
        st().tocar_hub(hub_id)
        app.state.fila.adotar(term.tid, lanc.session_id)
        if lanc.extra.get(segundo_plano.MARCA):
            app.state.segundo_plano.acordar()
        app.state.push.publicar("aba_aberta", term.tid)
        return term

    @app.get("/api/terminais")
    def listar_terminais() -> list[dict[str, Any]]:
        return [_resumo_terminal(t) for t in app.state.terminais.listar()]

    @app.post("/api/hubs/{hub_id}/terminais")
    def abrir_terminal(hub_id: int, body: TerminalIn, request: Request) -> dict[str, Any]:
        hub = _hub_ou_404(hub_id)
        pasta_principal = (body.pasta_principal or "").strip() or None
        if pasta_principal:
            if not _eh_workspace(hub):
                raise HTTPException(400, M("ws.nao_eh_workspace"))
            if body.modo not in ("novo", "shell"):
                raise HTTPException(400, M("ws.pasta_so_novo"))
            _pasta_por_alias(hub, pasta_principal)
        cli = (body.cli or "").strip() or None
        padrao = (hub.get("cli_padrao") or "").strip() or None
        if cli is None and body.modo == "novo" and padrao and not (body.comando or "").strip():
            # Agente padrão do Projeto; se ele foi removido (personalizado apagado), volta ao claude.
            try:
                perfil = launcher.perfil_de(padrao, st())
            except ValueError:
                perfil = clis.obter(clis.PADRAO)
        else:
            perfil = _perfil_ou_400(cli, body.comando)
        if body.grupo_id is not None:
            if body.modo == "shell":
                raise HTTPException(400, M("terminal.grupo_no_shell"))
            try:
                st().validar_grupo(body.grupo_id, hub_id)
            except GrupoInvalido as exc:
                raise HTTPException(400, i18n.de_excecao(exc)) from exc
            alvo = st().sessao(body.session_id or "") if body.modo == "resume" else None
            if alvo is not None and alvo["hub_id"] not in (None, hub_id):
                raise HTTPException(400, M("conversa.de_outro_projeto", session_id=body.session_id))
        prompt = (body.prompt or "").strip() or None  # montar() recusa fora do modo novo / agente sem prompt (400)
        term = _abrir(hub, body.modo, body.session_id, body.cols, body.rows, prompt=prompt, perfil=perfil,
                      idioma=_idioma(request), pasta_principal=pasta_principal)
        if body.grupo_id is not None:
            if term.lancamento.session_id:
                st().mover_sessoes(hub_id, [term.lancamento.session_id], body.grupo_id)
            else:
                term.lancamento.extra["grupo_id"] = body.grupo_id  # fork: aplicado no SessionStart
        return _resumo_terminal(term)

    def _estacionar(hub: dict[str, Any], perfil: clis.PerfilCLI, pasta_principal: str | None):
        """Aba parada: agente que não retoma conversa volta no lugar dele sem abrir nada. Aberto sozinho, seria um processo novo e vazio
        por aba, todos de uma vez, sem ninguém ter pedido. A linha no banco é a de uma aba comum: sem clicar, ela volta parada de novo."""
        cwd = _pasta_por_alias(hub, pasta_principal) if pasta_principal else hub["pasta"]
        lanc = launcher.Lancamento(argv=[], cwd=cwd, env={}, session_id=None, modo="novo", cli=perfil.id)
        titulo = M("aba.titulo_composto", projeto=hub["nome"], rotulo=perfil.nome)
        term = app.state.terminais.estacionar(hub["id"], titulo, lanc)
        app.state.perfis[term.tid] = perfil
        st().registrar_terminal(term.tid, app.state.execucao, hub["id"], "novo", None, None, cli=perfil.id, pasta=cwd)
        return term

    @app.post("/api/terminais/{tid}/abrir")
    def abrir_parada(tid: str, body: AbrirParadaIn, request: Request) -> dict[str, Any]:
        """A pessoa clicou em abrir numa aba parada: o agente nasce nela (mesmo tid: grupo, ordem, canais e janela continuam)."""
        with app.state.restauracao_trava:  # dois cliques (ou duas janelas): um processo só
            term = app.state.terminais.obter(tid)
            if term is None:
                raise HTTPException(404, M("terminal.nao_encontrado"))
            if term.parada:
                hub = _hub_ou_404(term.hub_id)
                term = _abrir(hub, "novo", None, body.cols, body.rows, perfil=_perfil_do_terminal(term), idioma=_idioma(request),
                              pasta_principal=_alias_da_pasta(hub, term.lancamento.cwd), tid=tid)
                linha = st()._one("SELECT fechado_por FROM terminais_abertos WHERE tid = ?", (tid,))
                if linha and linha["fechado_por"]:  # fechada em outra janela enquanto abria
                    app.state.terminais.fechar(tid)
                    raise HTTPException(404, M("terminal.nao_encontrado"))
            elif term.encerrado:
                raise HTTPException(409, M("aba.terminal_encerrado"))
        return _resumo_terminal(term)

    @app.post("/api/terminais/{tid}/retomar-aqui")
    def retomar_aqui(tid: str, request: Request) -> dict[str, Any]:
        """O claude saiu mas o PowerShell da aba está vivo: digita o --resume nele."""
        term = _aba_claude_ou_erro(tid)
        perfil = _perfil_do_terminal(term)
        if not perfil.caps.retomar:
            raise HTTPException(400, M("retomar.nao_permite", agente=perfil.nome))
        atual = _resumo_terminal(term)
        if atual["claude_ativo"]:
            raise HTTPException(409, M("retomar.agente_rodando"))
        sid = term.lancamento.session_id
        if not sid:
            raise HTTPException(400, M("retomar.sem_conversa"))
        projeto = _hub_ou_404(term.hub_id)
        hub = _hub_lancamento(projeto, _pasta_da_sessao(projeto, sid))
        _exigir_pasta(hub)
        existente = st().sessao(sid)
        sessions.restaurar_se_preciso(hub["pasta"], sid, existente.get("espelho_path") if existente else None)
        if not sessions.caminho_longo(sessions.transcript_esperado(hub["pasta"], sid)).is_file():
            raise HTTPException(400, M("retomar.nada_gravado"))
        try:
            ws = launcher.contexto_workspace(hub, _idioma(request))
        except OSError as exc:
            raise HTTPException(500, M("terminal.falha_abrir", erro=exc)) from exc
        term.relancar(st().ultimo_evento_id(tid))
        fundo = segundo_plano.da_sessao(sid) if perfil.id == clis.PADRAO else None
        term.lancamento.extra.pop(segundo_plano.MARCA, None)
        if fundo:
            term.lancamento.extra[segundo_plano.MARCA] = fundo
            app.state.segundo_plano.acordar()
        term.escrever(launcher.linha_retomar(
            sid, workspace=ws, tunel=term.lancamento.extra.get("tunel"), anexar=fundo["job"] if fundo else None) + "\r")
        return _resumo_terminal(term)

    @app.post("/api/terminais/{tid}/estado")
    def marcar_estado(tid: str, body: EstadoIn) -> dict[str, Any]:
        """O front viu Enter com texto numa aba de Claude ativa: "trabalhando" já, o hook confirma."""
        if body.estado != "trabalhando":
            raise HTTPException(400, M("estado.so_trabalhando"))
        term = _aba_claude_ou_erro(tid)
        if _perfil_do_terminal(term).caps.hooks != "completo":
            return _resumo_terminal(term)  # agente básico: sem hooks para confirmar, não marca
        if not _resumo_terminal(term)["claude_ativo"]:
            raise HTTPException(409, M("estado.agente_parado"))
        term.otimista = (time.time(), st().ultimo_evento_id(tid))
        return _resumo_terminal(term)

    # ---- visto / dispensado (servidor: vale para todas as janelas e sobrevive ao recarregar) ----

    @app.post("/api/terminais/{tid}/visto")
    def marcar_visto(tid: str, body: VistoIn | None = None) -> dict[str, Any]:
        """O front viu a aba no estado `estado_desde` (ausente = o atual). Resumo da aba com visto=true."""
        return _marcar(tid, "visto", body.estado_desde if body else None)

    @app.post("/api/terminais/{tid}/dispensado")
    def marcar_dispensado(tid: str, body: VistoIn | None = None) -> dict[str, Any]:
        """Dispensar o erro do estado `estado_desde` (ausente = o atual): erro_dispensado=true até o estado mudar."""
        return _marcar(tid, "dispensado", body.estado_desde if body else None)

    @app.post("/api/terminais/vistos")
    def marcar_vistos(body: VistosIn | None = None) -> dict[str, Any]:
        """"Marcar todas como vistas": cada aba (tids ausente = todas as abertas) no estado atual."""
        alvo = body.tids if body and body.tids is not None else [t.tid for t in app.state.terminais.listar()]
        marcadas = []
        for tid in alvo:
            term = app.state.terminais.obter(tid)
            if term is None:
                continue
            # um resumo por aba (para o estado_desde atual) e um push só no fim, não um por aba
            _gravar_marca(tid, "visto", _resumo_terminal(term).get("estado_desde"))
            marcadas.append(tid)
        if marcadas:
            app.state.push.publicar("visto", None)
        return {"marcadas": marcadas}

    # ---- push (WebSocket /ws/eventos; SSE /api/eventos/stream como alternativa) -----------

    async def _itens_push(desconectou):
        """Itens do push ({tipo, tid[, ...]}) de um assinante, do "ola" até o limite/prazo/desconexão.

        Comum ao WebSocket e ao SSE. `desconectou` é uma corrotina sem argumentos que diz se o cliente saiu."""
        barramento: push.Barramento = app.state.push
        sub = barramento.assinar()
        enviados = 0
        limite = app.state.sse_limite
        prazo = app.state.sse_prazo_s
        inicio = time.monotonic()
        try:
            ultimo_id = await asyncio.to_thread(st().ultimo_evento_global)
            yield {"tipo": "ola"}
            enviados += 1
            ultimo_envio = time.monotonic()
            while limite is None or enviados < limite:
                if await desconectou():
                    break
                if prazo is not None and time.monotonic() - inicio > prazo:
                    break
                item = await sub.proximo(float(app.state.sse_tick_s))
                saida = []
                if item is not None and item.get("tipo") != CUTUCAR:
                    saida.append(item)
                novos = await asyncio.to_thread(st().eventos_desde, ultimo_id)
                vistos: dict[Any, dict[str, Any]] = {}
                for ev in novos:
                    ultimo_id = max(ultimo_id, int(ev["id"]))
                    vistos[ev["tid"]] = {"tipo": "evento", "tid": ev["tid"], "evento": ev["tipo"]}  # o último por aba
                saida.extend(vistos.values())
                if not saida and time.monotonic() - ultimo_envio >= float(app.state.sse_heartbeat_s):
                    saida.append({"tipo": "ping"})
                for x in saida:
                    yield x
                    enviados += 1
                    if limite is not None and enviados >= limite:
                        break
                if saida:
                    ultimo_envio = time.monotonic()
        finally:
            barramento.cancelar(sub)

    @app.get("/api/eventos/stream")
    async def eventos_stream(request: Request) -> StreamingResponse:
        """text/event-stream com {tipo, tid[, ...]} a cada mudança; o front busca /api/terminais em seguida.

        tipos: ola (abriu: ressincronize), evento (o hook gravou evento da aba; `evento` = o tipo do hook),
        subagente, aba_aberta, aba_fechada, visto, dispensado, tunel, permissao (dica de ressincronizar: uma tecla que fecha o diálogo à vista; nem sempre muda o estado — numa pergunta o AGUARDA segue),
        ressincronizar (o assinante ficou para trás e perdeu itens) e ping (heartbeat a cada ~20 s). Token por ?token= (EventSource não manda header).
        Eventos gravados pelo hook exec (SessionStart; Notification/StopFailure só com CO_HOOK_ESTADO_EXEC=1)
        entram pela conferência do banco a cada SSE_TICK_S; os do hook http cutucam o stream e saem na hora.

        O front usa /ws/eventos (mesmo conteúdo): um SSE por janela conta no limite de 6 conexões HTTP/1.1
        por host do WebView2/Chromium, que todas as janelas do app dividem; WebSocket não conta. Este
        endpoint fica como alternativa (cliente sem WebSocket) e para os testes."""

        async def gerar():
            primeiro = True
            async for x in _itens_push(request.is_disconnected):
                yield ("retry: 3000\n" if primeiro else "") + push.formatar(x)
                primeiro = False

        return StreamingResponse(
            gerar(), media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.websocket("/ws/eventos")
    async def ws_eventos(ws: WebSocket):
        """O push do front: as mesmas mensagens do SSE, uma por frame de texto (JSON). Token por ?token=.

        WebSocket não entra no limite de 6 conexões HTTP/1.1 por host do Chromium; com um SSE por janela,
        6 janelas do Cais esgotariam o pool e todo fetch ficaria pendente. O cliente não manda nada: o
        receive em segundo plano só serve para notar a desconexão na hora."""
        enviado = ws.query_params.get("token") or ""
        origem = ws.headers.get("origin") or ""
        host = ws.headers.get("host") or ""
        if not chaves.igual(enviado, app.state.token) or not _host_local(host) or (origem and origem != f"http://{host}"):
            await ws.close(code=4401)
            return
        await ws.accept()
        leitor = asyncio.create_task(ws.receive())

        async def desconectou() -> bool:
            if not leitor.done():
                return False
            try:
                msg = leitor.result()
            except BaseException:  # noqa: BLE001
                return True
            return msg.get("type") == "websocket.disconnect"

        try:
            async for x in _itens_push(desconectou):
                await ws.send_text(json.dumps(x, ensure_ascii=False, separators=(",", ":")))
        except Exception:  # noqa: BLE001 (o cliente saiu no meio do envio)
            pass
        finally:
            leitor.cancel()
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass

    @app.put("/api/terminais/ordem")
    def reordenar_terminais(body: OrdemTerminaisIn) -> dict[str, bool]:
        st().reordenar_terminais(body.tids)
        return {"ok": True}

    @app.get("/api/terminais/anteriores")
    def terminais_anteriores(request: Request) -> list[dict[str, Any]]:
        """Abas de Claude abertas quando o app caiu ou fechou (sem as fechadas no ✕)."""
        idioma = _idioma(request)
        saida = []
        for t in st().terminais_anteriores(app.state.execucao):
            s = st().sessao(t["session_id"])
            hub_id = (s or {}).get("hub_id") or t["hub_id"]
            hub = st().hub(hub_id) if hub_id else None
            caminho = _transcript_de(s) if s else None
            if caminho is None and hub is not None:
                esperado = sessions.caminho_longo(sessions.transcript_esperado(hub["pasta"], t["session_id"]))
                caminho = esperado if esperado.exists() and not _alheio(esperado, hub["id"]) else None
            if caminho is None:
                continue  # aberta e fechada sem conversa: nada a retomar
            motivo = None
            if hub is None:
                motivo = i18n.t("reabrir.projeto_removido", idioma)
            elif not os.path.isdir(hub["pasta"]):
                motivo = i18n.t("reabrir.pasta_sumiu", idioma, pasta=hub["pasta"])
            saida.append({
                "session_id": t["session_id"],
                "hub_id": hub["id"] if hub else None,
                "hub_nome": hub["nome"] if hub else None,
                "titulo": _enriquecer(dict(s or {"session_id": t["session_id"]}), caminho)["titulo"],
                "modo": t["modo"],
                "ordem": t["ordem"],
                "aberto_em": t["aberto_em"],
                "disponivel": motivo is None,
                "motivo": motivo,
                **_grupo_anterior(t),
            })
        return saida

    def _grupo_anterior(t: dict[str, Any]) -> dict[str, Any]:
        """Grupo de abas em que a aba estava (o reabrir recria o vínculo com o tid novo)."""
        gid = t.get("grupo_aba_id")
        g = st()._one("SELECT nome, layout, ordem FROM grupos_abas WHERE id = ?", (gid,)) if gid else None
        if g is None:
            return {"grupo_aba_id": None, "posicao": None, "grupo_nome": None, "grupo_layout": None}
        return {"grupo_aba_id": gid, "posicao": t.get("posicao"), "grupo_nome": g["nome"], "grupo_layout": g["layout"]}

    @app.post("/api/terminais/reabrir")
    def reabrir_terminais(body: ReabrirIn, request: Request) -> dict[str, Any]:
        """Recria as abas via --resume, na ordem pedida; hub/pasta ausente vira aviso."""
        idioma = _idioma(request)
        anteriores = {t["session_id"]: t for t in st().terminais_anteriores(app.state.execucao)}
        ids = list(dict.fromkeys(body.session_ids))
        # Antes de abrir: as linhas novas desta execução esconderiam as antigas.
        st().resolver_anteriores(ids, app.state.execucao, FECHADO_REABERTO)
        _descartar_outros_da_partida()
        abertos, avisos = [], []
        grupos: dict[int, None] = {}  # grupos adotados, na ordem em que apareceram
        for sid in ids:
            s = st().sessao(sid)
            anterior = anteriores.get(sid) or {}
            hub_id = (s or {}).get("hub_id") or anterior.get("hub_id")
            hub = st().hub(hub_id) if hub_id else None
            if hub is None:
                avisos.append({"session_id": sid, "motivo": i18n.t("reabrir.projeto_removido", idioma)})
                continue
            try:
                term = _abrir(hub, "resume", sid, body.cols, body.rows, idioma=idioma)
            except HTTPException as exc:
                avisos.append({"session_id": sid, "motivo": i18n.traduzir(exc.detail, idioma)})
                continue
            gid = anterior.get("grupo_aba_id")
            if gid and (gid in grupos or st().adotar_grupo_aba(gid, app.state.execucao) is not None):
                grupos[gid] = None
                st().vincular_terminal_grupo_aba(term.tid, gid, anterior.get("posicao"))
            abertos.append(_resumo_terminal(term))
            if len(abertos) % app.state.restauracao_lote == 0 and sid != ids[-1]:
                time.sleep(app.state.reabrir_pausa)  # em levas, como a restauração: 10 terminais de uma vez pesam no PC
        return {"abertos": abertos, "avisos": avisos, "grupos": [_grupo_aba_dto(st().grupo_aba(g)) for g in grupos]}

    @app.post("/api/terminais/anteriores/descartar")
    def descartar_anteriores(body: DescartarIn) -> dict[str, Any]:
        ids = body.session_ids
        if ids is None:
            ids = [t["session_id"] for t in st().terminais_anteriores(app.state.execucao)]
        descartadas = st().resolver_anteriores(ids, app.state.execucao, FECHADO_DESCARTADO)
        _descartar_outros_da_partida()
        return {"ok": True, "descartadas": descartadas}

    # ---- restauração automática na partida ---------------------------------------
    #   O front pede as levas (POST .../proximos) depois de a janela aparecer; cada leva abre as próximas abas
    #   pendentes das execuções de origem, na ordem, sob uma trava (F5 no meio não abre duas vezes). Cada linha
    #   é resolvida antes de abrir: falha vira aviso e não insiste na próxima partida. Exceção: pasta do Projeto
    #   ausente agora (disco externo, OneDrive) adia a linha sem resolver; ela volta na partida seguinte.
    #   Preferência desligada na partida: esta execução não restaura (nem num F5 depois de religar).

    def _retomar_ligado() -> bool:
        return st().preferencia(PREF_RETOMAR, "1") != "0"

    @app.get("/api/preferencias/retomar")
    def obter_retomar() -> dict[str, bool]:
        return {"ligada": _retomar_ligado()}

    @app.put("/api/preferencias/retomar")
    def definir_retomar(body: RetomarIn) -> dict[str, bool]:
        st().definir_preferencia(PREF_RETOMAR, bool(body.ligada))
        return {"ligada": _retomar_ligado()}

    @app.get("/api/preferencias/titulo")
    def obter_titulo_auto() -> dict[str, bool]:
        return {"ligada": titulo.automatico(st())}

    @app.put("/api/preferencias/titulo")
    def definir_titulo_auto(body: RetomarIn) -> dict[str, bool]:
        """Título automático das conversas: chama o `claude` do usuário (modelo leve), então gasta a cota dele."""
        st().definir_preferencia(titulo.PREF_AUTO, "1" if body.ligada else "0")
        return {"ligada": titulo.automatico(st())}

    @app.get("/api/preferencias/copia")
    def obter_copia() -> dict[str, bool]:
        return {"ligada": hook.copia_ligada(st())}

    @app.put("/api/preferencias/copia")
    def definir_copia(body: RetomarIn) -> dict[str, bool]:
        """Segunda cópia das conversas do Claude na pasta de dados. Desligar não apaga as que já existem."""
        st().definir_preferencia(hook.PREF_COPIA, bool(body.ligada))
        return {"ligada": hook.copia_ligada(st())}

    def _estado_ui() -> dict[str, str]:
        try:
            salvo = json.loads(st().preferencia(PREF_ESTADO_UI) or "{}")
        except ValueError:
            salvo = {}
        if not isinstance(salvo, dict):
            return {}
        return {k: v for k, v in salvo.items() if k in CHAVES_ESTADO_UI and isinstance(v, str)}

    def _compositor_prefs() -> dict[str, Any]:
        try:
            salvo = json.loads(st().preferencia(PREF_COMPOSITOR) or "{}")
        except ValueError:
            salvo = {}
        return compositor.normalizar_prefs(salvo)

    @app.get("/api/preferencias/compositor")
    def obter_compositor() -> dict[str, Any]:
        """Compositor (caixa de mensagem do modo Chat): tecla de envio, fila, altura, snippets e historico."""
        return _compositor_prefs()

    @app.put("/api/preferencias/compositor")
    def definir_compositor(body: CompositorPrefIn) -> dict[str, Any]:
        """Mescla os campos enviados e normaliza (limites de tamanho e quantidade)."""
        dto = compositor.normalizar_prefs({**_compositor_prefs(), **body.valores})
        st().definir_preferencia(PREF_COMPOSITOR, json.dumps(dto, ensure_ascii=False))
        return dto

    @app.get("/api/preferencias/estado-ui")
    def obter_estado_ui() -> dict[str, str]:
        """Projeto selecionado, Bordo (aberto, vista, largura, seções), aba e grupo ativos da janela principal."""
        return _estado_ui()

    @app.put("/api/preferencias/estado-ui")
    def definir_estado_ui(body: EstadoUiIn) -> dict[str, str]:
        """Mescla: valor None apaga a chave. Chaves fora da lista são recusadas (400)."""
        estranhas = [k for k in body.valores if k not in CHAVES_ESTADO_UI]
        if estranhas:
            raise HTTPException(400, M("api.requisicao_invalida", campos=", ".join(estranhas)))
        atual = _estado_ui()
        for k, v in body.valores.items():
            if v is None:
                atual.pop(k, None)
            else:
                atual[k] = str(v)[:ESTADO_UI_MAX]
        st().definir_preferencia(PREF_ESTADO_UI, json.dumps(atual, ensure_ascii=False))
        return atual

    def _restauraveis() -> list[dict[str, Any]]:
        return [t for t in st().terminais_para_restaurar(app.state.execucao, app.state.restauracao_origens)
                if t["tid"] not in app.state.restauracao_adiadas]

    def _descartar_outros_da_partida() -> int:
        """Faixa: Terminais e agentes das origens não são oferecidos nela; decidir a faixa (reabrir ou "Agora
        não") os descarta também, senão voltariam numa partida depois (a execução vazia cai na de antes)."""
        # com a restauração automática nesta partida, Terminais e agentes já foram tratados por ela (e os adiados
        # por pasta ausente precisam sobreviver para a próxima partida)
        if not app.state.origens_partida or app.state.restauracao_origens:
            return 0
        tids = [t["tid"] for t in st().terminais_para_restaurar(app.state.execucao, app.state.origens_partida)
                if (t["modo"] == "shell" or (t.get("cli") or clis.PADRAO) != clis.PADRAO)
                and t["tid"] not in app.state.restauracao_adiadas]
        return st().resolver_terminais(tids, FECHADO_DESCARTADO) if tids else 0

    def _hub_da_linha(t: dict[str, Any]) -> dict[str, Any] | None:
        s = st().sessao(t["session_id"]) if t.get("session_id") else None
        hub_id = (s or {}).get("hub_id") or t.get("hub_id")
        return st().hub(hub_id) if hub_id else None

    def _transcript_da_linha(t: dict[str, Any], hub: dict[str, Any] | None) -> Path | None:
        sid = t.get("session_id")
        if not sid:
            return None
        s = st().sessao(sid)
        caminho = _transcript_de(s) if s else None
        if caminho is None and hub is not None:
            esperado = sessions.caminho_longo(sessions.transcript_esperado(hub["pasta"], sid))
            caminho = esperado if esperado.exists() and not _alheio(esperado, hub["id"]) else None
        return caminho

    def _tipo_da_linha(t: dict[str, Any]) -> str:
        if t["modo"] == "shell":
            return "terminal"
        return "claude" if (t.get("cli") or clis.PADRAO) == clis.PADRAO else "agente"

    def _item_restauracao(t: dict[str, Any], idioma: str) -> dict[str, Any]:
        hub = _hub_da_linha(t)
        tipo = _tipo_da_linha(t)
        titulo = None
        if tipo == "claude":
            caminho = _transcript_da_linha(t, hub)
            if caminho is not None:
                s = st().sessao(t["session_id"])
                titulo = _enriquecer(dict(s or {"session_id": t["session_id"]}), caminho)["titulo"]
        elif tipo == "agente":
            try:
                titulo = launcher.perfil_de(t.get("cli"), st()).nome
            except ValueError:
                titulo = t.get("cli")
        motivo = None
        if hub is None:
            motivo = i18n.t("reabrir.projeto_removido", idioma)
        elif not os.path.isdir(hub["pasta"]):
            motivo = i18n.t("reabrir.pasta_sumiu", idioma, pasta=hub["pasta"])
        gid = t.get("grupo_aba_id")
        return {
            "chave": t["tid"],
            "tipo": tipo,
            "cli": t.get("cli") or clis.PADRAO,
            "session_id": t.get("session_id"),
            "titulo": i18n.no_idioma(titulo, idioma) if titulo is not None else None,
            "hub_id": hub["id"] if hub else None,
            "hub_nome": hub["nome"] if hub else None,
            "ordem": t["ordem"],
            "grupo_aba_id": gid,
            "posicao": t.get("posicao") if gid else None,
            "disponivel": motivo is None,
            "motivo": motivo,
        }

    def _alias_da_pasta(hub: dict[str, Any], pasta: str | None) -> str | None:
        """Workspace: a pasta (alias) em que a aba abriu; fora dele (ou pasta que saiu do workspace) = padrão."""
        if not pasta or not _eh_workspace(hub):
            return None
        alvo = caminhos.chave(os.path.abspath(pasta))
        for p in st().pastas_workspace(hub["id"]):
            if caminhos.chave(os.path.abspath(p["pasta"])) == alvo:
                return p["alias"]
        return None

    def _restaurar_linha(t: dict[str, Any], cols: int, rows: int, idioma: str) -> Any:
        """Traz a aba de volta (agente que não retoma conversa: parada). Levanta HTTPException com o motivo."""
        hub = _hub_da_linha(t)
        if hub is None:
            raise HTTPException(404, M("reabrir.projeto_removido"))
        tipo = _tipo_da_linha(t)
        alias = _alias_da_pasta(hub, t.get("pasta"))
        if tipo == "terminal":
            return _abrir(hub, "shell", None, cols, rows, idioma=idioma, pasta_principal=alias)
        if tipo == "claude":
            sid = t.get("session_id")
            if sid and (_transcript_da_linha(t, hub) is not None or st().sessao_teve_conversa(sid)):
                # conversa real cujo transcript a busca não achou: tenta o resume (o espelho pode trazê-la de
                # volta; se não, o próprio Claude diz na aba) em vez de trocar calado por uma conversa nova
                return _abrir(hub, "resume", sid, cols, rows, idioma=idioma)
            # aba de Claude que nunca recebeu prompt: nada a retomar; abre uma conversa nova no mesmo lugar
            return _abrir(hub, "novo", None, cols, rows, perfil=clis.obter(clis.PADRAO), idioma=idioma,
                          pasta_principal=alias)
        try:
            perfil = launcher.perfil_de(t.get("cli"), st())
        except ValueError as exc:
            raise HTTPException(400, M("restauracao.agente_removido", cli=t.get("cli") or "?")) from exc
        if t.get("session_id") and "resume" in perfil.modos():
            return _abrir(hub, "resume", t["session_id"], cols, rows, perfil=perfil, idioma=idioma)
        return _estacionar(hub, perfil, alias)

    def _marcar_pendente(restam: int) -> None:
        st().definir_preferencia(PREF_RESTAURACAO_PENDENTE, json.dumps(
            {"exec": app.state.execucao, "de": app.state.restauracao_origens if restam else []}
        ))

    @app.get("/api/restauracao")
    def plano_restauracao(request: Request) -> dict[str, Any]:
        """O que a partida vai restaurar: abas pendentes (todas as do tipo), grupos com a marca de destacado,
        a preferência e o estado da interface salvo."""
        idioma = _idioma(request)
        if not _retomar_ligado():
            app.state.restauracao_origens = []  # desligada: esta execução não restaura mais (nem num F5)
        itens = [_item_restauracao(t, idioma) for t in _restauraveis()]
        gids = list(dict.fromkeys(i["grupo_aba_id"] for i in itens if i["grupo_aba_id"]))
        grupos = []
        for gid in gids:
            g = st()._one("SELECT id, nome, layout, ordem FROM grupos_abas WHERE id = ?", (gid,))
            if g is not None:
                grupos.append({**g, "destacado": gid in app.state.destacados_antes})
        return {"ligada": _retomar_ligado(), "itens": itens, "grupos": grupos, "ui": _estado_ui(),
                "lote": app.state.restauracao_lote, "outra_instancia": app.state.outra_instancia}

    @app.post("/api/restauracao/proximos")
    def restaurar_proximos(body: RestaurarIn, request: Request) -> dict[str, Any]:
        """Abre a próxima leva de abas pendentes (na ordem). Erro numa aba vira aviso e não para as outras."""
        idioma = _idioma(request)
        n = max(1, min(int(body.n or app.state.restauracao_lote), RESTAURACAO_LOTE_MAX))
        abertos: list[dict[str, Any]] = []
        avisos: list[dict[str, Any]] = []
        mapa: dict[str, str] = {}
        grupos: dict[int, None] = {}
        with app.state.restauracao_trava:
            leva = _restauraveis()[:n] if _retomar_ligado() else []
            for t in leva:
                item = _item_restauracao(t, idioma)
                if item["hub_id"] is not None and not item["disponivel"]:
                    # pasta ausente agora (disco externo, OneDrive): aviso sem resolver; volta na próxima partida
                    app.state.restauracao_adiadas.add(t["tid"])
                    avisos.append({"chave": t["tid"], "titulo": item["titulo"], "tipo": item["tipo"],
                                   "motivo": i18n.t("projeto.pasta_sumiu", idioma,
                                                    pasta=(_hub_da_linha(t) or {}).get("pasta", ""))})
                    continue
                st().resolver_terminais([t["tid"]], FECHADO_REABERTO)  # antes de abrir: nunca abre duas vezes
                try:
                    term = _restaurar_linha(t, body.cols, body.rows, idioma)
                except HTTPException as exc:
                    avisos.append({"chave": t["tid"], "titulo": item["titulo"], "tipo": item["tipo"],
                                   "motivo": i18n.traduzir(exc.detail, idioma)})
                    continue
                except Exception as exc:  # noqa: BLE001 — uma aba quebrada não derruba a leva
                    avisos.append({"chave": t["tid"], "titulo": item["titulo"], "tipo": item["tipo"],
                                   "motivo": i18n.t("terminal.falha_abrir", idioma, erro=exc)})
                    continue
                gid = t.get("grupo_aba_id")
                if gid and (gid in grupos or st().adotar_grupo_aba(gid, app.state.execucao) is not None):
                    grupos[gid] = None
                    st().vincular_terminal_grupo_aba(term.tid, gid, t.get("posicao"))
                st().herdar_canais_tunel(t["tid"], term.tid)
                mapa[t["tid"]] = term.tid
                abertos.append({"chave": t["tid"], "terminal": _resumo_terminal(term)})
            restam = len(_restauraveis())
            if leva:
                # as adiadas mantêm as origens pendentes: a próxima partida ainda as procura
                _marcar_pendente(restam + len(app.state.restauracao_adiadas))
        if abertos:
            app.state.push.publicar(CUTUCAR)
        return {
            "abertos": abertos,
            "avisos": avisos,
            "mapa": mapa,
            "grupos": [_grupo_aba_dto(st().grupo_aba(g)) for g in grupos],
            "restam": restam,
        }

    # ---- grupos de abas (faixa do topo; não confundir com Tópicos) ---------------

    def _grupo_aba_dto(g: dict[str, Any] | None) -> dict[str, Any]:
        """Grupo de abas para o front: sem `execucao`; com a janela destacada, se houver."""
        if g is None:
            return {}
        g = {k: v for k, v in g.items() if k != "execucao"}
        g["janela_id"] = _janela_do_grupo(g["id"])
        return g

    def _grupo_aba_ou_404(grupo_aba_id: int) -> dict[str, Any]:
        g = st().grupo_aba(grupo_aba_id)
        if g is None or g["execucao"] != app.state.execucao:
            raise HTTPException(404, M("grupo_aba.nao_encontrado"))
        return g

    def _membros(membros: list[MembroGrupoAbaIn] | None) -> list[dict[str, Any]]:
        return [m.model_dump() for m in membros or []]

    @app.get("/api/grupos-abas")
    def listar_grupos_abas() -> dict[str, Any]:
        return {
            "grupos": [_grupo_aba_dto(g) for g in st().listar_grupos_abas(app.state.execucao)],
            "layouts": list(LAYOUTS_GRUPO_ABA),
        }

    @app.post("/api/grupos-abas")
    def criar_grupo_aba(body: GrupoAbaIn, request: Request) -> dict[str, Any]:
        nome = (body.nome or "").strip()
        if not nome:
            n = len(st().listar_grupos_abas(app.state.execucao)) + 1
            nome = i18n.t("grupo_aba.nome_padrao", _idioma(request), n=n)
        try:
            g = st().criar_grupo_aba(app.state.execucao, nome, body.layout, _membros(body.membros))
        except GrupoAbaInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        return _grupo_aba_dto(g)

    @app.put("/api/grupos-abas/ordem")
    def reordenar_grupos_abas(body: OrdemIn) -> dict[str, bool]:
        try:
            st().reordenar_grupos_abas(app.state.execucao, body.ids)
        except GrupoAbaInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        return {"ok": True}

    @app.put("/api/grupos-abas/{grupo_aba_id}")
    def editar_grupo_aba(grupo_aba_id: int, body: GrupoAbaPatch) -> dict[str, Any]:
        """Parcial: só o que veio no corpo muda; null explícito = 400."""
        _grupo_aba_ou_404(grupo_aba_id)
        campos = {k: getattr(body, k) for k in body.model_fields_set}
        try:
            g = st().editar_grupo_aba(grupo_aba_id, **campos)
        except GrupoAbaInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        if "nome" in campos:
            _renomear_janela_do_grupo(grupo_aba_id, g["nome"])
        return _grupo_aba_dto(g)

    @app.put("/api/grupos-abas/{grupo_aba_id}/membros")
    def definir_membros_grupo_aba(grupo_aba_id: int, body: list[MembroGrupoAbaIn]) -> dict[str, Any]:
        _grupo_aba_ou_404(grupo_aba_id)
        try:
            g = st().definir_membros_grupo_aba(grupo_aba_id, _membros(body))
        except GrupoAbaInvalido as exc:
            raise HTTPException(400, i18n.de_excecao(exc)) from exc
        return _grupo_aba_dto(g)

    @app.delete("/api/grupos-abas/{grupo_aba_id}")
    def remover_grupo_aba(grupo_aba_id: int) -> dict[str, bool]:
        """Desagrupa (as abas continuam abertas); se o grupo estava destacado, a janela fecha."""
        _grupo_aba_ou_404(grupo_aba_id)
        jid = _janela_do_grupo(grupo_aba_id)
        if jid:
            _fechar_janela(jid, fechar_nativa=True)
        st().remover_grupo_aba(grupo_aba_id)
        return {"ok": True}

    # ---- janelas destacadas (snap-out) ------------------------------------------

    def _janela_do_grupo(grupo_aba_id: int) -> str | None:
        with app.state.janelas_trava:
            for j in app.state.janelas.values():
                if j["grupo_aba_id"] == grupo_aba_id:
                    return j["id"]
        return None

    def _janela_da_aba(tid: str) -> str | None:
        with app.state.janelas_trava:
            for j in app.state.janelas.values():
                if j["tid"] == tid:
                    return j["id"]
        return None

    def _renomear_janela_do_grupo(grupo_aba_id: int, nome: str) -> None:
        jid = _janela_do_grupo(grupo_aba_id)
        if not jid:
            return
        titulo_novo = i18n.t("janela.titulo_grupo", i18n.PADRAO, produto=config.NOME_PRODUTO, nome=nome)
        with app.state.janelas_trava:
            if jid in app.state.janelas:
                app.state.janelas[jid]["titulo"] = titulo_novo
            handle = app.state.janelas_handles.get(jid)
        renomear = getattr(handle, "renomear", None)
        if callable(renomear):
            try:
                renomear(titulo_novo)
            except Exception:  # noqa: BLE001 — título é cosmético
                pass

    def _fechar_janela(janela_id: str, fechar_nativa: bool = False) -> dict[str, Any] | None:
        """Tira a janela do registro e devolve o grupo à principal (destacado = 0).

        Idempotente: o evento `closed` da janela nativa chega depois do "trazer de volta"."""
        with app.state.janelas_trava:
            j = app.state.janelas.pop(janela_id, None)
            handle = app.state.janelas_handles.pop(janela_id, None)
            adiado = app.state.janelas_fechando.pop(janela_id, None)
            app.state.janelas_presenca.pop(janela_id, None)
        if adiado is not None:
            adiado.cancel()
        if j is None:
            return None
        if j["grupo_aba_id"] is not None and not getattr(app.state, "encerrando", False):
            try:
                st().editar_grupo_aba(j["grupo_aba_id"], destacado=False)
            except NaoEncontrado:
                pass
        fechar = getattr(handle, "fechar", None)
        if fechar_nativa and callable(fechar):
            try:
                fechar()
            except Exception:  # noqa: BLE001 — já pode estar fechada
                pass
        return j

    @app.get("/api/janelas")
    def listar_janelas() -> dict[str, Any]:
        with app.state.janelas_trava:
            janelas = [dict(j) for j in app.state.janelas.values()]
        return {"janelas": janelas, "nativo": app.state.abrir_janela is not None}

    def _codigo_de_entrada() -> str:
        """No navegador o endereço fica no histórico: em vez da chave, leva um código que vale uma vez, por 10 minutos."""
        with app.state.entradas_trava:
            agora_s = time.monotonic()
            for velho in [c for c, ate in app.state.entradas.items() if ate < agora_s]:
                app.state.entradas.pop(velho, None)
            codigo = secrets.token_urlsafe(24)
            app.state.entradas[codigo] = agora_s + 600
            return codigo

    app.state.entradas, app.state.entradas_trava = {}, threading.Lock()
    app.state.codigo_de_entrada = _codigo_de_entrada

    def _url_da_janela(request: Request, modo: str, consulta: dict[str, Any]) -> str:
        chave = {"token": app.state.token} if modo == "nativo" else {"entrada": _codigo_de_entrada()}  # a janela nativa não tem histórico
        return str(request.base_url).rstrip("/") + "/?" + urlencode({**chave, **consulta})

    @app.post("/api/janelas")
    def abrir_janela(body: JanelaIn, request: Request) -> dict[str, Any]:
        """Destaca um grupo de abas (ou uma aba solta) numa janela nova.

        Com janela nativa: abre e responde {"modo": "nativo", ...}. Sem (modo navegador,
        testes): responde {"modo": "navegador", "url": ...} e o front faz window.open.
        Grupo/aba já destacado: devolve a mesma janela (`ja_aberta: true`) e tenta focá-la.
        """
        idioma = _idioma(request)
        if (body.grupo_aba_id is None) == (not body.tid):
            raise HTTPException(400, M("janela.alvo"))
        if body.grupo_aba_id is not None:
            g = _grupo_aba_ou_404(body.grupo_aba_id)
            existente = _janela_do_grupo(g["id"])
            titulo_janela = i18n.t("janela.titulo_grupo", idioma, produto=config.NOME_PRODUTO, nome=g["nome"])
            consulta = {"grupo": g["id"]}
        else:
            term = app.state.terminais.obter(body.tid or "")
            if term is None:
                raise HTTPException(404, M("aba.nao_encontrada"))
            existente = _janela_da_aba(term.tid)
            titulo_janela = i18n.t("janela.titulo_aba", idioma, produto=config.NOME_PRODUTO,
                                   nome=i18n.no_idioma(term.titulo, idioma))
            consulta = {"aba": term.tid}
        modo = "nativo" if app.state.abrir_janela is not None else "navegador"
        if existente:
            with app.state.janelas_trava:
                j = dict(app.state.janelas.get(existente) or {})
                handle = app.state.janelas_handles.get(existente)
            focar = getattr(handle, "focar", None)
            if callable(focar):
                try:
                    focar()
                except Exception:  # noqa: BLE001
                    pass
            if j:
                if modo == "navegador":  # o código do endereço anterior já foi usado
                    j["url"] = _url_da_janela(request, modo, {"janela": j["id"], **consulta})
                return {"modo": modo, "url": j["url"], "janela": j, "ja_aberta": True}

        janela_id = uuid.uuid4().hex[:12]
        url = _url_da_janela(request, modo, {"janela": janela_id, **consulta})
        j = {
            "id": janela_id,
            "grupo_aba_id": body.grupo_aba_id,
            "tid": None if body.grupo_aba_id is not None else body.tid,
            "titulo": titulo_janela,
            "url": url,
            "modo": modo,
            "aberta_em": agora(),
        }
        with app.state.janelas_trava:
            app.state.janelas[janela_id] = j
        if body.grupo_aba_id is not None:
            st().editar_grupo_aba(body.grupo_aba_id, destacado=True)
        if app.state.abrir_janela is not None:
            try:
                handle = app.state.abrir_janela(
                    titulo=titulo_janela, url=url, ao_fechar=lambda: _fechar_janela(janela_id)
                )
            except Exception as exc:  # noqa: BLE001
                _fechar_janela(janela_id)
                raise HTTPException(500, M("janela.falha_abrir", erro=exc)) from exc
            if handle is None:  # create_window cancelado (pywebview devolve None)
                _fechar_janela(janela_id)
                raise HTTPException(500, M("janela.falha_abrir", erro="None"))
            with app.state.janelas_trava:
                if janela_id in app.state.janelas:
                    app.state.janelas_handles[janela_id] = handle
        return {"modo": modo, "url": url, "janela": dict(j), "ja_aberta": False}

    def _janela_que_hospeda(tid: str) -> str | None:
        """A janela destacada onde a aba está (solta ou pelo grupo dela); None = a principal."""
        jid = _janela_da_aba(tid)
        if jid:
            return jid
        for g in st().listar_grupos_abas(app.state.execucao):
            if g.get("destacado") and any(m["tid"] == tid for m in g.get("membros") or []):
                return _janela_do_grupo(g["id"])
        return None

    @app.post("/api/protocolo/focar")
    def focar_pelo_protocolo(body: FocarProtocoloIn) -> dict[str, Any]:
        """Clique no toast (cais://aba/<tid>, handler co/protocolo.py): foca a janela que hospeda a aba e o
        push {tipo: "ativar_aba", tid, janela} manda essa janela ativá-la (janela ausente = a principal).
        Aba que não existe mais: só a principal vem para a frente."""
        if not protocolo.tid_valido(body.tid):
            raise HTTPException(400, M("aba.nao_encontrada"))
        term = app.state.terminais.obter(body.tid)
        jid = _janela_que_hospeda(body.tid) if term is not None else None
        focar = None
        if jid:
            with app.state.janelas_trava:
                focar = getattr(app.state.janelas_handles.get(jid), "focar", None)
        if not callable(focar):
            focar = app.state.focar_principal
        focou = False
        if callable(focar):
            try:
                focar()
                focou = True
            except Exception:  # noqa: BLE001 — janela fechando: o push ainda ativa a aba
                pass
        if term is None:
            return {"ok": False, "motivo": "aba_nao_encontrada", "focou": focou}
        app.state.push.publicar("ativar_aba", body.tid, janela=jid)
        return {"ok": True, "janela": jid, "focou": focou}

    @app.delete("/api/janelas/{janela_id}")
    def trazer_de_volta(janela_id: str) -> dict[str, Any]:
        """"Trazer de volta": fecha a janela destacada (nativa) e devolve o grupo à principal."""
        j = _fechar_janela(janela_id, fechar_nativa=True)
        if j is None:
            raise HTTPException(404, M("janela.nao_encontrada"))
        return {"ok": True, "janela": j}

    def _cancelar_fechamento(janela_id: str) -> bool:
        with app.state.janelas_trava:
            tm = app.state.janelas_fechando.pop(janela_id, None)
        if tm is not None:
            tm.cancel()
        return tm is not None

    def _fechar_janela_adiada(janela_id: str, tm_esperado: threading.Timer) -> None:
        """Fim da carência: ninguém se apresentou (a janela fechou de verdade). Roda na thread do Timer."""
        try:
            with app.state.janelas_trava:
                if app.state.janelas_fechando.get(janela_id) is not tm_esperado:
                    return  # a janela se apresentou (F5) ou já foi fechada por outro caminho
                app.state.janelas_fechando.pop(janela_id, None)
            if _fechar_janela(janela_id) is not None:
                app.state.push.publicar("janela_fechada", None)
        except Exception:  # noqa: BLE001 — o fechamento adiado nunca derruba nada
            hook._log_excecao()
        finally:
            try:
                st().liberar_thread()
            except Exception:  # noqa: BLE001
                pass

    @app.post("/api/janelas/{janela_id}/fechada")
    def janela_fechada(janela_id: str) -> dict[str, bool]:
        """Aviso da própria janela ao sair da página (pagehide + sendBeacon com ?token=); idempotente.

        O pagehide também vem no F5: com carência (janela_graca_s > 0) o grupo só volta para a principal se a
        página não se apresentar de novo nesse prazo. Janela nativa fechada de verdade não depende disto
        (o evento `closed` do pywebview fecha na hora)."""
        graca = float(app.state.janela_graca_s or 0)
        with app.state.janelas_trava:
            conhecida = janela_id in app.state.janelas
            visto = app.state.janelas_presenca.get(janela_id)
        if not conhecida:
            return {"ok": True}
        folga = float(app.state.janela_presenca_folga_s or 0)
        if graca > 0 and visto is not None and time.monotonic() - visto < folga:
            return {"ok": True}  # beacon do F5 chegou depois da página nova se apresentar: a janela está viva
        if graca <= 0:
            _cancelar_fechamento(janela_id)
            _fechar_janela(janela_id)
            return {"ok": True}
        tm = threading.Timer(graca, lambda: _fechar_janela_adiada(janela_id, tm))
        tm.daemon = True
        with app.state.janelas_trava:
            velho = app.state.janelas_fechando.pop(janela_id, None)
            app.state.janelas_fechando[janela_id] = tm
        if velho is not None:
            velho.cancel()
        tm.start()
        return {"ok": True}

    @app.post("/api/janelas/{janela_id}/presente")
    def janela_presente(janela_id: str) -> dict[str, Any]:
        """A janela destacada (re)carregou: cancela o fechamento adiado do pagehide (F5) e devolve a janela.

        404 = a janela já não existe (o grupo voltou para a principal): a página mostra "voltou" e fecha."""
        _cancelar_fechamento(janela_id)
        with app.state.janelas_trava:
            j = app.state.janelas.get(janela_id)
            j = dict(j) if j is not None else None
            if j is not None:
                app.state.janelas_presenca[janela_id] = time.monotonic()
        if j is None:
            raise HTTPException(404, M("janela.nao_encontrada"))
        return {"ok": True, "janela": j}

    # ---- anexos do terminal (arquivo/imagem → caminho no prompt) --------------

    def _hub_do_terminal(tid: str) -> str | None:
        term = app.state.terminais.obter(tid)
        if term is None:
            raise HTTPException(404, M("terminal.nao_encontrado"))
        hub = st().hub(term.hub_id) if term.hub_id else None
        return hub["nome"] if hub else None

    def _resposta_anexos(tid: str, r: dict[str, Any], idioma: str) -> dict[str, Any]:
        for a in r["arquivos"]:
            if a["tipo"] in ("arquivo", "imagem"):
                app.state.pdfs_gerados.add(caminhos.chave(a["caminho"]))  # "Mostrar na pasta"
        term = app.state.terminais.obter(tid)
        if term is not None and r["arquivos"]:
            # registro por aba e por conversa: o Bordo lista, mostra a miniatura e cola de novo
            shell = term.lancamento.modo == "shell"
            if not shell:
                _sincronizar_sessao(term)
            try:
                st().registrar_anexos(tid, None if shell else term.lancamento.session_id, term.hub_id,
                                      [a for a in r["arquivos"] if a.get("tipo") != "pasta"])
            except Exception:  # noqa: BLE001 — o registro é acessório: o anexo já foi colado
                pass
        avisos = [i18n.traduzir(a, idioma) for a in r.get("avisos") or []]  # co/anexos.py escreve em pt-BR
        return {**r, "avisos": avisos, "ok": bool(r["arquivos"]), "texto": anexos.texto_para_o_prompt(r["arquivos"])}

    @app.post("/api/terminais/{tid}/anexos/area-de-transferencia")
    def anexar_da_area_de_transferencia(tid: str, request: Request) -> dict[str, Any]:
        """Ctrl+V com arquivos copiados no Explorer (cópias) ou com imagem (PNG) → caminhos para o prompt."""
        hub_nome = _hub_do_terminal(tid)
        try:
            return _resposta_anexos(tid, anexos.da_area_de_transferencia(hub_nome), _idioma(request))
        except OSError as exc:
            raise HTTPException(500, M("anexo.falha_salvar", erro=i18n.de_excecao(exc))) from exc

    @app.post("/api/terminais/{tid}/anexos")
    async def anexar_arquivo(tid: str, request: Request, nome: str = "arquivo") -> dict[str, Any]:
        """Arquivo solto na aba: os bytes vêm no corpo (o navegador não dá o caminho de origem)."""
        hub_nome = _hub_do_terminal(tid)
        dados = bytearray()
        async for parte in request.stream():  # conta enquanto chega: acima do limite, para antes de encher a memória
            dados += parte
            if len(dados) > anexos.MAX_BYTES:
                raise HTTPException(413, M("anexo.grande_demais", nome=nome, mb=anexos.MAX_BYTES // (1024 * 1024)))
        try:
            r = await asyncio.to_thread(anexos.salvar_bytes, nome, bytes(dados), hub_nome)
        except (OSError, ValueError) as exc:
            raise HTTPException(500, M("anexo.falha_salvar_nome", nome=nome, erro=i18n.de_excecao(exc))) from exc
        return _resposta_anexos(tid, r, _idioma(request))

    @app.delete("/api/terminais/{tid}")
    def fechar_terminal(tid: str) -> dict[str, bool]:
        st().fechar_terminal(tid)  # fechado pelo usuário: não volta na oferta de reabrir
        app.state.fila.esquecer_aba(tid)
        app.state.bots.esquecer_aba(tid)
        jid = _janela_da_aba(tid)
        if jid:  # aba destacada sozinha: a janela dela não tem mais o que mostrar
            _fechar_janela(jid, fechar_nativa=True)
        app.state.terminais.fechar(tid)
        app.state.perfis.pop(tid, None)
        app.state.tunel_bloqueios.pop(tid, None)
        app.state.pendentes.liberar_aba(tid, "aba_fechada")
        launcher.remover_config_tunel(tid)
        with app.state.marcas_trava:
            app.state.marcas.pop(tid, None)
        app.state.push.publicar("aba_fechada", tid)
        return {"ok": True}

    @app.websocket("/ws/terminais/{tid}")
    async def ws_terminal(ws: WebSocket, tid: str):
        enviado = ws.query_params.get("token") or ""
        origem = ws.headers.get("origin") or ""
        host = ws.headers.get("host") or ""
        if not chaves.igual(enviado, app.state.token) or not _host_local(host) or (origem and origem != f"http://{host}"):
            await ws.close(code=4401)
            return
        term = app.state.terminais.obter(tid)
        if not term:
            await ws.close(code=4404)
            return
        await ws.accept()
        loop = asyncio.get_running_loop()
        fila: asyncio.Queue = asyncio.Queue()
        cb = ponte_async(loop, fila)
        historico = sem_consultas(term.assinar(cb))  # replay sem consultas DA/DSR (o xterm responderia de novo)
        if historico:
            await ws.send_text(historico)
        if term.encerrado:
            fila.put_nowait(None)

        async def enviar():
            while True:
                dado = await fila.get()
                if dado is None:
                    break
                # agrupa o que já chegou para não mandar 1 frame por byte
                partes = [dado]
                while not fila.empty():
                    prox = fila.get_nowait()
                    if prox is None:
                        fila.put_nowait(None)
                        break
                    partes.append(prox)
                await ws.send_text("".join(partes))

        tarefa = asyncio.create_task(enviar())
        try:
            while True:
                msg = await ws.receive_text()
                try:
                    m = json.loads(msg)
                except ValueError:
                    continue
                if m.get("t") == "i":
                    d = m.get("d", "")
                    # a entrega automática do túnel não atropela o rascunho: tempo da última tecla e caixa suja
                    respondida = getattr(term, "permissao_respondida", None)
                    term.rascunho = rascunho_da_tecla(term, d)
                    if getattr(term, "permissao_respondida", None) != respondida:
                        # só uma dica para as janelas ressincronizarem já (o AGUARDA de permission_prompt sai sem
                        # esperar o poll); numa pergunta ou no Esc o estado pode não mudar — custa um sync a mais
                        app.state.push.publicar("permissao", tid)
                    if _RESPOSTAS_TERMINAL.sub("", d):
                        term.ultima_digitacao = time.time()
                        if tecla_de_resposta(d) == "fecha" or d in ("\x1b", "\x03"):
                            # tecla que responde o menu (no TUI ou mandada pelo chat): o diálogo fechou; os
                            # cartões somem e o hook que segurava solta com {}. Seta/Tab só navegam: nada muda.
                            app.state.pendentes.liberar_aba(tid, "tecla")
                    term.escrever(d)
                elif m.get("t") == "r":
                    term.redimensionar(int(m.get("c", 0)), int(m.get("r", 0)))
        except WebSocketDisconnect:
            pass
        finally:
            term.desassinar(cb)
            tarefa.cancel()

    @app.websocket("/ws/chat/{tid}")
    async def ws_chat(ws: WebSocket, tid: str):
        """O modo Chat da aba: a conversa em itens incrementais + os pedidos de permissão. Token por ?token=.

        Servidor → cliente (JSON por frame):
          {"t":"inicio", session_id, itens, inicio}  janela dos últimos turnos (abriu, sessão mudou: fork,
                                                    /clear — ou o arquivo foi reescrito); `inicio` = byte para
                                                    GET /api/terminais/{tid}/chat?antes_de= ("carregar anteriores")
          {"t":"itens", itens}                       novos itens / remendos (resultado de ferramenta, subagente)
          {"t":"pedidos", itens}                     pedidos de permissão/pergunta abertos da aba
          {"t":"hook", evento}                       UserPromptSubmit/Stop/…: o front ajusta o indicador
          {"t":"tarefas", itens, removidos, todos?}  rodapé: workflows e subagentes que mudaram (co/chat_tarefas.py);
                                                    a conversa de um deles vem de GET /api/terminais/{tid}/chat/agente/{id}
        A cauda lê o transcript a cada chat_tick_s (0,1 s por 2,5 s depois de um hook: o Stop chega antes da
        linha). Enquanto houver ao menos um chat aberto na aba, o hook PermissionRequest segura a decisão."""
        enviado = ws.query_params.get("token") or ""
        origem = ws.headers.get("origin") or ""
        host = ws.headers.get("host") or ""
        if not chaves.igual(enviado, app.state.token) or not _host_local(host) or (origem and origem != f"http://{host}"):
            await ws.close(code=4401)
            return
        term = app.state.terminais.obter(tid)
        if not term:
            await ws.close(code=4404)
            return
        await ws.accept()
        barramento = app.state.push_chat
        sub = barramento.assinar()
        vistas = app.state.chat_vistas
        vistas[tid] = vistas.get(tid, 0) + 1
        pend = app.state.pendentes
        leitor = asyncio.create_task(ws.receive())
        ass: dict[str, str] = {}  # tool_use_id → assinatura (fecha o pedido quando o resultado chega)

        async def enviar(obj: dict[str, Any]) -> None:
            await ws.send_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))

        def lembrar(itens: list[dict[str, Any]]) -> None:
            fechar = []
            for it in itens:
                if it.get("k") == "ferramenta" and it.get("ass"):
                    ass[it["id"]] = it["ass"]
                elif it.get("k") == "resultado" and it.get("id") in ass:
                    fechar.append(ass.pop(it["id"]))
            if len(ass) > 4000:
                ass.clear()
            for a in fechar:
                pend.fechar_por_assinatura(tid, a)

        def desconectou() -> bool:
            nonlocal leitor
            if not leitor.done():
                return False
            try:
                msg = leitor.result()
            except BaseException:  # noqa: BLE001
                return True
            if msg.get("type") == "websocket.disconnect":
                return True
            leitor = asyncio.create_task(ws.receive())  # o cliente não fala; se falar, ignora
            return False

        sid: str | None = None
        caminho: Path | None = None
        cauda: chat.Cauda | None = None
        tarefas: chat_tarefas.Tarefas | None = None  # rodapé de workflows/subagentes (co/chat_tarefas.py)

        async def abrir_janela() -> chat.Cauda:
            nonlocal tarefas
            j = await asyncio.to_thread(chat.janela, caminho, None, int(app.state.chat_turnos))
            c = chat.Cauda(caminho, j["fim"])
            subs = await asyncio.to_thread(c.ler_subagentes, True)
            ass.clear()
            lembrar(j["itens"])
            await enviar({"t": "inicio", "session_id": sid, "itens": j["itens"] + subs, "inicio": j["inicio"]})
            tarefas = chat_tarefas.Tarefas(caminho)
            tarefas.notar(j["itens"])
            quadro = await asyncio.to_thread(tarefas.quadro, True)
            if quadro["itens"]:  # "inicio" já zera o rodapé no front: quadro vazio não precisa ir
                await enviar(quadro)
            return c

        try:
            await enviar({"t": "pedidos", "itens": pend.abertos(tid)})
            proxima_sessao = 0.0
            rapido_ate = 0.0
            while not desconectou():
                if time.monotonic() >= proxima_sessao:
                    proxima_sessao = time.monotonic() + 1.0
                    if app.state.terminais.obter(tid) is None:
                        break
                    novo = await asyncio.to_thread(_chat_fonte, term)
                    if novo != (sid, caminho):
                        sid, caminho = novo
                        cauda = None
                        tarefas = None
                        if caminho is None:
                            await enviar({"t": "inicio", "session_id": sid, "itens": [], "inicio": 0, "vazio": True})
                        else:
                            cauda = await abrir_janela()
                if cauda is not None:
                    itens, reinicio = await asyncio.to_thread(cauda.ler)
                    if reinicio:
                        cauda = await abrir_janela()
                    else:
                        itens += await asyncio.to_thread(cauda.ler_subagentes)
                        if itens:
                            lembrar(itens)
                            await enviar({"t": "itens", "itens": itens})
                        if tarefas is not None:
                            tarefas.notar(itens)
                            quadro = await asyncio.to_thread(tarefas.quadro)  # só o que mudou (≤ 1 varredura/s)
                            if quadro:
                                await enviar(quadro)
                espera = 0.1 if time.monotonic() < rapido_ate else float(app.state.chat_tick_s)
                item = await sub.proximo(espera)
                while item is not None:
                    if item.get("tipo") == push.RESSINCRONIZAR or (item.get("tid") == tid and item.get("tipo") == "pedidos"):
                        await enviar({"t": "pedidos", "itens": pend.abertos(tid)})
                    elif item.get("tid") == tid and item.get("tipo") == "hook":
                        rapido_ate = time.monotonic() + 2.5
                        proxima_sessao = 0.0  # SessionStart (fork, /clear) vem pelo exec: confere já
                        await enviar({"t": "hook", "evento": item.get("evento")})
                    try:
                        item = sub.fila.get_nowait()
                    except asyncio.QueueEmpty:
                        item = None
        except Exception:  # noqa: BLE001 (o cliente saiu no meio do envio)
            pass
        finally:
            leitor.cancel()
            barramento.cancelar(sub)
            n = vistas.get(tid, 1) - 1
            if n <= 0:
                vistas.pop(tid, None)
                pend.soltar_aba(tid, "sem_chat")
            else:
                vistas[tid] = n
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass

    # ---- OpenBot (co/openbot.py): rotas /api/openbot/*, /api/preferencias/openbot e /ws/openbot ----
    openbot.registrar(app, st)

    # ---- Ferramental do Cais para agentes externos (co/ferramental.py, co/membros.py, co/cais_mcp.py):
    #      /api/membro/* (token de membro) e /api/membros/* + /api/preferencias/membros-kit (token principal) ----
    ganchos = ferramental.Ganchos(
        tun=_tun, resumo_terminal=_resumo_terminal, pares_de=_pares_de, ler_de=_ler_de,
        distribuir=_distribuir_mensagem, rotulo_aba=_rotulo_aba, chat_fonte=_chat_fonte, transcript_de=_transcript_de, pode_digitar=_pode_digitar,
        escrever_no_terminal=_escrever_no_terminal, perfil_do_terminal=_perfil_do_terminal, abrir=_abrir,
        hub_ou_404=_hub_ou_404, eh_workspace=_eh_workspace, pasta_por_alias=_pasta_por_alias,
        bordo_da_aba=bordo_da_aba, idioma_do_app=_idioma_do_app, idioma=_idioma,
    )
    bots_mod.registrar(app, st, ganchos)
    ferramental.registrar(app, st, ganchos)
    distribuir.registrar(app, st, ganchos, fila_mod.registrar(app, st, ganchos))
    torre.registrar(app, st, ganchos, torre.Fontes(
        aba_do_agente=_aba_do_agente, buscar=buscar, localizar=_localizar_conversa, exigir_token=TOKEN_HEADER,
        conversa_desta_aba=_conversa_desta_aba, enviar_tunel=_enviar_de_aba_para_aba, idioma_do_app=_idioma_do_app,
    ))

    # ---- estáticos --------------------------------------------------------

    @app.get("/")
    def index(entrada: str | None = None) -> Any:
        arquivo, cabecalho = config.STATIC / "index.html", {"Cache-Control": "no-store"}
        if entrada:
            with app.state.entradas_trava:
                ate = app.state.entradas.pop(entrada, 0)
            if ate >= time.monotonic():
                html = arquivo.read_text(encoding="utf-8")
                return HTMLResponse(html.replace("<head>", f'<head>\n<meta name="co-chave" content="{app.state.token}">', 1), headers=cabecalho)
        return FileResponse(arquivo, headers=cabecalho)

    app.mount("/static", StaticFiles(directory=config.STATIC), name="static")

    return app
