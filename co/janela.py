"""Onde a janela principal estava: guarda ao fechar, repõe antes de mostrar (janela.json na pasta de dados).

GetWindowPlacement/SetWindowPlacement do Windows, em vez de x/y/largura/altura do pywebview: guardam o tamanho de "restaurar"
mesmo com a janela maximizada, e o Windows traz de volta para a tela o que ficou num monitor que não existe mais.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from . import icone

SW_NORMAL, SW_MAXIMIZADA = 1, 3
MIN_L, MIN_A = 400, 300  # menor que isso não é uma janela que alguém deixou assim


def _estrutura():
    import ctypes
    from ctypes import wintypes

    class Posicao(ctypes.Structure):
        _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                    ("min", wintypes.POINT), ("max", wintypes.POINT), ("normal", wintypes.RECT)]

    p = Posicao()
    p.length = ctypes.sizeof(Posicao)
    return ctypes, wintypes, p


def ler(arquivo: Path) -> dict[str, Any] | None:
    try:
        d = json.loads(arquivo.read_text(encoding="utf-8"))
        x, y, x2, y2 = (int(v) for v in d["normal"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if x2 - x < MIN_L or y2 - y < MIN_A:
        return None
    return {"normal": [x, y, x2, y2], "maximizada": bool(d.get("maximizada"))}


def guardar(janela: Any, arquivo: Path) -> bool:
    try:
        ctypes, wintypes, p = _estrutura()
        hwnd = icone._hwnd_da_janela(janela)
        if not hwnd or not ctypes.windll.user32.GetWindowPlacement(wintypes.HWND(hwnd), ctypes.byref(p)):
            return False
        r = p.normal
        # minimizada: WPF_RESTORETOMAXIMIZED (2) diz se ela volta maximizada
        maximizada = p.showCmd == SW_MAXIMIZADA or (p.showCmd == 2 and bool(p.flags & 2))
        arquivo.write_text(json.dumps({"normal": [r.left, r.top, r.right, r.bottom], "maximizada": maximizada}), encoding="utf-8")
        return True
    except Exception:  # noqa: BLE001 — conforto: nunca impede de fechar
        return False


def repor(janela: Any, arquivo: Path) -> bool:
    d = ler(arquivo)
    if d is None:
        return False
    try:
        ctypes, wintypes, p = _estrutura()
        hwnd = icone._hwnd_da_janela(janela)
        if not hwnd:
            return False
        p.showCmd = SW_MAXIMIZADA if d["maximizada"] else SW_NORMAL
        p.normal = wintypes.RECT(*d["normal"])
        return bool(ctypes.windll.user32.SetWindowPlacement(wintypes.HWND(hwnd), ctypes.byref(p)))
    except Exception:  # noqa: BLE001
        return False


def lembrar(janela: Any, arquivo: Path) -> None:
    if sys.platform != "win32":
        return  # no macOS a janela abre sempre no tamanho padrão
    """Liga as duas pontas numa janela recém-criada."""
    try:
        janela.events.shown += lambda: repor(janela, arquivo)
        janela.events.closing += lambda: (guardar(janela, arquivo), None)[1]  # devolver False cancelaria o fechar
    except Exception:  # noqa: BLE001
        pass
