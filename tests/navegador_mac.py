"""A interface num Chrome que diz ser um Mac, com servidor de teste e dados fictícios; e de novo como Windows, para provar que nada mudou.

    python -m tests.navegador_mac [pasta das capturas]

Fora da suíte: precisa do Chrome. Não é o WebKit do macOS: prova a lógica dos atalhos, do colar e dos rótulos, e não o que o sistema faz
com cada tecla (docs/macos.md)."""

from __future__ import annotations

import base64
import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from tests.fakes import TOKEN, GerenciadorFalso, a, escrever_jsonl, u

import uvicorn
from websockets.sync.client import connect

from co import sessions
from co.server import criar_app

CHROMES = [os.environ.get("CHROME", ""), r"C:\Program Files\Google\Chrome\Application\chrome.exe",
           r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]

CMD, CTRL, SHIFT, ALT = 4, 2, 8, 1


def porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Pagina:
    def __init__(self, nav: "Navegador", nome: str, contexto: dict, **medidas) -> None:
        self.nav, self.nome = nav, nome
        alvo = nav.cmd("Target.createTarget", url="about:blank", **contexto)["targetId"]
        self.s = nav.cmd("Target.attachToTarget", targetId=alvo, flatten=True)["sessionId"]
        nav.nomes[self.s] = nome
        for d in ("Page", "Runtime", "Log", "Network"):
            self.cmd(f"{d}.enable")
        self.cmd("Emulation.setDeviceMetricsOverride", **medidas)

    def cmd(self, metodo: str, **p):
        return self.nav.cmd(metodo, self.s, **p)

    def js(self, expr: str):
        r = self.cmd("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True, userGesture=True)
        if "exceptionDetails" in r:
            raise AssertionError(f"{self.nome}: {expr[:120]}: {r['exceptionDetails'].get('exception', {}).get('description')}")
        return r["result"].get("value")

    def espera(self, expr: str, t: float = 12.0):
        fim = time.time() + t
        while time.time() < fim:
            v = self.js(f"Promise.resolve({expr}).then((v) => (v instanceof Object ? true : v))")
            if v:
                return v
            time.sleep(0.08)
        self.foto("falhou")
        raise AssertionError(f"{self.nome}: não aconteceu: {expr}\n{self.js('document.body.innerText')[:1500]}")

    def toca(self, seletor: str) -> None:
        """Toque ou clique de verdade, no meio do elemento: se algo o cobre ou ele está desabilitado, falha."""
        q = json.dumps(seletor)
        self.espera(f"(() => {{ const n = document.querySelector({q}); return n && !n.disabled && n.getClientRects().length > 0; }})()")
        self.espera(f"(() => {{ const n = document.querySelector({q}); n.scrollIntoView({{block: 'center'}}); const r = n.getBoundingClientRect(),"
                    f" t = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return n === t || n.contains(t); }})()", 6)
        x, y = self.js(f"(() => {{ const n = document.querySelector({q}); n.scrollIntoView({{block: 'center'}}); const r = n.getBoundingClientRect();"
                       f" return [r.x + r.width / 2, r.y + r.height / 2]; }})()")
        for tipo in ("mousePressed", "mouseReleased"):
            self.cmd("Input.dispatchMouseEvent", type=tipo, x=x, y=y, button="left", clickCount=1)

    def foto(self, nome: str) -> None:
        dados = self.cmd("Page.captureScreenshot", format="png")["data"]
        (self.nav.capturas / f"{self.nome}-{nome}.png").write_bytes(base64.b64decode(dados))


class Navegador:
    def __init__(self, pasta: Path, capturas: Path) -> None:
        exe = next((c for c in CHROMES if c and Path(c).exists()), None)
        if exe is None:
            sys.exit("Chrome ou Edge não encontrado (defina CHROME)")
        self.capturas, self.ids, self.nomes, self.erros = capturas, itertools.count(1), {}, []
        porta = porta_livre()
        self.proc = subprocess.Popen(
            [exe, "--headless=new", f"--remote-debugging-port={porta}", f"--user-data-dir={pasta / 'chrome'}", "--no-first-run", "--disable-extensions",
             "--disable-background-networking", "--disable-component-update", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                info = json.load(urllib.request.urlopen(f"http://127.0.0.1:{porta}/json/version", timeout=1))
                break
            except OSError:
                time.sleep(0.1)
        self.ws = connect(info["webSocketDebuggerUrl"], max_size=None)

    def cmd(self, metodo: str, sessao: str | None = None, **p):
        n = next(self.ids)
        self.ws.send(json.dumps({"id": n, "method": metodo, "params": p, **({"sessionId": sessao} if sessao else {})}))
        while True:
            m = json.loads(self.ws.recv(timeout=20))
            if m.get("id") == n:
                if "error" in m:
                    raise AssertionError(f"{metodo}: {m['error']}")
                return m["result"]
            self._evento(m)

    def _evento(self, m: dict) -> None:
        quem, p = self.nomes.get(m.get("sessionId"), "?"), m.get("params", {})
        if m.get("method") == "Runtime.exceptionThrown":
            self.erros.append(f"{quem}: {p['exceptionDetails'].get('exception', {}).get('description') or p['exceptionDetails']['text']}")
        elif m.get("method") == "Runtime.consoleAPICalled" and p["type"] in ("error", "warning"):
            self.erros.append(f"{quem}: console.{p['type']} {[x.get('value') or x.get('description') for x in p['args']]}")
        elif m.get("method") == "Log.entryAdded" and p["entry"]["level"] in ("error", "warning"):
            self.erros.append(f"{quem}: {p['entry']['level']} {p['entry']['text']} {p['entry'].get('url', '')}")

    def fechar(self) -> None:
        try:
            self.cmd("Browser.close")
        except Exception:  # noqa: BLE001
            pass
        try:
            self.proc.wait(5)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class Cenario:
    def __init__(self, pasta: Path) -> None:
        for k, v in {"CO_DATA_DIR": "data", "CO_CLAUDE_PROJECTS": "projects", "OPENBOT_AGENTS_DIR": "openbot-agents"}.items():
            os.environ[k] = str(pasta / v)
        os.environ.update(CO_FILA_AUTO="0", CO_VIGIAS_AUTO="0", CO_TUNEL_AUTO="0")
        self.pasta, self.porta = pasta, porta_livre()
        self.app = criar_app(token=TOKEN, porta=self.porta)
        self.app.state.terminais = GerenciadorFalso()
        self.servidor = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.porta, log_level="critical", ws_per_message_deflate=False))
        threading.Thread(target=self.servidor.run, daemon=True).start()
        while not self.servidor.started:
            time.sleep(0.02)
        self.abas = [self.aba("Loja Exemplo", "Ajustar o cálculo do frete", [
            u("O frete do carrinho está vindo dobrado quando o cupom é aplicado. Descubra por quê.", uuid="u1"),
            a("Encontrei: `aplicar_cupom` chama `calcular_frete` de novo sem limpar o valor anterior.\n\nVou corrigir e rodar os testes do carrinho.", uuid="a1")]),
            self.aba("Site Exemplo", "Revisar os textos da página inicial", [u("Revise os textos.", uuid="u2"), a("Textos revisados.", uuid="a2")])]

    def api(self, metodo: str, caminho: str, dados: dict | None = None, **cab):
        r = urllib.request.Request(f"http://127.0.0.1:{self.porta}{caminho}", method=metodo, data=json.dumps(dados).encode() if dados is not None else None,
                                   headers={"X-CO-Token": TOKEN, "Content-Type": "application/json", **cab})
        with urllib.request.urlopen(r, timeout=30) as f:
            return json.load(f)

    def aba(self, projeto: str, titulo: str, linhas: list[dict]) -> dict:
        pasta = self.pasta / projeto
        pasta.mkdir()
        hub = self.api("POST", "/api/hubs", {"nome": projeto, "pasta": str(pasta)})["id"]
        t = self.api("POST", f"/api/hubs/{hub}/terminais", {"modo": "novo"})
        arq = Path(sessions.transcript_esperado(str(pasta), t["session_id"]))
        escrever_jsonl(arq, [{**x, "sessionId": t["session_id"]} for x in linhas])
        d = {"tid": t["tid"], "sid": t["session_id"], "pasta": str(pasta), "arq": arq}
        self.hook(d, "SessionStart", source="startup", transcript_path=str(arq))
        self.api("PUT", f"/api/sessoes/{t['session_id']}", {"hub_id": hub, "titulo": titulo})
        return d

    def hook(self, d: dict, tipo: str, rota: str = "/api/hook", **extra):
        chave = self.app.state.chave_da_aba(d["tid"])
        return self.api("POST", rota, {"session_id": d["sid"], "hook_event_name": tipo, "cwd": d["pasta"], **extra},
                        **{"X-CO-Token": chave, "X-CO-Tid": d["tid"], "X-CO-Cli": "claude"})


def tecla(p: Pagina, letra: str, mod: int, codigo: str = "") -> None:
    codigo = codigo or (f"Digit{letra}" if letra.isdigit() else f"Key{letra.upper()}" if len(letra) == 1 else letra)
    vk = 9 if letra == "Tab" else ord(letra.upper())
    for tipo in ("rawKeyDown", "keyUp"):
        p.cmd("Input.dispatchKeyEvent", type=tipo, key=letra.upper() if mod & SHIFT and len(letra) == 1 else letra, code=codigo, modifiers=mod, windowsVirtualKeyCode=vk)


def colar(p: Pagina, texto: str, arquivo: str = "") -> bool:
    """O evento que o WebKit entrega no Cmd+V. Devolve se o app tomou conta dele."""
    return p.js(f"""(() => {{ const d = new DataTransfer(); if ({texto!r}) d.setData("text/plain", {texto!r});
        if ({arquivo!r}) d.items.add(new File([new Uint8Array([137, 80, 78, 71])], {arquivo!r}, {{ type: "image/png" }}));
        const e = new ClipboardEvent("paste", {{ clipboardData: d, bubbles: true, cancelable: true }});
        estado.terminais.get(estado.abaAtiva).term.textarea.dispatchEvent(e); return e.defaultPrevented; }})()""")


def roteiro(c: Cenario, nav: Navegador, mac: bool) -> None:
    nome = "mac" if mac else "windows"
    p = Pagina(nav, nome, {}, width=1360, height=860, deviceScaleFactor=1, mobile=False)
    if mac:
        p.cmd("Emulation.setUserAgentOverride", platform="MacIntel", acceptLanguage="pt-BR",
              userAgent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)")
    app = CMD if mac else CTRL
    p.cmd("Page.navigate", url=f"http://127.0.0.1:{c.porta}/?token={TOKEN}")
    p.espera("document.readyState === 'complete' && typeof estado !== 'undefined' && !document.querySelector('#splash')")
    assert p.js("CO_MAC.eh") is mac
    tids = [d["tid"] for d in c.abas]
    p.espera(f"typeof irParaTerminal === 'function' || estado.terminais.size >= {len(tids)}")
    p.espera(f"estado.terminais.has({tids[0]!r})")
    p.js(f"ativarAba({tids[0]!r})")
    p.espera(f"estado.abaAtiva === {tids[0]!r}")
    p.js("estado.terminais.get(estado.abaAtiva).term.focus()")
    p.espera("document.activeElement.classList.contains('xterm-helper-textarea')")
    proc = c.app.state.terminais.terminais[tids[0]].proc
    escritos = lambda: "".join(str(x) for x in proc.escrito)  # noqa: E731

    # com o foco no terminal, Ctrl+letra é do programa nos dois
    antes = p.js("estado.terminais.size")
    tecla(p, "k", CTRL)
    time.sleep(0.4)
    assert "\x0b" in escritos(), (nome, "Ctrl+K tem de chegar ao terminal", escritos())
    assert not p.js("!!document.querySelector('dialog[open]')")
    if mac:
        tecla(p, "v", CTRL)
        time.sleep(0.3)
        assert "\x16" in escritos(), "Ctrl+V é do programa no Mac"
        assert colar(p, "texto colado no mac")
        for _ in range(30):
            if "texto colado no mac" in escritos():
                break
            time.sleep(0.1)
        assert "texto colado no mac" in escritos(), escritos()
        assert colar(p, "tela.png", "tela.png"), "imagem copiada no Finder"
        for _ in range(40):
            if "tela" in escritos().split("texto colado no mac")[1]:
                break
            time.sleep(0.1)
        assert "tela" in escritos().split("texto colado no mac")[1], escritos()
        assert colar(p, "a\tb", "image.png") and not time.sleep(0.4) and "a\tb" in escritos(), "planilha: o texto vence a imagem"
    else:
        assert not colar(p, "x") or "x" in escritos(), "no Windows o evento segue com o xterm"
    p.js("fecharMenuContexto(false)")
    assert p.js("estado.terminais.size") <= antes

    # busca nas conversas, pelo atalho do sistema e não pelo do outro
    p.espera(f"estado.terminais.has({tids[1]!r})")
    p.js(f"ativarAba({tids[1]!r})")
    tecla(p, "f", (CTRL if mac else CMD) | SHIFT)
    time.sleep(0.3)
    assert not p.js("!!document.querySelector('dialog[open]')"), (nome, "a tecla do outro sistema não pode abrir nada", p.js("document.querySelector('dialog[open]').id"))
    tecla(p, "f", app | SHIFT)
    p.espera("document.querySelector('dialog[open]')")
    p.foto("busca")
    if mac:
        assert not p.js("(() => { const e = new KeyboardEvent('keydown', { key: 'w', metaKey: true, cancelable: true, bubbles: true });"
                        " document.body.dispatchEvent(e); return !e.defaultPrevented; })()"), "com um diálogo aberto, o Cmd+W não sobra para o pywebview"
    p.js("document.querySelectorAll('dialog[open]').forEach((d) => d.close())")

    # Ctrl+Tab nos dois; Início por Alt+0 ou Ctrl+Option+0
    aqui = p.js("estado.abaAtiva")
    tecla(p, "Tab", CTRL)
    p.espera(f"estado.abaAtiva !== {aqui!r}")
    p.js(f"ativarAba({tids[0]!r}); document.activeElement.blur()")  # o Ctrl+Tab pode ter dado a volta no Início
    if mac:
        tecla(p, "0", ALT)
        time.sleep(0.2)
        assert p.js("estado.abaAtiva") != "painel", "Option+0 escreve um caractere no Mac"
    tecla(p, "0", CTRL | ALT if mac else ALT)
    p.espera("estado.abaAtiva === 'painel' && estado.vista === 'geral'")

    # rótulos à vista
    kbds = p.js("[...document.querySelectorAll('kbd')].filter((n) => !n.closest('.so-windows')).map((n) => n.textContent)")
    if mac:
        ruins = [k for k in kbds if k.startswith("Ctrl") and k not in ("Ctrl C", "Ctrl Tab", "Ctrl Shift Tab", "Ctrl Espaço", "Ctrl Option 1", "Ctrl Option 0")]
        assert not ruins and "Cmd K" in kbds, (ruins, kbds)
        sobra = p.js("[...document.querySelectorAll('[title],[aria-label],[placeholder]')].flatMap((n) => [n.title, n.ariaLabel, n.placeholder])"
                     ".filter((s) => s && /Ctrl\\+(?!C\\b|Tab|Espaço|Option)|Alt\\+|Explorer|PowerShell|[A-Z]:\\\\/.test(s))")
        sobra = [s for s in sobra if str(c.pasta) not in s]  # os caminhos dos Projetos de teste vêm deste PC
        assert not sobra, sobra
    else:
        assert "Ctrl K" in kbds and not [k for k in kbds if "Cmd" in k or "Option" in k], kbds
    p.js("(document.querySelector('#dlg-atalhos') || { showModal() {} }).showModal()")
    p.foto("atalhos")
    print(f"ok   {nome}: {len(kbds)} teclas à vista", flush=True)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    capturas = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="cais-mac-capturas-"))
    capturas.mkdir(parents=True, exist_ok=True)
    pasta = Path(tempfile.mkdtemp(prefix="cais-navegador-"))
    c = Cenario(pasta)
    nav = Navegador(pasta, capturas)
    rc = 0
    try:
        for mac in (True, False):
            try:
                roteiro(c, nav, mac)
            except AssertionError as e:
                rc = 1
                import traceback
                traceback.print_exc(limit=-3)
                print("RUIM", e)
    finally:
        nav.fechar()
        c.app.state.pendentes.soltar_todos("fim")
        c.servidor.should_exit = True
        time.sleep(0.5)
        c.app.state.store.close()
        shutil.rmtree(pasta, ignore_errors=True)
    for e in nav.erros:
        print("console:", e)
    print("falhou" if rc else "passou", "| erros no console:", len(nav.erros), "| capturas em", capturas)
    return rc or (1 if nav.erros else 0)


if __name__ == "__main__":
    sys.exit(main())
