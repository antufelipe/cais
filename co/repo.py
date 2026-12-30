"""Abertura de URL, pasta, VS Code ou arquivo fora da janela do app."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser

from .i18n import M

MAC = sys.platform == "darwin"
CODE_NO_MAC = "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"  # o `code` só vai para o PATH se a pessoa pedir
SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # app de janela: sem piscar console
# `code` no Windows é code.cmd: o cmd.exe interpretaria estes caracteres na pasta.
META_CMD = set('&|<>^%"!') if os.name == "nt" else set()


def _abrir_no_sistema(alvo: str, mostrar: bool = False) -> None:
    """App padrão, ou o gerenciador de arquivos com o item selecionado (`mostrar`)."""
    if sys.platform == "win32":
        if mostrar:
            # Explorer com o arquivo selecionado ("Mostrar na pasta"); caminho do Windows não tem aspas.
            subprocess.Popen(f'explorer.exe /select,"{alvo}"', close_fds=True)
        else:
            os.startfile(alvo)  # type: ignore[attr-defined]
        return
    if MAC:
        # pasta com extensão pode ser um programa (.app): abrir a executaria, então o Finder só a mostra
        mostrar = mostrar or (os.path.isdir(alvo) and bool(os.path.splitext(alvo)[1]))
        args = ["/usr/bin/open", *(["-R"] if mostrar else []), alvo]
    else:
        args = ["xdg-open", os.path.dirname(alvo) if mostrar else alvo]
    r = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=20)
    if r.returncode:
        raise OSError(r.stderr.decode("utf-8", "replace").strip()[:300] or f"código {r.returncode}")


def abrir(tipo: str, alvo: str) -> None:
    """Executa a abertura (já validada pelo servidor). Levanta FileNotFoundError sem VS Code."""
    if tipo == "url":
        webbrowser.open(alvo)
    elif tipo == "pasta":
        _abrir_no_sistema(alvo)  # Explorer, Finder
    elif tipo == "arquivo":
        _abrir_no_sistema(alvo)  # app padrão do tipo
    elif tipo == "pasta_do_arquivo":
        _abrir_no_sistema(alvo, mostrar=True)
    elif tipo in ("vscode", "vscode_arquivo"):
        code = shutil.which("code") or (CODE_NO_MAC if MAC and os.path.isfile(CODE_NO_MAC) else None)
        if not code:
            raise FileNotFoundError(M("repo.vscode_ausente"))
        # arquivo: `code -g <arquivo>` abre no editor (na janela já aberta, se houver)
        args = [code, "-g", alvo] if tipo == "vscode_arquivo" else [code, alvo]
        subprocess.Popen(args, creationflags=SEM_JANELA, close_fds=True)
    else:
        raise ValueError(M("repo.tipo_invalido", tipo=tipo))
