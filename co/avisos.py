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
- Lembrete único de N1 (§4.6): a entrada relatada arma um timer de LEMBRETE_N1_S (mesmo com o app em foco,
  quando o relato vem de uma aba fora da vista). Se ao fim a aba segue no MESMO N1, ninguém a visitou
  (`visto`) e o app está sem foco: um segundo toast ("Ainda precisa de você", chave aindaPrecisaVoce), um
  novo flash e o som do Cais (o front toca, pela preferência dele, via `ao_lembrar`). Antes de soltar, a
  janela que relatou confirma (`conferir`) que a aba segue no mesmo N1 sem visita: um cancelamento perdido
  (esquecer processado antes de um avisar atrasado, janela que fechou) não vira lembrete falso. Uma vez por
  episódio (tid + chave); com o app em foco na hora, o episódio se dá por lembrado (o toast fixo e a linha
  acesa já estão à vista).
- Selo numérico (co/selo.py) no botão da barra de tarefas de cada janela: o número de N1 do título dela.

Notificação = toast do WinRT (ToastNotificationManager) por um powershell.exe 5.1 de curta duração, com o
AppUserModelID do app (co.icone.APP_ID, o mesmo da barra de tarefas). Textos vêm do agente (título,
detalhe): entram como TEXTO de nó XML montado aqui e chegam ao PowerShell por variável de ambiente — nunca
interpolados no script. Toast sempre silencioso: o som é o do próprio Cais (WebAudio, no front).

Sem toast (notificações desligadas no Windows, AUMID sem registro, sem PowerShell): só o flash. Um app sem
pacote precisa do AUMID registrado em HKCU\\Software\\Classes\\AppUserModelId\\<id> (DisplayName, IconUri) —
o mesmo padrão do Firefox. A chave só é gravada quando o Windows aceita notificações (sonda `.Setting`) e
na hora do primeiro toast; nenhum atalho é criado.

Clicar na notificação leva à aba: o toast sai com launch="cais://aba/<tid>" e activationType="protocol"
(no N1 e no PRONTO agrupados e no lembrete, a primeira aba do lote). O Windows abre a URL pelo esquema
registrado em HKCU\\Software\\Classes\\cais (o Iniciar-Cais.ps1 -Atalho registra; -RemoverProtocolo apaga), que
chama o handler co/protocolo.py: ele valida a URL, acha a instância viva pelo instancia.json da pasta de dados
e pede POST /api/protocolo/focar (foca a janela que hospeda a aba e o push manda o front ativá-la). Sem o
esquema registrado para ESTE handler e ESTA pasta de dados (conferido a cada toast, só leitura), o toast sai
sem launch e o clique só dispensa, como antes. Ativação em segundo plano (ativador COM com
CLSID + ToastActivatorCLSID no atalho) e o evento Activated em memória (o powershell do toast é de curta
duração) seguem de fora: o protocolo cobre o clique sem processo a mais.

Tudo tolerante a falha: aviso nunca derruba o app nem a ponte.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable
from xml.sax.saxutils import escape, quoteattr

from co import config, icone, protocolo
from co.selo import Selo

JUNTAR_N1_S = 1.5          # N1 em rajada (vários pedidos de permissão juntos): uma notificação só
AGRUPAR_PRONTO_S = 10.0    # PRONTO espera para juntar ("3 conversas terminaram")
TETO_PRONTO_S = 30.0       # no máximo uma notificação de PRONTO a cada 30 s
SONDA_VALIDA_S = 300.0     # a resposta do Windows (notificações ligadas?) vale 5 min
LEMBRETE_N1_S = 300.0      # N1 sem visita nem resposta há 5 min, app sem foco: um lembrete (uma vez só)
CONFERIR_S = 2.0           # resposta da janela que relatou, na hora do lembrete (evaluate_js sem prazo próprio)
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


def xml_toast(titulo: str, corpo: str = "", tid: str | None = None) -> str:
    """XML ToastGeneric silencioso (o som é o do Cais). Textos escapados como conteúdo de nó.

    Com `tid` de aba válido: launch="cais://aba/<tid>" activationType="protocol" (o clique leva à aba, pelo
    handler co/protocolo.py). tid fora do formato: o toast sai sem launch (o clique só dispensa)."""
    t = escape(limpar_texto(titulo, MAX_TITULO))
    c = limpar_texto(corpo, MAX_CORPO)
    linha2 = f"<text>{escape(c)}</text>" if c else ""
    url = protocolo.url_da_aba(tid)
    abre = f'<toast launch={quoteattr(url)} activationType="protocol">' if url else "<toast>"
    return (
        abre + '<visual><binding template="ToastGeneric">'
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
        selo: Selo | None = None,
        protocolo_registrado: Callable[[], bool] | None = None,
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
        self._lembretes: dict[str, dict[str, Any]] = {}  # tid -> {chave, item, hwnd, ao_lembrar, timer}
        self._lembrados: dict[str, str] = {}          # tid -> chave do episódio já lembrado (ou visto)
        self._lote_lembrete: list[dict[str, Any]] = []
        self._lembrete_timer: Any = None
        self.pontes: list[Any] = []  # ApiJanela vivas (lembrete de janela que fechou: outra confere)
        self.selo = selo if selo is not None else Selo(windows=self.windows)
        # o toast só leva launch="cais://..." quando o clique chega a ESTA instância (handler e pasta de dados)
        self._protocolo_registrado = protocolo_registrado or (lambda: protocolo.registrado_para(config.data_dir()))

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

    def _mostrar_toast(self, titulo: str, corpo: str, tag: str, tid: str | None = None) -> bool:
        if self.estado_toast() != "Enabled":
            return False
        if not self._registrado:
            self._registrado = bool(self._registrar())
        env = {
            "CAIS_TOAST_XML": xml_toast(titulo, corpo, tid if tid and self._protocolo_ok() else None),
            "CAIS_TOAST_TAG": limpar_texto(tag, 60) or "cais",
            "CAIS_TOAST_APP": self.app_id,
        }
        codigo, _ = self._rodar_ps(_PS_TOAST, env)
        return codigo == 0

    def _protocolo_ok(self) -> bool:
        try:
            return bool(self._protocolo_registrado())
        except Exception:
            return False

    def _enviar(self, titulo: str, corpo: str, tag: str, tid: str | None = None) -> None:
        """`tid`: a aba que o clique abre (num lote, a primeira)."""
        with self._trava:
            self.enviados.append({"titulo": titulo, "corpo": corpo, "tag": tag, "tid": tid or ""})
            del self.enviados[:-20]
        self._em_fundo(lambda: self._mostrar_toast(titulo, corpo, tag, tid))

    # ---- política ----------------------------------------------------------------------------

    def avisar(
        self, dados: dict[str, Any], hwnd: int | None = None, ao_lembrar: Callable[[str], None] | None = None,
        conferir: Callable[[str, str], bool | None] | None = None,
    ) -> dict[str, Any]:
        """Relato do front: {tipo: "n1"|"pronto", tid, chave, titulo, corpo, varios, lembrete, varios_lembrete}.

        `varios` é o modelo plural com {n} ("{n} conversas aguardam você"); `lembrete`/`varios_lembrete`, os
        textos do lembrete de 5 min. `ao_lembrar(tid)`: o lembrete saiu (a janela toca o som).
        `conferir(tid, chave)`: na hora do lembrete, a janela diz se a aba segue no mesmo N1 sem visita (False
        cancela; None = não soube, segue). Devolve o que foi feito."""
        if not isinstance(dados, dict):
            return {"ok": False}
        tipo = dados.get("tipo")
        tid = str(dados.get("tid") or "")
        chave = str(dados.get("chave") or "")
        if tipo not in ("n1", "pronto") or not tid:
            return {"ok": False}
        if tipo == "n1":
            self._armar_lembrete(tid, chave, dados, hwnd, ao_lembrar, conferir)
        else:  # terminou: o N1 que havia nesta aba acabou (rede para quando o front não mandou o visto)
            self._desarmar_lembrete(tid)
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
            self._lembrados.pop(tid, None)
            self._lote_lembrete = [x for x in self._lote_lembrete if x["tid"] != tid]
        self._desarmar_lembrete(tid)
        self.parar_piscar(tid)

    # ---- lembrete único de N1 ----------------------------------------------------------------

    @staticmethod
    def _cancelar(timer: Any) -> None:
        try:
            timer.cancel()
        except Exception:
            pass

    def _armar_lembrete(self, tid: str, chave: str, dados: dict[str, Any], hwnd: int | None,
                        ao_lembrar: Callable[[str], None] | None,
                        conferir: Callable[[str, str], bool | None] | None = None) -> None:
        with self._trava:
            if self._lembrados.get(tid) == chave:
                return  # este episódio já foi lembrado (ou visto)
            atual = self._lembretes.get(tid)
            if atual is not None and atual["chave"] == chave:
                return  # já armado para este episódio
            if atual is not None:
                self._cancelar(atual["timer"])
            item = {
                "tid": tid,
                "titulo": limpar_texto(dados.get("lembrete") or dados.get("titulo"), MAX_TITULO),
                "corpo": limpar_texto(dados.get("corpo"), MAX_CORPO),
                "varios": limpar_texto(dados.get("varios_lembrete") or dados.get("varios"), MAX_TITULO),
            }
            reg = {"tid": tid, "chave": chave, "item": item, "hwnd": hwnd, "ao_lembrar": ao_lembrar,
                   "conferir": conferir, "timer": None}
            self._lembretes[tid] = reg
        reg["timer"] = self._timer(LEMBRETE_N1_S, lambda: self._lembrar(tid, chave))

    def _desarmar_lembrete(self, tid: str) -> None:
        with self._trava:
            reg = self._lembretes.pop(tid, None)
        if reg is not None:
            self._cancelar(reg["timer"])

    def visto(self, tid: str, chave: str | None = None) -> None:
        """O usuário viu a aba em N1 (visitou): o lembrete deste episódio não sai mais. Não mexe no flash
        nem no "já avisado" (a aba segue em N1; o painel e o selo seguem dizendo)."""
        with self._trava:
            reg = self._lembretes.get(tid)
            if reg is not None and chave is not None and reg["chave"] != chave:
                return  # visto de um episódio antigo
            if reg is not None:
                self._lembrados[tid] = reg["chave"]
            elif chave is not None:
                self._lembrados[tid] = chave
        self._desarmar_lembrete(tid)

    def _lembrar(self, tid: str, chave: str) -> None:
        with self._trava:
            reg = self._lembretes.get(tid)
            if reg is None or reg["chave"] != chave:
                return  # saiu de N1, foi visto ou virou outro episódio
            del self._lembretes[tid]
            self._lembrados[tid] = chave
        if self.foco_no_app():
            return  # o usuário está no Cais: toast fixo e linha acesa à vista; não lembra depois
        with self._trava:
            self._lote_lembrete = [x for x in self._lote_lembrete if x["tid"] != tid] + [reg]
            if self._lembrete_timer is None:
                self._lembrete_timer = self._timer(JUNTAR_N1_S, self._soltar_lembretes)

    def _soltar_lembretes(self) -> None:
        with self._trava:
            regs, self._lote_lembrete, self._lembrete_timer = self._lote_lembrete, [], None
        if not regs or self.foco_no_app():
            return
        regs = [r for r in regs if self._ainda_em_n1(r)]
        if not regs:
            return
        titulo, corpo = self._texto_grupo([r["item"] for r in regs])
        self._enviar(titulo, corpo, "lembrete", regs[0]["tid"])
        for r in regs:
            if r["hwnd"] and self.piscar(r["hwnd"]):
                with self._trava:
                    self._piscando[r["tid"]] = int(r["hwnd"])
        tocar = next((r["ao_lembrar"] for r in regs if r["ao_lembrar"]), None)
        if tocar is not None:  # um som só para o lote (o front ainda aplica preferência e anti-spam)
            primeiro = regs[0]["tid"]
            self._em_fundo(lambda: self._chamar_seguro(tocar, primeiro))

    def _ainda_em_n1(self, reg: dict[str, Any]) -> bool:
        """A janela que relatou confirma o episódio (mesmo N1, sem visita) e nada o cancelou na junção."""
        with self._trava:
            if self._lembrados.get(reg["tid"]) != reg["chave"]:
                return False  # esquecer (saiu de N1, aba fechada) chegou durante a junção
        fn = reg.get("conferir")
        if fn is None:
            return True
        try:
            return fn(reg["tid"], reg["chave"]) is not False
        except Exception:
            return True

    @staticmethod
    def _chamar_seguro(fn: Callable[[str], None], tid: str) -> None:
        try:
            fn(tid)
        except Exception:
            pass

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
        self._enviar(titulo, corpo, "n1", itens[0]["tid"])

    def _soltar_pronto(self) -> None:
        with self._trava:
            itens, self._pronto, self._pronto_timer = list(self._pronto.values()), {}, None
        if not itens or self.foco_no_app():
            return  # suprimido: não conta no teto (o próximo PRONTO espera 10 s, não 30 s)
        with self._trava:
            self._ult_pronto = self._relogio()
        titulo, corpo = self._texto_grupo(itens)
        self._enviar(titulo, corpo, "pronto", itens[0]["tid"])


class ApiJanela:
    """O que o JavaScript de UMA janela enxerga (window.pywebview.api). Só métodos públicos viram ponte;
    a janela e os avisos ficam em atributos com "_" (o pywebview percorre os públicos)."""

    def __init__(self, avisos: Avisos, janela: Callable[[], Any]) -> None:
        self._avisos = avisos
        self._janela = janela
        self._hwnd: int | None = None
        self._titulo: str | None = None
        self._fechada = False
        pontes = getattr(avisos, "pontes", None)
        if isinstance(pontes, list):
            pontes.append(self)

    def _janela_fechou(self) -> None:
        """Evento closed da janela (app.py): sem evaluate_js num form destruído (prenderia a thread do aviso)
        e o hwnd sai do dedup do selo (o Windows pode reaproveitá-lo noutra janela)."""
        self._fechada = True
        try:
            self._avisos.pontes.remove(self)
        except Exception:
            pass
        try:
            self._avisos.selo.esquecer(self._hwnd)
        except Exception:
            pass

    def _w(self):
        if self._fechada:
            return None
        try:
            return self._janela()
        except Exception:
            return None

    def _hwnd_atual(self) -> int | None:
        if self._fechada:
            return None  # chamada atrasada da ponte: não devolve o hwnd ao dedup do selo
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
            return self._avisos.avisar(dados, self._hwnd_atual(), self._lembrar_js, self._conferir_js)
        except Exception:
            return {"ok": False}

    def _lembrar_js(self, tid: str) -> None:
        """O lembrete de N1 saiu: a janela que hospeda a aba toca o som (preferência e foco ficam com o front)."""
        w = self._w()
        if w is None:
            return
        try:
            w.evaluate_js(f"window.caisLembrete && window.caisLembrete({json.dumps(str(tid))})")
        except Exception:
            pass

    def _conferir_js(self, tid: str, chave: str) -> bool | None:
        """Na hora do lembrete: a aba segue no mesmo N1 e ninguém a visitou? None = sem resposta.

        Janela que relatou já fechada (grupo voltou à principal, por exemplo): outra janela viva responde (as
        visitas feitas na que fechou já chegaram ao Python pelo `visto`). O evaluate_js do pywebview espera sem
        prazo pela resposta: roda numa thread à parte, com CONFERIR_S de espera."""
        if self._fechada:
            outra = next((p for p in list(getattr(self._avisos, "pontes", ())) if p is not self and not p._fechada), None)
            return outra._conferir_js(tid, chave) if outra is not None else None
        w = self._w()
        if w is None:
            return None
        codigo = (f"window.caisN1Pendente ? window.caisN1Pendente({json.dumps(str(tid))}, "
                  f"{json.dumps(str(chave))}) : null")
        saida: list[Any] = []

        def avaliar() -> None:
            try:
                saida.append(w.evaluate_js(codigo))
            except Exception:
                pass

        t = threading.Thread(target=avaliar, daemon=True, name="cais-conferir")
        t.start()
        t.join(CONFERIR_S)
        r = saida[0] if saida else None
        return r if isinstance(r, bool) else None

    def esquecer(self, tid: str) -> bool:
        self._avisos.esquecer(str(tid or ""))
        return True

    def visto(self, tid: str, chave: str | None = None) -> bool:
        """A aba em N1 foi vista nesta janela: sem lembrete para este episódio."""
        try:
            self._avisos.visto(str(tid or ""), None if chave is None else str(chave))
        except Exception:
            return False
        return True

    def selo(self, n: int, descricao: str = "", forcar: bool = False) -> str:
        """Selo numérico (N1 desta janela) no botão da barra de tarefas; 0 tira. "ok"/"repetido" = pedido
        valendo; "" = não deu (o front pede de novo). `forcar`: reaplica mesmo repetido."""
        try:
            return self._avisos.selo.aplicar(self._hwnd_atual(), int(n or 0), limpar_texto(descricao, 120),
                                             bool(forcar))
        except Exception:
            return ""

    def focou(self) -> bool:
        """Uma janela do Cais ganhou foco: o app está em foco, nenhuma janela segue piscando."""
        try:
            self._avisos.parar_piscar()
        except Exception:
            return False
        return True
