"""Cais — janela desktop (pywebview) sobre a API local. Onde seus agentes de IA atracam.

Uso:
    python app.py              janela nativa
    python app.py --browser    abre no navegador padrão
    python app.py --port 8765  porta fixa (padrão: livre)
"""

from __future__ import annotations

import argparse
import os
import secrets
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# pythonw.exe (sem console) deixa sys.stdout/sys.stderr = None, e o formatter de log do
# uvicorn chama sys.stdout.isatty() na partida. Aponta os dois para o dispositivo nulo.
if sys.stdout is None or sys.stderr is None:
    _nulo = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115 — vive o processo todo
    sys.stdout = sys.stdout or _nulo
    sys.stderr = sys.stderr or _nulo

from co import versao_windows  # noqa: E402

versao_windows.sem_wmi()  # antes de qualquer import que pergunte a versão do Windows (o do pywebview pergunta)


def adiantar_janela() -> None:
    """Importa a interface nativa enquanto o servidor sobe: em série somava ~0,6 s antes da janela."""
    def importar() -> None:
        try:
            import webview.platforms.winforms  # noqa: F401
        except Exception:  # noqa: BLE001 — a falha de verdade aparece no import normal, em main()
            pass

    threading.Thread(target=importar, daemon=True, name="importa-janela").start()


if __name__ == "__main__" and sys.platform == "win32" and "--browser" not in sys.argv:
    adiantar_janela()  # antes dos imports pesados abaixo

import uvicorn  # noqa: E402

from co import anexos, chaves, config, mac, protocolo, shell_posix  # noqa: E402
from co.server import criar_app  # noqa: E402

MAX_CABECALHOS = 128 * 1024


def porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def subir_servidor(app, porta: int) -> uvicorn.Server:
    # Sem compressão por mensagem no WebSocket: a saída do terminal é pequena e frequente,
    # e o deflate custava CPU e latência a cada frame (onda 1, P-perf).
    # h11 (Python puro) mesmo que o httptools esteja instalado: é o que vai no instalador. O limite é da linha do pedido
    # mais os cabeçalhos, não do corpo; o padrão de 16 KB é pouco para os cookies que outros servidores deixam em 127.0.0.1.
    cfg = uvicorn.Config(app, host="127.0.0.1", port=porta, log_level="warning", ws_per_message_deflate=False,
                         http="h11", h11_max_incomplete_event_size=MAX_CABECALHOS)
    servidor = uvicorn.Server(cfg)
    threading.Thread(target=servidor.run, daemon=True, name="uvicorn").start()
    for _ in range(1000):
        if servidor.started:
            break
        time.sleep(0.005)
    return servidor


class JanelaNativa:
    """O que o servidor guarda de uma janela destacada: focar, renomear, fechar."""

    def __init__(self, w) -> None:
        self.w = w
        self.minimizada = False
        # restore() no winforms põe WindowState=Normal (desmaximizaria): só quando minimizada.
        try:
            w.events.minimized += self._minimizou
            w.events.restored += self._voltou
            w.events.maximized += self._voltou
        except Exception:
            pass

    def _minimizou(self) -> None:
        self.minimizada = True

    def _voltou(self) -> None:
        self.minimizada = False

    def focar(self) -> None:
        if self.minimizada:
            self.w.restore()
        self.w.show()  # winforms: Show() + Activate() traz para a frente

    def renomear(self, titulo: str) -> None:
        self.w.set_title(titulo)

    def fechar(self) -> None:
        self.w.destroy()


def main() -> int:
    ap = argparse.ArgumentParser(description=f"{config.NOME_PRODUTO} — {config.TAGLINE}")
    ap.add_argument("--browser", action="store_true", help="abrir no navegador em vez da janela nativa")
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args()
    if sys.platform != "win32":
        shell_posix.completar_path(os.environ)  # aberto pelo Finder, o PATH não tem os agentes

    token = secrets.token_urlsafe(24)
    janela = {"w": None}

    def escolher_pasta() -> str | None:
        import webview

        w = janela["w"]
        if w is None:
            return None
        escolha = w.create_file_dialog(webview.FileDialog.FOLDER)
        return escolha[0] if escolha else None

    destacadas: list = []  # janelas de snap-out vivas (fecham junto com a principal)
    # avisos nativos (foco, flash, toast) — um para o processo; cada janela ganha a sua ponte js_api
    from co.avisos import ApiJanela

    avisos = mac.novos_avisos()

    def abrir_janela(titulo: str, url: str, ao_fechar):
        """Snap-out: janela nativa nova com o mesmo app (?janela=&grupo=|&aba=).

        pywebview 6: create_window fora da MainThread, com o GUI já rodando, cria a janela
        na hora (webview/__init__.py: `threading.current_thread().name != 'MainThread' and guilib`).
        """
        import webview

        from co import icone

        ref: dict = {"w": None}
        ponte = ApiJanela(avisos, lambda: ref["w"])
        w = webview.create_window(titulo, url, width=1200, height=800, min_size=(640, 400), js_api=ponte, text_select=True)
        ref["w"] = w
        if w is None:
            return None
        icone.registrar_icone(w)
        try:  # winforms mostra a janela antes de create_window voltar: o `shown` já pode ter passado
            if w.events.shown.is_set():
                icone.aplicar_icone(w)
        except Exception:
            pass

        def fechou():
            # sem evaluate_js no form destruído e o hwnd fora do dedup do selo (o Windows reaproveita hwnd)
            ponte._janela_fechou()
            ref["w"] = None
            if w in destacadas:
                destacadas.remove(w)
            ao_fechar()

        w.events.closed += fechou
        destacadas.append(w)
        return JanelaNativa(w)

    # Clique no toast (cais://aba/<tid>): a rota de foco traz a principal para a frente (JanelaNativa restaura
    # quando minimizada). Criada junto com a janela principal, mais abaixo.
    principal: dict = {"h": None}

    def focar_principal() -> None:
        if principal["h"] is not None:
            principal["h"].focar()

    # A porta vem antes do app: o hook HTTP do agente (hook-settings.json) aponta para ela.
    porta = args.port or porta_livre()
    app = criar_app(
        token=token,
        escolher_pasta=None if args.browser else escolher_pasta,
        iniciar_titulos=True,
        porta=porta,
        abrir_janela=None if args.browser else abrir_janela,
        focar_principal=None if args.browser else focar_principal,
    )
    servidor = subir_servidor(app, porta)
    threading.Thread(target=anexos.fechar_existente, daemon=True, name="fecha-anexos").start()
    # O handler do protocolo cais:// (co/protocolo.py) acha esta instância por aqui; apagado na saída.
    try:
        protocolo.escrever_instancia(config.data_dir(), porta, chaves.do_foco(token))  # nunca a principal num arquivo
    except Exception:
        pass

    encerrado = threading.Lock()

    def encerrar() -> None:
        """Uma vez só: pela saída normal ou, no macOS, pelo Cmd+Q (mac.ao_encerrar)."""
        if not encerrado.acquire(blocking=False):
            return
        try:
            protocolo.remover_instancia(config.data_dir())
        except Exception:
            pass
        try:  # modo Chat: nenhum hook PermissionRequest fica segurado esperando um clique que não virá
            app.state.pendentes.soltar_todos("saida")
        except Exception:
            pass
        try:  # OpenBot (co/openbot.py): a thread de polling para antes de o processo sair
            app.state.openbot.parar()
        except Exception:
            pass
        try:  # fila de mensagens (co/fila.py): o que sobrou fica no banco e volta retido ao reabrir a conversa
            app.state.fila.parar()
            app.state.bots.parar()
            app.state.segundo_plano.parar()
        except Exception:
            pass
        app.state.terminais.fechar_todos()
        # json MCP do túnel por aba (leva o token desta execução): sem abas, nenhum serve mais a ninguém.
        # Crash não passa aqui; a partida seguinte limpa (criar_app → limpar_configs_tunel_orfas).
        try:
            from co import launcher

            launcher.limpar_configs_tunel_orfas(set(), porta_propria=porta)
        except Exception:
            pass
        # Os últimos Stop/SessionEnd ainda podem estar na fila (cópia de segurança final).
        app.state.pos_hook.esperar(timeout=10)
        servidor.should_exit = True

    url = f"http://127.0.0.1:{porta}/?" + (f"entrada={app.state.codigo_de_entrada()}" if args.browser else f"token={token}")

    try:
        if args.browser:
            print(f"{config.NOME_PRODUTO} em http://127.0.0.1:{porta}  (Ctrl+C para sair)")
            webbrowser.open(url)
            while True:
                time.sleep(1)
        else:
            import webview

            from co import icone, janela as posicao

            # Antes da primeira janela: o botão da barra de tarefas vira "Cais", não "Python".
            icone.definir_app_id()
            mac.nomear_app()
            ponte_principal = ApiJanela(avisos, lambda: janela["w"])
            janela["w"] = webview.create_window(
                config.NOME_PRODUTO, url, width=1400, height=900, min_size=(900, 600), js_api=ponte_principal,
                text_select=True,  # sem isto o pywebview trava a seleção de texto na página inteira; o app.css diz onde não vale
            )
            # Toda janela criada pelo app passa por registrar_icone (WM_SETICON ao ser mostrada).
            icone.registrar_icone(janela["w"])
            posicao.lembrar(janela["w"], config.data_dir() / "janela.json")
            principal["h"] = JanelaNativa(janela["w"])

            # O pywebview só encerra quando TODAS as janelas fecham: fechar a principal
            # fecha as destacadas (senão o processo fica vivo com uma janela sem rail).
            def fechar_destacadas():
                # saída do app: o grupo destacado continua marcado no banco e a próxima partida o destaca de novo
                app.state.encerrando = True
                for w in list(destacadas):
                    try:
                        w.destroy()
                    except Exception:
                        pass

            janela["w"].events.closed += fechar_destacadas
            janela["w"].events.closed += ponte_principal._janela_fechou
            # pywebview 6.x no winforms usa este ícone em todo form que cria.
            opcoes_start = {}
            try:
                import inspect

                arq_icone = mac.icone_do_dock() if sys.platform == "darwin" else icone.caminho_icone()
                if "icon" in inspect.signature(webview.start).parameters and arq_icone:
                    opcoes_start["icon"] = arq_icone
            except Exception:
                pass
            mac.ao_encerrar(encerrar)
            webview.start(**opcoes_start)
    except KeyboardInterrupt:
        pass
    finally:
        encerrar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
