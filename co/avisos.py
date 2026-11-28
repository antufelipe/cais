"""Avisos nativos do Windows para "precisa de você" (N1) e "terminou" (PRONTO), fable-estados §4.

O JavaScript de cada janela só RELATA a transição ("a aba X entrou em N1/PRONTO") pela ponte do pywebview
(`ApiJanela`, exposta como window.pywebview.api). A política mora aqui, num objeto só para o processo
(`Avisos`), porque é aqui que se sabe se ALGUMA janela do Cais tem o foco e porque os timers do Python não
sofrem o estrangulamento de setTimeout que o WebView2 aplica em janela oculta/minimizada:

- "App em foco" = a janela em primeiro plano (GetForegroundWindow) pertence a este processo. Vale para a
  principal e para as destacadas de uma vez só.
- N1 (AGUARDA/ERRO), app sem foco: pisca o botão da barra de tarefas da janela que hospeda a aba
  (FlashWindowEx com FLASHW_TRAY|FLASHW_TIMERNOFG: pisca até a janela ganhar foco) e mostra uma notificação
  do Windows. Entradas em N1 dentro de JUNTAR_N1_S viram uma notificação só ("3 conversas aguardam você").
- PRONTO, app sem foco: sem flash; notificação agrupada (espera AGRUPAR_PRONTO_S para juntar) e no máximo
  uma a cada TETO_PRONTO_S — o que chega no intervalo entra na seguinte.
- Mesma entrada (tid + chave do estado) não avisa duas vezes.

Notificação = toast do WinRT (ToastNotificationManager) por um powershell.exe 5.1 de curta duração, com o
AppUserModelID do app (co.icone.APP_ID, o mesmo da barra de tarefas). Textos vêm do agente (título,
detalhe): entram como TEXTO de nó XML montado aqui e chegam ao PowerShell por variável de ambiente — nunca
interpolados no script. Toast sempre silencioso: o som é o do próprio Cais (WebAudio, no front).

Sem toast (notificações desligadas no Windows, AUMID sem registro, sem PowerShell): só o flash. Um app sem
pacote precisa do AUMID registrado em HKCU\\Software\\Classes\\AppUserModelId\\<id> (DisplayName, IconUri) —
o mesmo padrão do Firefox. A chave só é gravada quando o Windows aceita notificações (sonda `.Setting`) e
na hora do primeiro toast; nenhum atalho é criado. Clicar na notificação não foca a aba (exigiria um
ativador COM): fica para depois.

Tudo tolerante a falha: aviso nunca derruba o app nem a ponte.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable
from xml.sax.saxutils import escape

from co import icone

JUNTAR_N1_S = 1.5          # N1 em rajada (vários pedidos de permissão juntos): uma notificação só
AGRUPAR_PRONTO_S = 10.0    # PRONTO espera para juntar ("3 conversas terminaram")
TETO_PRONTO_S = 30.0       # no máximo uma notificação de PRONTO a cada 30 s
SONDA_VALIDA_S = 300.0     # a resposta do Windows (notificações ligadas?) vale 5 min
PS_PRAZO_S = 15.0          # powershell que não volta em 15 s é abandonado
MAX_TITULO = 120
MAX_CORPO = 240

FLASHW_STOP = 0
FLASHW_TRAY = 0x2
FLASHW_TIMERNOFG = 0xC

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")
_CREATE_NO_WINDOW = 0x08000000

_PS_TOAST = r"""
$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$null = [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
$x = New-Object Windows.Data.Xml.Dom.XmlDocument
$x.LoadXml($env:CAIS_TOAST_XML)
$t = New-Object Windows.UI.Notifications.ToastNotification $x
$t.Tag = $env:CAIS_TOAST_TAG
$t.Group = 'cais'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:CAIS_TOAST_APP).Show($t)
'ok'
"""

_PS_SONDA = r"""
$ErrorActionPreference = 'Stop'
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:CAIS_TOAST_APP).Setting.ToString()
"""


def limpar_texto(texto: Any, maximo: int) -> str:
    """Texto seguro para nó XML de toast: sem caracteres de controle, espaços colapsados, cortado com reticências."""
    s = _CTRL.sub(" ", str(texto or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= maximo else s[: maximo - 1].rstrip() + "…"


def xml_toast(titulo: str, corpo: str = "") -> str:
    """XML ToastGeneric silencioso (o som é o do Cais). Textos escapados como conteúdo de nó."""
    t = escape(limpar_texto(titulo, MAX_TITULO))
    c = limpar_texto(corpo, MAX_CORPO)
    linha2 = f"<text>{escape(c)}</text>" if c else ""
    return (
        '<toast><visual><binding template="ToastGeneric">'
        f"<text>{t}</text>{linha2}"
        '</binding></visual><audio silent="true"/></toast>'
    )


def _powershell() -> str:
    """Windows PowerShell 5.1 (o WinRT por ContentType=WindowsRuntime não existe no pwsh 7)."""
    raiz = os.environ.get("SystemRoot") or r"C:\Windows"
    p = Path(raiz) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(p) if p.is_file() else "powershell.exe"


def executar_ps(script: str, env_extra: dict[str, str], prazo: float = PS_PRAZO_S) -> tuple[int, str]:
    """Roda um script fixo no powershell 5.1 sem janela; dados só pelo ambiente. (código, stdout)."""
    env = dict(os.environ)
    env.update(env_extra)
    try:
        r = subprocess.run(
            [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=prazo,
            creationflags=_CREATE_NO_WINDOW if sys.platform == "win32" else 0,
        )
        return r.returncode, (r.stdout or "").strip()
    except Exception:
        return -1, ""


def registrar_aumid(app_id: str = icone.APP_ID, nome: str = "Cais") -> bool:
    """HKCU\\Software\\Classes\\AppUserModelId\\<app_id> com DisplayName e IconUri (toast de app sem pacote).
    Só grava o que falta ou mudou. Sem atalho no Menu Iniciar."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        png = Path(icone.ICO).with_suffix(".png")
        valores = {"DisplayName": nome}
        if png.is_file():
            valores["IconUri"] = str(png)
        chave = rf"Software\Classes\AppUserModelId\{app_id}"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, chave, 0, winreg.KEY_READ | winreg.KEY_WRITE) as k:
            for nome_v, valor in valores.items():
                try:
                    atual, _ = winreg.QueryValueEx(k, nome_v)
                except OSError:
                    atual = None
                if atual != valor:
                    winreg.SetValueEx(k, nome_v, 0, winreg.REG_SZ, valor)
        return True
    except Exception:
        return False


class _User32:
    """Chamadas Win32 usadas aqui, numa instância própria de user32 (tipos não vazam para o pywebview)."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        class FLASHWINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT), ("hwnd", wintypes.HWND), ("dwFlags", wintypes.DWORD),
                ("uCount", wintypes.UINT), ("dwTimeout", wintypes.DWORD),
            ]

        self._ct = ctypes
        self._FLASHWINFO = FLASHWINFO
        u = ctypes.WinDLL("user32")
        u.GetForegroundWindow.restype = wintypes.HWND
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.FlashWindowEx.argtypes = [ctypes.POINTER(FLASHWINFO)]
        u.FlashWindowEx.restype = wintypes.BOOL
        self._u = u
        self._wt = wintypes

    def pid_em_primeiro_plano(self) -> int | None:
        hwnd = self._u.GetForegroundWindow()
        if not hwnd:
            return None
        pid = self._wt.DWORD()
        self._u.GetWindowThreadProcessId(hwnd, self._ct.byref(pid))
        return int(pid.value)

    def piscar(self, hwnd: int, flags: int) -> bool:
        info = self._FLASHWINFO(self._ct.sizeof(self._FLASHWINFO), self._wt.HWND(hwnd), flags, 0, 0)
        self._u.FlashWindowEx(self._ct.byref(info))
        return True


class Avisos:
    """Política de avisos nativos do processo (uma instância, compartilhada pelas janelas)."""

    def __init__(
        self,
        *,
        pid: int | None = None,
        user32: Any = None,
        rodar_ps: Callable[[str, dict[str, str]], tuple[int, str]] | None = None,
        registrar: Callable[[], bool] | None = None,
        relogio: Callable[[], float] = time.monotonic,
        timer: Callable[[float, Callable[[], None]], Any] | None = None,
        em_fundo: Callable[[Callable[[], None]], None] | None = None,
        app_id: str = icone.APP_ID,
        windows: bool | None = None,
    ) -> None:
        self.windows = (sys.platform == "win32") if windows is None else windows
        self.pid = os.getpid() if pid is None else pid
        self._user32 = user32
        self._rodar_ps = rodar_ps or executar_ps
        self._registrar = registrar or (lambda: registrar_aumid(app_id))
        self._relogio = relogio
        self._timer = timer or self._timer_padrao
        self._em_fundo = em_fundo or (lambda f: threading.Thread(target=f, daemon=True, name="cais-aviso").start())
        self.app_id = app_id
        self._trava = threading.RLock()
        self._ja_avisados: dict[str, str] = {}       # tid -> chave da última entrada avisada
        self._n1: list[dict[str, Any]] = []          # N1 esperando a janela de junção
        self._n1_timer: Any = None
        self._pronto: dict[str, dict[str, Any]] = {}  # tid -> dados, esperando o agrupamento/teto
        self._pronto_timer: Any = None
        self._ult_pronto = -1e9
        self._piscando: dict[str, int] = {}           # tid -> hwnd que piscou por ela (para o FLASHW_STOP)
        self._sonda: tuple[float, str] | None = None
        self._registrado = False
        self.enviados: list[dict[str, str]] = []      # histórico curto (diagnóstico e testes)

    # ---- peças Win32 -----------------------------------------------------------------------

    @staticmethod
    def _timer_padrao(segundos: float, fn: Callable[[], None]) -> Any:
        t = threading.Timer(segundos, fn)
        t.daemon = True
        t.start()
        return t

    def _u32(self):
        if self._user32 is None and self.windows:
            try:
                self._user32 = _User32()
            except Exception:
                self._user32 = False
        return self._user32 or None

    def foco_no_app(self) -> bool:
        """Alguma janela deste processo está em primeiro plano. Fora do Windows (ou falha): True — sem
        aviso nativo é melhor que aviso falso."""
        u = self._u32()
        if u is None:
            return True
        try:
            return u.pid_em_primeiro_plano() == self.pid
        except Exception:
            return True

    def piscar(self, hwnd: int | None) -> bool:
        """Pisca o botão da janela na barra de tarefas até ela ganhar foco."""
        u = self._u32()
        if u is None or not hwnd:
            return False
        try:
            return bool(u.piscar(int(hwnd), FLASHW_TRAY | FLASHW_TIMERNOFG))
        except Exception:
            return False

    def _parar_piscar(self, hwnd: int) -> None:
        u = self._u32()
        if u is None or not hwnd:
            return
        try:
            u.piscar(int(hwnd), FLASHW_STOP)
        except Exception:
            pass

    def parar_piscar(self, tid: str | None = None) -> None:
        """Para o flash: o da aba `tid` (se nenhuma outra aba piscou a mesma janela) ou, sem tid, todos.

        FLASHW_TIMERNOFG só para quando AQUELA janela ganha foco; se o usuário vai para outra janela do Cais
        (o app está em foco para a política), a principal seguiria piscando sem isto."""
        with self._trava:
            if tid is None:
                hwnds = set(self._piscando.values())
                self._piscando.clear()
            else:
                h = self._piscando.pop(tid, None)
                hwnds = {h} if h and h not in self._piscando.values() else set()
        for h in hwnds:
            self._parar_piscar(h)

    # ---- toast -------------------------------------------------------------------------------

    def estado_toast(self) -> str:
        """'Enabled' quando o Windows aceita notificações deste AUMID; senão o motivo (DisabledForUser…)."""
        if not self.windows:
            return "Unsupported"
        agora = self._relogio()
        with self._trava:
            if self._sonda and agora - self._sonda[0] < SONDA_VALIDA_S:
                return self._sonda[1]
        codigo, saida = self._rodar_ps(_PS_SONDA, {"CAIS_TOAST_APP": self.app_id})
        valor = saida.splitlines()[-1].strip() if codigo == 0 and saida else "Indisponivel"
        with self._trava:
            self._sonda = (agora, valor)
        return valor

    def _mostrar_toast(self, titulo: str, corpo: str, tag: str) -> bool:
        if self.estado_toast() != "Enabled":
            return False
        if not self._registrado:
            self._registrado = bool(self._registrar())
        env = {
            "CAIS_TOAST_XML": xml_toast(titulo, corpo),
            "CAIS_TOAST_TAG": limpar_texto(tag, 60) or "cais",
            "CAIS_TOAST_APP": self.app_id,
        }
        codigo, _ = self._rodar_ps(_PS_TOAST, env)
        return codigo == 0

    def _enviar(self, titulo: str, corpo: str, tag: str) -> None:
        with self._trava:
            self.enviados.append({"titulo": titulo, "corpo": corpo, "tag": tag})
            del self.enviados[:-20]
        self._em_fundo(lambda: self._mostrar_toast(titulo, corpo, tag))

    # ---- política ----------------------------------------------------------------------------

    def avisar(self, dados: dict[str, Any], hwnd: int | None = None) -> dict[str, Any]:
        """Relato do front: {tipo: "n1"|"pronto", tid, chave, titulo, corpo, varios}.

        `varios` é o modelo plural com {n} ("{n} conversas aguardam você"). Devolve o que foi feito."""
        if not isinstance(dados, dict):
            return {"ok": False}
        tipo = dados.get("tipo")
        tid = str(dados.get("tid") or "")
        chave = str(dados.get("chave") or "")
        if tipo not in ("n1", "pronto") or not tid:
            return {"ok": False}
        if self.foco_no_app():
            return {"ok": True, "foco": True}
        with self._trava:
            if self._ja_avisados.get(tid) == f"{tipo}|{chave}":
                return {"ok": True, "repetido": True}
            self._ja_avisados[tid] = f"{tipo}|{chave}"
            item = {
                "tid": tid,
                "titulo": limpar_texto(dados.get("titulo"), MAX_TITULO),
                "corpo": limpar_texto(dados.get("corpo"), MAX_CORPO),
                "varios": limpar_texto(dados.get("varios"), MAX_TITULO),
            }
            if tipo == "n1":
                self._n1 = [x for x in self._n1 if x["tid"] != tid] + [item]
                if self._n1_timer is None:
                    self._n1_timer = self._timer(JUNTAR_N1_S, self._soltar_n1)
            else:
                self._pronto[tid] = item
                if self._pronto_timer is None:
                    espera = max(AGRUPAR_PRONTO_S, self._ult_pronto + TETO_PRONTO_S - self._relogio())
                    self._pronto_timer = self._timer(espera, self._soltar_pronto)
        piscou = self.piscar(hwnd) if tipo == "n1" else False
        if piscou and hwnd:
            with self._trava:
                self._piscando[tid] = int(hwnd)
        return {"ok": True, "piscou": piscou}

    def esquecer(self, tid: str) -> None:
        """A aba saiu do estado avisado (ou foi vista): a próxima entrada avisa de novo; sai das filas e
        para o flash que ela acendeu."""
        with self._trava:
            self._ja_avisados.pop(tid, None)
            self._n1 = [x for x in self._n1 if x["tid"] != tid]
            self._pronto.pop(tid, None)
        self.parar_piscar(tid)

    @staticmethod
    def _texto_grupo(itens: list[dict[str, Any]]) -> tuple[str, str]:
        if len(itens) == 1:
            return itens[0]["titulo"], itens[0]["corpo"]
        modelo = itens[-1]["varios"] or "{n}"
        return modelo.replace("{n}", str(len(itens))), " · ".join(x["titulo"] for x in itens)[:MAX_CORPO]

    def _soltar_n1(self) -> None:
        with self._trava:
            itens, self._n1, self._n1_timer = self._n1, [], None
        if not itens or self.foco_no_app():
            return
        titulo, corpo = self._texto_grupo(itens)
        self._enviar(titulo, corpo, "n1")

    def _soltar_pronto(self) -> None:
        with self._trava:
            itens, self._pronto, self._pronto_timer = list(self._pronto.values()), {}, None
        if not itens or self.foco_no_app():
            return  # suprimido: não conta no teto (o próximo PRONTO espera 10 s, não 30 s)
        with self._trava:
            self._ult_pronto = self._relogio()
        titulo, corpo = self._texto_grupo(itens)
        self._enviar(titulo, corpo, "pronto")


class ApiJanela:
    """O que o JavaScript de UMA janela enxerga (window.pywebview.api). Só métodos públicos viram ponte;
    a janela e os avisos ficam em atributos com "_" (o pywebview percorre os públicos)."""

    def __init__(self, avisos: Avisos, janela: Callable[[], Any]) -> None:
        self._avisos = avisos
        self._janela = janela
        self._hwnd: int | None = None
        self._titulo: str | None = None

    def _w(self):
        try:
            return self._janela()
        except Exception:
            return None

    def _hwnd_atual(self) -> int | None:
        if self._hwnd is None:
            w = self._w()
            self._hwnd = icone._hwnd_da_janela(w) if w is not None else None
        return self._hwnd

    def foco(self) -> bool:
        """Alguma janela do Cais está em primeiro plano."""
        return self._avisos.foco_no_app()

    def titulo(self, texto: str) -> bool:
        """Espelha document.title na janela nativa (o pywebview não espelha sozinho)."""
        texto = limpar_texto(texto, 200)
        w = self._w()
        if w is None or not texto or texto == self._titulo:
            return False
        try:
            w.set_title(texto)
            self._titulo = texto
            return True
        except Exception:
            return False

    def avisar(self, dados: dict[str, Any]) -> dict[str, Any]:
        """Transição para N1/PRONTO de uma aba desta janela (ver Avisos.avisar)."""
        try:
            return self._avisos.avisar(dados, self._hwnd_atual())
        except Exception:
            return {"ok": False}

    def esquecer(self, tid: str) -> bool:
        self._avisos.esquecer(str(tid or ""))
        return True

    def focou(self) -> bool:
        """Uma janela do Cais ganhou foco: o app está em foco, nenhuma janela segue piscando."""
        try:
            self._avisos.parar_piscar()
        except Exception:
            return False
        return True
