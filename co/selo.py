"""Selo numérico no botão da barra de tarefas: quantas abas estão em N1 (AGUARDA + ERRO), fable-estados §3.8.

ITaskbarList3::SetOverlayIcon por ctypes puro (sem comtypes/pywin32): o ícone de sobreposição é desenhado
aqui, pixel a pixel (disco âmbar `alerta` #ffb020 com o número em `sobre-alerta` #0a0c10, o vídeo inverso
da célula acesa do DESIGN.md), e vira HICON por CreateIconIndirect. Zero = sem selo. Cada janela nativa
mostra o número que ela mesma põe no título: a principal, o total; uma destacada, as abas dela.

As chamadas COM rodam numa thread própria (STA, uma fila): a ponte js_api do pywebview chama de threads
quaisquer, e o objeto do TaskbarList é criado e usado sempre na mesma thread. Tudo tolerante a falha:
selo nunca derruba o app (sem Windows, sem Explorer, botão ainda não criado: não faz nada).

Vtable do ITaskbarList3 (contada a partir do IUnknown): 0 QueryInterface, 1 AddRef, 2 Release, 3 HrInit,
4 AddTab, 5 DeleteTab, 6 ActivateTab, 7 SetActiveAlt, 8 MarkFullscreenWindow, 9 SetProgressValue,
10 SetProgressState, 11 RegisterTab, 12 UnregisterTab, 13 SetTabOrder, 14 SetTabActive,
15 ThumbBarAddButtons, 16 ThumbBarUpdateButtons, 17 ThumbBarSetImageList, 18 SetOverlayIcon.
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from typing import Any, Callable

COR_DISCO = (0xFF, 0xB0, 0x20)   # --alerta (tema escuro): o selo é âmbar como a célula acesa
COR_NUMERO = (0x0A, 0x0C, 0x10)  # --sobre-alerta
MAX_SELO = 99
TAM_PADRAO = 16
NOVA_TENTATIVA_S = 60.0  # ITaskbarList3 indisponível (Explorer reiniciando, por exemplo): tenta de novo depois
REPETIR_FALHA_S = (1.0, 3.0, 8.0)  # SetOverlayIcon falhou na thread (botão ainda não criado): repete sozinho

CLSID_TASKBARLIST = "{56FDF344-FD6D-11D0-958A-006097C9A090}"
IID_ITASKBARLIST3 = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"
VT_HRINIT = 3
VT_SET_OVERLAY_ICON = 18

# Algarismos 3x5 (linhas de cima para baixo, 3 bits cada: 0b100 = coluna da esquerda).
_DIGITOS = {
    "0": (0b111, 0b101, 0b101, 0b101, 0b111),
    "1": (0b010, 0b110, 0b010, 0b010, 0b111),
    "2": (0b111, 0b001, 0b111, 0b100, 0b111),
    "3": (0b111, 0b001, 0b011, 0b001, 0b111),
    "4": (0b101, 0b101, 0b111, 0b001, 0b001),
    "5": (0b111, 0b100, 0b111, 0b001, 0b111),
    "6": (0b111, 0b100, 0b111, 0b101, 0b111),
    "7": (0b111, 0b001, 0b010, 0b010, 0b010),
    "8": (0b111, 0b101, 0b111, 0b101, 0b111),
    "9": (0b111, 0b101, 0b111, 0b001, 0b111),
}


def texto_selo(n: int) -> str:
    """O que vai escrito: "1".."99" ("99" para mais). Vazio para zero ou negativo."""
    n = int(n or 0)
    return "" if n <= 0 else str(min(n, MAX_SELO))


def pixels_selo(n: int, tam: int = TAM_PADRAO) -> bytes | None:
    """BGRA (de cima para baixo, alfa não pré-multiplicado) tam x tam do selo; None para zero.

    Disco com borda suavizada (4x4 amostras por pixel) e o número centrado em blocos inteiros: um algarismo
    em escala tam//8, dois em max(1, tam//12)."""
    txt = texto_selo(n)
    if not txt:
        return None
    tam = max(12, min(64, int(tam)))
    escala = max(1, tam // 8) if len(txt) == 1 else max(1, tam // 12)
    larg = (len(txt) * 3 + (len(txt) - 1)) * escala
    alt = 5 * escala
    x0, y0 = (tam - larg) // 2, (tam - alt) // 2
    marcados: set[tuple[int, int]] = set()
    for i, ch in enumerate(txt):
        ox = x0 + i * 4 * escala
        for lin, bits in enumerate(_DIGITOS[ch]):
            for col in range(3):
                if bits & (0b100 >> col):
                    for dy in range(escala):
                        for dx in range(escala):
                            marcados.add((ox + col * escala + dx, y0 + lin * escala + dy))
    raio = tam / 2.0
    saida = bytearray(tam * tam * 4)
    for y in range(tam):
        for x in range(tam):
            dentro = 0
            for sy in range(4):
                for sx in range(4):
                    px, py = x + (sx + 0.5) / 4 - raio, y + (sy + 0.5) / 4 - raio
                    if px * px + py * py <= raio * raio:
                        dentro += 1
            alfa = round(255 * dentro / 16)
            r, g, b = COR_NUMERO if (x, y) in marcados else COR_DISCO
            k = (y * tam + x) * 4
            saida[k:k + 4] = bytes((b, g, r, alfa))
    return bytes(saida)


class _Win32Selo:
    """As peças Win32 (HICON e ITaskbarList3), usadas só pela thread do selo."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ct, self._wt = ctypes, wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD),
                        ("d4", ctypes.c_ubyte * 8)]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                        ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

        class ICONINFO(ctypes.Structure):
            _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                        ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP)]

        self._GUID, self._BIH, self._ICONINFO = GUID, BITMAPINFOHEADER, ICONINFO
        self._ole32 = ctypes.WinDLL("ole32")
        self._gdi32 = ctypes.WinDLL("gdi32")
        self._user32 = ctypes.WinDLL("user32")
        o, g, u = self._ole32, self._gdi32, self._user32
        o.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        o.CoInitializeEx.restype = ctypes.c_long
        o.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(GUID)]
        o.CLSIDFromString.restype = ctypes.c_long
        o.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
        o.CoCreateInstance.restype = ctypes.c_long
        g.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
        g.CreateDIBSection.restype = wintypes.HBITMAP
        g.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
        g.CreateBitmap.restype = wintypes.HBITMAP
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteObject.restype = wintypes.BOOL
        u.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
        u.CreateIconIndirect.restype = wintypes.HICON
        u.DestroyIcon.argtypes = [wintypes.HICON]
        u.DestroyIcon.restype = wintypes.BOOL
        u.GetSystemMetrics.argtypes = [ctypes.c_int]
        u.GetSystemMetrics.restype = ctypes.c_int
        self._tb = ctypes.c_void_p()
        self._set_overlay = None

    def _guid(self, texto: str):
        gd = self._GUID()
        if self._ole32.CLSIDFromString(texto, self._ct.byref(gd)) != 0:
            raise OSError("GUID inválido")
        return gd

    def iniciar(self) -> bool:
        """CoInitialize (STA) e o ITaskbarList3 desta thread."""
        ct = self._ct
        self._ole32.CoInitializeEx(None, 0x2)
        hr = self._ole32.CoCreateInstance(ct.byref(self._guid(CLSID_TASKBARLIST)), None, 0x1,  # INPROC_SERVER
                                          ct.byref(self._guid(IID_ITASKBARLIST3)), ct.byref(self._tb))
        if hr != 0 or not self._tb.value:
            return False
        vt = ct.cast(self._tb, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
        hr_init = ct.WINFUNCTYPE(ct.c_long, ct.c_void_p)(vt[VT_HRINIT])
        if hr_init(self._tb) < 0:
            return False
        self._set_overlay = ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, self._wt.HWND, self._wt.HICON,
                                           ct.c_wchar_p)(vt[VT_SET_OVERLAY_ICON])
        return True

    def tamanho(self) -> int:
        try:
            return int(self._user32.GetSystemMetrics(49)) or TAM_PADRAO  # SM_CXSMICON
        except Exception:
            return TAM_PADRAO

    def criar_icone(self, bgra: bytes, tam: int) -> int | None:
        ct = self._ct
        bih = self._BIH()
        bih.biSize = ct.sizeof(self._BIH)
        bih.biWidth, bih.biHeight = tam, -tam  # negativo: de cima para baixo
        bih.biPlanes, bih.biBitCount, bih.biCompression = 1, 32, 0  # BI_RGB
        bits = ct.c_void_p()
        cor = self._gdi32.CreateDIBSection(None, ct.byref(bih), 0, ct.byref(bits), None, 0)
        if not cor or not bits.value:
            return None
        mascara = None
        try:
            ct.memmove(bits, bgra, len(bgra))
            mascara = self._gdi32.CreateBitmap(tam, tam, 1, 1, None)  # toda 0: vale o alfa da cor
            info = self._ICONINFO(True, 0, 0, mascara, cor)
            hicon = self._user32.CreateIconIndirect(ct.byref(info))
            return int(hicon) if hicon else None
        finally:  # o ícone copia os dois bitmaps
            self._gdi32.DeleteObject(cor)
            if mascara:
                self._gdi32.DeleteObject(mascara)

    def destruir_icone(self, hicon: int) -> None:
        try:
            self._user32.DestroyIcon(hicon)
        except Exception:
            pass

    def sobrepor(self, hwnd: int, hicon: int | None, descricao: str) -> bool:
        if self._set_overlay is None:
            return False
        return self._set_overlay(self._tb, hwnd, hicon or None, descricao or None) == 0


class Selo:
    """Selo por janela (hwnd -> número). `aplicar` só enfileira; a thread do selo faz o resto."""

    def __init__(self, *, win32_fabrica: Callable[[], Any] | None = None, windows: bool | None = None,
                 sincrono: bool = False, relogio: Callable[[], float] = time.monotonic) -> None:
        self.windows = (sys.platform == "win32") if windows is None else windows
        self._fabrica = win32_fabrica or _Win32Selo
        self._sincrono = sincrono  # testes: executa na thread de quem chama
        self._relogio = relogio
        self._trava = threading.Lock()
        self._atual: dict[int, tuple[int, str]] = {}  # hwnd -> (número, descrição) pedidos por último (dedup)
        self._fila: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._w32: Any = None
        self._icones: dict[tuple[str, int], int] = {}  # (texto, tamanho) -> HICON (no máximo 99 por tamanho)
        self.falhou = False
        self._falhou_em = 0.0
        self.aplicados: list[tuple[int, int, bool]] = []  # (hwnd, n, ok): diagnóstico e testes

    def aplicar(self, hwnd: int | None, n: int, descricao: str = "", forcar: bool = False) -> str:
        """Pede o selo `n` (0 tira) na janela `hwnd`. Devolve "ok" (pedido feito), "repetido" (o mesmo número
        e a mesma descrição já estão pedidos) ou "" (sem Windows, sem hwnd, TaskbarList indisponível ou, no
        modo síncrono, falhou). `forcar`: reaplica mesmo repetido (o overlay se perde quando o Explorer
        reinicia; o front pede de novo ao ganhar foco)."""
        if not self.windows or not hwnd:
            return ""
        if self.falhou:
            if self._relogio() - self._falhou_em < NOVA_TENTATIVA_S:
                return ""
            self.falhou = False  # passou o intervalo: o próximo _preparar tenta criar o TaskbarList de novo
        n = max(0, int(n or 0))
        pedido = (n, descricao if n else "")
        with self._trava:
            if not forcar and self._atual.get(int(hwnd)) == pedido:
                return "repetido"
            self._atual[int(hwnd)] = pedido
        if self._sincrono:
            return "ok" if self._executar(int(hwnd), n, pedido[1]) else ""
        self._garantir_thread()
        self._fila.put((int(hwnd), n, pedido[1], 0))
        return "ok"

    def esquecer(self, hwnd: int | None) -> None:
        """A janela fechou: o próximo pedido para o mesmo hwnd (reaproveitado) não é tomado por repetido."""
        if hwnd:
            with self._trava:
                self._atual.pop(int(hwnd), None)

    def _garantir_thread(self) -> None:
        with self._trava:
            if self._thread is None:
                self._thread = threading.Thread(target=self._laco, daemon=True, name="cais-selo")
                self._thread.start()

    def _laco(self) -> None:
        while True:
            hwnd, n, descricao, tentativa = self._fila.get()
            # rajada (título mudando várias vezes): só o último pedido de cada janela importa
            ultimo = {hwnd: (n, descricao, tentativa)}
            try:
                while True:
                    h2, n2, d2, t2 = self._fila.get_nowait()
                    ultimo[h2] = (n2, d2, t2)
            except queue.Empty:
                pass
            for h, (num, desc, tent) in ultimo.items():
                if tent:  # repetição agendada: só se ninguém pediu outra coisa para a janela nesse meio-tempo
                    with self._trava:
                        if self._atual.get(h) != (num, desc):
                            continue
                if not self._executar(h, num, desc, repetir=tent < len(REPETIR_FALHA_S)):
                    self._agendar_repeticao(h, num, desc, tent)

    def _agendar_repeticao(self, hwnd: int, n: int, descricao: str, tentativa: int) -> None:
        """O JS já recebeu "ok" (o pedido foi só enfileirado): a falha na thread é repetida aqui, com limite."""
        if tentativa >= len(REPETIR_FALHA_S):
            return
        t = threading.Timer(REPETIR_FALHA_S[tentativa], lambda: self._fila.put((hwnd, n, descricao, tentativa + 1)))
        t.daemon = True
        t.start()

    def _preparar(self) -> Any:
        if self._w32 is None and not self.falhou:
            try:
                w = self._fabrica()
                if not w.iniciar():
                    raise OSError("ITaskbarList3 indisponível")
                self._w32 = w
            except Exception:
                self.falhou = True
                self._falhou_em = self._relogio()
                self._w32 = None
        return self._w32

    def _executar(self, hwnd: int, n: int, descricao: str, repetir: bool = False) -> bool:
        ok = False
        try:
            w = self._preparar()
            if w is not None:
                hicon = None
                txt = texto_selo(n)
                if txt:
                    tam = w.tamanho()
                    chave = (txt, tam)
                    hicon = self._icones.get(chave)
                    if hicon is None:
                        bgra = pixels_selo(n, tam)
                        hicon = w.criar_icone(bgra, max(12, min(64, int(tam)))) if bgra else None
                        if hicon:
                            self._icones[chave] = hicon
                ok = bool(w.sobrepor(hwnd, hicon, descricao if txt else ""))
        except Exception:
            ok = False
        self.aplicados.append((hwnd, n, ok))
        del self.aplicados[:-50]
        if not ok and not repetir:  # desistiu (ou modo síncrono): o próximo pedido igual tenta de novo
            with self._trava:
                if self._atual.get(hwnd) == (n, descricao):
                    self._atual.pop(hwnd, None)
        return ok
