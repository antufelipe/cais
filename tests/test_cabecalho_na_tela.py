"""O cabeçalho da aba, a fila, o Distribuir, a lista "Para" e os cartões da Torre medidos num navegador de verdade, pelo teclado. Dados fictícios.

Sem Chrome nem Edge, ou se ele não abrir nesta máquina, é pulado."""

from __future__ import annotations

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
        p.cmd("Emulation.setFocusEmulationEnabled", enabled=True)
        p.cmd("Page.navigate", url=f"http://127.0.0.1:{cls.c.porta}/?token={TOKEN}")
        p.espera("document.readyState === 'complete' && typeof estado !== 'undefined' && !document.querySelector('#splash')")
        p.espera(f"estado.terminais.has({cls.plano['tid']!r})", 20)
        p.js(f"ativarAba({cls.plano['tid']!r})")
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
        p.js("document.querySelectorAll('dialog[open]').forEach((d) => d.close()); Torre.fechar(); document.querySelectorAll('.toast').forEach((x) => x.remove()); Compositor.fecharFila(); if (Chat.ligado(T())) Chat.alternar(T()); 0")
        self.c.app.state.fila._exec("DELETE FROM fila_mensagens")
        p.js("Torre._tw.rascunhos.clear(); sincronizarTerminais()")
        p.espera("topo('.ps-dist') && !topo('.ps-fila')", 20)

    def fila(self) -> list[dict]:
        r = self.c.api("GET", f"/api/terminais/{self.plano['tid']}/fila")
        return r if isinstance(r, list) else r.get("fila") or r.get("itens") or []

    def por_na_fila(self, *textos: str) -> None:
        for x in textos:
            self.c.api("POST", f"/api/terminais/{self.plano['tid']}/fila", {"texto": x})
        self.p.js("sincronizarTerminais()")
        self.p.espera("topo('.ps-fila')")

    def tecla(self, k: str) -> None:
        extra = {"text": "\r"} if k == "Enter" else {"text": " "} if k == " " else {}
        codigo = {" ": "Space"}.get(k, k)
        self.p.cmd("Input.dispatchKeyEvent", type="keyDown" if extra else "rawKeyDown", key=k, code=codigo, windowsVirtualKeyCode=TECLAS[k], **extra)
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
        tirar(".fila-pop")
        self.tecla("Enter")
        p.espera("T().info.fila.length === 1 && document.querySelector('.fila-pop').contains(document.activeElement)")
        for tipo in ("rawKeyDown", "keyUp"):
            p.cmd("Input.dispatchKeyEvent", type=tipo, key="z", code="KeyZ", modifiers=2, windowsVirtualKeyCode=90)
        p.espera("T().info.fila.length === 2")
        self.assertEqual([m["id"] for m in self.fila()], ids)
        # a última: o painel fecha, e o foco vai para o Desfazer
        for n in (1, 0):
            tirar(".fila-pop")
            self.tecla("Enter")
            p.espera(f"(T().info.fila || []).length === {n}")
        p.espera(no_desfazer)
        self.tecla("Enter")
        p.espera("T().info.fila.length === 1 && document.activeElement === topo('.ps-fila')")
        # acima da caixa do Chat: Esc deixa como está e volta a quem escreve
        self.ligar_chat()
        p.espera("document.querySelector('.cmp-fila .cmp-fila-ac.perigo')?.offsetWidth")
        tirar(".cmp-fila")
        self.tecla("Enter")
        p.espera(no_desfazer)
        self.tecla("Escape")
        p.espera("document.activeElement === T().cmp.texto")
        self.assertEqual(self.fila(), [])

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
