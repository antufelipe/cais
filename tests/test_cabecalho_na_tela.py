"""O cabeçalho da aba, a fila, o Distribuir, a lista "Para" e os cartões da Torre medidos num navegador de verdade, pelo teclado. Dados fictícios.

Sem Chrome nem Edge, ou se ele não abrir nesta máquina, é pulado."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.fakes import TOKEN, a, u

try:
    from tests import navegador_mac as nm
except ImportError:  # sem o websockets
    nm = None

LISTA = "Dá para dividir:\n\n1. Login: corrigir a mensagem\n2. Busca: achar sem acento\n3. Textos: revisar a ajuda\n4. Ícones: trocar o do carrinho"
TECLAS = {"Enter": 13, " ": 32, "Escape": 27, "Tab": 9, "ArrowDown": 40, "ArrowUp": 38, "Home": 36, "End": 35}


@unittest.skipUnless(nm and any(c and Path(c).exists() for c in nm.CHROMES), "sem Chrome nem Edge")
class CabecalhoNaTelaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pasta = Path(tempfile.mkdtemp(prefix="cais-tela-"))
        cls.addClassCleanup(cls.apagar_pasta)
        amb = mock.patch.dict(os.environ)
        amb.start()
        cls.addClassCleanup(amb.stop)
        try:
            cls.nav = nm.Navegador(cls.pasta, cls.pasta)
        except Exception as e:  # noqa: BLE001
            raise unittest.SkipTest(f"o navegador não abriu: {e}") from e
        cls.addClassCleanup(cls.nav.fechar)
        cls.c = nm.Cenario(cls.pasta)
        cls.addClassCleanup(cls.parar_servidor)
        cls.plano = cls.c.aba("Loja Aurora", "Plano da semana", [u("divida", uuid="p1"), a(LISTA, uuid="p2")])
        cls.p = p = nm.Pagina(cls.nav, "tela", {}, width=1440, height=900, deviceScaleFactor=1, mobile=False)
        # a tela em português em qualquer máquina: os testes acham os botões pelo texto. Sem isto valeria o idioma do navegador. No
        # servidor, como quem escolhe em Preferências, e já no primeiro desenho: trocar de idioma com a tela aberta refaria os cartões
        cls.c.api("PUT", "/api/preferencias/idioma", {"idioma": "pt-BR"})
        p.cmd("Page.addScriptToEvaluateOnNewDocument", source="if (location.protocol === 'http:') localStorage.setItem('co-idioma', 'pt-BR');")
        p.cmd("Emulation.setFocusEmulationEnabled", enabled=True)
        p.cmd("Page.navigate", url=f"http://127.0.0.1:{cls.c.porta}/?token={TOKEN}")
        p.espera("document.readyState === 'complete' && typeof estado !== 'undefined' && !document.querySelector('#splash')")
        p.espera("idiomas.iniciado && CO_I18N.idioma === 'pt-BR'")
        p.espera(f"estado.terminais.has({cls.plano['tid']!r})", 20)
        p.js(f"ativarAba({cls.plano['tid']!r})")
        p.espera("document.activeElement === estado.terminais.get(estado.abaAtiva).term.textarea")  # a aba ativada leva o foco um instante depois
        p.js("window.T = () => estado.terminais.get(estado.abaAtiva); window.topo = (c) => T().passe.querySelector(c); "
             "window.quadros = async (n = 3) => { while (n--) await new Promise((r) => requestAnimationFrame(r)); }; 0")

    @classmethod
    def parar_servidor(cls):
        cls.c.servidor.should_exit = True

    @classmethod
    def apagar_pasta(cls):
        for _ in range(20):  # o navegador e o banco levam um instante para soltar os arquivos
            if c := getattr(cls, "c", None):
                c.app.state.store.close()
            shutil.rmtree(cls.pasta, True)
            if not cls.pasta.exists():
                return
            time.sleep(0.5)

    def setUp(self):
        p = self.p
        p.cmd("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)
        # o clique: quem chega a outro lugar da tela chega por ele ou por uma tecla, e as do teste anterior já não contam
        p.js("document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true })); document.querySelectorAll('dialog[open]').forEach((d) => d.close()); Torre.fechar(); document.querySelectorAll('.toast').forEach((x) => x.remove()); Compositor.fecharFila(); if (Chat.ligado(T())) Chat.alternar(T()); 0")
        self.c.app.state.fila._exec("DELETE FROM fila_mensagens")
        p.js("Torre._tw.rascunhos.clear(); sincronizarTerminais()")
        self.assertEqual(p.js("CO_I18N.idioma"), "pt-BR", "o teste anterior deixou a tela em outro idioma")
        p.espera("topo('.ps-dist') && !topo('.ps-fila')", 20)

    def fila(self) -> list[dict]:
        r = self.c.api("GET", f"/api/terminais/{self.plano['tid']}/fila")
        return r if isinstance(r, list) else r.get("fila") or r.get("itens") or []

    def por_na_fila(self, *textos: str) -> None:
        for x in textos:
            self.c.api("POST", f"/api/terminais/{self.plano['tid']}/fila", {"texto": x})
        self.p.js("sincronizarTerminais()")
        self.p.espera("topo('.ps-fila')")

    def tecla(self, k: str, desce: bool = True, sobe: bool = True, repete: bool = False) -> None:
        extra = {"text": "\r"} if k == "Enter" else {"text": " "} if k == " " else {}
        codigo = {" ": "Space"}.get(k, k)
        if desce:
            self.p.cmd("Input.dispatchKeyEvent", type="keyDown" if extra else "rawKeyDown", key=k, code=codigo, windowsVirtualKeyCode=TECLAS[k], autoRepeat=repete, **extra)
        if sobe:
            self.p.cmd("Input.dispatchKeyEvent", type="keyUp", key=k, code=codigo, windowsVirtualKeyCode=TECLAS[k])

    def ligar_chat(self) -> None:
        """Com o Chat na tela e o foco já na caixa: ele chega um quadro depois, e tiraria o que o teste focasse antes."""
        self.p.js("Compositor.montar(T()); Chat.alternar(T()); 0")
        self.p.espera("T().cmp.destino.offsetWidth && document.activeElement === T().cmp.texto")
        self.p.js("quadros(4)")

    def test_o_estado_da_aba_aparece_inteiro_em_qualquer_largura(self):
        self.por_na_fila("Revise a página.", "Depois, as notas.")
        ruins = self.p.js("""(async () => {
          const ruins = [], real = codigoPartida, t = T(), p = t.passe, botao = Distribuir.botaoDoTopo, pintar = pintarPasse;
          pintarPasse = () => {}; // a sincronização não refaz o cabeçalho no meio da medida
          codigoPartida = (x) => (x === t ? "aguarda" : real(x));
          // o andamento mais longo, com o triângulo de aviso
          Distribuir.botaoDoTopo = (x) => { const n = botao(x); if (n && x === t) { n.querySelectorAll(".ps-dist-n, .ps-dist-c, .ps-dist-aviso").forEach((y) => y.remove()); n.title += "\\n3/7";
            n.append(icone("alert", "ic ps-dist-aviso"), el("span", { class: "ps-dist-n" }, "3 entregues · 1 na fila · 1 falhou · 2 faltam"), el("span", { class: "ps-dist-c" }, "3/7")); } return n; };
          // em grade a aba costuma estar num canal do túnel: o selo dele divide o mesmo canhoto
          const canal = { id: 901, nome: "Grupo 1", n_membros: 6, pausado: false };
          for (const [idioma, tunel] of [["pt-BR", true], ["pt-BR", false], ["en", true], ["en", false]]) {
            CO_I18N.definir(idioma); await quadros();
            for (const w of [300, 314, 320, 343, 360, 367, 380, 400, 440, 480, 520, 560, 600, 660, 720, 760, 820, 880, 940, 980, 1000]) {
              t.host.style.cssText = `width:${w}px;right:auto`;
              t.info.tunel_canais = tunel ? [canal] : [];
              p.dataset.sig = ""; pintar(t);
              await quadros(2); await new Promise((r) => setTimeout(r)); // com o quadro já pintado
              const segs = p.querySelector(".ps-segs").getBoundingClientRect(), cod = p.querySelector(".ps-status").firstElementChild, r = cod.getBoundingClientRect();
              const ve = (x) => cod.contains(document.elementFromPoint(x, r.top + r.height / 2));
              const visivel = Math.min(r.right, segs.right) - Math.max(r.left, segs.left);
              if (visivel < r.width - .5 || r.width < 70 || !ve(r.left + 2) || !ve(r.right - 2)) ruins.push([idioma, tunel, w, "estado", Math.round(visivel), Math.round(r.width)]);
              for (const s of p.querySelectorAll(".ps-seg:not(.ps-status)")) { const q = s.getBoundingClientRect(); if (q.width && q.right > segs.right + 1.5) ruins.push([idioma, tunel, w, "campo cortado", s.className]); }
              for (const c of [".ps-fila", ".ps-dist", ".ps-chat"]) { const n = p.querySelector(c), q = n.getBoundingClientRect(), ic = n.querySelector(".ic").getBoundingClientRect();
                if (q.right > p.getBoundingClientRect().right || ic.width < 12 || n.scrollWidth > n.clientWidth + 1) ruins.push([idioma, tunel, w, "botão", c]); }
              for (const c of [".ps-fila-n", ".ps-dist-c"]) if (c === ".ps-fila-n" || w < 980) if (!p.querySelector(c).getBoundingClientRect().width) ruins.push([idioma, tunel, w, "número", c]);
              if (!!p.querySelector(".tun-selo") !== tunel) ruins.push([idioma, tunel, w, "selo do túnel"]);
              if (!/2/.test(p.querySelector(".ps-fila").getAttribute("aria-label")) || !p.querySelector(".ps-dist").title) ruins.push([idioma, tunel, w, "nome acessível"]);
            }
          }
          // ERRO: os botões novos não empurram o "Dispensar" para fora num painel médio; no muito estreito ele sai inteiro
          codigoPartida = (x) => (x === t ? "erro" : real(x)); CO_I18N.definir("pt-BR"); await quadros();
          for (const w of [300, 343, 440, 500, 600, 700, 900]) {
            t.host.style.cssText = `width:${w}px;right:auto`; t.info.tunel_canais = []; p.dataset.sig = ""; pintar(t);
            await quadros(2); await new Promise((r) => setTimeout(r));
            const segs = p.querySelector(".ps-segs").getBoundingClientRect(), r = p.querySelector(".ps-status").firstElementChild.getBoundingClientRect(), d = p.querySelector(".ps-dispensar").getBoundingClientRect();
            if (r.right > segs.right || (d.width && d.right > segs.right + 1) || (w >= 500 && !d.width)) ruins.push(["erro", w, Math.round(d.width), Math.round(segs.width)]);
          }
          codigoPartida = real; pintarPasse = pintar; t.info.tunel_canais = []; Distribuir.botaoDoTopo = botao; t.host.style.cssText = ""; CO_I18N.definir("pt-BR"); return JSON.stringify(ruins); })()""")
        self.assertEqual(ruins, "[]")

    def test_depois_de_enviar_o_foco_volta_ao_distribuir(self):
        p = self.p
        p.js("topo('.ps-dist').focus()")
        self.tecla("Enter")
        p.espera("document.querySelector('#dlg-distribuir[open] .dt-linha select')")
        p.js("(() => { const s = [...document.querySelectorAll('.dt-linha select')].at(-1), o = [...s.options].find((x) => x.value && !x.disabled); s.value = o.value; s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        p.espera("[...document.querySelectorAll('#dlg-distribuir button.primario')].some((b) => !b.disabled && b.offsetWidth)")
        p.js("[...document.querySelectorAll('#dlg-distribuir button.primario')].find((b) => !b.disabled && b.offsetWidth).focus()")
        self.tecla("Enter")
        p.espera("topo('.ps-dist .ps-dist-n') || /Fechar/.test(document.activeElement.textContent)")
        time.sleep(0.5)
        self.tecla("Escape")
        p.espera("!document.querySelector('#dlg-distribuir[open]')")
        p.espera("document.activeElement === topo('.ps-dist')", 3)
        p.js("(async () => { for (let i = 0; i < 3; i++) { T().passe.dataset.sig = ''; pintarPasse(T()); await quadros(); } })()")
        self.assertTrue(p.js("document.activeElement === topo('.ps-dist')"), "o cabeçalho refeito não leva o foco embora")
        p.js("T().term.focus(); T().passe.dataset.sig = ''; pintarPasse(T())")
        self.assertTrue(p.js("document.activeElement.classList.contains('xterm-helper-textarea')"), "quem já está em outro lugar fica lá")

    def test_o_painel_da_fila_acompanha_o_botao(self):
        p = self.p
        p.cmd("Emulation.setDeviceMetricsOverride", width=320, height=900, deviceScaleFactor=1, mobile=False)
        self.por_na_fila("Revise a página.")
        p.js("topo('.ps-fila').focus()")
        self.tecla("Enter")
        p.espera("document.querySelector('.fila-pop')")
        self.assertEqual(p.js("topo('.ps-fila').getAttribute('aria-expanded')"), "true")
        p.cmd("Emulation.setDeviceMetricsOverride", width=1440, height=900, deviceScaleFactor=1, mobile=False)
        p.js("quadros(20)")
        time.sleep(0.4)
        d = p.js("(() => { const a = document.querySelector('.fila-pop').getBoundingClientRect(), b = topo('.ps-fila').getBoundingClientRect(); return [a.left, a.right, a.top, b.left, b.right, b.bottom, innerWidth]; })()")
        self.assertLessEqual(d[1], d[6] - 7, d)
        self.assertTrue(abs(d[0] - d[3]) < 2 or abs(d[1] - d[4]) < 2, f"alinhado ao botão por um dos lados: {d}")
        self.assertLess(abs(d[2] - d[5]), 10, d)
        self.tecla("Escape")
        self.assertEqual(p.js("[topo('.ps-fila').getAttribute('aria-expanded'), document.activeElement === topo('.ps-fila')]"), ["false", True])

    def test_a_lista_para_inteira_pelo_teclado(self):
        p = self.p
        self.ligar_chat()
        foco = lambda: p.js("document.activeElement.type === 'checkbox' ? 'aba' : document.activeElement.textContent.trim().slice(0, 24)")  # noqa: E731
        aberta = "!T().cmp.pop.hidden"
        p.js("T().cmp.destino.focus()")
        self.tecla("Enter")
        p.espera(aberta)
        self.assertIn("Esta aba", foco(), "o foco entra na lista")
        n = p.js("T().cmp.pop.querySelectorAll('input').length")
        self.assertGreaterEqual(n, 3)
        for _ in range(3):
            self.tecla("ArrowDown")
        self.assertEqual(foco(), "aba")
        self.tecla(" ")
        self.tecla("ArrowUp")
        self.tecla("Enter")
        self.assertEqual(p.js("T().cmp.pop.querySelectorAll('input:checked').length"), 3, "a própria aba, que já vinha marcada, e as duas")
        self.tecla("End")
        self.tecla("ArrowDown")
        self.assertIn("marcadas", foco())
        self.tecla("ArrowDown")
        self.assertIn("Esta aba", foco(), "dá a volta")
        self.tecla("Tab")
        self.assertIn("marcadas", foco())
        self.tecla("Enter")
        p.espera("T().cmp.pop.hidden")
        self.assertEqual(p.js("[T().cmp.destinoTids.length, document.activeElement === T().cmp.texto]"), [3, True])
        # no estreito o texto do botão sai e o número de destinos fica
        p.js("(async () => { T().host.style.cssText = 'width:360px;right:auto'; await quadros(); })()")
        self.assertEqual(p.js("[...T().cmp.destino.children].filter((x) => x.getBoundingClientRect().width && !x.matches('.ic, svg')).map((x) => x.textContent).join()"), "3")
        p.js("T().host.style.cssText = ''")
        # Esc fecha de qualquer ponto e devolve ao botão: da lista, do botão de usar e da barra
        for onde in ("0", "T().cmp.pop.querySelector('.cmp-pop-rodape button').focus()", "T().cmp.raiz.querySelector('[data-pop=snippets]').focus()"):
            p.js("T().cmp.destino.focus()")
            self.tecla("Enter")
            p.espera(aberta)
            p.js(onde)
            self.tecla("Escape")
            self.assertEqual(p.js("[T().cmp.pop.hidden, document.activeElement === T().cmp.destino]"), [True, True], onde)
        # o foco que sai da caixa fecha a lista
        self.tecla("Enter")
        p.espera(aberta)
        p.js("topo('.ps-chat').focus()")
        p.espera("T().cmp.pop.hidden", 3)

    def cartao(self, d: dict, **campos) -> int:
        chave = self.c.app.state.chave_da_aba(d["tid"])
        self.c.api("POST", "/api/torre/eu/assunto", campos, **{"X-CO-Token": chave, "X-CO-Tid": d["tid"]})
        aid = next(x["id"] for x in self.c.api("GET", "/api/torre")["assuntos"] if x["titulo"] == campos["titulo"])
        self.addCleanup(self.c.api, "DELETE", f"/api/assuntos/{aid}")
        return aid

    def reter(self, tid: str) -> None:
        self.c.app.state.fila._exec("UPDATE fila_mensagens SET situacao = 'retida', motivo = 'sem_confirmacao' WHERE tid = ?", (tid,))
        self.p.js("(async () => { await sincronizarTerminais(); Torre.atualizar(); })()")

    def abrir_torre(self) -> None:
        self.p.js("Torre.abrir(); window.Cartao = (c) => [...document.querySelectorAll('#torre-sala ' + c)].at(-1); 0")

    def botao_do_cartao(self, seletor: str, rotulo: str) -> None:
        self.p.js(f"(() => {{ const b = [...Cartao({seletor!r}).querySelectorAll('button')].find((x) => x.textContent.trim() === {rotulo!r}); b.focus(); b.click(); }})()")

    def test_tirar_no_cartao_devolve_o_texto_ao_campo(self):
        p, d = self.p, self.plano
        aid = self.cartao(d, assunto="cor", titulo="Cor do botão", pergunta="Qual cor?", opcoes=["Azul", "Verde"])
        self.abrir_torre()
        campo = f"#torre-sala textarea[data-chave=a{aid}]"
        p.espera(f"document.querySelector('{campo}')")
        self.botao_do_cartao(f".tw-acao:has(textarea[data-chave=a{aid}])", "Azul")
        p.espera("Cartao('.tw-enviada')")
        # não chegou: a linha da fila no lugar do campo e das opções, que poriam uma cópia
        self.reter(d["tid"])
        p.espera("Cartao('.tw-retida')")
        self.assertEqual(p.js(f"[!!document.querySelector('{campo}'), [...Cartao('.tw-acao:has(.tw-retida)').querySelectorAll('button')].some((b) => b.textContent === 'Azul'), /ainda está na fila/.test(Cartao('.tw-acao:has(.tw-retida)').textContent)]"), [False, False, True])
        self.botao_do_cartao(".tw-retida", "Tirar")
        p.espera(f"document.activeElement === document.querySelector('{campo}')")
        self.assertEqual(p.js(f"document.querySelector('{campo}').value"), "Azul")
        self.assertEqual(self.fila(), [])
        self.assertFalse(p.js("[...document.querySelectorAll('.toast')].some((x) => /tirada da fila/.test(x.textContent))"), "o texto está no campo: não há o que desfazer")
        # Tirar também em "Resposta enviada", com o campo já escrito: os dois textos ficam
        self.tecla("Enter")
        p.espera("Cartao('.tw-enviada')")
        p.js(f"Torre._tw.rascunhos.set('a{aid}', 'ou o cinza')")
        self.botao_do_cartao(".tw-enviada", "Tirar")
        p.espera(f"document.activeElement === document.querySelector('{campo}')")
        self.assertEqual(p.js(f"document.querySelector('{campo}').value"), "Azul\nou o cinza")
        p.js(f"Torre._tw.rascunhos.delete('a{aid}')")

    def test_so_sai_do_campo_o_que_foi_mandado(self):
        p, d = self.p, self.plano
        aid = self.cartao(d, assunto="cor", titulo="Cor do botão", pergunta="Qual cor?", opcoes=["Azul", "Verde"])
        self.abrir_torre()
        campo = f"#torre-sala textarea[data-chave=a{aid}]"
        # uma opção clicada com outro texto no campo: ele não foi mandado, então não some
        p.espera(f"document.querySelector('{campo}')")
        p.js(f"{{ const c = document.querySelector('{campo}'); c.value = 'ou o cinza'; c.dispatchEvent(new Event('input')); }} 0")
        self.botao_do_cartao(f".tw-acao:has(textarea[data-chave=a{aid}])", "Azul")
        p.espera("Cartao('.tw-enviada')")
        self.botao_do_cartao(".tw-enviada", "Tirar")
        p.espera(f"document.activeElement === document.querySelector('{campo}')")
        self.assertEqual(p.js(f"document.querySelector('{campo}').value"), "Azul\nou o cinza")
        # Tirar com o envio ainda terminando (a sincronização dele demora): o devolvido fica
        p.js("""window.Fim = 0; window.Sinc = sincronizarTerminais; const api0 = api; let lento = 0;
          api = async (m, r, c) => { const x = await api0(m, r, c); if (/responder$/.test(r)) lento = 1; return x; };
          sincronizarTerminais = async () => { if (!lento) return Sinc(); lento = 0; await Sinc(); Torre.atualizar(); await new Promise((r) => setTimeout(r, 1500)); await Sinc(); Fim = 1; };
          window.Voltar = () => { api = api0; sincronizarTerminais = Sinc; }; 0""")
        try:
            self.tecla("Enter")
            p.espera("Cartao('.tw-enviada')")
            self.botao_do_cartao(".tw-enviada", "Tirar")
            p.espera(f"document.querySelector('{campo}')?.value === 'Azul\\nou o cinza'")
            self.assertFalse(p.js("!!Fim"), "o envio ainda não tinha terminado")
            p.espera("Fim")
            p.js("quadros(4)")
            self.assertEqual(p.js(f"[document.querySelector('{campo}').value, Torre._tw.rascunhos.get('a{aid}')]"), ["Azul\nou o cinza"] * 2)
        finally:
            p.js("Voltar(); 0")
            p.js(f"Torre._tw.rascunhos.delete('a{aid}')")

    def test_tirar_com_o_campo_ja_escrito_nao_perde_nenhum(self):
        p, d = self.p, self.c.abas[0]
        self.c.hook(d, "UserPromptSubmit", prompt="veja o frete")
        self.c.hook(d, "Stop", last_assistant_message="Pronto.")
        self.c.api("POST", f"/api/terminais/{d['tid']}/fila", {"texto": "x" * 900 + "\nfim"})
        self.abrir_torre()
        self.reter(d["tid"])
        campo = f"#torre-sala textarea[data-chave=t{d['tid']}]"
        p.espera(f"document.querySelector('{campo}') && Cartao('.tw-retida')")
        p.js(f"(() => {{ const c = document.querySelector('{campo}'); c.value = 'já escrito'; c.dispatchEvent(new Event('input')); }})()")
        self.botao_do_cartao(".tw-retida", "Tirar")
        p.espera(f"document.activeElement === document.querySelector('{campo}')")
        self.assertEqual(p.js(f"document.querySelector('{campo}').value"), "x" * 900 + "\nfim\njá escrito")

    def test_tirar_no_painel_lateral_tambem_devolve(self):
        p, d = self.p, self.plano
        aid = self.cartao(d, assunto="borda", titulo="Borda do cartão", pergunta="Qual borda?", opcoes=["Fina"])
        self.addCleanup(p.js, "fecharBordo(); 0")
        p.js("mostrarBordo('torre'); TorrePainel.atualizar(); 0")
        campo = f"document.querySelector('#torre-vista textarea[data-chave=a{aid}]')"
        p.espera(f"{campo}?.offsetWidth")
        p.js("[...document.querySelectorAll('#torre-vista button')].find((b) => b.textContent === 'Fina').click()")
        p.espera("document.querySelector('#torre-vista .tw-enviada-txt')")
        self.reter(d["tid"])
        p.js("TorrePainel.atualizar(); 0")
        p.espera("document.querySelector('#torre-vista .tw-retida')")
        self.assertFalse(p.js(f"!!{campo}?.offsetWidth"), "sem campo enquanto a resposta está na fila")
        p.js("(() => { const b = [...document.querySelectorAll('#torre-vista .tw-retida button')].find((x) => x.textContent === 'Tirar'); b.focus(); b.click(); })()")
        p.espera(f"document.activeElement === {campo}")
        self.assertEqual(p.js(f"{campo}.value"), "Fina")

    def test_desfazer_o_tirar_pelo_teclado(self):
        p = self.p
        tirar = lambda raiz: p.js(f"[...document.querySelectorAll('{raiz} .cmp-fila-ac.perigo')].at(-1).focus()")  # noqa: E731
        no_desfazer = "document.activeElement.matches('.toast-acao')"
        self.por_na_fila("primeira", "segunda")
        ids = [m["id"] for m in self.fila()]
        p.js("topo('.ps-fila').focus()")
        self.tecla("Enter")
        p.espera("document.querySelector('.fila-pop')")
        # ainda há o que ver no painel: o foco fica nele, e Ctrl+Z desfaz dali
        self.atrasar("POST", "voltar$", ms=0)
        tirar(".fila-pop")
        self.tecla("Enter")
        p.espera("T().info.fila.length === 1 && document.querySelector('.fila-pop').contains(document.activeElement)")
        for tipo in ("rawKeyDown", "keyUp"):
            p.cmd("Input.dispatchKeyEvent", type=tipo, key="z", code="KeyZ", modifiers=2, windowsVirtualKeyCode=90)
        p.espera("T().info.fila.length === 2 && Fim && !sincEmVoo")  # o Desfazer terminou: o foco dele não chega no meio do próximo Tirar
        p.js("api = api0; 0")
        self.assertEqual([m["id"] for m in self.fila()], ids)
        # a última: o painel fecha, e o foco vai para o Desfazer
        for n in (1, 0):
            tirar(".fila-pop")
            self.tecla("Enter")
            p.espera(f"(T().info.fila || []).length === {n}")
        p.espera(no_desfazer)
        time.sleep(0.6)  # antes disso o Enter ainda seria o que sobrou do Tirar
        self.tecla("Enter")
        p.espera("T().info.fila.length === 1 && document.activeElement === topo('.ps-fila')")
        time.sleep(0.6)
        # acima da caixa do Chat: Esc deixa como está e volta a quem escreve
        self.ligar_chat()
        p.espera("document.querySelector('.cmp-fila .cmp-fila-ac.perigo')?.offsetWidth")
        tirar(".cmp-fila")
        self.tecla("Enter")
        p.espera(no_desfazer)
        self.tecla("Escape")
        p.espera("document.activeElement === T().cmp.texto")
        self.assertEqual(self.fila(), [])

    # ---- o servidor demora, e a pessoa já foi para outro campo: o foco é dela -------------------------
    def atrasar(self, metodo: str, rota: str, recusa: bool = False, ms: int = 2000, antes: int = 0) -> None:
        """A resposta dessa rota chega 2 s depois (`recusa`: com erro; `antes`: a parte da demora em que o servidor ainda não fez nada). `Idas` conta os pedidos, e `Fim` as respostas que já chegaram à tela."""
        self.p.js(f"""{{ window.api0 ||= api; window.Fim = window.Idas = 0; const vez = window.Vez = (window.Vez || 0) + 1; api = async (m, r, c) => {{ const alvo = m === {metodo!r} && /{rota}/.test(r); if (alvo) {{ Idas++; if ({antes}) await new Promise((ok) => setTimeout(ok, {antes})); }}
          const x = alvo && {str(recusa).lower()} ? null : await api0(m, r, c);
          if (alvo) {{ await new Promise((ok) => setTimeout(ok, {ms - antes})); setTimeout(() => {{ if (vez === Vez) Fim++; }}, 60); if (!x) throw new Error("recusado"); }} return x; }}; }} 0""")

    def caso(self, **nome):
        """Um caso com a tela limpa antes, e os cartões dele apagados depois, tenha passado ou não."""
        @contextlib.contextmanager
        def dentro():
            with self.subTest(**nome):
                self.setUp()
                n = len(self._cleanups)
                try:
                    yield
                finally:
                    self.p.js("window.api0 && (api = api0); if (T().cmp) T().cmp.texto.value = ''; fecharBordo(); 0")
                    while len(self._cleanups) > n:
                        f, a, k = self._cleanups.pop()
                        f(*a, **k)
        return dentro()

    def escrever_em(self, campo: str, espera: str = "Fim") -> None:
        """Clica no campo, digita antes e depois de a resposta chegar, e confere que tudo entrou nele."""
        p = self.p
        # o cartão que saiu muda os outros de lugar: o clique espera o campo parar e, se ele andou nesse instante, tenta de novo
        for _ in range(4):
            x, y = p.js(f"""(async () => {{ for (let i = 0, antes = ""; i < 20; i++) {{ await new Promise((ok) => setTimeout(ok, 50)); const e = {campo};
          e.scrollIntoView({{ block: "nearest" }}); const r = e.getBoundingClientRect(), p = [r.x + r.width / 2, r.y + r.height / 2];
          if (String(p) === antes && document.elementFromPoint(...p) === e) return p; antes = String(p); }} return [0, 0]; }})()""")
            p.js("window.Clicado = null; addEventListener('pointerdown', (e) => { Clicado = e.target; }, { capture: true, once: true }); 0")
            for tipo in ("mousePressed", "mouseReleased"):
                p.cmd("Input.dispatchMouseEvent", type=tipo, x=x, y=y, button="left", clickCount=1)
            if p.js(f"Clicado === {campo}"):
                break  # acertou: se o foco não está nele, alguém o tirou
        self.assertTrue(p.js(f"document.activeElement === {campo}"), "o clique pôs o foco no campo")
        p.cmd("Input.insertText", text="para ")
        self.assertFalse(p.js(f"!!({espera})"), "a resposta ainda não tinha chegado")
        p.espera(espera)
        p.js("quadros(6)")
        # antes de digitar: o texto inserido com o foco num seletor volta sozinho ao último campo, e esconderia o roubo
        self.assertTrue(p.js(f"document.activeElement === {campo}"), "a resposta tirou o foco do campo")
        p.cmd("Input.insertText", text="cá")
        self.assertEqual(p.js(f"[document.activeElement === {campo}, {campo}.value]"), [True, "para cá"])

    def ir_ao_terminal(self) -> None:
        """O mesmo, com a pessoa clicando no terminal."""
        p = self.p
        x, y = p.js("(() => { const r = T().term.element.getBoundingClientRect(); return [r.x + 40, r.bottom - 40]; })()")
        for tipo in ("mousePressed", "mouseReleased"):
            p.cmd("Input.dispatchMouseEvent", type=tipo, x=x, y=y, button="left", clickCount=1)
        self.assertEqual(p.js("[!!Fim, document.activeElement === T().term.textarea]"), [False, True])
        p.espera("Fim")
        time.sleep(0.3)
        self.assertTrue(p.js("document.activeElement === T().term.textarea"), "quem clicou no terminal digita nele")

    def duas_perguntas(self, raiz: str) -> tuple[int, str, str]:
        """Dois cartões, A respondido por uma opção e à espera na fila. Devolve os campos de A e de B."""
        p, d = self.p, self.plano
        ca = self.cartao(d, assunto="cor", titulo="Cor do botão", pergunta="Qual cor?", opcoes=["Azul", "Verde"])
        cb = self.cartao(d, assunto="letra", titulo="Letra do título", pergunta="Qual letra?", opcoes=["Fina"])
        if raiz == "#torre-vista":
            p.js("mostrarBordo('torre'); TorrePainel.atualizar(); 0")
        else:
            self.abrir_torre()
        ta, tb = (f"document.querySelector('{raiz} textarea[data-chave=a{x}]')" for x in (ca, cb))
        p.espera(f"{ta}?.offsetWidth && {tb}?.offsetWidth")
        return ca, ta, tb

    def clicar(self, raiz: str, rotulo: str) -> None:
        self.p.js(f"(() => {{ const b = [...document.querySelectorAll('{raiz} button')].find((x) => x.offsetWidth && x.textContent.trim() === {rotulo!r}); b.focus(); b.click(); }})()")

    def test_tirar_nao_tira_o_foco_de_quem_ja_foi_para_outro_campo(self):
        p = self.p
        for raiz in ("#torre-sala", "#torre-vista"):
            tirar = f"[...document.querySelectorAll('{raiz} button')].some((x) => x.offsetWidth && x.textContent === 'Tirar')"
            for rota in (("GET", "terminais$"), ("DELETE", "fila")):  # a lista atrasada, e o próprio Tirar atrasado
                for ficou in (False, True):
                    with self.caso(raiz=raiz, rota=rota, ficou=ficou):
                        _, ta, tb = self.duas_perguntas(raiz)
                        self.clicar(raiz, "Azul")
                        p.espera(tirar)
                        p.js("quadros(6)")
                        self.atrasar(*rota)
                        self.clicar(raiz, "Tirar")
                        if ficou:
                            p.espera(f"Fim && document.activeElement === {ta} && {ta}.value === 'Azul'")
                            continue
                        self.escrever_em(tb)
                        p.espera(f"{ta}?.value === 'Azul'")
                        time.sleep(1.1)  # o foco espera o campo por até 1 s
                        self.assertEqual(p.js(f"[document.activeElement === {tb}, {ta}.value, {tb}.value]"), [True, "Azul", "para cá"])

    # ---- a tecla repetida no painel da fila não cai no terminal, onde responderia a um pedido de permissão ----
    def no_painel(self, rotulo: str, *textos: str) -> None:
        """Abre o painel da fila com o foco nesse botão da primeira mensagem, e passa a contar o que o teclado manda ao terminal."""
        p = self.p
        self.por_na_fila(*(textos or ("Revise a página.",)))
        p.js("topo('.ps-fila').click(); window.Foi = ''; window.Conta?.dispose(); window.Conta = T().term.onData((d) => { Foi += d; }); 0")
        p.js(f"[...document.querySelectorAll('.fila-pop .cmp-fila-ac')].find((b) => b.textContent === {rotulo!r}).focus()")
        self.assertEqual(p.js("document.activeElement.textContent"), rotulo)

    def insistir(self, k: str, modo: str, espera: float) -> None:
        """Um toque, vários (0, 150 e 500 ms, e daí em diante) ou a tecla segurada, até bem depois de a resposta chegar."""
        fim = espera + 0.7
        if modo == "um":
            instantes = [0.0]
        else:
            instantes = [0.0, 0.15, 0.5] if modo == "vários" else [0.0, 0.25]
            while instantes[-1] < fim:
                instantes.append(instantes[-1] + (0.17 if modo == "vários" else 0.05))
        t0 = time.monotonic()
        for i, x in enumerate(instantes):
            time.sleep(max(0, t0 + x - time.monotonic()))
            self.tecla(k, sobe=modo != "segurada", repete=modo == "segurada" and i > 0)
        time.sleep(max(0, t0 + fim - time.monotonic()))
        if modo == "segurada":
            self.tecla(k, desce=False)
        self.p.js("quadros(3)")

    def agente_recebe_na_hora(self) -> None:
        """Sem agente de verdade ninguém confirma a mensagem enviada: aqui ela sai da fila assim que vai ao terminal."""
        fila = self.c.app.state.fila
        escrever = fila._escrever
        q = mock.patch.object(fila, "_escrever", lambda t, m: (escrever(t, m), fila._exec("DELETE FROM fila_mensagens WHERE id = ?", (m["id"],))))
        q.start()
        self.addCleanup(q.stop)

    def proc(self):
        return self.c.app.state.terminais.terminais[self.plano["tid"]].proc

    def repetir(self, rotulo: str, metodo: str, rota: str, confere, esperas: tuple = (0, 300, 700)) -> None:
        """Cada espera com cada jeito de insistir na tecla. Nada chega ao terminal, e o pedido sai uma vez só."""
        p = self.p
        for ms in esperas:
            for k, modo in (("Enter", "um"), ("Enter", "vários"), ("Enter", "segurada"), (" ", "vários"), (" ", "segurada")):
                with self.caso(botao=rotulo, ms=ms, tecla=k, modo=modo):
                    self.no_painel(rotulo)
                    self.atrasar(metodo, rota, ms=ms, antes=ms // 2)
                    antes = len(self.proc().escrito)
                    self.insistir(k, modo, ms / 1000)
                    p.espera("Fim && !topo('.ps-fila')")
                    self.assertEqual(p.js("Foi"), "", "nada do teclado chega ao terminal")
                    self.assertEqual(p.js("[Idas, [...document.querySelectorAll('.toast.erro, .toast.aviso')].map((x) => x.textContent)]"), [1, []])
                    confere(antes)

    def test_a_tecla_que_sobra_do_tirar_nao_vai_ao_terminal(self):
        p = self.p
        self.por_na_fila("x")
        p.js("window.Foi = ''; window.Conta?.dispose(); window.Conta = T().term.onData((d) => { Foi += d; }); T().term.focus()")
        self.tecla("Enter")
        self.tecla(" ")
        self.assertEqual(p.js("Foi"), "\r ", "a conta enxerga o que chega ao terminal")
        self.setUp()

        def confere(antes):
            self.assertEqual(self.proc().escrito[antes:], [])
            self.assertEqual(self.fila(), [], "o Desfazer não foi acionado sozinho")
            p.espera("document.activeElement.matches('.toast-acao')")
            time.sleep(0.6)
            self.tecla("Enter")  # agora é de propósito
            p.espera("T().info.fila?.length === 1 && document.activeElement === topo('.ps-fila')")  # acabou de desfazer
            self.assertEqual(p.js("Foi"), "")
        self.repetir("Tirar", "DELETE", "fila", confere)

    def test_a_tecla_que_sobra_do_enviar_ja_nao_vai_ao_terminal(self):
        p = self.p
        self.agente_recebe_na_hora()

        def confere(_):
            p.espera("document.activeElement === T().term.textarea")
            time.sleep(0.6)
            self.tecla("Enter")
            self.assertEqual(p.js("Foi"), "\r", "o terminal volta a receber a tecla")
        self.repetir("Enviar já", "POST", "agora", confere, (0, 300))

    def test_a_tecla_que_sobra_do_editar_nao_manda_o_texto(self):
        p = self.p
        confere = lambda _: p.espera("document.activeElement === T().cmp.texto && T().cmp.texto.value === 'Revise a página.'")  # noqa: E731
        self.repetir("Editar", "DELETE", "fila", confere, (0, 300))

    def test_quem_segue_digitando_depois_do_painel_nao_perde_tecla(self):
        p = self.p
        self.agente_recebe_na_hora()
        with self.caso(segue="terminal"):
            self.no_painel("Enviar já")
            self.tecla("Enter")
            p.espera("document.activeElement === T().term.textarea")
            p.cmd("Input.dispatchKeyEvent", type="keyDown", key="a", code="KeyA", text="a", windowsVirtualKeyCode=65)
            p.cmd("Input.dispatchKeyEvent", type="keyUp", key="a", code="KeyA", windowsVirtualKeyCode=65)
            self.tecla(" ")
            self.tecla("Enter")
            self.assertEqual(p.js("Foi"), "a \r")
        with self.caso(segue="Tab"):  # o botão para onde a pessoa foi some com o painel: o foco não pode sobrar no terminal
            self.no_painel("Tirar")
            self.atrasar("DELETE", "fila", ms=700, antes=600)
            self.tecla("Enter")
            self.tecla("Tab")
            p.espera("document.activeElement.matches('.toast-acao')")
            self.tecla("Enter")
            time.sleep(0.2)
            self.assertEqual([p.js("Foi"), self.fila()], ["", []])
        with self.caso(segue="a próxima mensagem"):  # a lista continua aberta: o Enter seguinte tira a outra
            self.no_painel("Tirar", "um", "dois")
            self.tecla("Enter")
            p.espera("T().info.fila.length === 1 && document.activeElement.matches('.fila-pop')")
            p.js("document.querySelector('.fila-pop .cmp-fila-ac.perigo').focus()")
            self.tecla("Enter")
            p.espera("document.activeElement.matches('.toast-acao')")
            self.assertEqual([p.js("Foi"), self.fila()], ["", []])
        with self.caso(segue="recusado"):  # saiu sozinha enquanto a pessoa a tirava: o foco volta ao terminal, sem a tecla
            self.no_painel("Tirar")
            self.c.app.state.fila._exec("DELETE FROM fila_mensagens")
            self.atrasar("DELETE", "fila", ms=300)
            self.insistir("Enter", "vários", 0.3)
            p.espera("document.activeElement === T().term.textarea")
            self.assertEqual(p.js("Foi"), "")

    def test_o_campo_do_cartao_nasce_com_a_altura_do_texto(self):
        """Uma linha só esconderia o rascunho, e o Enter mandaria junto o que a pessoa não está vendo."""
        p = self.p
        for raiz, largura in (("#torre-sala", 1440), ("#torre-sala", 360), ("#torre-vista", 1440)):
            for caso, antes, depois in (("opção", "Anotação minha: não publicar nada", "Azul\nAnotação minha: não publicar nada"), ("enter", "um\ndois\ntrês", "um\ndois\ntrês")):
                with self.caso(raiz=raiz, largura=largura, caso=caso):
                    p.cmd("Emulation.setDeviceMetricsOverride", width=largura, height=900, deviceScaleFactor=1, mobile=False)
                    _, ta, _ = self.duas_perguntas(raiz)
                    p.js(f"{ta}.focus()")
                    p.cmd("Input.insertText", text=antes)
                    self.clicar(raiz, "Azul") if caso == "opção" else self.tecla("Enter")
                    p.espera(f"[...document.querySelectorAll('{raiz} button')].some((x) => x.offsetWidth && x.textContent === 'Tirar')")
                    p.js("quadros(6)")
                    self.clicar(raiz, "Tirar")
                    p.espera(f"{ta}?.offsetWidth && document.activeElement === {ta}")
                    p.js("quadros(3)")
                    valor, visivel, conteudo, linha = p.js(f"[{ta}.value, {ta}.clientHeight, {ta}.scrollHeight, parseFloat(getComputedStyle({ta}).lineHeight)]")
                    self.assertEqual(valor, depois)
                    self.assertGreaterEqual(visivel, conteudo, "nada do texto fica escondido")
                    self.assertGreater(visivel, linha * len(depois.split("\n")))
        # o painel abriu com o rascunho já lá, e depois mudou de largura
        with self.caso(redesenho=True):
            _, ta, _ = self.duas_perguntas("#torre-vista")
            p.js(f"{ta}.focus()")
            p.cmd("Input.insertText", text="palavra " * 12)
            p.js("fecharBordo(); TorrePainel._pn.assuntos.clear(); mostrarBordo('torre'); TorrePainel.atualizar(); 0")
            p.espera(f"{ta}?.offsetWidth")
            p.js("quadros(3)")
            self.assertTrue(p.js(f"{ta}.clientHeight >= {ta}.scrollHeight && {ta}.clientHeight > 40"))

    def test_o_aviso_de_tirada_mostra_qual_mensagem(self):
        p = self.p
        textos = ["Revise o texto da página inicial e confira os preços do plano anual", "Revise o texto da página inicial e confira os preços do plano mensal " + "x" * 400]
        for largura in (1440, 360):
            with self.caso(largura=largura):
                p.cmd("Emulation.setDeviceMetricsOverride", width=largura, height=900, deviceScaleFactor=1, mobile=False)
                self.por_na_fila(*textos)
                p.js("topo('.ps-fila').click()")
                for n in (1, 0):
                    p.js("document.querySelector('.fila-pop .cmp-fila-ac.perigo').click()")
                    p.espera(f"(T().info.fila || []).length === {n}")
                p.js("quadros(20)")
                avisos = p.js("""[...document.querySelectorAll('.toast')].map((t) => { const s = t.querySelector('.toast-sub'), r = s.getBoundingClientRect(), a = t.getBoundingClientRect(), b = t.querySelector('.toast-acao').getBoundingClientRect();
                  return { texto: s.textContent, linhas: Math.round(r.height / parseFloat(getComputedStyle(s).lineHeight)), largura: r.width / a.width, cortado: s.scrollHeight > s.clientHeight + 1, fora: r.right > a.right || b.bottom > a.bottom }; })""")
                self.assertEqual(len(avisos), 2)
                for a in avisos:
                    self.assertEqual((a["linhas"], a["fora"]), (2, False))
                    self.assertGreater(a["largura"], .7)
                curto = next(a for a in avisos if "anual" in a["texto"])
                self.assertFalse(curto["cortado"], "o que distingue uma da outra aparece")
                self.assertLessEqual(max(len(a["texto"]) for a in avisos), 201)

    def test_enviar_nao_tira_o_foco_de_quem_ja_foi_para_outro_campo(self):
        p = self.p
        for raiz in ("#torre-sala", "#torre-vista"):
            for recusa in (False, True):  # recusado, o campo continua na tela com o texto
                for ficou in (False, True):
                    with self.caso(raiz=raiz, recusa=recusa, ficou=ficou):
                        _, ta, tb = self.duas_perguntas(raiz)
                        p.js(f"{ta}.focus()")
                        p.cmd("Input.insertText", text="Cinza")
                        self.atrasar("POST", "responder$", recusa)
                        self.tecla("Enter")
                        if not ficou:
                            self.escrever_em(tb)
                        elif recusa:
                            p.espera(f"Fim && document.activeElement === {ta} && {ta}.value === 'Cinza'")
                        else:
                            p.espera("Fim")
        for recusa in (False, True):
            for ficou in (False, True):
                with self.caso(escrever=True, recusa=recusa, ficou=ficou):
                    sem = self.cartao(self.plano, assunto="nota", titulo="Nota", proximo="seguir")
                    _, _, tb = self.duas_perguntas("#torre-vista")
                    tc = f"document.querySelector('#torre-vista textarea[data-chave=a{sem}]')"
                    p.js(f"{tc}?.offsetWidth || [...document.querySelectorAll('#torre-vista .tl-assunto button[aria-expanded=false]')].find((b) => b.textContent.trim() === tx('tpEscrever')).click(); 0")
                    p.espera(f"{tc}?.offsetWidth")
                    p.js(f"{tc}.focus()")
                    p.cmd("Input.insertText", text="lembrete")
                    self.atrasar("POST", "responder$", recusa)
                    self.tecla("Enter")
                    if not ficou:
                        self.escrever_em(tb)
                    elif recusa:
                        p.espera(f"Fim && document.activeElement === {tc}")
                    else:
                        p.espera("Fim && document.activeElement.textContent.trim() === tx('tpEscrever')")

    def test_editar_e_desfazer_nao_tiram_o_foco_de_quem_ja_foi_para_outro_campo(self):
        p = self.p
        for ficou in (False, True):
            with self.caso(editar=True, ficou=ficou):
                self.ligar_chat()
                _, _, tb = self.duas_perguntas("#torre-vista")
                self.por_no_chat("revise")
                self.atrasar("DELETE", "fila")
                self.clicar(".cmp-fila", "Editar")
                if ficou:
                    p.espera("Fim && document.activeElement === T().cmp.texto")
                else:
                    self.escrever_em(tb)
                self.assertEqual(p.js("T().cmp.texto.value"), "revise")
        for rota in (("DELETE", "fila"), ("GET", "terminais$")):
            with self.caso(desfazer=True, rota=rota):
                self.ligar_chat()
                self.por_no_chat("revise")
                self.atrasar(*rota)
                p.js("document.querySelector('.cmp-fila .cmp-fila-ac.perigo').focus()")
                self.tecla("Enter")  # pelo teclado o foco iria para o Desfazer
                self.escrever_em("T().cmp.texto")
            with self.caso(desfazer="no terminal", rota=rota):
                self.por_na_fila("revise")
                p.js("topo('.ps-fila').click()")
                p.espera("document.querySelector('.fila-pop .cmp-fila-ac.perigo')")
                self.atrasar(*rota)
                p.js("document.querySelector('.fila-pop .cmp-fila-ac.perigo').focus()")
                self.tecla("Enter")
                self.ir_ao_terminal()

    def test_distribuir_nao_tira_o_foco_de_quem_ja_foi_para_outro_campo(self):
        p = self.p
        comum = "document.querySelector('#dt-comum')"
        botao = "[...document.querySelectorAll('#dlg-distribuir button')].find((b) => b.offsetWidth && b.textContent.trim() === tx('{}'))"
        for acao, rota in (("distTirar", ("DELETE", "distribuir")), ("distRecomecar", ("POST", "recomecar$"))):
            for ficou in (False, True):
                with self.caso(acao=acao, ficou=ficou):
                    p.js("window.confirmar0 ||= confirmar; confirmar = async () => true; topo('.ps-dist').click(); 0")
                    p.espera("document.querySelector('#dlg-distribuir[open] .dt-linha select')")
                    # o que outro teste mandou desta mesma lista ainda está nela
                    p.espera(f"{botao.format('distRecomecar')} || [...document.querySelectorAll('.dt-linha select')].every((s) => !s.disabled)", 20)
                    p.js(f"{botao.format('distRecomecar')}?.click(); 0")
                    p.espera("[...document.querySelectorAll('.dt-linha select')].every((s) => !s.disabled)")
                    p.js("(() => { const s = [...document.querySelectorAll('.dt-linha select')].at(-1), o = [...s.options].find((x) => x.value && !x.disabled); s.value = o.value; s.dispatchEvent(new Event('change', { bubbles: true })); })()")
                    enviar = "[...document.querySelectorAll('#dlg-distribuir button.primario')].find((b) => !b.disabled && b.offsetWidth)"
                    p.espera(enviar)
                    p.js(f"{enviar}.click(); 0")
                    p.espera(botao.format("distTirar"))
                    if acao == "distRecomecar":
                        # foi aceita e sumiu da fila sem registro: "conferir", que é quando se pode começar de novo
                        self.c.app.state.fila._exec("DELETE FROM fila_mensagens")
                        p.espera(f"{botao.format('distRecomecar')}", 20)
                    self.atrasar(*rota, ms=1200)  # antes da consulta periódica, que aos 1,5 s já tira o botão de onde está o foco
                    p.js(f"(() => {{ const b = {botao.format(acao)}; b.focus(); b.click(); }})()")
                    if ficou:
                        p.espera("Fim && document.activeElement.matches('.dt-linha select')")
                    else:
                        self.escrever_em(comum)
                    p.js(f"{comum}.value = ''; {comum}.dispatchEvent(new Event('input')); document.querySelector('#dlg-distribuir').close(); window.confirmar0 && (confirmar = confirmar0); 0")

    # ---- Distribuir: a resposta do servidor não desfaz o que a pessoa fez enquanto isso ----------------
    PRIMEIRA = "document.querySelector('.dt-linha textarea')"
    SEGUNDA = "document.querySelectorAll('.dt-linha textarea')[1]"

    def listas(self, nome: str, *quantas: int) -> list[list[str]]:
        """Listas que nenhum outro caso usou: o servidor lembra o que já saiu de cada uma."""
        return [[f"{nome} {'ABC'[i]}{n + 1}: revisar" for n in range(q)] for i, q in enumerate(quantas)]

    def mandada(self, itens: list[str], n: int = 0) -> None:
        """Outra janela já mandou esta linha."""
        t = self.p.js("[T().info.session_id, T().info.hub_id]")
        r = self.c.api("POST", "/api/distribuir", {"hub_id": t[1], "origem": t[0], "itens": itens, "linhas": [
            {"chave": f"teste-{abs(hash(itens[n])):020d}"[:36], "n": n, "tid": self.plano["tid"], "session_id": t[0], "texto": itens[n]}]})
        self.assertIn(r["linhas"][0]["situacao"], ("fila", "enviando", "entregue"), r)

    def abrir_distribuir(self, listas: list[list[str]]) -> None:
        self.p.js(f"Distribuir.abrir(T(), {{ listas: {json.dumps(listas)}, fonte: 'x' }}); 0")
        self.addCleanup(self.p.js, "document.querySelector('#dlg-distribuir').close(); 0")

    def escolher(self, seletor: str, valor: str) -> None:
        self.p.js(f"(() => {{ const s = {seletor}; s.focus(); s.value = {valor}; s.dispatchEvent(new Event('change', {{ bubbles: true }})); }})()")

    def test_distribuir_abrindo_devagar_nao_troca_a_lista_de_quem_ja_mexeu(self):
        p = self.p
        janela = "[document.querySelector('#dt-lista').value, [...document.querySelectorAll('.dt-linha')].map((x) => x.dataset.sit), document.querySelector('.dt-linha textarea').value]"
        for ms in (100, 1500):
            for onde in ("nada", "linha", "instrução", "destino", "lista", "só o foco"):
                with self.caso(ms=ms, onde=onde):
                    a, b, c = ls = self.listas(f"{onde} {ms}", 2, 3, 2)
                    self.mandada(a)
                    self.atrasar("POST", "andamento", ms=ms)
                    self.abrir_distribuir(ls)
                    self.assertEqual(p.js("document.querySelector('#dt-lista').value"), "2")
                    alvo, lista, primeira = self.PRIMEIRA, "2", c[0]
                    if onde == "destino":
                        alvo = "document.querySelector('.dt-linha select')"
                        self.escolher(alvo, "[...s.options].find((o) => o.value).value")
                    elif onde == "lista":
                        alvo, lista, primeira = "document.querySelector('#dt-lista')", "1", b[0]
                        self.escolher(alvo, "'1'")
                    elif onde != "nada":
                        alvo = "document.querySelector('#dt-comum')" if onde == "instrução" else alvo
                        p.js(f"{alvo}.focus(); {alvo}.setSelectionRange(0, 0)")
                        if onde != "só o foco":
                            p.cmd("Input.insertText", text="Meu ")
                            primeira = "Meu " + primeira if onde == "linha" else primeira
                    self.assertFalse(p.js("!!Fim"), "a resposta ainda não tinha chegado")
                    p.espera("Fim")
                    p.js("quadros(4)")
                    agora = p.js(janela)
                    if onde == "nada":  # ninguém mexeu: abre na lista que já começou, com a linha travada
                        self.assertEqual([agora[0], agora[1][0] != "", agora[2]], ["0", True, a[0]])
                        continue
                    self.assertEqual([agora[0], set(agora[1]), agora[2]], [lista, {""}, primeira])
                    self.assertTrue(p.js(f"document.activeElement === {alvo}"), "o foco fica onde a pessoa está")
                    if onde == "linha":
                        self.assertEqual(p.js(f"{alvo}.selectionStart"), 4)
                    # a que já começou segue travada quando a pessoa vai até ela
                    self.escolher("document.querySelector('#dt-lista')", "'0'")
                    self.assertEqual(p.js("[...document.querySelectorAll('.dt-linha')].map((x) => [!!x.dataset.sit, x.querySelector('textarea').readOnly, x.querySelector('select').disabled])"),
                                     [[True] * 3, [False] * 3])

    def test_distribuir_linha_que_ja_saiu_trava_mesmo_com_a_pessoa_nela(self):
        p = self.p
        for onde in ("linha", "destino"):
            with self.caso(onde=onde):
                ls = self.listas(f"já saiu {onde}", 2)
                self.mandada(ls[0])
                self.atrasar("POST", "andamento", ms=600)
                self.abrir_distribuir(ls)
                if onde == "linha":
                    p.js(f"{self.PRIMEIRA}.focus(); {self.PRIMEIRA}.setSelectionRange(0, 0)")
                    p.cmd("Input.insertText", text="Meu ")
                else:
                    self.escolher("document.querySelector('.dt-linha select')", "[...s.options].findLast((o) => o.value).value")
                self.assertFalse(p.js("!!Fim"))
                p.espera("Fim")
                p.js("quadros(4)")
                texto = ("Meu " if onde == "linha" else "") + ls[0][0]
                self.assertEqual(p.js(f"[{self.PRIMEIRA}.value, {self.PRIMEIRA}.readOnly, document.querySelector('.dt-linha select').disabled, document.querySelector('.dt-linha select').value, document.activeElement === {self.PRIMEIRA}]"),
                                 [texto, True, True, self.plano["tid"], True])
                self.assertEqual(p.js("document.querySelector('.dt-linha').textContent.includes(tx('distEscritaTarde'))"), onde == "linha")
                self.assertTrue(p.js("[...document.querySelectorAll('#dlg-distribuir button.primario')].every((x) => x.disabled)"), "não há o que enviar: ela já foi")

    def test_distribuir_comecar_de_novo_devagar_guarda_o_que_a_pessoa_fez(self):
        p = self.p
        botao = "[...document.querySelectorAll('#dlg-distribuir button')].find((b) => b.offsetWidth && b.textContent.trim() === tx('distRecomecar'))"
        for onde in ("nada", "linha", "destino", "lista"):
            with self.caso(onde=onde):
                ls = self.listas(f"de novo {onde}", 3, 2)
                self.mandada(ls[0])
                self.c.app.state.fila._exec("DELETE FROM fila_mensagens")  # saiu da fila sem registro: "conferir"
                p.js("window.confirmar0 ||= confirmar; confirmar = async () => true; 0")
                self.addCleanup(p.js, "confirmar = confirmar0; 0")
                self.abrir_distribuir(ls)
                p.espera(botao)
                p.js(f"{self.SEGUNDA}.value = 'escrito antes'; {self.SEGUNDA}.dispatchEvent(new Event('input')); document.querySelector('#dt-lista').disabled = false; 0")
                self.atrasar("POST", "recomecar", ms=1500)
                p.js(f"(() => {{ const b = {botao}; b.focus(); b.click(); }})()")
                p.espera("Idas === 1")
                alvo = {"linha": self.SEGUNDA, "destino": "document.querySelectorAll('.dt-linha select')[1]", "lista": "document.querySelector('#dt-lista')"}.get(onde)
                if onde == "linha":
                    p.js(f"{alvo}.focus(); {alvo}.setSelectionRange(0, 0)")
                    p.cmd("Input.insertText", text="Meu ")
                elif onde == "destino":
                    self.escolher(alvo, "[...s.options].find((o) => o.value).value")
                    self.assertTrue(p.js("[...document.querySelectorAll('#dlg-distribuir button.primario')].every((x) => x.disabled)"), "enquanto o servidor esquece a lista, nada sai")
                elif onde == "lista":
                    p.js(f"{alvo}.focus()")
                self.assertFalse(p.js("!!Fim"))
                p.espera("Fim")
                p.js("quadros(4)")
                self.assertEqual(p.js("[...document.querySelectorAll('.dt-linha')].map((x) => [x.dataset.sit, x.querySelector('textarea').value, x.querySelector('textarea').readOnly, x.querySelector('select').disabled, !!x.querySelector('select').value])"),
                                 [["", ls[0][0], False, False, False], ["", "Meu escrito antes" if onde == "linha" else ls[0][1], False, False, onde == "destino"], ["", ls[0][2], False, False, False]])
                self.assertTrue(p.js(f"document.activeElement === {alvo or 'document.querySelector(`.dt-linha select`)'}"), "o foco fica onde a pessoa está")
                if onde == "linha":
                    p.cmd("Input.insertText", text="texto ")
                    self.assertEqual(p.js(f"{alvo}.value"), "Meu texto escrito antes")

    def test_o_rascunho_aparece_inteiro_na_outra_torre_que_estava_escondida(self):
        p = self.p
        for largura, como in ((1440, "digitado"), (360, "digitado"), (1440, "tirar"), (1440, "devolvido")):  # na outra; "devolvido": direto no campo escondido
            for primeiro, depois in (("#torre-vista", "#torre-sala"), ("#torre-sala", "#torre-vista")):
                with self.caso(largura=largura, reabre=primeiro, como=como):
                    p.cmd("Emulation.setDeviceMetricsOverride", width=largura, height=900, deviceScaleFactor=1, mobile=False)
                    abrir = lambda raiz: p.js("mostrarBordo('torre'); TorrePainel.atualizar(); 0") if raiz == "#torre-vista" else self.abrir_torre()  # noqa: E731
                    fechar = lambda raiz: p.js("fecharBordo(); 0" if raiz == "#torre-vista" else "Torre.fechar(); 0")  # noqa: E731
                    cid = self.cartao(self.plano, assunto="cor", titulo="Cor do botão", pergunta="Qual cor?", opcoes=["Azul"])
                    campo = lambda raiz: f"document.querySelector('{raiz} textarea[data-chave=a{cid}]')"  # noqa: E731
                    abrir(primeiro)
                    p.espera(f"{campo(primeiro)}?.offsetWidth")
                    p.js("quadros(4)")
                    fechar(primeiro)
                    p.espera(f"!{campo(primeiro)}?.offsetWidth")
                    abrir(depois)
                    p.espera(f"{campo(depois)}?.offsetWidth")
                    p.js(f"{campo(depois)}.focus()")
                    p.cmd("Input.insertText", text="um\ndois\ntrês\nquatro")
                    p.js("quadros(4)")
                    if como == "devolvido":  # sem barra de rolagem: ela estreitaria o campo, e só por isso a altura seria refeita
                        p.js(f"document.querySelectorAll('textarea[data-chave=a{cid}]').forEach((c) => {{ c.style.scrollbarWidth = 'none'; }}); 0")
                        p.js(f"document.querySelectorAll('textarea[data-chave=a{cid}]').forEach((c) => {{ c.value = {campo(depois)}.value; c.dispatchEvent(new Event('input')); }}); 0")
                    if como == "tirar":
                        self.clicar(depois, "Azul")
                        p.espera(f"[...document.querySelectorAll('{depois} button')].some((x) => x.offsetWidth && x.textContent === 'Tirar')")
                        p.js("quadros(6)")
                        self.clicar(depois, "Tirar")
                        p.espera(f"/^Azul/.test({campo(depois)}?.value)")
                    fechar(depois)
                    p.js("quadros(4)")
                    abrir(primeiro)
                    p.espera(f"{campo(primeiro)}?.offsetWidth")
                    p.js("quadros(6)")
                    self.assertEqual(p.js(f"{campo(primeiro)}.value"), ("Azul\n" if como == "tirar" else "") + "um\ndois\ntrês\nquatro")
                    visivel, conteudo = p.js(f"[{campo(primeiro)}.clientHeight, {campo(primeiro)}.scrollHeight]")
                    self.assertGreaterEqual(visivel, conteudo)
                    self.assertGreater(visivel, 60)

    # ---- a sala aberta por cima do painel: os campos do mesmo cartão mostram o mesmo rascunho ----------
    def painel_por_baixo(self, antes: str) -> tuple[int, str, str]:
        """Escreve `antes` no campo do painel e abre a sala por "Torre completa". Devolve os campos do painel e da sala."""
        p = self.p
        cid, painel, _ = self.duas_perguntas("#torre-vista")
        sala = painel.replace("#torre-vista", "#torre-sala")
        p.js(f"{painel}.focus()")
        if antes:
            p.cmd("Input.insertText", text=antes)
        self.clicar("#torre-vista", "Torre completa")
        p.espera(f"{sala}?.offsetWidth && {sala}.value === {antes!r}")
        p.js("quadros(4)")
        return cid, painel, sala

    def trocar(self, campo: str, texto: str) -> None:
        """Apaga tudo e escreve, pelo teclado."""
        self.p.js(f"{campo}.focus(); {campo}.select()")
        for tipo in ("rawKeyDown", "keyUp"):
            self.p.cmd("Input.dispatchKeyEvent", type=tipo, key="Backspace", code="Backspace", windowsVirtualKeyCode=8)
        if texto:
            self.p.cmd("Input.insertText", text=texto)

    def test_o_rascunho_da_sala_chega_ao_painel_que_ficou_por_baixo(self):
        p, tres = self.p, "primeira\nsegunda\nterceira"
        for antes, depois in (("rascunho antigo", tres), ("", tres), ("rascunho antigo", ""), (tres, "")):
            with self.caso(antes=antes, depois=depois):
                _, painel, sala = self.painel_por_baixo(antes)
                largura = p.js(f"{painel}.offsetWidth")
                self.assertGreater(largura, 0, "o painel continua montado por baixo")
                self.trocar(sala, depois)
                p.js("quadros(3)")
                self.assertTrue(p.js(f"document.activeElement === {sala}"))
                self.clicar("#torre-sala", "Fechar")
                p.espera(f"!{sala}?.offsetWidth")
                p.js("quadros(3)")
                self.assertEqual(p.js(f"[{painel}.value, {painel}.offsetWidth]"), [depois, largura])
                visivel, conteudo = p.js(f"[{painel}.clientHeight, {painel}.scrollHeight]")
                self.assertGreaterEqual(visivel, conteudo)
                self.assertTrue(visivel > 60 if depois else visivel < 40, visivel)
                # o que o Enter manda é o último texto escrito
                p.js(f"{painel}.focus()")
                self.tecla("Enter")
                if depois:
                    p.espera("(T().info.fila || []).length === 1")
                else:
                    p.js("new Promise((ok) => setTimeout(ok, 400))")
                textos = [m["texto"] for m in self.fila()]
                self.assertEqual(len(textos), 1 if depois else 0, textos)
                if depois:
                    self.assertTrue(textos[0].endswith(depois), textos)
                    self.assertNotIn("rascunho antigo", textos[0])

    def test_espelhar_o_rascunho_nao_mexe_em_quem_digita(self):
        p = self.p
        with self.caso(parte="cursor"):
            _, painel, sala = self.painel_por_baixo("começo fim")
            p.js(f"{sala}.focus(); {sala}.setSelectionRange(7, 7)")
            for c in "meio ":
                p.cmd("Input.insertText", text=c)
            p.js("quadros(3)")
            self.assertEqual(p.js(f"[{sala}.value, {painel}.value, {sala}.selectionStart, {sala}.selectionEnd, document.activeElement === {sala}]"), ["começo meio fim"] * 2 + [12, 12, True])
        with self.caso(parte="acento"):
            _, painel, sala = self.painel_por_baixo("caf")
            p.js(f"{sala}.focus(); {sala}.setSelectionRange(3, 3); window.Fins = 0; {sala}.addEventListener('compositionend', () => {{ Fins++; }}); 0")
            p.cmd("Input.imeSetComposition", text="´", selectionStart=1, selectionEnd=1)
            p.js("quadros(3)")
            self.assertEqual(p.js("Fins"), 0, "a composição segue aberta")
            p.cmd("Input.imeSetComposition", text="é", selectionStart=1, selectionEnd=1)
            p.cmd("Input.insertText", text="é")
            p.js("quadros(3)")
            self.assertEqual(p.js(f"[{sala}.value, {painel}.value, Fins]"), ["café", "café", 1])
        with self.caso(parte="os dois à vista na sala"):  # a aba em Terminou, e a linha dela aberta
            d = self.c.abas[1]
            self.c.hook(d, "UserPromptSubmit", prompt="revise")
            self.c.hook(d, "Stop", last_assistant_message="Pronto.")
            self.abrir_torre()
            campos = f"[...document.querySelectorAll('#torre-sala textarea[data-chave=t{d['tid']}]')].filter((c) => c.offsetWidth)"
            p.espera(f"{campos}.length === 1")
            p.js("quadros(6)")
            p.js("document.querySelectorAll('.tw-linhas [aria-expanded=false]').forEach((b) => b.click()); 0")
            p.espera(f"{campos}.length === 2")
            for i, texto in enumerate(("um\ndois\n", "três\nquatro")):
                p.js(f"{campos}[{i}].focus()")
                p.cmd("Input.insertText", text=texto)
                p.js("quadros(4)")
                escrito = "um\ndois\n" + "três\nquatro" * i
                self.assertEqual(p.js(f"{campos}.map((c) => [c.value, c.clientHeight >= c.scrollHeight, c === document.activeElement])"), [[escrito, True, i == 0], [escrito, True, i == 1]])

    def test_o_campo_que_esta_enviando_nao_recebe_o_rascunho_do_outro(self):
        p = self.p
        for recusa in (False, True):
            for outro in ("outra coisa", ""):
                with self.caso(recusa=recusa, outro=outro):
                    _, painel, sala = self.painel_por_baixo("vai agora")
                    self.atrasar("POST", "responder$", recusa=recusa, ms=3100, antes=3000)  # até lá o servidor não fez nada: o cartão não muda
                    p.js(f"window.Sala = {sala}; Sala.focus()")
                    self.tecla("Enter")
                    p.espera("Idas === 1 && Sala.disabled")
                    self.clicar("#torre-sala", "Fechar")
                    # o mesmo texto no painel, ainda sem resposta: o Enter dali não manda de novo
                    p.js(f"{painel}.focus()")
                    self.tecla("Enter")
                    p.js("quadros(3)")
                    self.assertEqual(p.js(f"[Idas, {painel}.value]"), [1, "vai agora"])
                    self.trocar(painel, outro)
                    p.js("quadros(3)")
                    self.assertEqual(p.js("[Sala.value, Sala.disabled, Fim]"), ["vai agora", True, 0])
                    p.espera("Fim && !Sala.disabled")
                    p.js("quadros(3)")
                    self.assertEqual(p.js("[Sala.value, Idas]"), [outro, 1])
                    self.assertEqual(p.js("[...Torre._tw.rascunhos.entries()].filter(([k]) => k === Sala.dataset.chave).map(([, v]) => v).join()"), outro, "o que a pessoa escreveu no painel não se perde")
                    self.assertEqual(len(self.fila()), 0 if recusa else 1)
                    if recusa:
                        self.assertEqual(p.js(f"{painel}.value"), outro)

    def por_no_chat(self, texto: str) -> None:
        self.c.api("POST", f"/api/terminais/{self.plano['tid']}/fila", {"texto": texto})
        self.p.js("sincronizarTerminais()")
        self.p.espera("document.querySelector('.cmp-fila .cmp-fila-ac.perigo')?.offsetWidth")

    def test_resposta_de_cartao_nao_passa_por_terminou(self):
        p, d = self.p, self.c.abas[1]
        self.c.hook(d, "UserPromptSubmit", prompt="revise")
        self.c.hook(d, "Stop", last_assistant_message="Pronto.")
        aid = self.cartao(d, assunto="tom", titulo="Tom do texto", pergunta="Formal?", opcoes=["Sim"])
        self.abrir_torre()
        p.espera(f"document.querySelector('#torre-sala textarea[data-chave=a{aid}]') && document.querySelector('#torre-sala textarea[data-chave=t{d['tid']}]')")
        # a leitura da Torre demora; a da fila, não: é nesse intervalo que a tela desenhava a aba em Terminou
        p.js("""(() => { window.passou = []; const real = api; api = async (m, r, c) => { const x = await real(m, r, c); if (/responder$/.test(r) || /^\\/api\\/torre/.test(r)) await new Promise((f) => setTimeout(f, 500)); return x; };
          window.vigia = new MutationObserver(() => { for (const x of Torre._tw.partes.terminou.querySelectorAll('.tw-enviada')) passou.push(x.textContent); });
          vigia.observe(Torre._tw.partes.terminou, { childList: true, subtree: true }); window.apiReal = real; })()""")
        self.botao_do_cartao(f".tw-acao:has(textarea[data-chave=a{aid}])", "Sim")
        p.js("(async () => { for (let i = 0; i < 6; i++) { await sincronizarTerminais(); await quadros(); await new Promise((r) => setTimeout(r, 60)); } })()")
        p.espera("Cartao('.tw-enviada')")
        self.assertEqual(p.js("(() => { api = apiReal; vigia.disconnect(); return passou; })()"), [])

    def test_o_painel_da_fila_mostra_o_texto_inteiro_e_tirar_tem_volta(self):
        p, longo = self.p, "\n".join(f"Linha {i} do pedido, com detalhe bastante para passar do resumo." for i in range(40)) + "\nfim"
        self.por_na_fila("Revise.\nDepois publique.", longo)
        self.assertLess(p.js("T().info.fila[1].texto.length"), 401, "o resumo continua curto")
        p.js("topo('.ps-fila').focus()")
        self.tecla("Enter")
        textos = "[...document.querySelectorAll('.fila-pop .cmp-fila-txt')].map((x) => x.textContent)"
        p.espera(f"{textos}[1]?.endsWith('fim')")
        self.assertEqual(p.js(textos), ["Revise.\nDepois publique.", longo])
        # o longo rola nele mesmo: os botões da linha dele continuam na tela
        self.assertTrue(p.js("[...document.querySelectorAll('.fila-pop .cmp-fila-ac')].at(-1).getBoundingClientRect().bottom <= document.querySelector('.fila-pop').getBoundingClientRect().bottom + 1"))
        ids = [m["id"] for m in self.fila()]
        p.js("[...document.querySelectorAll('.fila-pop .cmp-fila-ac.perigo')].at(-1).click()")
        aviso = "[...document.querySelectorAll('.toast')].find((x) => /tirada da fila/.test(x.textContent))"
        p.espera(aviso)
        self.assertEqual([m["id"] for m in self.fila()], ids[:1])
        p.espera("T().info.fila.length === 1")  # senão o "2" de baixo é o de antes do Tirar
        p.js(f"{aviso}.querySelector('.toast-acao').click()")
        p.espera("T().info.fila.length === 2")
        self.assertEqual([(m["id"], m["texto"]) for m in self.fila()], list(zip(ids, ["Revise.\nDepois publique.", longo])))

    def test_nenhum_erro_na_pagina(self):
        self.assertEqual([e for e in self.nav.erros if "console.error" in e or "Error" in e], [])


if __name__ == "__main__":
    unittest.main()
