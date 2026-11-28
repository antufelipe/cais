"""Leitura da área de transferência do Windows para o colar do terminal.

O terminal (xterm.js) dependia do colar nativo do WebView2, que falhava com texto
de várias linhas. O front agora trata Ctrl+V / Ctrl+Shift+V / Shift+Insert, pede o
texto aqui e entrega ao xterm com `term.paste()`. Arquivos copiados no Explorer
(`ler_arquivos`) e imagens (`salvar_imagem_png`) viram anexos: `co/anexos.py` os põe
numa pasta no disco e o caminho vai para o prompt.

Só leitura: nunca escreve na área de transferência.
"""

from __future__ import annotations

import ctypes
import sys
import time
from typing import Any

CF_BITMAP = 2
CF_DIB = 8
CF_UNICODETEXT = 13
CF_HDROP = 15
CF_DIBV5 = 17
FORMATOS_IMAGEM = (CF_BITMAP, CF_DIB, CF_DIBV5)
TENTATIVAS = 10  # outro processo pode estar com a área de transferência aberta


def _api():
    if sys.platform != "win32":
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.CloseClipboard.restype = ctypes.c_bool
    user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
    user32.IsClipboardFormatAvailable.restype = ctypes.c_bool
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    return user32, kernel32


def ler() -> dict[str, Any]:
    """`{"texto": str|None, "tem_imagem": bool, "tem_arquivos": bool}` (ou `erro`)."""
    api = _api()
    if api is None:
        return {"texto": None, "tem_imagem": False, "tem_arquivos": False, "erro": "indisponivel"}
    user32, kernel32 = api
    for _ in range(TENTATIVAS):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        return {"texto": None, "tem_imagem": False, "tem_arquivos": False, "erro": "ocupada"}
    try:
        texto = None
        if user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            h = user32.GetClipboardData(CF_UNICODETEXT)
            if h:
                p = kernel32.GlobalLock(h)
                if p:
                    try:
                        texto = ctypes.wstring_at(p)
                    finally:
                        kernel32.GlobalUnlock(h)
        return {
            "texto": texto,
            "tem_imagem": any(user32.IsClipboardFormatAvailable(f) for f in FORMATOS_IMAGEM),
            "tem_arquivos": bool(user32.IsClipboardFormatAvailable(CF_HDROP)),
        }
    finally:
        user32.CloseClipboard()


def ler_arquivos() -> list[str] | None:
    """Caminhos copiados no Explorer (CF_HDROP), na ordem; None se não houver/indisponível."""
    api = _api()
    if api is None:
        return None
    user32, _kernel32 = api
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
    shell32.DragQueryFileW.restype = ctypes.c_uint
    for _ in range(TENTATIVAS):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        return None
    try:
        if not user32.IsClipboardFormatAvailable(CF_HDROP):
            return None
        h = user32.GetClipboardData(CF_HDROP)
        if not h:
            return None
        n = shell32.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
        caminhos = []
        for i in range(n):
            tam = shell32.DragQueryFileW(h, i, None, 0)
            buf = ctypes.create_unicode_buffer(tam + 1)
            shell32.DragQueryFileW(h, i, buf, tam + 1)
            if buf.value:
                caminhos.append(buf.value)
        return caminhos or None
    finally:
        user32.CloseClipboard()


# A imagem da área de transferência vem como DIB; o PNG sai do System.Drawing do próprio
# Windows (PowerShell em STA), sem dependência nova. Só lê a área de transferência.
_SALVAR_PNG = (
    "Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
    "$img = [System.Windows.Forms.Clipboard]::GetImage(); "
    "if ($null -eq $img) { exit 3 }; "
    "$img.Save($env:CO_DESTINO_PNG, [System.Drawing.Imaging.ImageFormat]::Png); exit 0"
)


def salvar_imagem_png(destino: str, timeout: float = 30.0) -> bool:
    """Grava a imagem da área de transferência em `destino` (PNG). False se não havia imagem."""
    import os
    import subprocess

    if sys.platform != "win32":
        return False
    env = dict(os.environ)
    env["CO_DESTINO_PNG"] = destino
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-Command", _SALVAR_PNG],
        capture_output=True, env=env, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return r.returncode == 0 and os.path.isfile(destino) and os.path.getsize(destino) > 0
