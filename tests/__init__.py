"""Rede da suíte: nenhum teste abre programa de verdade na tela de quem a roda (VS Code, navegador, Finder, Explorer, notificação).

O aviso de auditoria do Python chega antes de o processo nascer e recusar aqui o impede. Vale para o processo da suíte, com ou sem
tests/base.py; o teste que esquecer o objeto falso recebe um erro em vez de abrir o programa."""

from __future__ import annotations

import os
import re
import sys

PROGRAMAS = {"open", "xdg-open", "osascript", "code", "explorer"}


class AbriuDeVerdade(PermissionError):
    pass


def _programa(args: object) -> str:
    """Nome do programa de uma chamada do subprocess: lista no Unix, texto no Windows."""
    if isinstance(args, (list, tuple)):
        primeiro = os.fsdecode(args[0]) if args else ""
    else:
        m = re.match(r'\s*(?:"([^"]+)"|(\S+))', os.fsdecode(args) if args else "")
        primeiro = (m[1] or m[2]) if m else ""
    nome = re.split(r"[\\/]", primeiro)[-1].lower()
    return re.sub(r"\.(exe|cmd|bat)$", "", nome)


def _vigiar(evento: str, args: tuple) -> None:
    if evento in ("os.startfile", "webbrowser.open") or evento == "subprocess.Popen" and _programa(args[1]) in PROGRAMAS:
        raise AbriuDeVerdade(f"teste tentou abrir um programa de verdade: {evento} {args[:2]!r}")


sys.addaudithook(_vigiar)
