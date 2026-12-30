"""Peças nativas do macOS: área de transferência, foco, atenção e selo no Dock, notificação, encerramento e git.

O AppKit vem do pyobjc, que o pywebview já instala no macOS; nada novo entra por aqui. Todo import dele fica dentro das funções: o arquivo
carrega em qualquer sistema, e uma falha vira "não deu" em vez de derrubar o app.

Escrito pela documentação da Apple e do pyobjc e testado com objetos falsos (tests/test_mac.py). Num Mac de verdade, os módulos carregam e a
janela abre e o Cmd+Q encerra tudo; Dock, notificação e colar ainda não foram conferidos. A lista está em docs/macos.md."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from typing import Any, Callable

from . import avisos, icone

# NSApplication.requestUserAttention: a "crítica" faz o ícone pular até o app ganhar foco (como o flash da barra de tarefas)
_ATENCAO_CRITICA = 0

# Os textos vêm do que o agente escreveu. Vão pelo ambiente e são lidos como dado: nunca entram no código do script nem nos argumentos.
_NOTIFICAR = """ObjC.import('Foundation');
var amb = $.NSProcessInfo.processInfo.environment;
function ler(nome) { var v = amb.objectForKey(nome); return v.isNil() ? '' : ObjC.unwrap(v); }
var app = Application.currentApplication();
app.includeStandardAdditions = true;
app.displayNotification(ler('CAIS_AVISO_CORPO'), { withTitle: ler('CAIS_AVISO_TITULO') });"""


def _no_mac() -> bool:
    return sys.platform == "darwin"


def na_principal(fn: Callable[[], Any]) -> None:
    """O AppKit só pode ser mexido na thread principal, que é a da janela."""
    from PyObjCTools import AppHelper

    AppHelper.callAfter(fn)


# ---- área de transferência -----------------------------------------------------------------------------

def _pasteboard() -> tuple[Any, Any]:
    import AppKit

    return AppKit, AppKit.NSPasteboard.generalPasteboard()


def ler_area() -> dict[str, Any]:
    """O mesmo que area_transferencia.ler no Windows."""
    try:
        kit, pb = _pasteboard()
        texto = pb.stringForType_(kit.NSPasteboardTypeString)
        imagem = pb.availableTypeFromArray_([kit.NSPasteboardTypePNG, kit.NSPasteboardTypeTIFF])
        return {"texto": None if texto is None else str(texto), "tem_imagem": imagem is not None, "tem_arquivos": bool(arquivos_copiados())}
    except Exception:  # noqa: BLE001
        return {"texto": None, "tem_imagem": False, "tem_arquivos": False, "erro": "indisponivel"}


def arquivos_copiados() -> list[str] | None:
    """Caminhos dos arquivos copiados no Finder."""
    try:
        kit, pb = _pasteboard()
        urls = pb.readObjectsForClasses_options_([kit.NSURL], {kit.NSPasteboardURLReadingFileURLsOnlyKey: True}) or []
        return [str(u.path()) for u in urls if u.path()] or None
    except Exception:  # noqa: BLE001
        return None


def salvar_imagem_png(destino: str) -> bool:
    try:
        kit, pb = _pasteboard()
        dado = pb.dataForType_(kit.NSPasteboardTypePNG)
        if dado is None:  # os prints do sistema trazem PNG; outros programas, só TIFF
            tiff = pb.dataForType_(kit.NSPasteboardTypeTIFF)
            rep = tiff is not None and kit.NSBitmapImageRep.imageRepWithData_(tiff)
            dado = rep.representationUsingType_properties_(kit.NSBitmapImageFileTypePNG, {}) if rep else None
        if dado is None:
            return False
        with open(destino, "wb") as f:
            f.write(bytes(dado))
        return True
    except Exception:  # noqa: BLE001
        return False


# ---- foco, Dock e notificação --------------------------------------------------------------------------

class Dock:
    """Faz o papel do user32 em co/avisos.py: quem está em primeiro plano, e chamar a atenção."""

    def __init__(self, pid: int | None = None) -> None:
        self._pid = os.getpid() if pid is None else pid
        self._pedido: int | None = None

    def pid_em_primeiro_plano(self) -> int | None:
        import AppKit

        return self._pid if AppKit.NSApplication.sharedApplication().isActive() else None

    def piscar(self, janela: int, flags: int) -> bool:
        def pedir() -> None:
            import AppKit

            app = AppKit.NSApplication.sharedApplication()
            if self._pedido is not None:
                app.cancelUserAttentionRequest_(self._pedido)
                self._pedido = None
            if flags != avisos.FLASHW_STOP:
                self._pedido = app.requestUserAttention_(_ATENCAO_CRITICA)

        na_principal(pedir)
        return True


class SeloDock:
    """O ícone do Dock é um só: mostra a soma do que cada janela pede. Mesma interface de co/selo.Selo."""

    def __init__(self) -> None:
        self._trava = threading.Lock()
        self._por_janela: dict[int, int] = {}

    def aplicar(self, janela: int | None, n: int, descricao: str = "", forcar: bool = False) -> str:  # noqa: ARG002
        if not janela:
            return ""
        n = max(0, int(n or 0))
        with self._trava:
            if not forcar and self._por_janela.get(janela, 0) == n:
                return "repetido"
            self._por_janela[janela] = n
        return "ok" if self._mostrar() else ""

    def esquecer(self, janela: int | None) -> None:
        with self._trava:
            tinha = self._por_janela.pop(janela or 0, 0)
        if tinha:
            self._mostrar()

    def _mostrar(self) -> bool:
        from .selo import texto_selo

        def por() -> None:
            import AppKit

            with self._trava:
                total = sum(self._por_janela.values())
            AppKit.NSApplication.sharedApplication().dockTile().setBadgeLabel_(texto_selo(total) or None)

        try:
            na_principal(por)
            return True
        except Exception:  # noqa: BLE001
            return False


def notificar(titulo: str, corpo: str) -> bool:
    env = {"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", ""), "CAIS_AVISO_TITULO": titulo, "CAIS_AVISO_CORPO": corpo}
    try:
        r = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", _NOTIFICAR], env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class AvisosMac(avisos.Avisos):
    """A mesma política (quando avisar, juntar, lembrar) com as peças do macOS. Clicar na notificação não abre a aba: não há cais:// aqui."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**{"windows": False, "user32": Dock(), "selo": SeloDock(), "protocolo_registrado": lambda: False, **kw})

    def estado_toast(self) -> str:
        return "Enabled"  # o sistema não conta ao app se a pessoa desligou as notificações

    def _mostrar_toast(self, titulo: str, corpo: str, tag: str, tid: str | None = None) -> bool:  # noqa: ARG002
        return notificar(avisos.limpar_texto(titulo, avisos.MAX_TITULO), avisos.limpar_texto(corpo, avisos.MAX_CORPO))


def novos_avisos() -> avisos.Avisos:
    return AvisosMac() if _no_mac() else avisos.Avisos()


# ---- app -----------------------------------------------------------------------------------------------

def ao_encerrar(fn: Callable[[], None]) -> None:
    """Cmd+Q, "Encerrar" no Dock e o fim da sessão do usuário terminam o processo ali mesmo, sem voltar ao Python: sem isto, a limpeza da
    saída (fechar as abas, soltar pedidos de permissão, apagar chaves da execução) não rodaria."""
    if not _no_mac():
        return
    try:
        import AppKit

        AppKit.NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            AppKit.NSApplicationWillTerminateNotification, None, None, lambda _n: fn())
    except Exception:  # noqa: BLE001
        pass


def nomear_app() -> None:
    """O menu do pywebview usa o nome do programa que está rodando, que seria "Python". Antes de abrir a janela."""
    if not _no_mac():
        return
    try:
        import AppKit

        info = AppKit.NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = info["CFBundleDisplayName"] = "Cais"
    except Exception:  # noqa: BLE001
        pass


def icone_do_dock() -> str | None:
    png = icone.ICO.with_suffix(".png")
    return str(png) if png.is_file() else None


_git_ok = False


def git_de_verdade(git: str) -> bool:
    """O /usr/bin/git do macOS é um atalho para as ferramentas da Apple. Sem elas, chamá-lo abre uma janela do sistema pedindo para
    instalar, a cada consulta do Cais: aí conta como "sem git"."""
    global _git_ok
    if not _no_mac() or os.path.realpath(git) != "/usr/bin/git" or _git_ok:
        return True
    try:
        _git_ok = subprocess.run(["/usr/bin/xcode-select", "-p"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, timeout=5).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    return _git_ok
