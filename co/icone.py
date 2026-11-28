"""Ícone do Cais na janela nativa e na barra de tarefas (Windows).

Sem isto a janela pywebview herda o ícone do python.exe e o Windows agrupa o botão da
barra de tarefas sob o Python. Três peças, todas tolerantes a falha (ícone nunca impede
o app de abrir):

- `definir_app_id()`: AppUserModelID próprio, chamado ANTES de criar a primeira janela.
- `caminho_icone()`: assets/cais.ico, para `webview.start(icon=...)` (o backend winforms
  do pywebview 6.x usa `_state['icon']` em toda BrowserForm que cria).
- `aplicar_icone(janela)`: reforço via Win32 (WM_SETICON pequeno e grande) numa janela já
  mostrada; serve para qualquer janela que o app criar, inclusive as destacadas.
  `registrar_icone(janela)` liga isso ao evento `shown`.
"""

from __future__ import annotations

import sys
from pathlib import Path

APP_ID = "Cais.App"
ICO = Path(__file__).resolve().parent.parent / "assets" / "cais.ico"

_WM_SETICON = 0x0080
_ICON_SMALL = 0
_ICON_BIG = 1
_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010
_SM_CXICON, _SM_CYICON, _SM_CXSMICON, _SM_CYSMICON = 11, 12, 49, 50

# HICONs carregados uma vez e mantidos vivos enquanto o processo existir: a janela só
# guarda o handle, e destruí-lo apagaria o ícone.
_hicons: dict[str, int] = {}


def _windows() -> bool:
    return sys.platform == "win32"


def _user32():
    """Instância própria de user32: argtypes/restype aqui não vazam para o pywebview,
    que usa `ctypes.windll.user32` com seus próprios tipos."""
    import ctypes

    return ctypes.WinDLL("user32")


def caminho_icone() -> str | None:
    """Caminho absoluto do .ico, ou None se o arquivo não existir."""
    return str(ICO) if ICO.is_file() else None


def definir_app_id(app_id: str = APP_ID) -> bool:
    """Dá ao processo um AppUserModelID próprio (barra de tarefas não agrupa sob o Python)."""
    if not _windows():
        return False
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        return True
    except Exception:
        return False


def _carregar_hicons() -> tuple[int, int] | None:
    if "pequeno" in _hicons:
        return _hicons["pequeno"], _hicons["grande"]
    caminho = caminho_icone()
    if caminho is None:
        return None
    import ctypes
    from ctypes import wintypes

    user32 = _user32()
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    pequeno = user32.LoadImageW(
        None, caminho, _IMAGE_ICON,
        user32.GetSystemMetrics(_SM_CXSMICON), user32.GetSystemMetrics(_SM_CYSMICON), _LR_LOADFROMFILE,
    )
    grande = user32.LoadImageW(
        None, caminho, _IMAGE_ICON,
        user32.GetSystemMetrics(_SM_CXICON), user32.GetSystemMetrics(_SM_CYICON), _LR_LOADFROMFILE,
    )
    if not pequeno or not grande:
        return None
    _hicons["pequeno"], _hicons["grande"] = pequeno, grande
    return pequeno, grande


def _hwnd_da_janela(janela) -> int | None:
    """HWND da janela pywebview: handle do form winforms ou, na falta, busca pelo título."""
    nativo = getattr(janela, "native", None)
    handle = getattr(nativo, "Handle", None)
    if handle is not None:
        try:
            return int(handle.ToInt64())
        except Exception:
            try:
                return int(handle)
            except Exception:
                pass
    titulo = getattr(janela, "title", None)
    if titulo:
        import ctypes
        import os
        from ctypes import wintypes

        u32 = _user32()
        u32.FindWindowW.restype = wintypes.HWND
        hwnd = u32.FindWindowW(None, str(titulo))
        if not hwnd:
            return None
        # Outra instância do Cais pode ter o mesmo título: só serve janela deste processo.
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return hwnd if pid.value == os.getpid() else None
    return None


def aplicar_icone(janela) -> bool:
    """Põe o ícone do Cais (pequeno e grande) na janela. True se aplicou; nunca levanta."""
    if not _windows() or janela is None:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = _hwnd_da_janela(janela)
        if not hwnd:
            return False
        hicons = _carregar_hicons()
        if hicons is None:
            return False
        pequeno, grande = hicons
        user32 = _user32()
        user32.SendMessageW.restype = wintypes.LPARAM
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW(hwnd, _WM_SETICON, _ICON_SMALL, pequeno)
        user32.SendMessageW(hwnd, _WM_SETICON, _ICON_BIG, grande)
        return True
    except Exception:
        return False


def registrar_icone(janela) -> None:
    """Aplica o ícone quando a janela for mostrada (use em toda janela que o app criar)."""
    if janela is None:
        return
    try:
        janela.events.shown += lambda: aplicar_icone(janela)
    except Exception:
        pass
