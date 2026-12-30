"""Ícone do Cais na janela nativa e na barra de tarefas (Windows).

Sem isto a janela pywebview herda o ícone do python.exe e o Windows agrupa o botão da
barra de tarefas sob o Python. Três peças, todas tolerantes a falha (ícone nunca impede
o app de abrir):

- `definir_app_id()`: AppUserModelID próprio, chamado ANTES de criar a primeira janela.
- `gravar_aumid_atalho(lnk)`: o mesmo AppUserModelID na propriedade System.AppUserModel.ID do
  atalho (.lnk). Sem ela, o atalho fixado e a janela viram dois botões na barra de tarefas (o
  atalho aponta para o pythonw.exe, a janela tem o ID Cais.App). Rodável como script:
  `python co/icone.py --atalho <caminho.lnk>`.
- `criar_atalho(...)`: o próprio atalho (`python cais.py --atalho`), sem passar por PowerShell.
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
    """Dá ao processo um AppUserModelID próprio (barra de tarefas não agrupa sob o Python). True só com S_OK."""
    if not _windows():
        return False
    try:
        import ctypes

        fn = ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [ctypes.c_wchar_p]
        fn.restype = ctypes.c_long
        return fn(app_id) == 0
    except Exception:
        return False


def app_id_do_processo() -> str | None:
    """O AppUserModelID explícito do processo (None se nenhum foi definido ou fora do Windows)."""
    if not _windows():
        return None
    try:
        import ctypes

        shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
        saida = ctypes.c_void_p()
        fn = shell32.GetCurrentProcessExplicitAppUserModelID
        fn.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        fn.restype = ctypes.c_long
        if fn(ctypes.byref(saida)) != 0 or not saida.value:
            return None
        try:
            return ctypes.wstring_at(saida.value)
        finally:
            ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
            ole32.CoTaskMemFree(saida)
    except Exception:
        return None


# ---- System.AppUserModel.ID num atalho (.lnk), por IPropertyStore (ctypes puro, sem pywin32) ------------
_IID_IPROPERTYSTORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
_PKEY_AUMID = ("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}", 5)  # PKEY_AppUserModel_ID
_GPS_DEFAULT, _GPS_READWRITE = 0, 2
_VT_LPWSTR = 31


def _com_property_store(caminho: str, modo: int):
    """IPropertyStore do arquivo: (ps, vtable, chave, PROPVARIANT, PROPERTYKEY, ole32). O chamador faz Release.
    Vtable do IPropertyStore: 0-2 IUnknown, 3 GetCount, 4 GetAt, 5 GetValue, 6 SetValue, 7 Commit."""
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

    class PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

    class PROPVARIANT(ctypes.Structure):  # 16 bytes no x86, 24 no x64 (a união tem 2 ponteiros de espaço)
        _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort),
                    ("r3", ctypes.c_ushort), ("p", ctypes.c_void_p), ("p2", ctypes.c_void_p)]

    ole32, shell32 = ctypes.WinDLL("ole32"), ctypes.WinDLL("shell32")
    ole32.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(GUID)]
    ole32.CLSIDFromString.restype = ctypes.c_long
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoInitializeEx(None, 0x2)  # STA; S_FALSE / RPC_E_CHANGED_MODE: a thread já tinha COM, serve igual

    def guid(texto: str) -> GUID:
        g = GUID()
        if ole32.CLSIDFromString(texto, ctypes.byref(g)) != 0:
            raise OSError("GUID inválido")
        return g

    fn = shell32.SHGetPropertyStoreFromParsingName
    fn.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    fn.restype = ctypes.c_long
    ps = ctypes.c_void_p()
    hr = fn(caminho, None, modo, ctypes.byref(guid(_IID_IPROPERTYSTORE)), ctypes.byref(ps))
    if hr != 0 or not ps.value:
        raise OSError(f"SHGetPropertyStoreFromParsingName: 0x{hr & 0xFFFFFFFF:08X}")
    vt = ctypes.cast(ps, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    chave = PROPERTYKEY(guid(_PKEY_AUMID[0]), _PKEY_AUMID[1])
    return ps, vt, chave, PROPVARIANT, PROPERTYKEY, ole32


def pasta_da_area_de_trabalho() -> Path:
    """A Área de Trabalho de verdade (pode estar no OneDrive ou em outra unidade)."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            pasta = Path(winreg.ExpandEnvironmentStrings(winreg.QueryValueEx(k, "Desktop")[0]))
        if pasta.is_dir():
            return pasta
    except (ImportError, OSError):
        pass
    return Path.home() / "Desktop"


def criar_atalho(lnk: str | Path, alvo: str | Path, argumentos: str, pasta: str | Path, descricao: str,
                 app_id: str = APP_ID) -> bool:
    """Cria ou atualiza um atalho .lnk (IShellLinkW) com o ícone e o AppUserModelID do Cais. True se gravou; nunca levanta.
    Vtable do IShellLinkW: 7 SetDescription, 9 SetWorkingDirectory, 11 SetArguments, 17 SetIconLocation, 20 SetPath.
    IPersistFile: 6 Save."""
    if not _windows():
        return False
    try:
        import ctypes
        import uuid

        HR, vp, txt = ctypes.c_long, ctypes.c_void_p, ctypes.c_wchar_p
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = [vp, ctypes.c_uint32]
        ole32.CoCreateInstance.argtypes = [ctypes.c_char_p, vp, ctypes.c_uint32, ctypes.c_char_p, ctypes.POINTER(vp)]
        ole32.CoCreateInstance.restype = HR
        ole32.CoInitializeEx(None, 0x2)
        iid = lambda g: uuid.UUID(g).bytes_le  # noqa: E731

        def metodo(o, i, *tipos):
            vt = ctypes.cast(o, ctypes.POINTER(ctypes.POINTER(vp))).contents
            f = ctypes.WINFUNCTYPE(HR, vp, *tipos)(vt[i])

            def chamar(*a):
                hr = f(o, *a)
                if hr < 0:
                    raise OSError(f"atalho: 0x{hr & 0xFFFFFFFF:08X}")
            return chamar

        link, arq = vp(), vp()
        if ole32.CoCreateInstance(iid("{00021401-0000-0000-C000-000000000046}"), None, 1,
                                  iid("{000214F9-0000-0000-C000-000000000046}"), ctypes.byref(link)) < 0:
            return False
        try:
            metodo(link, 20, txt)(str(alvo))
            metodo(link, 11, txt)(argumentos)
            metodo(link, 9, txt)(str(pasta))
            metodo(link, 7, txt)(descricao)
            if caminho_icone():
                metodo(link, 17, txt, ctypes.c_int)(caminho_icone(), 0)
            metodo(link, 0, ctypes.c_char_p, ctypes.POINTER(vp))(iid("{0000010B-0000-0000-C000-000000000046}"), ctypes.byref(arq))
            metodo(arq, 6, txt, ctypes.c_int)(str(Path(lnk).resolve()), 1)
        finally:
            for o in (arq, link):
                if o.value:
                    vt = ctypes.cast(o, ctypes.POINTER(ctypes.POINTER(vp))).contents
                    ctypes.WINFUNCTYPE(ctypes.c_ulong, vp)(vt[2])(o)
        return gravar_aumid_atalho(lnk, app_id)
    except Exception:
        return False


def gravar_aumid_atalho(lnk: str | Path, app_id: str = APP_ID) -> bool:
    """Grava System.AppUserModel.ID = app_id no atalho .lnk (o atalho e a janela viram um botão só).
    Não cria nem move o atalho: só a propriedade. True se gravou; nunca levanta."""
    if not _windows():
        return False
    try:
        import ctypes

        caminho = str(Path(lnk).resolve())
        if not Path(caminho).is_file():
            return False
        ps, vt, chave, PROPVARIANT, PROPERTYKEY, _ = _com_property_store(caminho, _GPS_READWRITE)
        HR = ctypes.c_long
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])
        try:
            set_value = ctypes.WINFUNCTYPE(HR, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY),
                                           ctypes.POINTER(PROPVARIANT))(vt[6])
            commit = ctypes.WINFUNCTYPE(HR, ctypes.c_void_p)(vt[7])
            texto = ctypes.create_unicode_buffer(app_id)
            pv = PROPVARIANT()
            pv.vt = _VT_LPWSTR
            pv.p = ctypes.cast(texto, ctypes.c_void_p).value
            # SUCCEEDED (>= 0): o SetValue devolve S_FALSE quando o atalho já tem esse mesmo ID
            if set_value(ps, ctypes.byref(chave), ctypes.byref(pv)) < 0:
                return False
            return commit(ps) >= 0
        finally:
            release(ps)
    except Exception:
        return False


def ler_aumid_atalho(lnk: str | Path) -> str | None:
    """System.AppUserModel.ID do atalho (None se ausente ou fora do Windows)."""
    if not _windows():
        return None
    try:
        import ctypes

        caminho = str(Path(lnk).resolve())
        ps, vt, chave, PROPVARIANT, PROPERTYKEY, ole32 = _com_property_store(caminho, _GPS_DEFAULT)
        release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])
        try:
            get_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY),
                                           ctypes.POINTER(PROPVARIANT))(vt[5])
            pv = PROPVARIANT()
            if get_value(ps, ctypes.byref(chave), ctypes.byref(pv)) != 0:
                return None
            try:
                return ctypes.wstring_at(pv.p) if pv.vt == _VT_LPWSTR and pv.p else None
            finally:
                ole32.PropVariantClear.argtypes = [ctypes.POINTER(PROPVARIANT)]
                ole32.PropVariantClear(ctypes.byref(pv))
        finally:
            release(ps)
    except Exception:
        return None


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
    if not _windows():
        return id(janela) if janela is not None else None  # só um número que não muda, para o selo e o aviso separarem as janelas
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


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--atalho":
        sys.exit(0 if gravar_aumid_atalho(sys.argv[2]) else 1)
    print("uso: python co/icone.py --atalho <caminho.lnk>", file=sys.stderr)
    sys.exit(2)
