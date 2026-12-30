"""Shell da aba fora do Windows: um zsh interativo que roda a linha do agente e continua aberto na pasta do projeto.

É o equivalente do `powershell -NoExit -Command <linha>`: quando o agente sai, o zsh fica, e o "retomar aqui" digita nele.

O zsh lê os arquivos de partida da pasta em ZDOTDIR. O Cais aponta para `<dados>/zsh`, cujos arquivos carregam os da pessoa e, no
fim, deixam a linha do agente para o primeiro `precmd` (o gancho que o zsh chama antes de mostrar o prompt). Não direto no .zshrc:
há temas (powerlevel10k) que desviam a saída enquanto o .zshrc roda, e o agente desenharia num arquivo em vez de na tela; e o
.zlogin da pessoa só seria lido depois que o agente saísse. A ZDOTDIR da pessoa volta ao que era antes de a linha rodar, também
quando o .zshenv dela a troca.

A linha vai em CO_CMD_INICIAL, apagada antes de o agente começar. Tudo aqui é função pura ou texto, para os testes rodarem em qualquer
sistema; quem abre processo é co/pty_posix.py."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Mapping, MutableMapping

from . import privado

ENV_COMANDO = "CO_CMD_INICIAL"
ENV_SHELL = "CO_SHELL"  # outro zsh (o padrão é o do PATH, e no macOS o /bin/zsh sempre existe)
PASTA = "zsh"
_CABECALHO = "# Gerado pelo Cais a cada abertura de aba: não edite. Carrega os seus arquivos do zsh e depois a linha do agente.\n"


def definicao_fim(funcao: str, osc: str) -> str:
    """A função do marcador de fim: um OSC invisível com o código de saída do comando anterior."""
    return f"{funcao}() {{ printf '\\033]{osc}%s\\007' \"$?\"; }}"


def aspas(valor: str) -> str:
    """Literal do shell, sempre entre aspas simples: também o nome do agente, para um alias da pessoa com o mesmo nome (que pode trazer
    opções, como a de pular permissões) não entrar no lugar dele. NUL não existe num argumento de programa: sai fora."""
    return "'" + str(valor).replace("\0", "").replace("'", "'\"'\"'") + "'"


def _carregar(nome: str) -> str:
    return (f'if [[ -n "$CO_ZDOTDIR_ORIG" ]]; then ZDOTDIR="$CO_ZDOTDIR_ORIG"; else unset ZDOTDIR; fi\n'
            f'[[ -f "${{ZDOTDIR:-$HOME}}/{nome}" ]] && source "${{ZDOTDIR:-$HOME}}/{nome}"\n')


_VOLTAR = 'CO_ZDOTDIR_ORIG="${ZDOTDIR:-}"\nZDOTDIR="$CO_ZDOTDIR_CAIS"\n'  # o arquivo da pessoa pode ter trocado a ZDOTDIR


def arquivos_rc() -> dict[str, str]:
    return {
        ".zshenv": _CABECALHO + 'CO_ZDOTDIR_CAIS="$ZDOTDIR"\n' + _carregar(".zshenv") + _VOLTAR,
        ".zprofile": _CABECALHO + _carregar(".zprofile") + _VOLTAR,
        ".zshrc": _CABECALHO + (
            # o /etc/zshrc do macOS já rodou e pôs o histórico dentro da ZDOTDIR: o histórico é o da pessoa
            'if [[ -n "$CO_ZDOTDIR_ORIG" ]]; then ZDOTDIR="$CO_ZDOTDIR_ORIG"; else unset ZDOTDIR; fi\n'
            '[[ "$HISTFILE" == "$CO_ZDOTDIR_CAIS"/* ]] && HISTFILE="${ZDOTDIR:-$HOME}/${HISTFILE:t}"\n'
            '[[ -f "${ZDOTDIR:-$HOME}/.zshrc" ]] && source "${ZDOTDIR:-$HOME}/.zshrc"\n'
            "unset CO_ZDOTDIR_ORIG CO_ZDOTDIR_CAIS\n"
            f'if [[ -n "${ENV_COMANDO}" ]]; then\n'
            f'  __co_cmd="${ENV_COMANDO}"\n'
            f"  unset {ENV_COMANDO}\n"
            "  __co_inicio() {\n"
            "    precmd_functions=(${precmd_functions:#__co_inicio})\n"
            '    local cmd="$__co_cmd"\n'
            "    unset __co_cmd\n"
            '    eval "$cmd"\n'
            "  }\n"
            "  precmd_functions+=(__co_inicio)\n"
            "fi\n"),
    }


def gravar_rc(data_dir: Path) -> Path:
    """<dados>/zsh com os três arquivos (só regrava o que mudou). Atômico: outra aba pode estar lendo."""
    pasta = privado.pasta(Path(data_dir) / PASTA)
    for nome, texto in arquivos_rc().items():
        alvo = pasta / nome
        try:
            if alvo.read_text(encoding="utf-8") == texto:
                continue
        except (OSError, ValueError):
            pass
        tmp = alvo.with_name(f"{nome}.{os.getpid()}.tmp")
        privado.escrever(tmp, texto)
        os.replace(tmp, alvo)
    return pasta


def zsh(env: Mapping[str, str] | None = None) -> str:
    """O zsh da aba. CO_SHELL só vale se for um zsh: outro shell não lê a ZDOTDIR e a linha do agente nunca rodaria."""
    pedido = (os.environ if env is None else env).get(ENV_SHELL) or ""
    if pedido and os.path.basename(pedido).startswith("zsh"):
        achado = shutil.which(pedido)
        if achado:
            return achado
    return "/bin/zsh" if os.access("/bin/zsh", os.X_OK) else shutil.which("zsh") or "/bin/zsh"


def argv(shell: str | None = None) -> list[str]:
    return [shell or zsh(), "-l", "-i"]


def ambiente(env: Mapping[str, str], comando: str | None, data_dir: Path) -> dict[str, str]:
    """O que o ambiente da aba precisa a mais. `env`: o ambiente de onde ela nasce."""
    saida = {"CO_ZDOTDIR_ORIG": env.get("ZDOTDIR") or "", "ZDOTDIR": str(gravar_rc(data_dir))}
    if comando:
        saida[ENV_COMANDO] = comando
    # Aberto pelo Terminal, a aba herdaria a identificação dele, e o /etc/zshrc do macOS ligaria a restauração de janelas do Terminal
    saida["TERM_PROGRAM"], saida["TERM_SESSION_ID"], saida["TERM_PROGRAM_VERSION"] = "Cais", "", ""
    if not (env.get("LC_ALL") or env.get("LC_CTYPE") or env.get("LANG")):
        saida["LANG"] = "en_US.UTF-8"  # aberto pelo Finder não há LANG, e sem UTF-8 os acentos saem quebrados
    return saida


# ---- PATH de quem não veio de um terminal --------------------------------------------------------------
#
# Aberto pelo Finder ou pelo Dock, o app nasce com PATH=/usr/bin:/bin:/usr/sbin:/sbin: as abas até acham os agentes (o zsh delas lê os
# arquivos da pessoa), mas o app em si diria que não há agente, git nem VS Code instalado.

_MARCA = "__cais_path__"
PASTAS_COMUNS = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin")


def ler_path(saida: str) -> str | None:
    """O que está entre as duas marcas (o .zshrc da pessoa pode escrever o que quiser em volta)."""
    partes = saida.split(_MARCA)
    return partes[1].strip() or None if len(partes) == 3 else None


def path_do_login(prazo: float = 8.0) -> str | None:
    """O PATH que um terminal desta pessoa teria. None se o shell não respondeu a tempo."""
    try:
        r = subprocess.run([zsh(), "-l", "-i", "-c", f'printf "%s" "{_MARCA}$PATH{_MARCA}"'], stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=prazo, cwd=str(Path.home()), start_new_session=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return ler_path(r.stdout.decode("utf-8", "replace"))


def completar_path(env: MutableMapping[str, str]) -> None:
    """Só quando o app não veio de um terminal (sem TERM). Acrescenta: nada do PATH atual se perde."""
    if env.get("TERM"):
        return
    novas = (path_do_login() or "").split(os.pathsep) + [os.path.expanduser(p) for p in PASTAS_COMUNS]
    atuais = (env.get("PATH") or "").split(os.pathsep)
    vistas = dict.fromkeys(p for p in (*novas, *atuais) if os.path.isabs(p))
    env["PATH"] = os.pathsep.join(p for p in vistas if p in atuais or os.path.isdir(p))
