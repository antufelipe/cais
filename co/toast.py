"""Notificação do Windows (toast) pela API WinRT, direto do processo do Cais, sem abrir PowerShell.

Antes cada aviso abria um `powershell.exe -ExecutionPolicy Bypass` escondido por um instante: caro (~0,5 s) e, para um
antivírus corporativo, igual ao que um programa malicioso faz. Aqui são as mesmas chamadas, por ctypes, sem dependência nova.

Só duas funções: `situacao(app_id)` e `mostrar(app_id, xml, tag)`. Nunca levantam; quem chama já roda numa thread própria.
Índices da vtable (windows.ui.notifications.h / windows.data.xml.dom.h): 0-2 IUnknown, 3-5 IInspectable, 6+ da interface.
"""

from __future__ import annotations

import sys
from typing import Any

GRUPO = "cais"
INDISPONIVEL = "Indisponivel"
# Windows.UI.Notifications.NotificationSetting
SITUACOES = ("Enabled", "DisabledForApplication", "DisabledForUser", "DisabledByGroupPolicy", "DisabledByManifest")

_GERENTE = ("Windows.UI.Notifications.ToastNotificationManager", "{50AC103F-D235-4598-BBEF-98FE4D1A3AD4}")
_AVISO = ("Windows.UI.Notifications.ToastNotification", "{04124B20-82C6-4229-B109-FD9ED4662B53}")
_XML = "Windows.Data.Xml.Dom.XmlDocument"
_IID_XML = "{F7F3A506-1E87-42D6-BCFB-B8C809FA5494}"
_IID_XML_IO = "{6CD0E74E-EE65-4489-9EBF-CA43E87BA637}"
_IID_AVISO2 = "{9DFB9FD1-143A-490E-90BF-B9FBA7132DE7}"


class _WinRT:
    """Uma conversa curta com o WinRT: guarda o que abriu e solta tudo na saída do `with`."""

    def __init__(self) -> None:
        import ctypes

        self.ct = ct = ctypes
        self.base = ct.WinDLL("combase")
        self.base.WindowsCreateString.argtypes = [ct.c_wchar_p, ct.c_uint32, ct.POINTER(ct.c_void_p)]
        self.base.WindowsDeleteString.argtypes = [ct.c_void_p]
        self.base.RoInitialize.argtypes = [ct.c_int]
        self.base.RoGetActivationFactory.argtypes = [ct.c_void_p, ct.c_char_p, ct.POINTER(ct.c_void_p)]
        self.base.RoActivateInstance.argtypes = [ct.c_void_p, ct.POINTER(ct.c_void_p)]
        for f in ("WindowsCreateString", "WindowsDeleteString", "RoInitialize", "RoGetActivationFactory", "RoActivateInstance"):
            getattr(self.base, f).restype = ct.c_long
        self.objetos: list[Any] = []
        self.textos: list[Any] = []
        self.iniciou = False

    def __enter__(self) -> "_WinRT":
        self.iniciou = self.base.RoInitialize(1) >= 0  # RPC_E_CHANGED_MODE: a thread já tinha COM, serve igual (e não é nossa para fechar)
        return self

    def __exit__(self, *_: Any) -> None:
        for o in reversed(self.objetos):
            self.ct.WINFUNCTYPE(self.ct.c_ulong, self.ct.c_void_p)(self._vt(o)[2])(o)
        for h in self.textos:
            self.base.WindowsDeleteString(h)
        if self.iniciou:
            self.base.RoUninitialize()

    def _vt(self, o: Any) -> Any:
        return self.ct.cast(o, self.ct.POINTER(self.ct.POINTER(self.ct.c_void_p))).contents

    @staticmethod
    def _ok(hr: int) -> None:
        if hr < 0:
            raise OSError(f"WinRT 0x{hr & 0xFFFFFFFF:08X}")

    @staticmethod
    def _iid(texto: str) -> bytes:
        import uuid

        return uuid.UUID(texto).bytes_le

    def texto(self, s: str) -> Any:
        h = self.ct.c_void_p()
        self._ok(self.base.WindowsCreateString(s, len(s.encode("utf-16-le")) // 2, self.ct.byref(h)))
        self.textos.append(h)
        return h

    def fabrica(self, classe: str, iid: str) -> Any:
        o = self.ct.c_void_p()
        self._ok(self.base.RoGetActivationFactory(self.texto(classe), self._iid(iid), self.ct.byref(o)))
        self.objetos.append(o)
        return o

    def novo(self, classe: str) -> Any:
        o = self.ct.c_void_p()
        self._ok(self.base.RoActivateInstance(self.texto(classe), self.ct.byref(o)))
        self.objetos.append(o)
        return o

    def como(self, o: Any, iid: str) -> Any:
        ct, r = self.ct, self.ct.c_void_p()
        self._ok(ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, ct.c_char_p, ct.POINTER(ct.c_void_p))(self._vt(o)[0])(o, self._iid(iid), ct.byref(r)))
        self.objetos.append(r)
        return r

    def chamar(self, o: Any, i: int, *args: Any) -> None:
        """Método `i` que só recebe ponteiros (interfaces e textos)."""
        ct = self.ct
        self._ok(ct.WINFUNCTYPE(ct.c_long, ct.c_void_p, *[ct.c_void_p] * len(args))(self._vt(o)[i])(o, *args))

    def obter(self, o: Any, i: int, *args: Any) -> Any:
        """O mesmo, com um objeto de volta no último parâmetro."""
        r = self.ct.c_void_p()
        self.chamar(o, i, *args, self.ct.cast(self.ct.byref(r), self.ct.c_void_p))
        self.objetos.append(r)
        return r

    def notificador(self, app_id: str) -> Any:
        return self.obter(self.fabrica(*_GERENTE), 7, self.texto(app_id))  # CreateToastNotifierWithId


def situacao(app_id: str) -> str:
    """'Enabled' quando o Windows aceita notificações deste AUMID; senão o motivo."""
    if sys.platform != "win32":
        return INDISPONIVEL
    try:
        with _WinRT() as w:
            n = w.ct.c_int(-1)
            w.chamar(w.notificador(app_id), 8, w.ct.cast(w.ct.byref(n), w.ct.c_void_p))  # get_Setting
            return SITUACOES[n.value] if 0 <= n.value < len(SITUACOES) else INDISPONIVEL
    except Exception:  # noqa: BLE001 — aviso é acessório
        return INDISPONIVEL


def mostrar(app_id: str, xml: str, tag: str) -> bool:
    """Mostra o toast. Os textos vêm do agente: já chegam escapados como nó XML (avisos.xml_toast)."""
    if sys.platform != "win32":
        return False
    try:
        with _WinRT() as w:
            doc = w.novo(_XML)
            w.chamar(w.como(doc, _IID_XML_IO), 6, w.texto(xml))  # LoadXml
            aviso = w.obter(w.fabrica(*_AVISO), 6, w.como(doc, _IID_XML))  # CreateToastNotification
            a2 = w.como(aviso, _IID_AVISO2)
            w.chamar(a2, 6, w.texto(tag))  # put_Tag
            w.chamar(a2, 8, w.texto(GRUPO))  # put_Group
            w.chamar(w.notificador(app_id), 6, aviso)  # Show
        return True
    except Exception:  # noqa: BLE001
        return False
