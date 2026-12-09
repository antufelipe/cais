"""Abertura de URL, pasta, VS Code ou arquivo fora da janela do app."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import webbrowser

from .i18n import M

SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # app de janela: sem piscar console
# `code` no Windows é code.cmd: o cmd.exe interpretaria estes caracteres na pasta.
META_CMD = set('&|<>^%"!')


def _abrir_no_sistema(alvo: str) -> None:
    if sys.platform == "win32":
        os.startfile(alvo)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", alvo], close_fds=True)
    else:
        subprocess.Popen(["xdg-open", alvo], close_fds=True)


def abrir(tipo: str, alvo: str) -> None:
    """Executa a abertura (já validada pelo servidor). Levanta FileNotFoundError sem VS Code."""
    if tipo == "url":
        webbrowser.open(alvo)
    elif tipo == "pasta":
        _abrir_no_sistema(alvo)  # Explorer / Finder
    elif tipo == "arquivo":
        _abrir_no_sistema(alvo)  # app padrão do tipo
    elif tipo == "pasta_do_arquivo":
        # Explorer com o arquivo selecionado ("Mostrar na pasta"); caminho do Windows não tem aspas.
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", alvo], close_fds=True)
        elif sys.platform == "win32":
            subprocess.Popen(f'explorer.exe /select,"{alvo}"', close_fds=True)
        else:
            _abrir_no_sistema(os.path.dirname(alvo))
    elif tipo in ("vscode", "vscode_arquivo"):
        code = shutil.which("code")
        if not code:
            raise FileNotFoundError(M("repo.vscode_ausente"))
        # arquivo: `code -g <arquivo>` abre no editor (na janela já aberta, se houver)
        args = [code, "-g", alvo] if tipo == "vscode_arquivo" else [code, alvo]
        subprocess.Popen(args, creationflags=SEM_JANELA, close_fds=True)
    else:
        raise ValueError(M("repo.tipo_invalido", tipo=tipo))
