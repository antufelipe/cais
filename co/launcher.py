"""Monta a linha do PowerShell embutido que dispara o agente de IA na pasta do projeto.

O que muda de um CLI para outro (comando, modos, nomes de processo) fica no perfil
(co/clis). Aqui ficam o PowerShell da aba, o marcador de fim, o ambiente e o
settings de hooks que o Claude Code recebe por --settings.
"""

from __future__ import annotations

import base64
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import clis, config
from .i18n import M
from . import workspaces
from .hook import ENV_ALVO, ENV_HUB, ENV_ORIGEM, ENV_TID, EVENTOS_SUBAGENTE, MATCHER_SUBAGENTE

# Contrato C1: o hook HTTP lê estes do ambiente do processo do agente (headers $VAR).
ENV_HOOK_TOKEN = "CO_HOOK_TOKEN"
ENV_CLI = "CO_CLI"
ENV_HOOK_PORTA = "CO_HOOK_PORTA"
ENV_HOOK_MODO = "CO_HOOK_MODO"
MODOS_HOOK = ("http", "exec", "powershell")
MODO_HOOK_PADRAO = "http"

# Notification e StopFailure alimentam o estado vivo da aba (co/estado.py).
# Ambos existem no Claude Code 2.1.285 (schemas conferidos no binário).
EVENTOS_HOOK = ("SessionStart", "UserPromptSubmit", "Stop", "SessionEnd", "Notification", "StopFailure")
# Notification é frequente: só os tipos que mudam o estado da aba disparam o hook.
# idle_prompt ficou de fora (onda 3): chega depois de todo fim de turno e não muda o estado.
MATCHERS = {"Notification": "permission_prompt|agent_needs_input|elicitation_dialog"}
MODOS = ("novo", "resume", "fork", "shell")
# No modo http, SessionStart continua como command (exec): o Claude Code descarta hook http
# em SessionStart e Setup ("HTTP hooks are not supported for SessionStart", no binário 2.1.332;
# smoke do L3 confirmou). Sem ele, fork e /clear não ligam o ID novo à aba.
EVENTOS_SO_COMMAND = ("SessionStart",)
# Notification e StopFailure vão por http desde o lote Estados: o 2.1.332 os roda pelo mesmo
# executor dos outros eventos (o filtro de http só pega SessionStart/Setup) e o StopFailure por
# http foi visto chegar num smoke local (API stub devolvendo 400, sem LLM). Chegam ao servidor na
# hora (cutucam o push) em vez de esperar a conferência do banco. Válvula: CO_HOOK_ESTADO_EXEC=1
# devolve os dois ao exec (o caminho antigo, que segue funcionando pela conferência do banco).
ENV_HOOK_ESTADO_EXEC = "CO_HOOK_ESTADO_EXEC"
# Modo Chat: PermissionRequest por http (só no modo http). CO_CHAT_PERMISSOES=0 desliga.
ENV_CHAT_PERMISSOES = "CO_CHAT_PERMISSOES"
TIMEOUT_PERMISSAO = 330  # s; o servidor solta antes (co/chat.py: PRAZO_PERMISSAO_S = 300)
EVENTOS_ESTADO = ("Notification", "StopFailure")


def eventos_so_command() -> tuple[str, ...]:
    """Eventos que ficam em exec mesmo no modo http (SessionStart; + Notification/StopFailure pela válvula)."""
    if os.environ.get(ENV_HOOK_ESTADO_EXEC, "").strip() in ("1", "true", "sim"):
        return EVENTOS_SO_COMMAND + EVENTOS_ESTADO
    return EVENTOS_SO_COMMAND
HOOK_ENTRY = config.RAIZ / "hook_entry.py"

# Marcador de fim do claude: quando o `claude` retorna ao PowerShell da aba, a
# função abaixo imprime um OSC invisível (o xterm.js ignora OSC desconhecido; o
# ConPTY o repassa) com o exit code. A thread leitora do PTY o reconhece
# (co/pty_bridge.py) e a aba vira "claude_saiu" na hora — inclusive quando o
# claude sai antes de qualquer hook (ex.: "No conversation found").
OSC_FIM = "633;co-claude-fim;"
FUNCAO_FIM = "__co_fim"
WINDOWS = sys.platform == "win32"
if WINDOWS:
    DEFINICAO_FIM = (
        f"function global:{FUNCAO_FIM} {{ [Console]::Write([char]27 + ']{OSC_FIM}' + $LASTEXITCODE + [char]7) }}"
    )
    # O que aparece na cauda do terminal quando o agente devolveu o prompt do shell da aba.
    PROMPT_SHELL = "PS "
else:  # macOS/Linux: a aba roda o zsh (co/shell_posix) e o marcador sai por printf
    DEFINICAO_FIM = f"{FUNCAO_FIM}() {{ printf '\\033]{OSC_FIM}%s\\007' \"$?\"; }}"
    PROMPT_SHELL = "\x1b]" + OSC_FIM


def op_chamada() -> list[str]:
    """Operador de chamada antes do executável: `&` no PowerShell; nada no zsh."""
    return ["&"] if WINDOWS else []


def ps_quote(valor: str) -> str:
    """Literal PowerShell entre aspas simples, escapando aspas e crases (fora do Windows: shlex)."""
    if not WINDOWS:
        return shlex.quote(str(valor))
    s = str(valor)
    # o PowerShell fecha aspas simples tamb\u00e9m com \u2018 \u2019 \u201a \u201b (U+2018\u2013U+201B): todas viram '' (literal)
    for q in ("'", '"', "\u2018", "\u2019", "\u201a", "\u201b", "\u201c", "\u201d", "\u201e", "`"):
        s = s.replace(q, "''")
    return "'" + s + "'"


def comando_hook(python: str | None = None, data_dir: Path | None = None) -> str:
    """Comando do hook no modo powershell (v1). Os hooks rodam no PowerShell: precisa do '&'."""
    python = python or sys.executable
    data_dir = data_dir or config.data_dir()
    return f"& {ps_quote(python)} {ps_quote(str(HOOK_ENTRY))} --data-dir {ps_quote(str(data_dir))}"


def python_base() -> str:
    """Python de verdade, sem o redirecionador do venv (que cria um segundo processo).

    O hook só usa a biblioteca padrão e o hook_entry.py põe a própria pasta no
    sys.path para achar o pacote co: não precisa do site-packages do venv.
    """
    base = getattr(sys, "_base_executable", None) or sys.executable
    return base if base and Path(base).is_file() else sys.executable


def args_hook(data_dir: Path | None = None, cli: str = "claude") -> list[str]:
    data_dir = data_dir or config.data_dir()
    return [str(HOOK_ENTRY), "--data-dir", str(data_dir), "--cli", cli]


def resolver_modo_hook(modo: str | None = None, porta: int | None = None) -> str:
    """CO_HOOK_MODO: http (padrão) | exec | powershell. http sem porta conhecida cai para exec."""
    valor = (modo or os.environ.get(ENV_HOOK_MODO) or MODO_HOOK_PADRAO).strip().lower()
    if valor not in MODOS_HOOK:
        valor = MODO_HOOK_PADRAO
    if valor == "http" and not porta:
        valor = "exec"
    return valor


# Headers do hook HTTP: o Claude Code interpola $VAR do próprio ambiente (só as de allowedEnvVars).
HEADERS_HOOK = {
    "X-CO-Token": ENV_HOOK_TOKEN,
    "X-CO-Tid": ENV_TID,
    "X-CO-Hub": ENV_HUB,
    "X-CO-Origem": ENV_ORIGEM,
    "X-CO-Alvo": ENV_ALVO,
    "X-CO-Cli": ENV_CLI,
}


def entrada_hook(
    modo: str, python: str | None = None, data_dir: Path | None = None, porta: int | None = None
) -> dict:
    """Uma entrada de hook. Nunca async: a ordem dos eventos define o estado da aba."""
    if modo == "powershell":
        return {"type": "command", "shell": "powershell", "command": comando_hook(python, data_dir), "timeout": 15}
    if modo == "http":
        return {
            "type": "http",
            "url": f"http://127.0.0.1:{int(porta)}/api/hook",
            "timeout": 15,
            "headers": {h: f"${v}" for h, v in HEADERS_HOOK.items()},
            "allowedEnvVars": list(HEADERS_HOOK.values()),
        }
    # exec: sem shell, o Claude chama o Python direto (herda o ambiente da aba)
    return {"type": "command", "command": python or python_base(), "args": args_hook(data_dir), "timeout": 15}


# Mensagens entre sessões locais (ListAgents/SendMessage do Claude Code): duas abas abertas
# pelo app se enxergam pelo socket local e uma passava a receber mensagens da outra. O
# setting `crossSessionInbound` do próprio Claude decide o que a sessão faz com mensagem
# de outra sessão: "refuse" (recusa), "hold" (segura para revisão) ou "accept" (entrega).
ENV_MENSAGENS = "CO_MENSAGENS_ENTRE_SESSOES"
MENSAGENS_VALIDAS = ("refuse", "hold", "accept")
MENSAGENS_PADRAO = "refuse"


def politica_mensagens() -> str:
    valor = (os.environ.get(ENV_MENSAGENS) or MENSAGENS_PADRAO).strip().lower()
    return valor if valor in MENSAGENS_VALIDAS else MENSAGENS_PADRAO


def hook_settings(
    python: str | None = None,
    data_dir: Path | None = None,
    porta: int | None = None,
    modo: str | None = None,
) -> dict:
    modo = resolver_modo_hook(modo, porta)
    entrada = entrada_hook(modo, python, data_dir, porta)
    hooks = {}
    so_command = eventos_so_command()
    for evento in EVENTOS_HOOK:
        if modo == "http" and evento in so_command:
            grupo: dict = {"hooks": [entrada_hook("exec", python, data_dir)]}
        else:
            grupo = {"hooks": [dict(entrada)]}
        if evento in MATCHERS:
            grupo = {"matcher": MATCHERS[evento], **grupo}
        hooks[evento] = [grupo]
    if modo == "http":
        # Subagentes (Task/Agent): só por http — um processo Python por Task no modo exec pesaria.
        # Fora de EVENTOS_HOOK: o modo powershell continua idêntico à v1.
        for evento in EVENTOS_SUBAGENTE:
            grupo = {"hooks": [dict(entrada)]}
            if evento not in ("SubagentStart", "SubagentStop"):  # o matcher deles é o tipo de agente
                grupo = {"matcher": MATCHER_SUBAGENTE, **grupo}
            hooks[evento] = [grupo]
        if os.environ.get(ENV_CHAT_PERMISSOES, "1").strip() not in ("0", "false", "nao"):
            # Modo Chat: o cartão de permissão do chat responde pelo hook (co/chat.py). Rota própria, sem
            # hook.processar; o servidor só segura com o chat da aba aberto e devolve {} no resto (o menu
            # do TUI decide, como sem o Cais). Timeout longo: o servidor solta antes (PRAZO_PERMISSAO_S).
            hooks["PermissionRequest"] = [{"hooks": [{
                **entrada, "url": f"http://127.0.0.1:{int(porta)}/api/hook/permissao", "timeout": TIMEOUT_PERMISSAO,
            }]}]
    settings: dict = {"hooks": hooks}
    if modo == "http" and os.environ.get("CO_TUNEL", "1") != "0":
        # Só as ferramentas do túnel do próprio Cais (mcp__cais__*): sem isto o agente pede
        # permissão a cada pares()/enviar()/mensagens(). Nada além do servidor "cais" é liberado.
        settings["permissions"] = {"allow": ["mcp__cais"]}
    politica = politica_mensagens()
    if politica != "accept":  # "accept": não força nada, vale a configuração do usuário
        settings["crossSessionInbound"] = politica
    return settings


def escrever_hook_settings(
    data_dir: Path | None = None,
    porta: int | None = None,
    modo: str | None = None,
    *,
    path: Path | None = None,
    python: str | None = None,
) -> Path:
    """Grava <data_dir>/hook-settings.json (só se mudou) e devolve o caminho.

    Compatibilidade: um caminho .json no primeiro argumento é tratado como `path` (v1).
    """
    if data_dir is not None and Path(data_dir).suffix.lower() == ".json" and path is None:
        path, data_dir = Path(data_dir), None
    if path is None:
        path = Path(data_dir) / config.hook_settings_path().name if data_dir else config.hook_settings_path()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    dd = Path(data_dir) if data_dir else None
    novo = json.dumps(hook_settings(python, dd, porta, modo), indent=2, ensure_ascii=False)
    if not path.exists() or path.read_text(encoding="utf-8") != novo:
        path.write_text(novo, encoding="utf-8")
    return path


def claude_bin() -> str:
    return os.environ.get("CO_CLAUDE_BIN") or "claude"


def powershell_bin() -> str:
    if os.environ.get("CO_USE_PWSH"):
        return shutil.which("pwsh.exe") or "powershell.exe"
    return "powershell.exe"


# ---- shell da aba fora do Windows (zsh) ------------------------------------------
# O equivalente ao `powershell -NoExit -EncodedCommand`: um zsh interativo com ZDOTDIR apontando
# para <data>/zsh, cujos rc carregam os do usuário e depois rodam CO_CMD_INICIAL (a linha do
# agente + marcador de fim). Quando o agente sai, o zsh continua aberto na pasta do projeto.
ENV_CMD_INICIAL = "CO_CMD_INICIAL"
_RC_POSIX = {
    ".zshenv": '[ -f "$CO_ZDOTDIR_ORIG/.zshenv" ] && source "$CO_ZDOTDIR_ORIG/.zshenv"\n',
    ".zprofile": '[ -f "$CO_ZDOTDIR_ORIG/.zprofile" ] && source "$CO_ZDOTDIR_ORIG/.zprofile"\n',
    ".zshrc": (
        'ZDOTDIR="$CO_ZDOTDIR_ORIG"\n'
        '[ -f "$ZDOTDIR/.zshrc" ] && source "$ZDOTDIR/.zshrc"\n'
        f"{FUNCAO_FIM}() {{ printf '\\033]{OSC_FIM}%s\\007' \"$?\"; }}\n"
        f'if [ -n "${ENV_CMD_INICIAL}" ]; then\n'
        f'  __co_cmd="${ENV_CMD_INICIAL}"; unset {ENV_CMD_INICIAL}\n'
        '  eval "$__co_cmd"\n'
        'fi\n'
    ),
}


def shell_posix() -> str:
    return os.environ.get("CO_SHELL") or shutil.which("zsh") or "/bin/zsh"


def pasta_rc_posix(data_dir: Path | None = None) -> Path:
    pasta = Path(data_dir or config.data_dir()) / "zsh"
    pasta.mkdir(parents=True, exist_ok=True)
    for nome, conteudo in _RC_POSIX.items():
        arq = pasta / nome
        if not arq.exists() or arq.read_text(encoding="utf-8") != conteudo:
            arq.write_text(conteudo, encoding="utf-8")
    return pasta


def shell_posix_argv() -> list[str]:
    return [shell_posix(), "-l", "-i"]


def shell_posix_env(comando: str | None) -> dict[str, str]:
    env = {
        "CO_ZDOTDIR_ORIG": os.environ.get("ZDOTDIR") or str(Path.home()),
        "ZDOTDIR": str(pasta_rc_posix()),
    }
    if comando:
        env[ENV_CMD_INICIAL] = comando
    return env


# Variáveis que marcam "estou dentro de uma sessão Claude". Se o app for aberto
# de dentro de um terminal do Claude, elas vazariam e o claude filho sairia na hora.
ENV_DE_SESSAO = (
    "CLAUDECODE",
    "CLAUDE_PID",
    "CLAUDE_EFFORT",
    "CLAUDE_CODE_SESSION_ID",
    "CLAUDE_CODE_CHILD_SESSION",
    "CLAUDE_CODE_SESSION_ATTENDED",
    "CLAUDE_CODE_ENTRYPOINT",
    "CLAUDE_CODE_EXECPATH",
    "CLAUDE_CODE_MESSAGING_SOCKET",
    "CLAUDE_CODE_MESSAGING_TOKEN",
    "CLAUDE_PROJECT_DIR",
)


def ambiente_limpo() -> dict[str, str]:
    env = dict(os.environ)
    for chave in list(env):
        if chave.upper() in ENV_DE_SESSAO:
            env.pop(chave)
    return env


# Token do hook HTTP: o servidor registra aqui na partida (ou passa hook_token a montar).
_token_hook: str | None = None


def definir_token_hook(token: str | None) -> None:
    global _token_hook
    _token_hook = token or None


@dataclass
class Lancamento:
    argv: list[str]
    cwd: str
    env: dict[str, str]
    session_id: str | None  # conhecido antes (novo/resume); None em fork
    modo: str
    nome: str | None = None
    linha: str | None = None  # a chamada do claude (legível)
    comando: str | None = None  # o que vai codificado no argv: marcador + linha + marcador de fim
    extra: dict = field(default_factory=dict)
    # ID da aba, conhecido antes do spawn: vai no ambiente (CO_TID) e o hook grava
    # em cada evento. É o que liga fork e /clear (ID de sessão novo) à aba certa.
    tid: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    cli: str = "claude"
    # Nomes de processo para o vigia (do perfil). nomes_definidos=False: o
    # gerenciador resolve pelo `cli` (Lancamento montado à mão, testes).
    nomes_processo: frozenset[str] | None = None
    nomes_definidos: bool = False

    @property
    def cmdline(self) -> str:
        return subprocess.list2cmdline(self.argv)


def codificar_ps(comando: str) -> str:
    """-EncodedCommand: base64 de UTF-16LE. Evita qualquer problema de aspas no argv."""
    return base64.b64encode(comando.encode("utf-16-le")).decode("ascii")


def prompt_seguro(prompt: str) -> str:
    """Prompt posicional numa linha que o PowerShell 5.1 repassa intacto ao exe.

    O 5.1 não escapa aspas duplas ao chamar executável nativo, e quebra de linha
    ou '-' inicial mudariam o parse do CLI; barra no fim escaparia a aspa de fecho.
    """
    texto = " ".join(str(prompt).replace('"', "'").split())
    return texto.lstrip("-").rstrip("\\").strip()


TOOLKIT = config.RAIZ / "toolkit"
ENV_TOOLKIT = "CO_TOOLKIT"  # "0" não carrega o plugin do toolkit


def pasta_toolkit() -> Path | None:
    """Plugin do app (skills) carregado em toda sessão do app via --plugin-dir."""
    if (os.environ.get(ENV_TOOLKIT) or "1").strip() == "0":
        return None
    return TOOLKIT if (TOOLKIT / ".claude-plugin" / "plugin.json").is_file() else None


def linha_claude(
    modo: str, session_id: str | None, nome: str | None, settings: Path, prompt: str | None = None,
    workspace: dict | None = None, tunel: dict | None = None,
) -> str:
    """Compatibilidade: a linha do claude agora mora no perfil (co/clis/claude.py)."""
    return clis.linha_claude(modo, session_id, nome, settings, prompt, workspace=workspace, tunel=tunel)


def comando_da_aba(linha: str) -> str:
    """Linha do claude + marcador de fim (a função fica definida para o "retomar aqui")."""
    return f"{DEFINICAO_FIM}; {linha}; {FUNCAO_FIM}"


def linha_retomar(
    session_id: str, settings: Path | None = None, workspace: dict | None = None, tunel: dict | None = None,
) -> str:
    """O que o "retomar aqui" digita no PowerShell da aba (a função do marcador já existe lá).

    `workspace`: o contexto de co/workspaces.contexto_lancamento (--add-dir, --plugin-dir, mapa).
    `tunel`: o contexto de `contexto_tunel` (o mesmo da abertura da aba)."""
    settings = settings or config.hook_settings_path()
    return f"{linha_claude('resume', session_id, None, settings, workspace=workspace, tunel=tunel)}; {FUNCAO_FIM}"


# ---- túnel entre abas (co/tunel_mcp.py) ------------------------------------------
ENV_TUNEL = "CO_TUNEL"  # "0" desliga a injeção do servidor MCP do túnel
ENV_IDIOMA = "CO_IDIOMA"  # idioma do app: o servidor MCP do túnel fala nele com o agente
TUNEL_SCRIPT = config.PACOTE / "tunel_mcp.py"
NOME_MCP_TUNEL = "cais"
# Variáveis da aba que o servidor MCP precisa (o Codex só repassa as listadas em env_vars).
ENV_DO_TUNEL = (ENV_TID, ENV_HOOK_TOKEN, ENV_HOOK_PORTA, ENV_IDIOMA)
TOOL_TIMEOUT_TUNEL_S = 150  # aguardar() espera até 120 s; o padrão do Codex é 60 s


def tunel_ligado() -> bool:
    return (os.environ.get(ENV_TUNEL) or "1").strip() != "0"


def tunel_auto_entrega() -> bool:
    """Digita a mensagem do túnel no Claude ocioso (CO_TUNEL_AUTO=0 desliga; túnel desligado também)."""
    return tunel_ligado() and (os.environ.get("CO_TUNEL_AUTO") or "1").strip() != "0"


def pasta_tunel(data_dir: Path | None = None) -> Path:
    return Path(data_dir or config.data_dir()) / "tunel"


def caminho_mcp_tunel(tid: str, data_dir: Path | None = None) -> Path:
    return pasta_tunel(data_dir) / f"mcp-{tid}.json"


def python_tunel() -> str:
    """O Python do venv do app (sys.executable); pythonw.exe vira o python.exe ao lado (stdio do MCP)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        return str(exe.parent / "python.exe")
    return str(exe)


def entrada_mcp_tunel(python: str | None = None, env: dict[str, str] | None = None) -> dict:
    """{command, args[, env]} do servidor MCP do túnel. Sem env: o CLI repassa o ambiente da aba."""
    entrada: dict[str, Any] = {"command": python or python_tunel(), "args": [str(TUNEL_SCRIPT)]}
    if env:
        entrada["env"] = dict(env)
    return entrada


def contexto_tunel(
    tid: str, porta: int, token: str, idioma: str | None = None, data_dir: Path | None = None,
    python: str | None = None,
) -> dict:
    """Contexto do túnel para a linha do CLI; grava <data>/tunel/mcp-<tid>.json (--mcp-config do claude).

    O JSON leva CO_TID, a porta, o token e o idioma no `env` do servidor: não depende do
    Claude repassar o ambiente da aba ao processo do MCP. O arquivo some quando a aba fecha."""
    from .i18n import t as traduzir_texto

    python = python or python_tunel()
    env = {ENV_TID: tid, ENV_HOOK_PORTA: str(int(porta)), ENV_HOOK_TOKEN: token, ENV_IDIOMA: idioma or "pt-BR"}
    caminho = caminho_mcp_tunel(tid, data_dir)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    dados = {"mcpServers": {NOME_MCP_TUNEL: {"type": "stdio", **entrada_mcp_tunel(python, env)}}}
    caminho.write_text(json.dumps(dados, indent=2, ensure_ascii=False), encoding="utf-8")
    return {
        "python": python,
        "script": str(TUNEL_SCRIPT),
        "mcp_config": str(caminho),
        "prompt": traduzir_texto("tunel.prompt_sistema", idioma),
        "env_vars": list(ENV_DO_TUNEL),
        "tool_timeout_s": TOOL_TIMEOUT_TUNEL_S,
    }


def remover_config_tunel(tid: str, data_dir: Path | None = None) -> None:
    try:
        caminho_mcp_tunel(tid, data_dir).unlink()
    except OSError:
        pass


def _porta_ouvindo(porta: int, timeout: float = 0.2) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(porta)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def limpar_configs_tunel_orfas(
    vivos: "set[str] | frozenset[str]" = frozenset(), porta_propria: int | None = None, data_dir: Path | None = None,
) -> list[str]:
    """Apaga <data>/tunel/mcp-<tid>.json de abas que não existem (crash: o fechar da aba não rodou).

    Cada arquivo leva o token do app; um que sobra de uma execução morta não serve a ninguém. Defesa
    para dois apps na mesma pasta de dados: se a porta gravada no arquivo (que não é a deste app)
    ainda responde, o dono pode estar vivo e o arquivo fica. Devolve os tids apagados."""
    apagados: list[str] = []
    try:
        arquivos = list(pasta_tunel(data_dir).glob("mcp-*.json"))
    except OSError:
        return apagados
    sondadas: dict[int, bool] = {}  # uma conexão por porta, não por arquivo (a subida não pode demorar)
    for arq in arquivos:
        tid = arq.stem[len("mcp-"):]
        if tid in vivos:
            continue
        porta = None
        try:
            dados = json.loads(arq.read_text(encoding="utf-8"))
            porta = int(((dados.get("mcpServers") or {}).get(NOME_MCP_TUNEL) or {}).get("env", {}).get(ENV_HOOK_PORTA))
        except (OSError, ValueError, TypeError, AttributeError):
            porta = None
        if porta and porta != porta_propria:
            if porta not in sondadas:
                sondadas[porta] = _porta_ouvindo(porta)
            if sondadas[porta]:
                continue
        try:
            arq.unlink()
            apagados.append(tid)
        except OSError:
            pass
    return apagados


def toml_str(valor: str) -> str:
    """String TOML sem aspas duplas: literal ('...') ou, com apóstrofo, literal multilinha ('''...''').

    O valor vai no argv do Codex pela linha do PowerShell 5.1, que remove as aspas duplas ao
    chamar executável nativo: uma string básica ("...") chegava sem as aspas e o -c virava texto
    cru (ex.: `args` como string em vez de lista — caminho com apóstrofo, C:\\Users\\O'Brien).
    Só cai na básica (com escapes) no que nenhum literal representa: quebra de linha ou '''."""
    valor = str(valor)
    if "\n" in valor or "\r" in valor:
        return json.dumps(valor, ensure_ascii=False)
    if "'" not in valor:
        return f"'{valor}'"
    if "'''" not in valor:
        return f"'''{valor}'''"  # até dois apóstrofos colados aos delimitadores são válidos
    return json.dumps(valor, ensure_ascii=False)


def flags_codex_tunel(tunel: dict) -> list[str]:
    """`-c mcp_servers.cais.*` (valores TOML) para o Codex: command, args, env_vars e o timeout."""
    base = f"mcp_servers.{NOME_MCP_TUNEL}"

    def lista(itens) -> str:
        return "[" + ",".join(toml_str(i) for i in itens) + "]"

    pares = [
        f"{base}.command={toml_str(tunel['python'])}",
        f"{base}.args={lista([tunel['script']])}",
        f"{base}.env_vars={lista(tunel.get('env_vars') or ENV_DO_TUNEL)}",
        f"{base}.tool_timeout_sec={int(tunel.get('tool_timeout_s') or TOOL_TIMEOUT_TUNEL_S)}",
    ]
    saida: list[str] = []
    for par in pares:
        saida += ["-c", par]
    return saida


# Notificações do TUI do Codex como OSC 9 na saída (fim de turno, pedido de aprovação): co/sinais_pty.py.
# Só nesta linha (-c), nunca no ~/.codex/config.toml; "always" porque o foco do xterm não chega ao TUI.
SINAIS_CODEX = (("tui.notifications", "true"), ("tui.notification_method", "osc9"), ("tui.notification_condition", "always"))


def flags_codex_sinais() -> list[str]:
    """`-c tui.notifications=true -c tui.notification_method='osc9' -c tui.notification_condition='always'`."""
    saida: list[str] = []
    for chave, valor in SINAIS_CODEX:
        saida += ["-c", f"{chave}={valor if valor == 'true' else toml_str(valor)}"]
    return saida


def contexto_workspace(hub: dict, idioma: str | None = None) -> dict | None:
    """Contexto de lançamento de um hub workspace (`tipo`, `pastas` e `pasta` = cwd desta conversa)."""
    return workspaces.contexto_lancamento(hub, config.data_dir(), idioma)


def nome_projeto(hub: dict) -> str:
    """Nome do projeto para o -n da conversa (o nome dado pelo usuário; senão a pasta)."""
    nome = str(hub.get("nome") or "").strip()
    return nome or Path(str(hub.get("pasta") or "")).name or "Projeto"


def perfil_de(cli: "str | clis.PerfilCLI | None" = None, comando_personalizado: Any = None) -> clis.PerfilCLI:
    """Perfil pelo id.

    `comando_personalizado`: a linha de clis_personalizados (dict), só o comando (str),
    a lista de personalizados / o Store (procura `cli` nela) ou um PerfilCLI pronto.
    """
    if isinstance(cli, clis.PerfilCLI):
        return cli
    if comando_personalizado is None:
        return clis.obter(cli)
    if isinstance(comando_personalizado, clis.PerfilCLI):
        return comando_personalizado
    if isinstance(comando_personalizado, (list, tuple)) or hasattr(comando_personalizado, "clis_personalizados"):
        return clis.obter(cli, comando_personalizado)
    return clis.perfil_personalizado(comando_personalizado, id=cli if cli and cli != clis.PADRAO else None)


def perfil_tem_tunel(perfil: clis.PerfilCLI) -> bool:
    """Claude (--mcp-config) e Codex (-c mcp_servers.cais.*). Cursor/Gemini: registro global."""
    return bool(getattr(perfil, "suporta_tunel", lambda: False)())


def montar(
    hub: dict,
    modo: str = "novo",
    session_id: str | None = None,
    settings: Path | None = None,
    agora: datetime | None = None,
    prompt: str | None = None,
    cli: "str | clis.PerfilCLI" = "claude",
    hook_porta: int | None = None,
    comando_personalizado: Any = None,
    hook_token: str | None = None,
    idioma: str | None = None,
) -> Lancamento:
    """`hub` de tipo workspace traz `pastas` e `pasta` = o cwd da conversa (a principal, ou a
    escolhida ao abrir): as demais viram --add-dir e plugins (perfil claude) ou --add-dir (codex)."""
    if modo not in MODOS:
        raise ValueError(M("launcher.modo_invalido", modo=modo))
    perfil = perfil_de(cli, comando_personalizado)
    if modo not in perfil.modos():
        raise ValueError(M(f"launcher.nao_permite.{modo}", agente=perfil.nome))
    if modo in ("resume", "fork") and not session_id:
        raise ValueError(M("launcher.exige_id"))
    if prompt and modo != "novo":
        raise ValueError(M("launcher.prompt_so_novo"))
    if prompt and not perfil.aceita_prompt():
        raise ValueError(M("launcher.sem_prompt", agente=perfil.nome))

    settings = settings or config.hook_settings_path()
    tid = uuid.uuid4().hex[:12]  # antes da linha: o --mcp-config do túnel é por aba
    token = hook_token or _token_hook or os.environ.get(ENV_HOOK_TOKEN)
    nome = None
    if modo == "novo":
        session_id = str(uuid.uuid4()) if perfil.caps.id_controlavel else None
        # Sem aspas duplas nem quebra de linha: o PowerShell 5.1 as remove ao chamar o exe e
        # uma aspa sem par desloca os argumentos seguintes (projeto chamado `Loja "A"`).
        nome = " ".join(f"{nome_projeto(hub)} {(agora or datetime.now()).strftime('%Y-%m-%d %H:%M')}"
                        .replace('"', "'").split())

    argv = [powershell_bin(), "-NoLogo", "-NoExit"] if WINDOWS else shell_posix_argv()
    linha = comando = None
    ws = contexto_workspace(hub, idioma) if modo != "shell" else None
    tun = None
    if modo != "shell" and hook_porta and token and tunel_ligado() and perfil_tem_tunel(perfil):
        tun = contexto_tunel(tid, int(hook_porta), token, idioma)
    if modo != "shell":
        extras: dict[str, Any] = {}
        if ws:
            extras["workspace"] = ws
        if tun:
            extras["tunel"] = tun
        linha = perfil.linha(modo, session_id, nome, settings, prompt, **extras)
        comando = comando_da_aba(linha)
        if WINDOWS:
            argv += ["-EncodedCommand", codificar_ps(comando)]

    env = ambiente_limpo()
    if not WINDOWS:
        env.update(shell_posix_env(comando))
    env[ENV_TID] = tid
    env[ENV_HUB] = str(hub["id"])
    env[ENV_ORIGEM] = modo
    env["CO_DATA_DIR"] = str(config.data_dir())
    if modo in ("resume", "fork"):
        env[ENV_ALVO] = session_id or ""
    else:
        env.pop(ENV_ALVO, None)
    env[ENV_CLI] = perfil.id
    env[ENV_IDIOMA] = idioma or "pt-BR"
    if token:
        env[ENV_HOOK_TOKEN] = token
    if hook_porta:
        env[ENV_HOOK_PORTA] = str(int(hook_porta))
    env.setdefault("TERM", "xterm-256color")
    if not WINDOWS:
        env.setdefault("LANG", "en_US.UTF-8")
        if modo == "shell":
            env.pop(ENV_CMD_INICIAL, None)
    nomes = None if modo == "shell" else perfil.nomes_processo()

    return Lancamento(
        argv=argv,
        cwd=hub["pasta"],
        env=env,
        session_id=None if modo in ("fork", "shell") else session_id,
        modo=modo,
        nome=nome,
        linha=linha,
        comando=comando,
        extra={**({"alvo": session_id} if modo in ("resume", "fork") else {}), **({"workspace": ws} if ws else {}),
               **({"tunel": tun} if tun else {}),
               **({"sinais": perfil.fonte_sinais()} if modo != "shell" and perfil.fonte_sinais() else {}),
               # aba aberta com prompt: o detector de turno (co/sinais_pty.py) conta o primeiro spinner como turno
               **({"sinais_prompt": True} if prompt and modo != "shell" and perfil.fonte_sinais() else {})},
        tid=tid,
        cli=perfil.id,
        nomes_processo=frozenset(nomes) if nomes else None,
        nomes_definidos=True,
    )
