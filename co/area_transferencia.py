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
import struct
import sys
import time
import uuid
from typing import Any

from . import mac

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
    if sys.platform == "darwin":
        return mac.ler_area()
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
    if sys.platform == "darwin":
        return mac.arquivos_copiados()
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


# CLSID do codificador PNG do GDI+ (fixo no Windows)
_PNG = "557cf406-1a04-11d3-9a73-0000f81ef32e"


def ler_dib() -> bytes | None:
    """A imagem copiada como DIB (cabeçalho, paleta e pontos). O Windows converte os outros formatos de bitmap para este."""
    api = _api()
    if api is None:
        return None
    user32, kernel32 = api
    kernel32.GlobalSize.argtypes, kernel32.GlobalSize.restype = [ctypes.c_void_p], ctypes.c_size_t
    for _ in range(TENTATIVAS):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.02)
    else:
        return None
    try:
        h = user32.GetClipboardData(CF_DIB) if user32.IsClipboardFormatAvailable(CF_DIB) else None
        p = kernel32.GlobalLock(h) if h else None
        if not p:
            return None
        try:
            return ctypes.string_at(p, kernel32.GlobalSize(h))
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def _inicio_dos_pontos(dib: bytes) -> int | None:
    """Onde acabam cabeçalho, máscaras e paleta. None se não é um DIB inteiro."""
    if len(dib) < 40:
        return None
    tam, larg, alt, _planos, bits, compressao, _bytes, _x, _y, cores = struct.unpack_from("<IiiHHIIiiI", dib)
    if tam < 40 or larg <= 0 or alt == 0 or bits not in (1, 4, 8, 16, 24, 32) or compressao not in (0, 3) or cores > 256:
        return None
    mascaras = 12 if compressao == 3 and tam == 40 else 0
    paleta = (cores or (1 << bits)) if bits <= 8 else cores
    inicio = tam + mascaras + paleta * 4
    return inicio if inicio + ((larg * bits + 31) // 32) * 4 * abs(alt) <= len(dib) else None


def dib_para_png(dib: bytes, destino: str) -> bool:
    """Grava o DIB como PNG pelo GDI+ do próprio Windows (antes, um PowerShell escondido fazia isto)."""
    inicio = _inicio_dos_pontos(dib)
    if inicio is None or sys.platform != "win32":
        return False

    class Entrada(ctypes.Structure):
        _fields_ = [("versao", ctypes.c_uint32), ("cb", ctypes.c_void_p), ("a", ctypes.c_int), ("b", ctypes.c_int)]

    g, vp = ctypes.WinDLL("gdiplus"), ctypes.c_void_p
    g.GdiplusStartup.argtypes = [ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(Entrada), vp]
    g.GdiplusShutdown.argtypes, g.GdiplusShutdown.restype = [ctypes.c_size_t], None
    g.GdipCreateBitmapFromGdiDib.argtypes = [vp, vp, ctypes.POINTER(vp)]
    g.GdipSaveImageToFile.argtypes = [vp, ctypes.c_wchar_p, ctypes.c_char_p, vp]
    g.GdipDisposeImage.argtypes = [vp]
    ficha = ctypes.c_size_t()
    if g.GdiplusStartup(ctypes.byref(ficha), ctypes.byref(Entrada(1, None, 0, 0)), None) != 0:
        return False
    try:
        mem = ctypes.create_string_buffer(dib, len(dib))  # vive até o GdipDisposeImage: o GDI+ lê os pontos daqui
        img, base = vp(), ctypes.addressof(mem)
        if g.GdipCreateBitmapFromGdiDib(base, base + inicio, ctypes.byref(img)) != 0:
            return False
        try:
            return g.GdipSaveImageToFile(img, destino, uuid.UUID(_PNG).bytes_le, None) == 0
        finally:
            g.GdipDisposeImage(img)
    finally:
        g.GdiplusShutdown(ficha)


def salvar_imagem_png(destino: str) -> bool:
    """Grava a imagem da área de transferência em `destino` (PNG). False se não havia imagem."""
    if sys.platform == "darwin":
        return mac.salvar_imagem_png(destino)
    dib = ler_dib()
    return bool(dib) and dib_para_png(dib, destino)
