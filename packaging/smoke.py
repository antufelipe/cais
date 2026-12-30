"""Run by build.ps1 with the Python that ships in the installer: what the app needs works there, without network.

    runtime\\python.exe packaging\\smoke.py <stage folder>
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

# every executable that ships; a new one has to be looked at before it goes to users
_SITE = "runtime/Lib/site-packages"
EXECUTAVEIS = {"runtime/python.exe", "runtime/pythonw.exe", f"{_SITE}/winpty/OpenConsole.exe", f"{_SITE}/winpty/winpty-agent.exe",
               f"{_SITE}/pip/_vendor/distlib/t64.exe", f"{_SITE}/pip/_vendor/distlib/w64.exe"}
# the only packages that may bring compiled libraries (.pyd, .dll); most are not signed, so each one needs a reason to be here
COMPILADOS = {"pydantic_core", "_cffi_backend", "clr_loader", "pythonnet", "webview", "winpty"}
# optional extras of the web server that Cais does not use
DISPENSADOS = ("httptools", "watchfiles", "yaml", "websockets.speedups")


def importar() -> None:
    import fastapi, uvicorn, webview.platforms.winforms, winpty  # noqa: E401, F401  (winforms: the native window, through .NET)

    import co
    import co.server  # noqa: F401

    print("ok", co.__version__)


def rede() -> None:
    """The local server as app.py starts it: HTTP with long headers and a large body, and a WebSocket, both without compiled helpers."""
    import asyncio
    import importlib.util
    import urllib.request

    import app
    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route, WebSocketRoute
    from websockets.asyncio.client import connect

    sobra = [n for n in DISPENSADOS if importlib.util.find_spec(n)]
    if sobra:
        sys.exit(f"these should not ship: {', '.join(sobra)}")

    async def eco(request):
        return JSONResponse({"corpo": len(await request.body()), "cabecalho": len(request.headers["x-longo"])})

    async def ws(w):
        await w.accept()
        await w.send_text((await w.receive_text())[::-1])

    api = Starlette(routes=[Route("/eco", eco, methods=["POST"]), WebSocketRoute("/ws", ws)])
    porta = app.porta_livre()
    servidor = app.subir_servidor(api, porta)
    req = urllib.request.Request(f"http://127.0.0.1:{porta}/eco", data=b"x" * 5_000_000, headers={"X-Longo": "y" * 60_000})
    with urllib.request.urlopen(req, timeout=30) as r:
        if r.read() != b'{"corpo":5000000,"cabecalho":60000}':
            sys.exit("the local server did not get the whole request")

    async def conversar() -> str:
        async with connect(f"ws://127.0.0.1:{porta}/ws") as w:
            await w.send("ação" * 50_000)
            return str(await w.recv())

    if asyncio.run(conversar()) != "oãça" * 50_000:
        sys.exit("the WebSocket did not answer")
    servidor.should_exit = True
    print("ok local server")


def terminal() -> None:
    """A real terminal: writes, reads the answer and closes (the import alone does not start OpenConsole.exe)."""
    from winpty import PtyProcess

    lido: list[str] = []
    achou = threading.Event()

    def conversar() -> None:  # in a thread: read() blocks, and the limit below has to hold
        p = PtyProcess.spawn(["cmd.exe", "/d", "/q"], dimensions=(24, 80))
        try:
            p.write("set /a 6*7000\r\n")
            while "42000" not in "".join(lido):
                lido.append(p.read(4096))
            achou.set()
        finally:
            p.terminate(force=True)

    threading.Thread(target=conversar, daemon=True).start()
    if not achou.wait(30):
        sys.exit(f"the terminal did not answer: {''.join(lido)!r}")
    print("ok terminal")


def pip_com_comando() -> None:
    """`pip install --target` of a package that creates a command: what the voice feature does (pip needs t64.exe for it)."""
    with tempfile.TemporaryDirectory() as tmp:
        roda = Path(tmp) / "exemplo-1.0-py3-none-any.whl"
        info = "exemplo-1.0.dist-info/"
        with zipfile.ZipFile(roda, "w") as z:
            z.writestr("exemplo.py", "def main(): pass\n")
            z.writestr(info + "METADATA", "Metadata-Version: 2.1\nName: exemplo\nVersion: 1.0\n")
            z.writestr(info + "WHEEL", "Wheel-Version: 1.0\nGenerator: cais\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
            z.writestr(info + "entry_points.txt", "[console_scripts]\nexemplo = exemplo:main\n[gui_scripts]\nexemplow = exemplo:main\n")
            z.writestr(info + "RECORD", "")
        destino = Path(tmp) / "pacotes"
        subprocess.run([sys.executable, "-m", "pip", "install", "--target", str(destino), "--no-index", "--no-input",
                        "--disable-pip-version-check", "--only-binary", ":all:", str(roda)], check=True, stdin=subprocess.DEVNULL)
        if not (destino / "exemplo.py").is_file():
            sys.exit("pip did not install the package")
    print("ok pip")


def executaveis(estagio: Path) -> None:
    sobra = sorted({p.relative_to(estagio).as_posix() for p in estagio.rglob("*.exe")} - EXECUTAVEIS)
    if sobra:
        sys.exit(f"unexpected executables in the installer: {', '.join(sobra)}")
    site = estagio / _SITE
    # the first part of the path, without the ".cp314-win_amd64.pyd" of a module that sits right in site-packages
    libs = {p.relative_to(site).parts[0].split(".")[0] for ext in ("*.pyd", "*.dll") for p in site.rglob(ext)}
    if libs - COMPILADOS:
        sys.exit(f"compiled libraries from unexpected packages: {', '.join(sorted(libs - COMPILADOS))}")
    print("ok executables and libraries")


if __name__ == "__main__":
    executaveis(Path(sys.argv[1]))
    importar()
    rede()
    terminal()
    pip_com_comando()
