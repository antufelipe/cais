"""SQLite do app: hubs (Projetos), grupos (Tópicos), sessões, eventos do hook, checkpoints,
terminais abertos (para reabrir após reinício), CLIs personalizados, preferências e o
índice da busca (co/busca.py)."""

from __future__ import annotations

import json
import re
import os
import sqlite3
import threading
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import busca, caminhos, config, privado
from . import i18n
from .i18n import M, Mensagem

SCHEMA = """
CREATE TABLE IF NOT EXISTS hubs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    nome          TEXT NOT NULL UNIQUE,
    pasta         TEXT NOT NULL,
    criado_em     TEXT NOT NULL,
    ultimo_acesso TEXT
);
CREATE TABLE IF NOT EXISTS sessoes (
    session_id       TEXT PRIMARY KEY,
    hub_id           INTEGER REFERENCES hubs(id) ON DELETE SET NULL,
    nome             TEXT,
    titulo           TEXT,
    origem           TEXT NOT NULL DEFAULT 'novo',
    pai_session_id   TEXT,
    transcript_path  TEXT,
    espelho_path     TEXT,
    iniciada_em      TEXT NOT NULL,
    encerrada_em     TEXT,
    motivo_fim       TEXT,
    ultimo_evento_em TEXT,
    grupo_id         INTEGER REFERENCES grupos(id) ON DELETE SET NULL,
    arquivada        INTEGER NOT NULL DEFAULT 0,
    ordem_grupo      INTEGER NOT NULL DEFAULT 0,
    titulo_manual    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS grupos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    hub_id    INTEGER REFERENCES hubs(id) ON DELETE CASCADE,
    nome      TEXT NOT NULL,
    cor       TEXT,
    ordem     INTEGER NOT NULL DEFAULT 0,
    recolhido INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL,
    UNIQUE (hub_id, nome)
);
CREATE TABLE IF NOT EXISTS eventos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT NOT NULL,
    tipo         TEXT NOT NULL,
    ts           TEXT NOT NULL,
    payload_json TEXT,
    tid          TEXT
);
CREATE TABLE IF NOT EXISTS checkpoints (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL,
    turno         INTEGER NOT NULL,
    ts            TEXT NOT NULL,
    linhas        INTEGER NOT NULL,
    bytes         INTEGER NOT NULL,
    sha256        TEXT NOT NULL,
    prompt_resumo TEXT
);
CREATE TABLE IF NOT EXISTS terminais_abertos (
    tid         TEXT PRIMARY KEY,
    execucao    TEXT NOT NULL,
    hub_id      INTEGER,
    modo        TEXT NOT NULL,
    session_id  TEXT,
    alvo        TEXT,
    ordem       INTEGER NOT NULL DEFAULT 0,
    aberto_em   TEXT NOT NULL,
    fechado_em  TEXT,
    fechado_por TEXT
);
CREATE TABLE IF NOT EXISTS esteira_repos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    repo      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    nome      TEXT,
    oculto    INTEGER NOT NULL DEFAULT 0,
    ordem     INTEGER,
    manual    INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS titulo_pedidos (
    session_id TEXT PRIMARY KEY,
    pedido_em  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS clis_personalizados (
    id        INTEGER PRIMARY KEY,
    nome      TEXT NOT NULL,
    comando   TEXT NOT NULL,
    processos TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS grupos_abas (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    nome      TEXT NOT NULL,
    layout    TEXT NOT NULL DEFAULT '1',
    ordem     INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL,
    destacado INTEGER NOT NULL DEFAULT 0,
    execucao  TEXT
);
CREATE TABLE IF NOT EXISTS preferencias (
    chave TEXT PRIMARY KEY,
    valor TEXT
);
CREATE TABLE IF NOT EXISTS workspace_pastas (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    hub_id    INTEGER NOT NULL REFERENCES hubs(id) ON DELETE CASCADE,
    alias     TEXT NOT NULL,
    pasta     TEXT NOT NULL,
    ordem     INTEGER NOT NULL DEFAULT 0,
    principal INTEGER NOT NULL DEFAULT 0,
    cor       TEXT,
    UNIQUE (hub_id, alias)
);
CREATE TABLE IF NOT EXISTS subagentes (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    tid           TEXT,
    session_id    TEXT NOT NULL,
    tool_use_id   TEXT,
    subagent_type TEXT NOT NULL,
    descricao     TEXT,
    inicio        TEXT NOT NULL,
    fim           TEXT,
    motivo_fim    TEXT
);
CREATE TABLE IF NOT EXISTS tunel_canais (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    nome         TEXT NOT NULL,
    cor          TEXT NOT NULL,
    origem       TEXT NOT NULL DEFAULT 'manual',
    grupo_aba_id INTEGER,
    criado_em    TEXT NOT NULL,
    pausado      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tunel_membros (
    canal_id INTEGER NOT NULL REFERENCES tunel_canais(id) ON DELETE CASCADE,
    tid      TEXT NOT NULL,
    PRIMARY KEY (canal_id, tid)
);
CREATE TABLE IF NOT EXISTS tunel_mensagens (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    canal_id    INTEGER NOT NULL,
    de_tid      TEXT NOT NULL,
    para_tid    TEXT,
    texto       TEXT NOT NULL,
    criada_em   TEXT NOT NULL,
    entregue_em TEXT,
    lida_em     TEXT,
    saltos      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tunel_entregas (
    mensagem_id INTEGER NOT NULL,
    tid         TEXT NOT NULL,
    entregue_em TEXT,
    lida_em     TEXT,
    PRIMARY KEY (mensagem_id, tid)
);
CREATE TABLE IF NOT EXISTS anexos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    tid        TEXT,
    session_id TEXT,
    hub_id     INTEGER,
    caminho    TEXT NOT NULL,
    nome       TEXT,
    tipo       TEXT,
    bytes      INTEGER,
    criado_em  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS membros_externos (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    agente_id         TEXT NOT NULL UNIQUE,
    nome              TEXT NOT NULL,
    par               TEXT NOT NULL UNIQUE,
    token_hash        TEXT,
    nivel             TEXT NOT NULL DEFAULT 'leitura',
    projetos_leitura  TEXT,
    projetos_controle TEXT NOT NULL DEFAULT '[]',
    responder_pedidos INTEGER NOT NULL DEFAULT 0,
    criado_em         TEXT NOT NULL,
    kit_em            TEXT,
    skill_em          TEXT,
    revogado_em       TEXT,
    orfao             INTEGER NOT NULL DEFAULT 0,
    aviso             TEXT,
    estrutura_em      TEXT,
    ultimo_uso_em     TEXT
);
CREATE TABLE IF NOT EXISTS membros_atividade (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    membro_id  INTEGER NOT NULL,
    ts         TEXT NOT NULL,
    ferramenta TEXT NOT NULL,
    tid        TEXT,
    ok         INTEGER NOT NULL DEFAULT 1,
    detalhe    TEXT,
    escrita    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS fila_mensagens (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    tid        TEXT NOT NULL,
    session_id TEXT,
    texto      TEXT NOT NULL,
    criada_em  TEXT NOT NULL,
    situacao   TEXT NOT NULL DEFAULT 'espera',
    motivo     TEXT,
    de         TEXT,
    validade   TEXT,
    chave      TEXT,
    presa      INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS bot_chamados (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    tid        TEXT NOT NULL,
    session_id TEXT,
    agente_id  TEXT NOT NULL,
    nome       TEXT NOT NULL,
    origem     TEXT NOT NULL,
    texto      TEXT NOT NULL,
    situacao   TEXT NOT NULL,
    entrega    TEXT,
    resposta   TEXT,
    criado_em  TEXT NOT NULL,
    fim_em     TEXT
);
CREATE TABLE IF NOT EXISTS bot_vigias (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    membro_id INTEGER NOT NULL,
    eventos   TEXT NOT NULL,
    hub_id    INTEGER,
    tid       TEXT,
    criado_em TEXT NOT NULL,
    ate       TEXT NOT NULL,
    avisos    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS assuntos (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    hub_id        INTEGER,
    tid           TEXT,
    session_id    TEXT NOT NULL,
    origem        TEXT NOT NULL DEFAULT 'cais',
    slug          TEXT NOT NULL,
    titulo        TEXT NOT NULL,
    fechado       INTEGER NOT NULL DEFAULT 0,
    pergunta      TEXT,
    opcoes        TEXT NOT NULL DEFAULT '[]',
    espera        TEXT,
    proximo       TEXT,
    resumo        TEXT,
    achados       TEXT NOT NULL DEFAULT '[]',
    criado_em     TEXT NOT NULL,
    atualizado_em TEXT NOT NULL,
    fechado_em    TEXT,
    UNIQUE (session_id, slug)
);
CREATE INDEX IF NOT EXISTS ix_fila_tid ON fila_mensagens(tid);
-- o que já saiu de cada lista distribuída (co/distribuir.py). Sem o texto: `lista` é um resumo SHA-256 dela
CREATE TABLE IF NOT EXISTS distribuicoes (
    lista      TEXT NOT NULL,
    n          INTEGER NOT NULL,      -- posição do item na lista
    chave      TEXT NOT NULL,         -- a mensagem que vale para esta linha
    tid        TEXT NOT NULL,
    session_id TEXT,
    situacao   TEXT,                  -- como acabou; NULL = ver fila_mensagens
    criada_em  TEXT NOT NULL,
    PRIMARY KEY (lista, n)
);
CREATE INDEX IF NOT EXISTS ix_distribuicoes_chave ON distribuicoes(chave);
CREATE INDEX IF NOT EXISTS ix_bot_chamados_tid ON bot_chamados(tid, id);
CREATE INDEX IF NOT EXISTS ix_assuntos_hub ON assuntos(hub_id);
CREATE INDEX IF NOT EXISTS ix_eventos_ts ON eventos(ts);
CREATE INDEX IF NOT EXISTS ix_sessoes_hub ON sessoes(hub_id);
CREATE INDEX IF NOT EXISTS ix_terminais_sessao ON terminais_abertos(session_id);
CREATE INDEX IF NOT EXISTS ix_checkpoints_sessao ON checkpoints(session_id);
CREATE INDEX IF NOT EXISTS ix_grupos_hub ON grupos(hub_id);
"""

# Colunas que entraram depois da v1: o CREATE TABLE IF NOT EXISTS não as cria
# num centro.db que já existe, então vão por ALTER TABLE.
COLUNAS_NOVAS = {
    "subagentes": [
        # agentId do Claude Code (PostToolUse.tool_response.agentId, SubagentStart/SubagentStop.agent_id):
        # a única chave que casa as duas pontas; background = Agent com run_in_background (async_launched)
        ("agent_id", "TEXT"),
        ("background", "INTEGER NOT NULL DEFAULT 0"),
    ],
    "hubs": [
        ("repo_github", "TEXT"),  # owner/nome do quadro da esteira; NULL = detectar pelo remote
        ("pasta_base", "TEXT"),  # pasta escolhida quando o hub mora numa subpasta com o nome dele
        ("cli_padrao", "TEXT"),  # perfil de CLI (co.clis) sugerido ao abrir aba; NULL = claude
        ("cor", "TEXT"),  # chave da paleta de Projeto (CORES_PROJETO) ou #rrggbb; NULL = padrão pelo id
        ("tipo", "TEXT NOT NULL DEFAULT 'pasta'"),  # pasta | workspace (pastas em workspace_pastas)
    ],
    "sessoes": [
        ("grupo_id", "INTEGER REFERENCES grupos(id) ON DELETE SET NULL"),
        ("arquivada", "INTEGER NOT NULL DEFAULT 0"),
        ("ordem_grupo", "INTEGER NOT NULL DEFAULT 0"),
        ("titulo_manual", "INTEGER NOT NULL DEFAULT 0"),
        # título pelo assunto (co/titulo.py): de onde veio (prompt|ia|claude), quando o
        # modelo avaliou pela última vez e qual título o Claude já recebeu (sessionTitle)
        ("titulo_fonte", "TEXT"),
        ("titulo_avaliado_em", "TEXT"),
        ("titulo_enviado", "TEXT"),
        # uma geração por conversa: quantas vezes o modelo foi chamado e o título gerado que o do usuário cobriu
        ("titulo_tentativas", "INTEGER NOT NULL DEFAULT 0"),
        ("titulo_gerado", "TEXT"),
        ("cli", "TEXT NOT NULL DEFAULT 'claude'"),  # perfil de CLI (co.clis) que gerou a conversa
        # cwd em que a conversa nasceu (SessionStart): num workspace o transcript fica no slug dele,
        # e retomar/duplicar precisa reabrir na mesma pasta
        ("pasta_cwd", "TEXT"),
        # título montado pelo app (Mensagem: chave + variáveis em JSON, co/i18n.para_json): volta no idioma de
        # quem lê. Qualquer título gravado sem ela (usuário, hook, co/titulo.py) zera a coluna.
        ("titulo_chave", "TEXT"),
    ],
    "eventos": [
        ("tid", "TEXT"),
    ],
    "fila_mensagens": [
        ("de", "TEXT"),        # par ob:<Nome> do bot que pôs a mensagem (NULL = o usuário)
        ("validade", "TEXT"),  # passou disto sem sair, a mensagem do bot é descartada
        ("chave", "TEXT"),  # dada por quem envia: repetir o pedido com a mesma chave não põe outra mensagem
        ("presa", "INTEGER NOT NULL DEFAULT 0"),  # 1 = só vale para a conversa de session_id (tarefas distribuídas)
    ],
    "tunel_canais": [
        ("par", "TEXT"),  # canal de um membro externo (origem 'openbot'): o par ob:<Nome> dono do canal
    ],
    "terminais_abertos": [
        ("cli", "TEXT NOT NULL DEFAULT 'claude'"),  # genéricos (!= claude) não reabrem sozinhos
        ("grupo_aba_id", "INTEGER"),  # grupo de abas (grupos_abas) da aba; NULL = aba solta
        ("posicao", "INTEGER"),  # painel da grade do grupo (0-based); várias abas podem dividir um painel
        # cwd em que a aba abriu: Terminal e agentes básicos (sem conversa no banco) voltam na mesma pasta
        ("pasta", "TEXT"),
    ],
}

CLI_PADRAO = "claude"
FONTES_GERADAS = ("ia", "claude")  # titulo_fonte de um título pelo assunto (co/titulo.py)
# Tipo de Projeto (= co/workspaces.TIPOS). Literais: o hook importa o store e não pode pagar
# por co/workspaces (hashlib, shutil).
TIPO_PASTA = "pasta"
TIPO_WORKSPACE = "workspace"
TIPOS_HUB = (TIPO_PASTA, TIPO_WORKSPACE)

POS_MIGRACAO = """
CREATE INDEX IF NOT EXISTS ix_sessoes_grupo ON sessoes(grupo_id);
CREATE INDEX IF NOT EXISTS ix_eventos_sessao ON eventos(session_id, id);
CREATE INDEX IF NOT EXISTS ix_eventos_tid ON eventos(tid, id);
CREATE INDEX IF NOT EXISTS ix_eventos_inicio ON eventos(tid, id) WHERE tipo = 'SessionStart';
CREATE INDEX IF NOT EXISTS ix_terminais_grupo_aba ON terminais_abertos(grupo_aba_id);
CREATE INDEX IF NOT EXISTS ix_grupos_abas_execucao ON grupos_abas(execucao);
CREATE INDEX IF NOT EXISTS ix_workspace_pastas_hub ON workspace_pastas(hub_id, ordem);
CREATE INDEX IF NOT EXISTS ix_subagentes_tid ON subagentes(tid, id);
CREATE INDEX IF NOT EXISTS ix_subagentes_sessao ON subagentes(session_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tunel_canal_do_grupo ON tunel_canais(grupo_aba_id) WHERE origem = 'grupo';
CREATE INDEX IF NOT EXISTS ix_tunel_membros_tid ON tunel_membros(tid);
CREATE INDEX IF NOT EXISTS ix_tunel_mensagens_canal ON tunel_mensagens(canal_id, id);
CREATE INDEX IF NOT EXISTS ix_tunel_entregas_tid ON tunel_entregas(tid, lida_em, entregue_em);
CREATE INDEX IF NOT EXISTS ix_anexos_tid ON anexos(tid, id);
CREATE INDEX IF NOT EXISTS ix_anexos_sessao ON anexos(session_id, id);
CREATE UNIQUE INDEX IF NOT EXISTS ux_tunel_canal_do_bot ON tunel_canais(par) WHERE origem = 'openbot';
CREATE INDEX IF NOT EXISTS ix_membros_atividade ON membros_atividade(membro_id, id);
CREATE INDEX IF NOT EXISTS ix_membros_atividade_tid ON membros_atividade(tid, id);
CREATE INDEX IF NOT EXISTS ix_membros_token ON membros_externos(token_hash);
"""

# Layouts da grade de um grupo de abas: 1 painel, 2 lado a lado, 2x2, 3 colunas, 2x3.
LAYOUTS_GRUPO_ABA = ("1", "2", "2x2", "3", "2x3")

# Paleta de Projeto (borda das abas/painéis): longe do âmbar de alerta, do vermelho de erro,
# do verde ok, do azul ativo/foco e das cores de agente (ΔE76 >= 20 no tema escuro, >= 15 no claro).
# (chave, hex no tema escuro — contraste >= 3:1 sobre o painel #12161c —, hex no tema claro).
CORES_PROJETO: tuple[tuple[str, str, str], ...] = (
    ("teal", "#5ee0c0", "#008c8c"),
    ("violeta", "#cf86ff", "#8b3fd1"),
    ("rosa", "#f37ab0", "#be2f78"),
    ("lima", "#a6d644", "#4d7c0f"),
    ("ciano", "#40c4e8", "#0e7490"),
    ("indigo", "#7c6cf0", "#4b3fd6"),
    ("terroso", "#b08a6c", "#87574f"),
    ("oliva", "#a3ad52", "#636b1c"),
    ("magenta", "#e85fc8", "#a3249a"),
    ("areia", "#dcc6a0", "#80703e"),
)
_COR_POR_CHAVE = {c[0]: c for c in CORES_PROJETO}
PAINEL_ESCURO = "#12161c"
CONTRASTE_MIN_COR = 3.0
_RE_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _luminancia(hexa: str) -> float:
    canais = [int(hexa[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canais]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contraste(a: str, b: str) -> float:
    x, y = sorted((_luminancia(a), _luminancia(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def normalizar_cor(valor: Any) -> str | None:
    """Cor de Projeto como gravada: chave da paleta ou #rrggbb minúsculo; vazio/None = padrão.

    Hex fora da paleta precisa de contraste >= 3:1 sobre o painel escuro (CorInvalida)."""
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise CorInvalida(M("cor.invalida", cor=valor))
    v = valor.strip()
    if not v:
        return None
    if v.lower() in _COR_POR_CHAVE:
        return v.lower()
    if not _RE_HEX.match(v):
        raise CorInvalida(M("cor.invalida", cor=v))
    v = v.lower()
    for chave, escuro, _claro in CORES_PROJETO:
        if v == escuro:
            return chave
    if contraste(v, PAINEL_ESCURO) < CONTRASTE_MIN_COR:
        raise CorInvalida(M("cor.contraste_baixo", cor=v))
    return v


def cor_padrao(hub_id: int) -> str:
    """Chave determinística pelo id: os 10 primeiros Projetos ganham cores todas diferentes."""
    return CORES_PROJETO[(max(int(hub_id), 1) - 1) % len(CORES_PROJETO)][0]


def _escurecer_para_claro(hexa: str, fundo: str = "#eaecf0") -> str:
    """Hex livre no tema claro: escurece até contraste >= 3:1 sobre o painel claro."""
    r, g, b = (int(hexa[i:i + 2], 16) for i in (1, 3, 5))
    for passo in range(21):
        f = 1 - passo * 0.05
        cand = "#{:02x}{:02x}{:02x}".format(int(r * f), int(g * f), int(b * f))
        if contraste(cand, fundo) >= CONTRASTE_MIN_COR:
            return cand
    return "#000000"


def resolver_cor(hub: dict[str, Any]) -> dict[str, Any]:
    """Campos de cor do DTO do Projeto (a coluna `cor` sai resolvida)."""
    gravada = hub.get("cor")
    valor = gravada or cor_padrao(hub["id"])
    if valor in _COR_POR_CHAVE:
        chave, escuro, claro = _COR_POR_CHAVE[valor]
    else:
        chave, escuro, claro = None, valor, _escurecer_para_claro(valor)
    return {"cor": escuro, "cor_claro": claro, "cor_chave": chave, "cor_definida": gravada is not None}

# Fechamento de aba: só 'usuario' tira a sessão da oferta de reabrir. Queda e
# saída do app deixam fechado_por NULL (fechar_todos não toca no banco).
FECHADO_USUARIO = "usuario"
FECHADO_REABERTO = "reaberto"
FECHADO_DESCARTADO = "descartado"


class HubInvalido(ValueError):
    pass


class HubDuplicado(HubInvalido):
    """A pasta já é de outro hub (409): leva o hub existente para o front oferecer abri-lo."""

    def __init__(self, msg: str, hub_existente: dict[str, Any], sugestao_subpasta: str | None = None):
        super().__init__(msg)
        self.hub_existente = hub_existente
        self.sugestao_subpasta = sugestao_subpasta  # <pasta>\<nome do hub>: vários hubs na mesma pasta


class GrupoInvalido(ValueError):
    pass


class NaoEncontrado(LookupError):
    pass


class CorInvalida(ValueError):
    """Cor de Projeto fora da paleta, mal formada ou com pouco contraste (400)."""


class GrupoAbaInvalido(ValueError):
    """Grupo de abas com nome vazio, layout desconhecido ou membros inválidos (400)."""


class CliInvalido(ValueError):
    """CLI personalizado sem nome ou sem comando (400)."""


def agora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalizar_pasta(pasta: str) -> str:
    return caminhos.chave(os.path.abspath(os.path.expandvars(os.path.expanduser(pasta.strip()))))


def _pasta_exibicao(pasta: str) -> str:
    return os.path.abspath(os.path.expandvars(os.path.expanduser(pasta.strip())))


def nome_de_pasta(nome: str) -> str:
    """Subpasta de um Projeto: o nome sem acentos nem caracteres inválidos ("Operação" → "Operacao")."""
    ascii_ = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", ascii_)
    limpo = re.sub(r"\s+", " ", limpo).strip().strip(".").replace(" ", "-")
    return limpo[:60] or "projeto"


def dobrar_nome(nome: str) -> str:
    """Chave de comparação de nomes: sem caixa e sem acento ("Vigência" == "vigencia")."""
    decomposto = unicodedata.normalize("NFD", " ".join((nome or "").split()))
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold()


class Store:
    """Uma conexão SQLite por thread.

    O FastAPI roda as rotas síncronas num threadpool; uma conexão única
    compartilhada entre threads quebra com `InterfaceError: bad parameter or
    other API misuse` quando duas chamadas coincidem. Com WAL, várias
    conexões ao mesmo arquivo convivem bem.
    """

    def __init__(self, path: Path | str | None = None, timeout: float = 5.0):
        self.path = str(path or config.db_path())
        self.timeout = timeout
        self._local = threading.local()
        self._conexoes: list[sqlite3.Connection] = []
        self._trava = threading.Lock()
        privado.reservar(self.path)  # uma vez, antes da primeira conexão
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self._migrar()
        self.conn.executescript(POS_MIGRACAO)
        self.modo_busca = busca.preparar(self.conn)
        self.conn.commit()

    def _migrar(self) -> None:
        """Acrescenta as colunas que faltam (idempotente, não perde dados)."""
        for tabela, colunas in COLUNAS_NOVAS.items():
            existentes = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({tabela})")}
            for nome, definicao in colunas:
                if nome not in existentes:
                    self.conn.execute(f"ALTER TABLE {tabela} ADD COLUMN {nome} {definicao}")
        self.conn.commit()

    @property
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=self.timeout, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
            with self._trava:
                self._conexoes.append(conn)
        return conn

    def liberar_thread(self) -> None:
        """Fecha a conexão da thread atual (thread de vida curta: Timer, worker avulso). Sem isso a conexão
        fica em _conexoes, com os handles do .db/-wal/-shm, até o close() do app."""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            return
        self._local.conn = None
        with self._trava:
            self._conexoes = [c for c in self._conexoes if c is not conn]
        try:
            conn.close()
        except sqlite3.Error:
            pass

    def close(self) -> None:
        with self._trava:
            conexoes, self._conexoes = self._conexoes, []
        for conn in conexoes:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()

    def _all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        row = self.conn.execute(sql, args).fetchone()
        return dict(row) if row else None

    # ---- hubs -------------------------------------------------------------

    def listar_hubs(self) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM hubs ORDER BY nome COLLATE NOCASE")

    def hub(self, hub_id: int) -> dict[str, Any] | None:
        return self._one("SELECT * FROM hubs WHERE id = ?", (hub_id,))

    def _validar(self, nome: str, pasta: str, hub_id: int | None = None,
                 subpasta: bool = False, workspace: bool = False) -> tuple[str, str, str | None]:
        """(nome, pasta efetiva, pasta base). Com `subpasta`, o hub mora em <pasta>/<nome do hub>
        (criada aqui): vários hubs apontando para a mesma pasta, cada um com as próprias sessões."""
        nome = (nome or "").strip()
        if not nome:
            raise HubInvalido(M("hub.nome_vazio"))
        if not pasta or not pasta.strip():
            raise HubInvalido(M("hub.pasta_vazia"))
        # Relativo seria resolvido contra a pasta de onde o servidor subiu.
        if not os.path.isabs(os.path.expandvars(os.path.expanduser(pasta.strip()))):
            raise HubInvalido(M("hub.caminho_relativo"))
        exibicao = _pasta_exibicao(pasta)
        if not os.path.isdir(exibicao):
            raise HubInvalido(M("pasta.nao_encontrada", pasta=exibicao))
        base = exibicao if subpasta else None
        if subpasta:
            exibicao = os.path.join(base, nome_de_pasta(nome))
        alvo = normalizar_pasta(exibicao)
        for h in ([] if workspace else self.listar_hubs()):
            # Workspaces não entram na regra de pasta única: juntar pastas que já são Projetos é o uso normal.
            if (h.get("tipo") or TIPO_PASTA) == TIPO_WORKSPACE:
                continue
            if h["id"] != hub_id and normalizar_pasta(h["pasta"]) == alvo:
                sugestao = None if subpasta else os.path.join(exibicao, nome_de_pasta(nome))
                raise HubDuplicado(
                    M("hub.pasta_duplicada", nome=h["nome"]), {"id": h["id"], "nome": h["nome"]}, sugestao
                )
        if subpasta:
            try:
                os.makedirs(exibicao, exist_ok=True)
            except OSError as exc:
                raise HubInvalido(M("hub.falha_subpasta", pasta=exibicao, erro=exc.strerror or exc)) from exc
        return nome, exibicao, base

    @staticmethod
    def _tipo(tipo: str | None) -> str:
        valor = (tipo or TIPO_PASTA).strip().lower()
        if valor not in TIPOS_HUB:
            raise HubInvalido(M("ws.tipo_invalido", tipo=tipo))
        return valor

    def _preparar_workspace(self, pastas: Any) -> tuple[list[dict[str, Any]], str]:
        """Pastas validadas (WorkspaceInvalido → HubInvalido) e o caminho da principal."""
        from . import workspaces  # tardio: fora do caminho do hook

        try:
            lista = workspaces.normalizar_pastas(pastas or [], normalizar_cor)
        except workspaces.WorkspaceInvalido as exc:
            raise HubInvalido(*exc.args) from exc
        return lista, next(p["pasta"] for p in lista if p["principal"])

    def _gravar_pastas(self, hub_id: int, pastas: list[dict[str, Any]]) -> None:
        self.conn.execute("DELETE FROM workspace_pastas WHERE hub_id = ?", (hub_id,))
        self.conn.executemany(
            "INSERT INTO workspace_pastas (hub_id, alias, pasta, ordem, principal, cor) VALUES (?, ?, ?, ?, ?, ?)",
            [(hub_id, p["alias"], p["pasta"], p["ordem"], 1 if p["principal"] else 0, p["cor"]) for p in pastas],
        )

    def pastas_workspace(self, hub_id: int) -> list[dict[str, Any]]:
        linhas = self._all("SELECT * FROM workspace_pastas WHERE hub_id = ? ORDER BY ordem, id", (hub_id,))
        for p in linhas:
            p["principal"] = bool(p["principal"])
        return linhas

    def adicionar_hub(self, nome: str, pasta: str, repo_github: str | None = None, subpasta: bool = False,
                      cli_padrao: str | None = None, cor: str | None = None, tipo: str | None = None,
                      pastas: Any = None) -> dict[str, Any]:
        """`tipo="workspace"`: `pastas` = [{pasta, alias?, principal?, cor?}]; `pasta` é ignorada
        (a coluna hubs.pasta guarda a pasta principal)."""
        tipo = self._tipo(tipo)
        cor = normalizar_cor(cor)  # antes de criar a subpasta: cor inválida não deixa rastro
        lista: list[dict[str, Any]] = []
        if tipo == TIPO_WORKSPACE:
            lista, pasta = self._preparar_workspace(pastas)
            nome, pasta, base = self._validar(nome, pasta, workspace=True)
        else:
            nome, pasta, base = self._validar(nome, pasta, subpasta=subpasta)
        try:
            cur = self.conn.execute(
                "INSERT INTO hubs (nome, pasta, criado_em, repo_github, pasta_base, cli_padrao, cor, tipo) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (nome, pasta, agora(), repo_github or None, base, (cli_padrao or "").strip() or None, cor, tipo),
            )
            if lista:
                self._gravar_pastas(cur.lastrowid, lista)
        except sqlite3.IntegrityError as exc:
            self.conn.rollback()  # senão a transação fica aberta e trava as outras conexões
            raise HubInvalido(M("hub.nome_duplicado", nome=nome)) from exc
        self.conn.commit()
        return self.hub(cur.lastrowid)  # type: ignore[return-value]

    def editar_hub(self, hub_id: int, nome: str, pasta: str, **extra: Any) -> dict[str, Any]:
        """`repo_github`, `cli_padrao` e `cor` só mudam se vierem em `extra` (None/"" limpa).

        `tipo` e `pastas` (workspace): sem `tipo`, vale o atual; workspace sem `pastas` mantém as
        gravadas; voltar a "pasta" apaga as pastas do workspace."""
        cor = normalizar_cor(extra["cor"]) if "cor" in extra else None
        atual = self.hub(hub_id)
        tipo = self._tipo(extra.get("tipo") or (atual or {}).get("tipo"))
        lista: list[dict[str, Any]] | None = None
        if tipo == TIPO_WORKSPACE:
            if extra.get("pastas") is not None:
                lista, pasta = self._preparar_workspace(extra["pastas"])
            else:
                gravadas = self.pastas_workspace(hub_id)
                if not gravadas:
                    raise HubInvalido(M("ws.sem_pastas"))
                lista, pasta = self._preparar_workspace(gravadas)
            nome, pasta, base = self._validar(nome, pasta, hub_id, workspace=True)
        else:
            nome, pasta, base = self._validar(nome, pasta, hub_id, subpasta=bool(extra.get("subpasta")))
        sets, args = ["nome = ?", "pasta = ?", "tipo = ?"], [nome, pasta, tipo]
        if base:
            sets.append("pasta_base = ?")
            args.append(base)
        if "repo_github" in extra:
            sets.append("repo_github = ?")
            args.append(extra["repo_github"] or None)
        if "cli_padrao" in extra:
            sets.append("cli_padrao = ?")
            args.append((extra["cli_padrao"] or "").strip() or None)
        if "cor" in extra:
            sets.append("cor = ?")
            args.append(cor)
        try:
            self.conn.execute(f"UPDATE hubs SET {', '.join(sets)} WHERE id = ?", (*args, hub_id))
            if atual is not None:
                if lista is not None:
                    self._gravar_pastas(hub_id, lista)
                else:
                    self.conn.execute("DELETE FROM workspace_pastas WHERE hub_id = ?", (hub_id,))
        except sqlite3.IntegrityError as exc:
            self.conn.rollback()  # senão a transação fica aberta e trava as outras conexões
            raise HubInvalido(M("hub.nome_duplicado", nome=nome)) from exc
        self.conn.commit()
        hub = self.hub(hub_id)
        if hub is None:
            raise HubInvalido(M("projeto.nao_encontrado"))
        return hub

    def remover_hub(self, hub_id: int) -> None:
        """Remove o hub; as sessões ficam (hub_id vira NULL)."""
        self.conn.execute("DELETE FROM workspace_pastas WHERE hub_id = ?", (hub_id,))
        self.conn.execute("DELETE FROM hubs WHERE id = ?", (hub_id,))
        self.conn.commit()

    def tocar_hub(self, hub_id: int) -> None:
        self.conn.execute("UPDATE hubs SET ultimo_acesso = ? WHERE id = ?", (agora(), hub_id))
        self.conn.commit()

    def hub_por_pasta(self, cwd: str) -> dict[str, Any] | None:
        """Hub cuja pasta é o cwd ou um ancestral dele (o mais específico vence)."""
        alvo = normalizar_pasta(cwd)
        melhor, tamanho = None, -1
        for hub in self.listar_hubs():
            base = caminhos.raiz_de(alvo, caminhos.chaves_da_pasta(_pasta_exibicao(hub["pasta"])))
            if base is not None and len(base) > tamanho:
                melhor, tamanho = hub, len(base)
        return melhor

    def pasta_registrada(self, caminho: str) -> bool:
        """O caminho está na pasta de um Projeto ou em qualquer pasta de um workspace."""
        if self.hub_por_pasta(caminho) is not None:
            return True
        alvo = normalizar_pasta(caminho)
        return any(caminhos.raiz_de(alvo, caminhos.chaves_da_pasta(_pasta_exibicao(p["pasta"])))
                   for p in self._all("SELECT pasta FROM workspace_pastas"))

    # ---- subagentes (hooks PreToolUse/PostToolUse Task|Agent e SubagentStop) ----

    def registrar_subagente(self, tid: str | None, session_id: str, subagent_type: str,
                            tool_use_id: str | None = None, descricao: str | None = None) -> None:
        if tool_use_id:
            existe = self.conn.execute(
                "SELECT 1 FROM subagentes WHERE tool_use_id = ? AND session_id = ?", (tool_use_id, session_id)
            ).fetchone()
            if existe:
                return
        self.conn.execute(
            "INSERT INTO subagentes (tid, session_id, tool_use_id, subagent_type, descricao, inicio) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (tid, session_id, tool_use_id, subagent_type, descricao, agora()),
        )
        self.conn.commit()

    def _subagente_aberto(self, coluna: str, valor: str, agent_id: str) -> Any:
        return self.conn.execute(
            f"SELECT id FROM subagentes WHERE {coluna} = ? AND agent_id = ? AND fim IS NULL ORDER BY id LIMIT 1",
            (valor, agent_id),
        ).fetchone()

    def iniciar_subagente(self, tid: str | None, session_id: str, agent_id: str, agent_type: str | None) -> None:
        """SubagentStart: liga o agent_id à invocação aberta mais antiga do mesmo tipo ainda sem id (o
        PreToolUse dela veio antes); sem nenhuma (Workflow, skill com fork), abre uma linha só com o id.
        Se a ordem enganar (paralelos), o PostToolUse com agentId corrige por troca (ligar_agent_id)."""
        coluna, valor = ("tid", tid) if tid else ("session_id", session_id)
        if self.conn.execute(f"SELECT 1 FROM subagentes WHERE {coluna} = ? AND agent_id = ?", (valor, agent_id)).fetchone():
            return
        tipo = agent_type or "general-purpose"
        alvo = self.conn.execute(
            f"SELECT id FROM subagentes WHERE {coluna} = ? AND fim IS NULL AND agent_id IS NULL AND subagent_type = ? "
            "ORDER BY id LIMIT 1",
            (valor, tipo),
        ).fetchone()
        if alvo is not None:
            self.conn.execute("UPDATE subagentes SET agent_id = ? WHERE id = ?", (agent_id, alvo[0]))
        else:
            self.conn.execute(
                "INSERT INTO subagentes (tid, session_id, subagent_type, inicio, agent_id) VALUES (?, ?, ?, ?, ?)",
                (tid, session_id, tipo, agora(), agent_id),
            )
        self.conn.commit()

    def ligar_agent_id(self, tid: str | None, session_id: str, tool_use_id: str, agent_id: str,
                       background: bool = False) -> bool:
        """PostToolUse(Agent): a linha do tool_use_id recebe o agentId verdadeiro. Se outra linha ficou com
        esse id (SubagentStart casado pela ordem), as duas trocam; uma linha avulsa só com o id é absorvida."""
        coluna, valor = ("tid", tid) if tid else ("session_id", session_id)
        linha = self.conn.execute(
            f"SELECT id, agent_id FROM subagentes WHERE {coluna} = ? AND tool_use_id = ?", (valor, tool_use_id)
        ).fetchone()
        if linha is None:
            return False
        if linha[1] != agent_id:
            outra = self.conn.execute(
                f"SELECT id, tool_use_id FROM subagentes WHERE {coluna} = ? AND agent_id = ? AND id != ?",
                (valor, agent_id, linha[0]),
            ).fetchone()
            if outra is not None:
                if outra[1] is None:
                    self.conn.execute("DELETE FROM subagentes WHERE id = ?", (outra[0],))
                else:
                    self.conn.execute("UPDATE subagentes SET agent_id = ? WHERE id = ?", (linha[1], outra[0]))
            self.conn.execute("UPDATE subagentes SET agent_id = ? WHERE id = ?", (agent_id, linha[0]))
        if background:
            self.conn.execute("UPDATE subagentes SET background = 1 WHERE id = ?", (linha[0],))
        self.conn.commit()
        return True

    def encerrar_subagente(self, tid: str | None, session_id: str, tool_use_id: str | None = None,
                           agent_type: str | None = None, agent_id: str | None = None, motivo: str = "fim") -> bool:
        """Fecha uma invocação aberta: pelo agent_id; pelo tool_use_id; sem nenhum dos dois casando, a mais
        antiga do mesmo tipo AINDA SEM agent_id (CLI sem SubagentStart). Nunca "qualquer uma"."""
        coluna, valor = ("tid", tid) if tid else ("session_id", session_id)
        alvo = None
        if agent_id:
            alvo = self._subagente_aberto(coluna, valor, agent_id)
            if alvo is None and self.conn.execute(
                f"SELECT 1 FROM subagentes WHERE {coluna} = ? AND agent_id = ?", (valor, agent_id)
            ).fetchone():
                return False  # já fechou (PostToolUse antes do SubagentStop)
        if alvo is None and tool_use_id:
            alvo = self.conn.execute(
                f"SELECT id FROM subagentes WHERE {coluna} = ? AND tool_use_id = ? AND fim IS NULL",
                (valor, tool_use_id),
            ).fetchone()
            if alvo is None:
                return False  # PostToolUse de uma invocação que já fechou (SubagentStop chegou antes)
        if alvo is None and agent_type:
            alvo = self.conn.execute(
                f"SELECT id FROM subagentes WHERE {coluna} = ? AND fim IS NULL AND agent_id IS NULL "
                "AND subagent_type = ? ORDER BY id LIMIT 1",
                (valor, agent_type),
            ).fetchone()
        if alvo is None:
            return False
        self.conn.execute("UPDATE subagentes SET fim = ?, motivo_fim = ? WHERE id = ?", (agora(), motivo, alvo[0]))
        self.conn.commit()
        return True

    def reconciliar_subagentes(self, tid: str, rodando: set[str] | None) -> int:
        """Stop do principal: os de primeiro plano já acabaram (motivo "turno"); os de segundo plano fora
        de background_tasks running também (motivo "stop_lista"). O Stop é a fonte confiável.
        `rodando` None = o Stop não trouxe background_tasks (CLI antiga): os de fundo ficam para o SubagentStop."""
        lista = json.dumps(sorted(rodando or ()))
        n = 0
        passagens = ((0, "turno"),) if rodando is None else ((0, "turno"), (1, "stop_lista"))
        for bg, motivo in passagens:
            n += self.conn.execute(
                "UPDATE subagentes SET fim = ?, motivo_fim = ? WHERE tid = ? AND fim IS NULL AND background = ? "
                "AND (agent_id IS NULL OR agent_id NOT IN (SELECT value FROM json_each(?)))",
                (agora(), motivo, tid, bg, lista),
            ).rowcount
        if n:
            self.conn.commit()
        return n

    def subagentes_confirmados(self, tid: str, ids: list[str] | set[str] | None = None) -> int:
        """Quantos subagentes da aba seguem abertos com o agent_id dado por hook (SubagentStart ou PostToolUse
        async_launched) e sem SubagentStop. `ids`: só os que o último Stop listou como running (vazio = qualquer
        um aberto com id). É o sinal "silencioso mas vivo" da rede de segurança do SUBAG (co/estado.py).

        Com `ids`, também conta o que a própria rede fechou (motivo "sem_atividade"): o teto usado no cálculo
        não pode encolher depois que os chips fecham, senão o estado_desde do "concluído" mudaria (visto perdido)."""
        lista = sorted(x for x in (ids or ()) if x)
        if not lista:
            return int(self.conn.execute(
                "SELECT COUNT(*) FROM subagentes WHERE tid = ? AND fim IS NULL AND agent_id IS NOT NULL", (tid,)
            ).fetchone()[0])
        return int(self.conn.execute(
            "SELECT COUNT(*) FROM subagentes WHERE tid = ? AND agent_id IN (SELECT value FROM json_each(?)) "
            "AND (fim IS NULL OR motivo_fim = 'sem_atividade')",
            (tid, json.dumps(lista)),
        ).fetchone()[0])

    def encerrar_subagentes_da_aba(self, tid: str, motivo: str = "sessao") -> int:
        cur = self.conn.execute(
            "UPDATE subagentes SET fim = ?, motivo_fim = ? WHERE tid = ? AND fim IS NULL", (agora(), motivo, tid)
        )
        self.conn.commit()
        return cur.rowcount

    def subagentes_do_terminal(self, tid: str, ativos: bool = False, limite: int = 200) -> list[dict[str, Any]]:
        """Invocações da aba, mais recentes primeiro (`ativos`: só as abertas, mais antigas primeiro)."""
        if ativos:
            return self._all("SELECT * FROM subagentes WHERE tid = ? AND fim IS NULL ORDER BY id", (tid,))
        return self._all("SELECT * FROM subagentes WHERE tid = ? ORDER BY id DESC LIMIT ?", (tid, limite))

    # ---- sessões ----------------------------------------------------------

    def _fmt_sessao(self, s: dict[str, Any] | None) -> dict[str, Any] | None:
        if s is not None:
            for k in ("arquivada", "titulo_manual"):
                if k in s:
                    s[k] = bool(s[k])
            guardada = s.pop("titulo_chave", None)
            if guardada and not s.get("titulo_manual"):
                m = i18n.de_json(guardada)
                if m is not None:  # título do app: no idioma de quem lê (a requisição em curso)
                    s["titulo"] = m.em(i18n.idioma_leitor(self))
        return s

    def sessao(self, session_id: str) -> dict[str, Any] | None:
        return self._fmt_sessao(self._one("SELECT * FROM sessoes WHERE session_id = ?", (session_id,)))

    def registrar_sessao(
        self,
        session_id: str,
        hub_id: int | None,
        origem: str = "novo",
        nome: str | None = None,
        pai_session_id: str | None = None,
        transcript_path: str | None = None,
        cli: str | None = None,
    ) -> dict[str, Any]:
        """Upsert: cria a sessão ou completa campos vazios de uma existente.

        `cli` None = 'claude' numa sessão nova e não mexe no de uma existente."""
        ts = agora()
        self.conn.execute(
            """
            INSERT INTO sessoes (session_id, hub_id, nome, origem, pai_session_id,
                                 transcript_path, iniciada_em, ultimo_evento_em, cli)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, COALESCE(?, 'claude'))
            ON CONFLICT(session_id) DO UPDATE SET
                cli             = COALESCE(?, sessoes.cli),
                hub_id          = COALESCE(sessoes.hub_id, excluded.hub_id),
                nome            = COALESCE(sessoes.nome, excluded.nome),
                pai_session_id  = COALESCE(sessoes.pai_session_id, excluded.pai_session_id),
                transcript_path = COALESCE(excluded.transcript_path, sessoes.transcript_path),
                encerrada_em    = NULL,
                motivo_fim      = NULL,
                ultimo_evento_em = excluded.ultimo_evento_em
            """,
            (session_id, hub_id, nome, origem, pai_session_id, transcript_path, ts, ts, cli, cli),
        )
        self.conn.commit()
        return self.sessao(session_id)  # type: ignore[return-value]

    def atualizar_sessao(self, session_id: str, **campos: Any) -> None:
        permitidos = {
            "titulo", "transcript_path", "espelho_path", "encerrada_em",
            "motivo_fim", "ultimo_evento_em", "nome", "pai_session_id", "hub_id",
            "iniciada_em", "grupo_id", "arquivada", "ordem_grupo", "titulo_manual",
            "titulo_fonte", "titulo_avaliado_em", "titulo_enviado", "titulo_tentativas", "titulo_gerado", "cli", "pasta_cwd", "titulo_chave",
        }
        campos = {k: v for k, v in campos.items() if k in permitidos}
        if not campos:
            return
        if "titulo" in campos and "titulo_chave" not in campos:
            # um ponto só: título Mensagem (montado pelo app) guarda a chave; qualquer outro a apaga
            v = campos["titulo"]
            campos["titulo_chave"] = i18n.para_json(v) if isinstance(v, Mensagem) else None
            campos["titulo"] = None if v is None else str(v)
        sets = ", ".join(f"{k} = ?" for k in campos)
        self.conn.execute(
            f"UPDATE sessoes SET {sets} WHERE session_id = ?",
            (*campos.values(), session_id),
        )
        self.conn.commit()

    # ---- título pelo assunto (co/titulo.py) ----------------------------------

    def pedir_titulo(self, session_id: str) -> None:
        """Pedido para a thread de títulos; marca a avaliação já (segura rajadas de prompts)."""
        ts = agora()
        self.conn.execute(
            "INSERT INTO titulo_pedidos (session_id, pedido_em) VALUES (?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET pedido_em = excluded.pedido_em",
            (session_id, ts),
        )
        self.conn.execute("UPDATE sessoes SET titulo_avaliado_em = ? WHERE session_id = ?", (ts, session_id))
        self.conn.commit()

    def proximo_pedido_titulo(self) -> dict[str, Any] | None:
        return self._one("SELECT * FROM titulo_pedidos ORDER BY pedido_em, session_id LIMIT 1")

    def concluir_pedido_titulo(self, session_id: str, pedido_em: str) -> None:
        """Apaga o pedido atendido; um pedido mais novo da mesma sessão (outro prompt) fica."""
        self.conn.execute("DELETE FROM titulo_pedidos WHERE session_id = ? AND pedido_em = ?", (session_id, pedido_em))
        self.conn.commit()

    def prompts_da_sessao(self, session_id: str, limite: int = 20) -> list[str]:
        """Prompts registrados pelo hook, mais antigos primeiro (o primeiro sempre entra)."""
        linhas = self.conn.execute(
            "SELECT payload_json FROM eventos WHERE session_id = ? AND tipo = 'UserPromptSubmit' ORDER BY id",
            (session_id,),
        ).fetchall()
        prompts = []
        for (bruto,) in linhas:
            try:
                p = json.loads(bruto or "{}").get("prompt")
            except ValueError:
                p = None
            if p:
                prompts.append(p)
        return prompts if len(prompts) <= limite else [prompts[0], *prompts[-(limite - 1):]]

    def sessoes_do_hub(self, hub_id: int, arquivadas: bool = False) -> list[dict[str, Any]]:
        """Sessões do hub, mais recentes primeiro; as arquivadas só entram com arquivadas=True."""
        filtro = "" if arquivadas else " AND s.arquivada = 0"
        linhas = self._all(
            f"""
            SELECT s.*,
                   (SELECT COUNT(*) FROM checkpoints c WHERE c.session_id = s.session_id) AS n_checkpoints
            FROM sessoes s
            WHERE s.hub_id = ?{filtro}
            ORDER BY COALESCE(s.ultimo_evento_em, s.iniciada_em) DESC
            """,
            (hub_id,),
        )
        return [self._fmt_sessao(s) for s in linhas]  # type: ignore[misc]

    def sessoes_recentes(self, limite: int) -> list[dict[str, Any]]:
        """As últimas de todos os hubs, sem as arquivadas."""
        linhas = self._all("SELECT * FROM sessoes WHERE arquivada = 0 AND hub_id IS NOT NULL "
                           "ORDER BY COALESCE(ultimo_evento_em, iniciada_em) DESC LIMIT ?", (limite,))
        return [self._fmt_sessao(s) for s in linhas]  # type: ignore[misc]

    def sessoes_do_grupo(self, grupo_id: int) -> list[dict[str, Any]]:
        """Sessões não arquivadas do grupo, mais recentes primeiro."""
        linhas = self._all(
            "SELECT * FROM sessoes WHERE grupo_id = ? AND arquivada = 0 "
            "ORDER BY COALESCE(ultimo_evento_em, iniciada_em) DESC",
            (grupo_id,),
        )
        return [self._fmt_sessao(s) for s in linhas]  # type: ignore[misc]

    def ids_sessoes_do_hub(self, hub_id: int) -> set[str]:
        """Todas as sessões registradas no hub, arquivadas inclusive."""
        return {r[0] for r in self.conn.execute("SELECT session_id FROM sessoes WHERE hub_id = ?", (hub_id,))}

    def validar_grupo(self, grupo_id: int | None, hub_id: int) -> None:
        if grupo_id is None:
            return
        grupo = self.grupo(grupo_id)
        if grupo is None or grupo["hub_id"] != hub_id:
            raise GrupoInvalido(M("topico.de_outro_projeto"))

    def _validar_sessao(self, session_id: str, hub_id: int) -> None:
        sessao = self.sessao(session_id)
        if sessao is None:
            raise NaoEncontrado(M("conversa.nao_encontrada", session_id=session_id))
        if sessao["hub_id"] is not None and sessao["hub_id"] != hub_id:
            raise GrupoInvalido(M("conversa.de_outro_projeto", session_id=session_id))

    def editar_sessao(self, session_id: str, hub_id: int, **campos: Any) -> dict[str, Any]:
        """PUT parcial: só mexe no que veio; grupo_id=None tira do grupo."""
        campos = {k: v for k, v in campos.items() if k in ("titulo", "grupo_id", "arquivada", "ordem_grupo")}
        for k in ("arquivada", "ordem_grupo"):
            if k in campos and campos[k] is None:
                raise GrupoInvalido(M("campo.nao_nulo", campo=k))
        if "grupo_id" in campos:
            self.validar_grupo(campos["grupo_id"], hub_id)
        self._validar_sessao(session_id, hub_id)
        if "titulo" in campos:
            # Título do usuário vence qualquer automático; vazio devolve ao automático: o já gerado volta, sem gerar outro.
            campos["titulo"] = (campos["titulo"] or "").strip() or None
            campos["titulo_manual"] = int(campos["titulo"] is not None)
            atual = self.sessao(session_id) or {}
            gerado = atual.get("titulo_gerado")
            if not atual.get("titulo_manual") and atual.get("titulo_fonte") in FONTES_GERADAS:
                gerado = atual.get("titulo")
            if campos["titulo_manual"]:
                campos["titulo_gerado"] = gerado
            else:
                campos["titulo"] = gerado
                if not gerado:
                    campos["titulo_fonte"] = None
                elif atual.get("titulo_fonte") not in FONTES_GERADAS:  # o nome do usuário chegou durante a geração
                    campos["titulo_fonte"] = "ia"
        if "arquivada" in campos:
            campos["arquivada"] = int(bool(campos["arquivada"]))
        self.atualizar_sessao(session_id, hub_id=hub_id, **campos)
        return self.sessao(session_id)  # type: ignore[return-value]

    def mover_sessoes(self, hub_id: int, session_ids: list[str], grupo_id: int | None) -> int:
        """Põe as sessões no fim do grupo, ou em "Sem grupo" com grupo_id=None."""
        self.validar_grupo(grupo_id, hub_id)
        ids = list(dict.fromkeys(session_ids))
        for sid in ids:
            self._validar_sessao(sid, hub_id)
        base = 0
        if grupo_id is not None:
            base = self.conn.execute(
                "SELECT COALESCE(MAX(ordem_grupo), -1) + 1 FROM sessoes WHERE grupo_id = ?", (grupo_id,)
            ).fetchone()[0]
        self.conn.executemany(
            "UPDATE sessoes SET hub_id = ?, grupo_id = ?, ordem_grupo = ? WHERE session_id = ?",
            [(hub_id, grupo_id, base + i if grupo_id is not None else 0, sid) for i, sid in enumerate(ids)],
        )
        self.conn.commit()
        return len(ids)

    def arquivar_sessoes(self, hub_id: int, session_ids: list[str], arquivada: bool) -> int:
        """Arquiva ou desarquiva várias sessões do hub (tudo ou nada)."""
        ids = list(dict.fromkeys(session_ids))
        for sid in ids:
            self._validar_sessao(sid, hub_id)
        self.conn.executemany(
            "UPDATE sessoes SET hub_id = ?, arquivada = ? WHERE session_id = ?",
            [(hub_id, int(bool(arquivada)), sid) for sid in ids],
        )
        self.conn.commit()
        return len(ids)

    def remover_sessao(self, session_id: str) -> None:
        """Apaga o registro (só para desfazer um fork que não chegou a abrir)."""
        self.conn.execute("DELETE FROM checkpoints WHERE session_id = ?", (session_id,))
        self.conn.execute("DELETE FROM sessoes WHERE session_id = ?", (session_id,))
        self.conn.commit()

    # ---- grupos -----------------------------------------------------------

    _SQL_GRUPO = """
        SELECT g.*, (SELECT COUNT(*) FROM sessoes s
                     WHERE s.grupo_id = g.id AND s.arquivada = 0) AS n_sessoes
        FROM grupos g
    """

    @staticmethod
    def _fmt_grupo(g: dict[str, Any] | None) -> dict[str, Any] | None:
        if g is not None:
            g["recolhido"] = bool(g["recolhido"])
        return g

    def grupo(self, grupo_id: int) -> dict[str, Any] | None:
        return self._fmt_grupo(self._one(self._SQL_GRUPO + " WHERE g.id = ?", (grupo_id,)))

    def listar_grupos(self, hub_id: int) -> list[dict[str, Any]]:
        linhas = self._all(
            self._SQL_GRUPO + " WHERE g.hub_id = ? ORDER BY g.ordem, g.nome COLLATE NOCASE", (hub_id,)
        )
        return [self._fmt_grupo(g) for g in linhas]  # type: ignore[misc]

    def _nome_grupo(self, nome: str | None, hub_id: int | None, grupo_id: int | None = None) -> str:
        """Nome limpo e único no hub sem diferenciar maiúsculas nem acentos.

        A constraint UNIQUE (hub_id, nome) continua valendo para o nome exato;
        a comparação dobrada é feita aqui.
        """
        nome = (nome or "").strip()
        if not nome:
            raise GrupoInvalido(M("topico.nome_vazio"))
        chave = dobrar_nome(nome)
        for g in self._all("SELECT id, nome FROM grupos WHERE hub_id IS ?", (hub_id,)):
            if g["id"] != grupo_id and dobrar_nome(g["nome"]) == chave:
                raise GrupoInvalido(M("topico.nome_duplicado", nome=g["nome"]))
        return nome

    def criar_grupo(self, hub_id: int, nome: str, cor: str | None = None) -> dict[str, Any]:
        if self.hub(hub_id) is None:
            raise NaoEncontrado(M("projeto.nao_encontrado"))
        nome = self._nome_grupo(nome, hub_id)
        ordem = self.conn.execute(
            "SELECT COALESCE(MAX(ordem), -1) + 1 FROM grupos WHERE hub_id = ?", (hub_id,)
        ).fetchone()[0]
        try:
            cur = self.conn.execute(
                "INSERT INTO grupos (hub_id, nome, cor, ordem, criado_em) VALUES (?, ?, ?, ?, ?)",
                (hub_id, nome, cor, ordem, agora()),
            )
        except sqlite3.IntegrityError as exc:
            self.conn.rollback()  # senão a transação fica aberta e trava as outras conexões
            raise GrupoInvalido(M("topico.nome_duplicado", nome=nome)) from exc
        self.conn.commit()
        return self.grupo(cur.lastrowid)  # type: ignore[arg-type,return-value]

    def editar_grupo(self, grupo_id: int, **campos: Any) -> dict[str, Any]:
        """Parcial: nome, cor (None apaga), recolhido, ordem."""
        atual = self.grupo(grupo_id)
        if atual is None:
            raise NaoEncontrado(M("topico.nao_encontrado"))
        campos = {k: v for k, v in campos.items() if k in ("nome", "cor", "recolhido", "ordem")}
        if "nome" in campos:
            campos["nome"] = self._nome_grupo(campos["nome"], atual["hub_id"], grupo_id)
        for k in ("recolhido", "ordem"):
            if k in campos and campos[k] is None:
                raise GrupoInvalido(M("campo.nao_nulo", campo=k))
        if "recolhido" in campos:
            campos["recolhido"] = int(bool(campos["recolhido"]))
        if campos:
            sets = ", ".join(f"{k} = ?" for k in campos)
            try:
                self.conn.execute(f"UPDATE grupos SET {sets} WHERE id = ?", (*campos.values(), grupo_id))
            except sqlite3.IntegrityError as exc:
                self.conn.rollback()  # senão a transação fica aberta e trava as outras conexões
                raise GrupoInvalido(M("topico.nome_duplicado", nome=campos["nome"])) from exc
            self.conn.commit()
        return self.grupo(grupo_id)  # type: ignore[return-value]

    def remover_grupo(self, grupo_id: int) -> None:
        """Remove o grupo; as sessões voltam para "Sem grupo" (nunca são apagadas)."""
        if self.grupo(grupo_id) is None:
            raise NaoEncontrado(M("topico.nao_encontrado"))
        self.conn.execute("UPDATE sessoes SET grupo_id = NULL, ordem_grupo = 0 WHERE grupo_id = ?", (grupo_id,))
        self.conn.execute("DELETE FROM grupos WHERE id = ?", (grupo_id,))
        self.conn.commit()

    def reordenar_grupos(self, hub_id: int, ids: list[int]) -> None:
        """A ordem da lista vira a ordem dos grupos (drag)."""
        do_hub = {g["id"] for g in self.listar_grupos(hub_id)}
        estranhos = [i for i in ids if i not in do_hub]
        if estranhos:
            raise GrupoInvalido(M("topico.estranhos", ids=estranhos))
        self.conn.executemany(
            "UPDATE grupos SET ordem = ? WHERE id = ?", [(i, gid) for i, gid in enumerate(ids)]
        )
        self.conn.commit()

    # ---- eventos e checkpoints --------------------------------------------

    def registrar_evento(
        self, session_id: str, tipo: str, payload: dict[str, Any], tid: str | None = None, ts: str | None = None
    ) -> None:
        self.conn.execute(
            "INSERT INTO eventos (session_id, tipo, ts, payload_json, tid) VALUES (?, ?, ?, ?, ?)",
            (session_id, tipo, ts or agora(), json.dumps(payload, ensure_ascii=False), tid),
        )
        self.conn.commit()

    def _eventos(self, coluna: str, valor: str, limite: int, desde_id: int = 0) -> list[dict[str, Any]]:
        linhas = self._all(
            f"SELECT id, session_id, tipo, ts, payload_json FROM eventos WHERE {coluna} = ? AND id > ? "
            "ORDER BY id DESC LIMIT ?",
            (valor, desde_id, limite),
        )
        for e in linhas:
            try:
                e["payload"] = json.loads(e.pop("payload_json") or "{}") or {}
            except ValueError:
                e["payload"] = {}
        return linhas

    def eventos_do_terminal(self, tid: str, limite: int = 30, desde_id: int = 0) -> list[dict[str, Any]]:
        """Eventos do hook vindos desta aba (CO_TID), mais recentes primeiro.

        `desde_id`: só os posteriores a esse evento (o "retomar aqui" relança o
        claude na mesma aba e o ciclo anterior deixa de contar).
        """
        return self._eventos("tid", tid, limite, desde_id)

    def ultimo_evento_do_tipo(self, tid: str, tipo: str, desde_id: int = 0) -> dict[str, Any] | None:
        """O evento mais recente da aba com este tipo (UserPromptSubmit, Stop…), com o payload lido."""
        e = self._one(
            "SELECT id, session_id, tipo, ts, payload_json FROM eventos WHERE tid = ? AND tipo = ? AND id > ? "
            "ORDER BY id DESC LIMIT 1",
            (tid, tipo, desde_id),
        )
        if e is not None:
            try:
                e["payload"] = json.loads(e.pop("payload_json") or "{}") or {}
            except ValueError:
                e["payload"] = {}
        return e

    # ---- anexos (registro por aba: o Bordo lista, mostra a miniatura e cola de novo) ----------

    def registrar_anexos(self, tid: str | None, session_id: str | None, hub_id: int | None,
                         itens: list[dict[str, Any]]) -> list[int]:
        ids = []
        for a in itens:
            if not a.get("caminho"):
                continue
            cur = self.conn.execute(
                "INSERT INTO anexos (tid, session_id, hub_id, caminho, nome, tipo, bytes, criado_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, session_id, hub_id, str(a["caminho"]), a.get("nome"), a.get("tipo"), a.get("tamanho"), agora()),
            )
            ids.append(int(cur.lastrowid))
        self.conn.commit()
        return ids

    def anexos_da_aba(self, tid: str | None, session_id: str | None, limite: int = 60) -> list[dict[str, Any]]:
        """Anexos desta aba ou desta conversa (o tid morre com o processo; a conversa reaberta continua), mais recentes primeiro."""
        if not tid and not session_id:
            return []
        return self._all(
            "SELECT * FROM anexos WHERE (tid = ? AND ? IS NOT NULL) OR (session_id = ? AND ? IS NOT NULL) ORDER BY id DESC LIMIT ?",
            (tid, tid, session_id, session_id, limite),
        )

    def anexo(self, anexo_id: int) -> dict[str, Any] | None:
        return self._one("SELECT * FROM anexos WHERE id = ?", (anexo_id,))

    def anexo_registrado(self, caminho: str) -> bool:
        """O caminho é de um anexo do registro? (abrir-externo aceita "Mostrar na pasta" de qualquer execução)."""
        alvo = caminhos.chave(os.path.abspath(caminho))
        for (c,) in self.conn.execute("SELECT caminho FROM anexos WHERE caminho = ? COLLATE NOCASE", (caminho,)):
            if caminhos.chave(os.path.abspath(c)) == alvo:
                return True
        return False

    def ultimo_sinal(self, session_id: str) -> str | None:
        """Quando a conversa andou pela última vez, em qualquer aba."""
        e = self._one("SELECT ts FROM eventos WHERE session_id = ? AND tipo IN "
                      "('UserPromptSubmit', 'Stop', 'StopFailure', 'TurnoCortado') ORDER BY id DESC LIMIT 1", (session_id,))
        return e["ts"] if e else None

    def pedido_sem_fim(self, session_id: str) -> dict[str, Any] | None:
        """O último pedido da conversa, em qualquer aba, se nenhum fim de turno chegou depois dele. `pelo_cais`: o próprio
        Cais fechou a aba com o turno rodando (evento TurnoCortado); sem isso, só a conversa diz se acabou."""
        e = self._one("SELECT id, tipo FROM eventos WHERE session_id = ? AND tipo IN "
                      "('UserPromptSubmit', 'Stop', 'StopFailure', 'TurnoCortado') ORDER BY id DESC LIMIT 1", (session_id,))
        if e is None or e["tipo"] not in ("UserPromptSubmit", "TurnoCortado"):
            return None
        p = self._one("SELECT ts, payload_json FROM eventos WHERE session_id = ? AND tipo = 'UserPromptSubmit' AND id <= ? "
                      "ORDER BY id DESC LIMIT 1", (session_id, e["id"]))
        if p is None:
            return None
        try:
            prompt = (json.loads(p["payload_json"] or "{}") or {}).get("prompt")
        except ValueError:
            prompt = None
        return {"ts": p["ts"], "prompt": prompt, "pelo_cais": e["tipo"] == "TurnoCortado"}

    def ultimo_evento_id(self, tid: str) -> int:
        """Id do evento mais recente da aba (0 se nenhum): marca de "algo chegou depois"."""
        row = self.conn.execute("SELECT COALESCE(MAX(id), 0) FROM eventos WHERE tid = ?", (tid,)).fetchone()
        return int(row[0])

    def ultimo_evento_global(self) -> int:
        """Id do evento mais recente de qualquer aba (0 se nenhum): ponto de partida do push (SSE)."""
        return int(self.conn.execute("SELECT COALESCE(MAX(id), 0) FROM eventos").fetchone()[0])

    def eventos_desde(self, ultimo_id: int, limite: int = 200) -> list[dict[str, Any]]:
        """[{id, tid, tipo}] dos eventos depois de `ultimo_id`, em ordem (o push vê também os do hook exec)."""
        return self._all("SELECT id, tid, tipo FROM eventos WHERE id > ? ORDER BY id LIMIT ?", (ultimo_id, limite))

    def sessao_atual_do_terminal(self, tid: str) -> str | None:
        """Sessão do último SessionStart da aba: resolve fork e /clear (ID novo na mesma aba)."""
        row = self.conn.execute(
            "SELECT session_id FROM eventos WHERE tid = ? AND tipo = 'SessionStart' ORDER BY id DESC LIMIT 1",
            (tid,),
        ).fetchone()
        return row[0] if row else None

    # ---- terminais abertos (reabrir após reinício) --------------------------

    def registrar_terminal(
        self, tid: str, execucao: str, hub_id: int, modo: str, session_id: str | None, alvo: str | None,
        cli: str = CLI_PADRAO, pasta: str | None = None,
    ) -> None:
        ordem = self.conn.execute(
            "SELECT COALESCE(MAX(ordem), -1) + 1 FROM terminais_abertos WHERE execucao = ?", (execucao,)
        ).fetchone()[0]
        self.conn.execute(
            "INSERT OR REPLACE INTO terminais_abertos "
            "(tid, execucao, hub_id, modo, session_id, alvo, ordem, aberto_em, cli, pasta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (tid, execucao, hub_id, modo, session_id, alvo, ordem, agora(), cli or CLI_PADRAO, pasta),
        )
        self.conn.commit()

    def atualizar_terminal(self, tid: str, **campos: Any) -> None:
        campos = {k: v for k, v in campos.items() if k in ("session_id", "ordem", "fechado_em", "fechado_por")}
        if campos:
            sets = ", ".join(f"{k} = ?" for k in campos)
            self.conn.execute(f"UPDATE terminais_abertos SET {sets} WHERE tid = ?", (*campos.values(), tid))
            self.conn.commit()

    def fechar_terminal(self, tid: str, por: str = FECHADO_USUARIO) -> None:
        self.atualizar_terminal(tid, fechado_em=agora(), fechado_por=por)

    def limpar_terminais(self, dias: int = 30) -> None:
        """Esquece abas abertas há mais de N dias (oferta velha de reabrir não serve)."""
        corte = (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat(timespec="seconds")
        self.conn.execute("DELETE FROM terminais_abertos WHERE aberto_em < ?", (corte,))
        self.conn.commit()

    def reordenar_terminais(self, tids: list[str]) -> None:
        self.conn.executemany(
            "UPDATE terminais_abertos SET ordem = ? WHERE tid = ?", [(i, t) for i, t in enumerate(tids)]
        )
        self.conn.commit()

    # ---- grupos de abas (faixa do topo; não confundir com `grupos` = Tópicos) ---

    def _fmt_grupo_aba(self, g: dict[str, Any] | None) -> dict[str, Any] | None:
        if g is None:
            return None
        g["destacado"] = bool(g["destacado"])
        g["membros"] = self._all(
            "SELECT tid, posicao FROM terminais_abertos WHERE grupo_aba_id = ? AND execucao IS ? "
            "AND fechado_em IS NULL ORDER BY COALESCE(posicao, 0), ordem, rowid",
            (g["id"], g["execucao"]),
        )
        return g

    def grupo_aba(self, grupo_aba_id: int) -> dict[str, Any] | None:
        return self._fmt_grupo_aba(self._one("SELECT * FROM grupos_abas WHERE id = ?", (grupo_aba_id,)))

    def listar_grupos_abas(self, execucao: str) -> list[dict[str, Any]]:
        """Grupos desta execução (os de execuções anteriores só voltam pelo "reabrir abas")."""
        linhas = self._all("SELECT * FROM grupos_abas WHERE execucao = ? ORDER BY ordem, id", (execucao,))
        return [self._fmt_grupo_aba(g) for g in linhas]  # type: ignore[misc]

    @staticmethod
    def _nome_grupo_aba(nome: Any) -> str:
        nome = " ".join(str(nome or "").split())
        if not nome:
            raise GrupoAbaInvalido(M("grupo_aba.nome_vazio"))
        return nome[:80]

    @staticmethod
    def _layout_grupo_aba(layout: Any) -> str:
        layout = str(layout if layout is not None else "").strip().lower()
        if layout not in LAYOUTS_GRUPO_ABA:
            raise GrupoAbaInvalido(M("grupo_aba.layout_invalido", layout=layout, validos=", ".join(LAYOUTS_GRUPO_ABA)))
        return layout

    def criar_grupo_aba(self, execucao: str, nome: str, layout: str = "1",
                        membros: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        nome = self._nome_grupo_aba(nome)
        layout = self._layout_grupo_aba(layout)
        if membros:
            self._validar_membros(execucao, membros)
        ordem = self.conn.execute(
            "SELECT COALESCE(MAX(ordem), -1) + 1 FROM grupos_abas WHERE execucao = ?", (execucao,)
        ).fetchone()[0]
        cur = self.conn.execute(
            "INSERT INTO grupos_abas (nome, layout, ordem, criado_em, destacado, execucao) VALUES (?, ?, ?, ?, 0, ?)",
            (nome, layout, ordem, agora(), execucao),
        )
        gid = cur.lastrowid
        self.conn.commit()
        if membros:
            self.definir_membros_grupo_aba(gid, membros)  # type: ignore[arg-type]
        return self.grupo_aba(gid)  # type: ignore[arg-type,return-value]

    def editar_grupo_aba(self, grupo_aba_id: int, **campos: Any) -> dict[str, Any]:
        """Parcial: nome, layout, ordem, destacado (None em qualquer um = GrupoAbaInvalido)."""
        if self.grupo_aba(grupo_aba_id) is None:
            raise NaoEncontrado(M("grupo_aba.nao_encontrado"))
        campos = {k: v for k, v in campos.items() if k in ("nome", "layout", "ordem", "destacado")}
        for k, v in campos.items():
            if v is None:
                raise GrupoAbaInvalido(M("campo.nao_nulo", campo=k))
        if "nome" in campos:
            campos["nome"] = self._nome_grupo_aba(campos["nome"])
        if "layout" in campos:
            campos["layout"] = self._layout_grupo_aba(campos["layout"])
        if "destacado" in campos:
            campos["destacado"] = int(bool(campos["destacado"]))
        if "ordem" in campos:
            campos["ordem"] = int(campos["ordem"])
        if campos:
            sets = ", ".join(f"{k} = ?" for k in campos)
            self.conn.execute(f"UPDATE grupos_abas SET {sets} WHERE id = ?", (*campos.values(), grupo_aba_id))
            self.conn.commit()
        return self.grupo_aba(grupo_aba_id)  # type: ignore[return-value]

    def remover_grupo_aba(self, grupo_aba_id: int) -> None:
        """Desagrupa: as abas ficam abertas e soltas; só o grupo some."""
        if self.grupo_aba(grupo_aba_id) is None:
            raise NaoEncontrado(M("grupo_aba.nao_encontrado"))
        self.conn.execute(
            "UPDATE terminais_abertos SET grupo_aba_id = NULL, posicao = NULL WHERE grupo_aba_id = ?", (grupo_aba_id,)
        )
        self.conn.execute("DELETE FROM grupos_abas WHERE id = ?", (grupo_aba_id,))
        self.conn.commit()

    def _validar_membros(self, execucao: str, membros: list[dict[str, Any]]) -> list[tuple[str, int]]:
        pares: list[tuple[str, int]] = []
        vistos: set[str] = set()
        for m in membros:
            tid = str((m or {}).get("tid") or "")
            posicao = (m or {}).get("posicao", 0)
            if not tid:
                raise GrupoAbaInvalido(M("grupo_aba.membro_sem_tid"))
            if tid in vistos:
                raise GrupoAbaInvalido(M("grupo_aba.membro_repetido", tid=tid))
            if isinstance(posicao, bool) or not isinstance(posicao, int) or posicao < 0:
                raise GrupoAbaInvalido(M("grupo_aba.posicao_invalida", tid=tid))
            linha = self._one(
                "SELECT tid FROM terminais_abertos WHERE tid = ? AND execucao = ? AND fechado_em IS NULL",
                (tid, execucao),
            )
            if linha is None:
                raise GrupoAbaInvalido(M("grupo_aba.aba_desconhecida", tid=tid))
            vistos.add(tid)
            pares.append((tid, posicao))
        return pares

    def definir_membros_grupo_aba(self, grupo_aba_id: int, membros: list[dict[str, Any]]) -> dict[str, Any]:
        """Substitui os membros: a lista vira o grupo (abas de outro grupo mudam para este;
        as que saíram ficam soltas). Lista vazia esvazia o grupo sem apagá-lo."""
        g = self.grupo_aba(grupo_aba_id)
        if g is None:
            raise NaoEncontrado(M("grupo_aba.nao_encontrado"))
        pares = self._validar_membros(g["execucao"], membros)
        # Só as abas desta execução: as de uma execução anterior que ainda esperam o
        # "reabrir" (reabertura em levas) não podem perder o grupo.
        self.conn.execute(
            "UPDATE terminais_abertos SET grupo_aba_id = NULL, posicao = NULL WHERE grupo_aba_id = ? AND execucao IS ?",
            (grupo_aba_id, g["execucao"]),
        )
        self.conn.executemany(
            "UPDATE terminais_abertos SET grupo_aba_id = ?, posicao = ? WHERE tid = ?",
            [(grupo_aba_id, pos, tid) for tid, pos in pares],
        )
        self.conn.commit()
        return self.grupo_aba(grupo_aba_id)  # type: ignore[return-value]

    def vincular_terminal_grupo_aba(self, tid: str, grupo_aba_id: int | None, posicao: int | None) -> None:
        """Põe uma aba num grupo (sem validar: uso interno do reabrir)."""
        self.conn.execute(
            "UPDATE terminais_abertos SET grupo_aba_id = ?, posicao = ? WHERE tid = ?",
            (grupo_aba_id, posicao if grupo_aba_id is not None else None, tid),
        )
        self.conn.commit()

    def grupo_aba_do_terminal(self, tid: str) -> tuple[int | None, int | None]:
        row = self.conn.execute(
            "SELECT grupo_aba_id, posicao FROM terminais_abertos WHERE tid = ?", (tid,)
        ).fetchone()
        return (row[0], row[1]) if row else (None, None)

    def reordenar_grupos_abas(self, execucao: str, ids: list[int]) -> None:
        """A ordem da lista vira a ordem dos grupos desta execução."""
        da_execucao = {g["id"] for g in self._all("SELECT id FROM grupos_abas WHERE execucao = ?", (execucao,))}
        estranhos = [i for i in ids if i not in da_execucao]
        if estranhos:
            raise GrupoAbaInvalido(M("grupo_aba.estranhos", ids=estranhos))
        self.conn.executemany(
            "UPDATE grupos_abas SET ordem = ? WHERE id = ?", [(i, gid) for i, gid in enumerate(ids)]
        )
        self.conn.commit()

    def adotar_grupo_aba(self, grupo_aba_id: int, execucao: str) -> dict[str, Any] | None:
        """O "reabrir abas" traz o grupo de uma execução anterior para esta (mesma linha,
        não destacado). Idempotente: reabrir o grupo em duas levas não duplica."""
        if self._one("SELECT id FROM grupos_abas WHERE id = ?", (grupo_aba_id,)) is None:
            return None
        self.conn.execute(
            "UPDATE grupos_abas SET execucao = ?, destacado = 0 WHERE id = ?", (execucao, grupo_aba_id)
        )
        self.conn.commit()
        return self.grupo_aba(grupo_aba_id)

    def grupos_destacados(self) -> list[int]:
        """Grupos marcados como destacados (lido na partida, antes de `limpar_destacados`)."""
        return [r["id"] for r in self._all("SELECT id FROM grupos_abas WHERE destacado != 0 ORDER BY id")]

    def limpar_destacados(self) -> None:
        """Na partida nenhuma janela destacada existe ainda."""
        self.conn.execute("UPDATE grupos_abas SET destacado = 0 WHERE destacado != 0")
        self.conn.commit()

    def terminais_anteriores(self, execucao_atual: str) -> list[dict[str, Any]]:
        """Abas de Claude que estavam abertas quando uma execução anterior caiu ou fechou.

        Por session_id vale a linha mais recente (de qualquer execução): se ela é da
        execução atual (já reaberta ou fechada agora) ou teve a oferta resolvida
        (fechada pelo usuário, reaberta, descartada), a sessão não entra. Fork e
        /clear são resolvidos pelo último SessionStart da aba. Abas de CLIs genéricos
        (cli != 'claude') não entram: sem hooks completos não há como retomar sozinho.
        """
        # rowid = ordem de inserção: decide "a mais recente" sem depender do relógio.
        linhas = self._all("SELECT * FROM terminais_abertos WHERE modo != 'shell' AND cli = 'claude' ORDER BY rowid")
        ultima: dict[str, dict[str, Any]] = {}
        for t in linhas:
            sid = self.sessao_atual_do_terminal(t["tid"]) or t["session_id"]
            if sid:
                t["session_id"] = sid
                ultima[sid] = t  # a última aba aberta com a sessão vence
        pendentes = [t for t in ultima.values() if t["execucao"] != execucao_atual and t["fechado_por"] is None]
        return sorted(pendentes, key=lambda t: (t["execucao"], t["ordem"]))

    def terminais_para_reabrir(self, execucao_atual: str) -> list[dict[str, Any]]:
        """Nome do contrato V2 (C4) para `terminais_anteriores`."""
        return self.terminais_anteriores(execucao_atual)

    def resolver_anteriores(self, session_ids: list[str], execucao_atual: str, por: str) -> int:
        """Tira as sessões da oferta (reabertas ou descartadas): não reaparecem na próxima partida."""
        alvo = set(session_ids)
        tids = [t["tid"] for t in self.terminais_anteriores(execucao_atual) if t["session_id"] in alvo]
        self.conn.executemany(
            "UPDATE terminais_abertos SET fechado_em = ?, fechado_por = ? WHERE tid = ?",
            [(agora(), por, tid) for tid in tids],
        )
        self.conn.commit()
        return len(tids)

    # ---- restauração automática na partida (o estado vem do banco: crash também volta) ----

    def execucao_anterior(self, execucao_atual: str) -> str | None:
        """A execução mais recente (antes desta) que abriu alguma aba."""
        row = self.conn.execute(
            "SELECT execucao FROM terminais_abertos WHERE execucao != ? ORDER BY rowid DESC LIMIT 1", (execucao_atual,)
        ).fetchone()
        return row[0] if row else None

    def terminais_para_restaurar(self, execucao_atual: str, origens: list[str]) -> list[dict[str, Any]]:
        """Abas ainda abertas (sem fechado_por) nas execuções `origens`, na ordem em que estavam.

        Claude (não-shell) segue a regra da oferta de reabrir (`terminais_anteriores`: uma por conversa, fork
        e /clear pelo último SessionStart); Terminal e agentes básicos não têm conversa e entram pela linha.
        Só das `origens` (a última execução, mais as que ela não terminou de restaurar): linhas antigas de
        Terminal nunca foram resolvidas e não podem voltar todas de uma vez."""
        alvo = [o for o in dict.fromkeys(origens) if o and o != execucao_atual]
        if not alvo:
            return []
        claude = [t for t in self.terminais_anteriores(execucao_atual) if t["execucao"] in alvo]
        marcas = ",".join("?" for _ in alvo)
        outros = self._all(
            f"SELECT * FROM terminais_abertos WHERE execucao IN ({marcas}) AND fechado_por IS NULL "
            f"AND (modo = 'shell' OR cli != 'claude') ORDER BY rowid",
            tuple(alvo),
        )
        pos = {e: i for i, e in enumerate(alvo)}  # a última execução primeiro; dentro dela, a ordem das abas
        return sorted(claude + outros, key=lambda t: (pos.get(t["execucao"], 99), t["ordem"], t["aberto_em"]))

    def resolver_terminais(self, tids: list[str], por: str) -> int:
        """Tira as linhas da restauração/oferta (já restauradas ou que não deu para abrir)."""
        cur = self.conn.executemany(
            "UPDATE terminais_abertos SET fechado_em = ?, fechado_por = ? WHERE tid = ? AND fechado_por IS NULL",
            [(agora(), por, tid) for tid in tids],
        )
        self.conn.commit()
        return cur.rowcount

    def herdar_canais_tunel(self, tid_antigo: str, tid_novo: str) -> None:
        """A aba restaurada entra nos canais manuais em que a antiga estava (os de grupo seguem o grupo) e herda os avisos de bots."""
        # troca o tid (não copia): o antigo está morto e não pode se acumular como par fantasma no canal
        self.conn.execute("UPDATE OR IGNORE tunel_membros SET tid = ? WHERE tid = ?", (tid_novo, tid_antigo))
        self.conn.execute("DELETE FROM tunel_membros WHERE tid = ?", (tid_antigo,))
        # o bot que pediu para ser avisado desta conversa continua avisado
        self.conn.execute("UPDATE bot_vigias SET tid = ? WHERE tid = ?", (tid_novo, tid_antigo))
        self.conn.commit()

    def sessao_teve_conversa(self, session_id: str) -> bool:
        """A conversa recebeu algum prompt (UserPromptSubmit) ou tem ponto na Linha do tempo ou cópia do transcript."""
        if self.conn.execute(
            "SELECT 1 FROM eventos WHERE session_id = ? AND tipo = 'UserPromptSubmit' LIMIT 1", (session_id,)
        ).fetchone():
            return True
        s = self.sessao(session_id)
        return bool(s and s.get("espelho_path")) or self.ultimo_checkpoint(session_id) is not None

    def ultimo_checkpoint(self, session_id: str) -> dict[str, Any] | None:
        return self._one(
            "SELECT * FROM checkpoints WHERE session_id = ? ORDER BY turno DESC LIMIT 1",
            (session_id,),
        )

    def checkpoints(self, session_id: str) -> list[dict[str, Any]]:
        return self._all(
            "SELECT * FROM checkpoints WHERE session_id = ? ORDER BY turno", (session_id,)
        )

    def registrar_checkpoint(
        self, session_id: str, linhas: int, tamanho: int, sha256: str, prompt_resumo: str | None
    ) -> dict[str, Any]:
        ultimo = self.ultimo_checkpoint(session_id)
        turno = (ultimo["turno"] if ultimo else 0) + 1
        self.conn.execute(
            """INSERT INTO checkpoints (session_id, turno, ts, linhas, bytes, sha256, prompt_resumo)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (session_id, turno, agora(), linhas, tamanho, sha256, prompt_resumo),
        )
        self.conn.commit()
        return self.ultimo_checkpoint(session_id)  # type: ignore[return-value]

    # ---- preferências (chave → texto) ---------------------------------------

    def preferencia(self, chave: str, padrao: str | None = None) -> str | None:
        row = self.conn.execute("SELECT valor FROM preferencias WHERE chave = ?", (chave,)).fetchone()
        return padrao if row is None or row[0] is None else row[0]

    def definir_preferencia(self, chave: str, valor: Any) -> None:
        """Grava como texto (bool → "1"/"0"); None apaga a chave (volta ao padrão)."""
        if valor is None:
            self.conn.execute("DELETE FROM preferencias WHERE chave = ?", (chave,))
        else:
            if isinstance(valor, bool):
                valor = "1" if valor else "0"
            self.conn.execute(
                "INSERT INTO preferencias (chave, valor) VALUES (?, ?) "
                "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
                (chave, str(valor)),
            )
        self.conn.commit()

    def preferencias(self) -> dict[str, str]:
        return {r["chave"]: r["valor"] for r in self._all("SELECT chave, valor FROM preferencias")}

    # ---- CLIs personalizados (perfis genéricos do usuário, co.clis) ----------

    def clis_personalizados(self) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM clis_personalizados ORDER BY nome COLLATE NOCASE, id")

    def cli_personalizado(self, cli_id: int) -> dict[str, Any] | None:
        return self._one("SELECT * FROM clis_personalizados WHERE id = ?", (cli_id,))

    def salvar_cli_personalizado(
        self, nome: str, comando: str, processos: str = "", id: int | None = None
    ) -> dict[str, Any]:
        """Cria (id None) ou edita. Nome/comando vazios → CliInvalido; id inexistente → NaoEncontrado.

        `processos`: nomes de executável separados por vírgula (vigia da aba); vazio = do comando."""
        nome = " ".join((nome or "").split())
        comando = (comando or "").strip()
        processos = ",".join(p.strip() for p in (processos or "").replace(";", ",").split(",") if p.strip())
        if not nome:
            raise CliInvalido(M("cli.nome_vazio"))
        if not comando:
            raise CliInvalido(M("cli.comando_vazio"))
        if id is None:
            cur = self.conn.execute(
                "INSERT INTO clis_personalizados (nome, comando, processos, criado_em) VALUES (?, ?, ?, ?)",
                (nome, comando, processos, agora()),
            )
            id = cur.lastrowid
        else:
            if self.cli_personalizado(id) is None:
                raise NaoEncontrado(M("cli.personalizado_nao_encontrado"))
            self.conn.execute(
                "UPDATE clis_personalizados SET nome = ?, comando = ?, processos = ? WHERE id = ?",
                (nome, comando, processos, id),
            )
        self.conn.commit()
        return self.cli_personalizado(id)  # type: ignore[arg-type,return-value]

    def remover_cli_personalizado(self, id: int) -> bool:  # noqa: A002 — nome do contrato C4
        cur = self.conn.execute("DELETE FROM clis_personalizados WHERE id = ?", (id,))
        self.conn.commit()
        return cur.rowcount > 0
