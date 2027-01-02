"""Distribuir tarefas, a janela montada (static/distribuir.js) num DOM mínimo: o que o campo mostra, o que vai no pedido, onde fica o foco."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tests.test_chat import _DOM as _DOM_DO_CHAT

ESTATICO = Path(__file__).resolve().parent.parent / "static"
JS = (ESTATICO / "distribuir.js").read_text(encoding="utf-8")

_DOM = _DOM_DO_CHAT.replace("txp = tx,", 'txp = (k, n) => (k === "distRecomecarMsg" ? [k, n] : k),').replace("capsDaAba = () => ({})", 'capsDaAba = () => ({ hooks: "completo" })').replace(
    "const el = (tag, attrs, ...f) => { const n = new No(tag, attrs || {}); n.append(...f); return n; };", r"""
const el = (tag, attrs, ...f) => {
  const n = new No(tag, {});
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (["value", "disabled", "hidden", "rows"].includes(k)) n[k] = v;
    else n.a[k] = v;
  }
  n.append(...f);
  return n;
};
Object.defineProperties(No.prototype, {
  textContent: { get() { return this.f.map((x) => (x instanceof No ? x.textContent : String(x))).join(""); }, set(v) { this.f = [String(v)]; } },
  lastChild: { get() { return this.f[this.f.length - 1]; } }, childNodes: { get() { return this.f; } }, clientWidth: { get: () => 300 },
  classList: { get() { const n = this; return { toggle(c, sim) { n.a.class = [...n.cls.filter((x) => x && x !== c), ...(sim ? [c] : [])].join(" "); } }; } },
});
No.prototype.matches = function (s) { return this.casa(s); };
No.prototype.showModal = function () { this.open = true; };
No.prototype.close = function () { this.open = false; for (const fn of this.ouvintes.close || []) fn(); };
No.prototype.focus = function () { if (!this.disabled && !this.hidden) foco = this; };
""")

_CASOS = r"""
document.body = el("body");
let visiveis = [], avisos = [], responde; const naoReenviar = el("button", {}, "cancelar");
const confirmar = (x) => { avisos.push(x); return new Promise((ok) => { responde = ok; }); };
document.getElementById = (id) => (id === "cf-cancelar" ? naoReenviar : null);
document.createElement = () => ({ getContext: () => ({ measureText: (x) => ({ width: x.length * 7 }) }) });
window.addEventListener = () => {};
const getComputedStyle = () => ({ font: "x" }), nada = () => {}, pintarPasse = nada, terminaisVisiveis = () => visiveis, CO_I18N = { existe: () => false };
const tituloPartida = (t) => t.info.titulo, rotuloEstado = () => "livre", temEstadoDeTurno = () => true, horaDaVolta = () => "";
const toast = nada, copiar = nada, focarTerminalDe = nada, ondeEstou = () => { const de = foco; return () => !foco || foco === de || foco === document.body; }, sincronizarTerminais = async () => {};
const LONGO = "Conferência do relatório semanal de indicadores da equipe de revisão ";
const aba = (tid, titulo) => [tid, { info: { tid, titulo, hub_id: 7, vivo: true, modo: "novo", session_id: `s-${tid}` } }];
const estado = { terminais: new Map([aba("a", "Livre"), aba("b", "Cheia"), aba("c", `${LONGO}1`), aba("d", `${LONGO}2`)]) };
let chaves = 0, pedidos = [], responder;
Compositor.novaChave = () => `chave-${++chaves}`;
const api = async (metodo, rota, corpo) => {
  if (rota.endsWith("/andamento")) return { i: null, listas: corpo.listas.map(() => []) };
  if (rota === "/api/distribuir") pedidos.push(...corpo.linhas.map((x) => ({ ...x })));
  return responder(metodo, rota, corpo);
};
const para = (sit, motivo) => (m, r, c) => ({ linhas: c.linhas.map((x) => ({ chave: x.chave, situacao: sit, motivo })) });
const tique = (ms = 5) => new Promise((ok) => setTimeout(ok, ms));
const dispara = (n, tipo) => { for (const fn of n.ouvintes[tipo] || []) fn({ target: n, preventDefault: nada }); };
const dlg = () => document.body.querySelector("dialog");
const campo = (i) => dlg().querySelectorAll("li")[i].querySelector("textarea"), seletor = (i) => dlg().querySelectorAll("li")[i].querySelector("select");
const botao = (txt) => dlg().querySelector("footer").querySelectorAll("button").concat(dlg().querySelectorAll("li button")).find((b) => b.textContent === txt && !b.hidden);
const aperta = (txt) => { const b = botao(txt); b.focus(); dispara(b, "click"); };
const escreve = (n, v) => { n.value = v; dispara(n, "input"); };
const escolhe = (i, tid) => { seletor(i).value = tid; dispara(seletor(i), "change"); };
const comum = () => dlg().querySelector("input");
const onde = () => (!foco || foco.disabled || foco.hidden || !document.body.contains(foco) ? "BODY" : foco.tag === "button" ? foco.textContent : foco.tag);
async function janela(itens) { pedidos = []; Distribuir.abrir(estado.terminais.get("a"), { listas: [itens] }); await tique(); }
const Distribuir = window.Distribuir, r = {};

(async () => {
  // falhou, editar, mudar a instrução e repetir
  await janela(["Parte A", "Parte B", "/limpar"]);
  escreve(comum(), "não publicar"); escolhe(1, "b"); escolhe(2, "b");
  responder = para("falhou", "cheia"); aperta("distEnviar"); await tique();
  r.voltou = [campo(1).value, campo(2).value, campo(1).readOnly];
  aperta("distRepetir"); await tique();
  r.mesmaChave = pedidos[0].chave === pedidos[2].chave && pedidos[0].texto === pedidos[2].texto;
  escreve(campo(1), `${campo(1).value}!`); escreve(comum(), "em inglês");
  pedidos = []; responder = para("fila", "ocupada"); aperta("distRepetir"); await tique();
  r.repetida = pedidos.map((x) => x.texto); r.outraChave = !["chave-1", "chave-2"].includes(pedidos[0].chave);
  r.naFila = campo(1).value;
  // tirar da fila também devolve só o corpo
  responder = () => ({ situacao: "sem_destino", motivo: "removida" }); aperta("distTirar"); await tique();
  r.tirada = campo(1).value;

  // a resposta se perdeu, a pessoa mudou o texto, e a primeira tinha chegado: a linha mostra o que foi
  await janela(["Parte A", "Parte B"]); escreve(comum(), "x"); escolhe(0, "a");
  responder = (m, rota) => { if (rota === "/api/distribuir") throw new Error("rede"); return { linhas: [{ chave: pedidos[0].chave, situacao: "desconhecida" }] }; };
  aperta("distEnviar"); await tique(800);
  escreve(campo(0), "Parte A, mudada"); const primeira = pedidos[0].chave;
  responder = (m, rota, c) => ({ linhas: [{ chave: c.linhas[0].chave, situacao: "entregue", vale: primeira, tid: "a", session_id: "s-a" }] });
  aperta("distRepetir"); await tique();
  r.jaTinhaIdo = [pedidos.length, campo(0).value, campo(0).readOnly];

  // foco: no envio vai para Fechar; quem já foi para outro campo fica nele; ao repetir, também
  await janela(["Parte A", "Parte B"]); escolhe(0, "b");
  let solta; responder = (...x) => new Promise((ok) => { solta = () => ok(para("falhou", "cheia")(...x)); });
  aperta("distEnviar"); r.foco = [onde()]; await tique(); solta(); await tique(); r.foco.push(onde());
  aperta("distRepetir"); r.foco.push(onde()); campo(1).focus(); await tique(); solta(); await tique(); r.foco.push(onde(), foco === campo(1));
  let seguiu = true; for (const fn of botao("fechar2").ouvintes.keydown || []) fn({ repeat: true, preventDefault: () => { seguiu = false; } });
  r.enterPreso = seguiu;

  // nomes que só diferem no fim
  await janela(["Parte A", "Parte B", "Parte C"]); escolhe(0, "c"); escolhe(1, "d"); escolhe(2, "b");
  r.nomes = [0, 1, 2].map((i) => { const n = dlg().querySelectorAll("li")[i].querySelector(".dt-nome"); return [n && !n.hidden ? n.textContent : null, seletor(i).title]; });

  // começar de novo com linha que talvez tenha chegado: avisa quantas e espera a segunda ação
  await janela(["Parte A", "Parte B", "Parte C"]); escolhe(0, "a"); escolhe(1, "b"); escolhe(2, "b");
  const rotas = []; let vez = 0;
  responder = (m, rota, c) => { rotas.push(rota); return rota.endsWith("/recomecar") ? { ok: true } : { linhas: c.linhas ? c.linhas.map((x) => ({ chave: x.chave, situacao: vez++ ? "conferir" : "entregue", motivo: "sem_confirmacao" })) : [] }; };
  aperta("distEnviar"); await tique(); avisos = []; rotas.length = 0;
  aperta("distRecomecar"); await tique();
  r.recomecar = { aviso: [avisos[0]?.mensagem, avisos[0]?.ok], foco: foco === naoReenviar, antes: [...rotas] };
  responde?.(false); await tique(); r.recomecar.nao = [[...rotas], campo(1).readOnly];
  aperta("distRecomecar"); await tique(); responde?.(true); await tique(); r.recomecar.sim = [[...rotas], campo(1).readOnly];
  await janela(["Parte A", "Parte B"]); escolhe(0, "a"); vez = 0; aperta("distEnviar"); await tique(); avisos = []; rotas.length = 0;
  aperta("distRecomecar"); await tique(); r.recomecar.semDuvida = [avisos.length, [...rotas]];

  // várias listas na conversa
  const lista = el("div"), msg = (com) => lista.append(el("article", { class: com === 2 ? "lt-msg cmp-chat-user" : "lt-msg" }, com ? el("div", { class: "chat-dist" }, el("button")) : null));
  const marca = () => { Distribuir.soAUltima?.(lista); return lista.querySelectorAll(".chat-dist").map((b) => b.cls.includes("anterior")); };
  [1, 0, 1, 1, 0].forEach(msg); r.listas = [marca()]; msg(1); r.listas.push(marca());
  lista.replaceChildren(); [2, 1, 2].forEach(msg);
  marca(); r.fora = lista.querySelectorAll(".lt-msg").map((m) => m.cls.includes("com-dist-fora"));
  console.log(JSON.stringify(r));
  process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "sem node")
class TelaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = subprocess.run([shutil.which("node"), "-"], input=_DOM + JS + _CASOS, capture_output=True, text=True, encoding="utf-8", timeout=30)
        if p.returncode:
            raise AssertionError(p.stderr[-3000:])
        cls.r = json.loads(p.stdout)

    def test_linha_que_volta_a_ser_editavel_traz_so_o_corpo(self):
        self.assertEqual(self.r["voltou"], ["Parte B", "/limpar", False])
        self.assertEqual(self.r["repetida"], ["Parte B!\n\nem inglês", "- /limpar\n\nem inglês"], "a instrução entra uma vez, a de agora")
        self.assertEqual(self.r["naFila"], "Parte B!\n\nem inglês", "a que foi mostra o que a aba recebe")
        self.assertEqual(self.r["tirada"], "Parte B!")

    def test_mesma_chave_e_sempre_o_mesmo_texto(self):
        self.assertTrue(self.r["mesmaChave"])
        self.assertTrue(self.r["outraChave"])
        self.assertEqual(self.r["jaTinhaIdo"], [2, "Parte A\n\nx", True], "a primeira tinha chegado: a linha mostra o texto dela, não o mudado")

    def test_o_foco_do_envio_fica_na_janela(self):
        self.assertEqual(self.r["foco"], ["fechar2", "fechar2", "fechar2", "textarea", True])
        self.assertFalse(self.r["enterPreso"], "o Enter do envio, ainda apertado, não fecha a janela")

    def test_nome_que_nao_cabe_aparece_inteiro(self):
        longo = "Conferência do relatório semanal de indicadores da equipe de revisão "
        self.assertEqual(self.r["nomes"], [[longo + "1", longo + "1 · livre"], [longo + "2", longo + "2 · livre"], [None, "Cheia · livre"]])

    def test_comecar_de_novo_avisa_do_que_talvez_chegou(self):
        r = self.r["recomecar"]
        self.assertEqual(r["aviso"], [["distRecomecarMsg", 2], "distRecomecarOk"], "só as duas em Confira a aba contam")
        self.assertTrue(r["foco"], "o foco começa em Cancelar: um Enter preso não confirma")
        self.assertEqual(r["antes"], [], "nada é esquecido antes da segunda ação")
        self.assertEqual(r["nao"], [[], True])
        self.assertEqual(r["sim"], [["/api/distribuir/recomecar"], False])
        self.assertEqual(r["semDuvida"], [0, ["/api/distribuir/recomecar"]], "sem dúvida, sem pergunta a mais")

    def test_textos_nos_dois_idiomas(self):
        sem, um = {"pt-BR": "a aba recebe o que você enviou", "en": "the tab gets what you sent"}, {"pt-BR": "1 aba escolhida", "en": "1 chosen tab"}
        for idioma in sem:
            fonte = (ESTATICO / "i18n" / f"{idioma}.js").read_text(encoding="utf-8")
            self.assertIn(sem[idioma], next(x for x in fonte.splitlines() if '"distReaberta"' in x))
            self.assertIn(f'"=1": "{um[idioma]}"', fonte.split('"cmpDestinoLista"')[1][:60])

    def test_dicas_dizem_o_que_acontece(self):
        fonte = {i: (ESTATICO / "i18n" / f"{i}.js").read_text(encoding="utf-8") for i in ("pt-BR", "en")}
        linha = lambda i, k: next(x for x in fonte[i].splitlines() if f'"{k}":' in x)  # noqa: E731
        for i, outra, nao in (("pt-BR", "Escolha outra aba", "nterrompe"), ("en", "Choose another tab", "nterrupt")):
            self.assertIn(outra, linha(i, "distFalhou_cheia"))
            for k in ("filaEnviarJaDica", "cmpDicaFila", "cmpAtalhos"):
                self.assertIn(nao, linha(i, k).replace("nterromper", "nterrompe"), k)
            self.assertNotIn("{modo}", linha(i, "cmpModoTituloSem"))
        comp = (ESTATICO / "compositor.js").read_text(encoding="utf-8")
        self.assertIn('tx("filaEnviarJaDica")', comp)
        self.assertIn('modo ? tx("cmpModoTitulo", { modo: rot }) : tx("cmpModoTituloSem")', comp, "sem saber o modo, o nome não se repete")

    def test_tirar_le_o_texto_inteiro_antes(self):
        """O resumo da aba só traz o começo: tirar e devolver a prévia perderia o resto do que a pessoa escreveu."""
        torre = (ESTATICO / "torre.js").read_text(encoding="utf-8").split("const tirar = async")[1][:700]
        self.assertLess(torre.index("Compositor.textoInteiro(t, m)"), torre.index('chamar("DELETE"'))
        fila = (ESTATICO / "compositor.js").read_text(encoding="utf-8").split("const levar = async")[1][:300]
        self.assertLess(fila.index("textoInteiro(t, m)"), fila.index('"DELETE"'))

    def test_so_o_botao_da_ultima_lista_fica_a_vista(self):
        self.assertEqual(self.r["listas"], [[True, True, False], [True, True, True, False]])
        chat = (ESTATICO / "chat.js").read_text(encoding="utf-8")
        self.assertEqual(chat.count("soAUltima(ch.lista)"), 3, "ao abrir, ao chegar mensagem e ao carregar as anteriores")
        self.assertEqual(self.r["fora"], [True, False, False], "no seu balão o botão anterior passa para fora; no do agente não sai do lugar")
        regras = [x for x in (ESTATICO / "distribuir.css").read_text(encoding="utf-8").splitlines() if ".chat-dist.anterior" in x]
        self.assertTrue(any("opacity: 0" in x for x in regras))
        self.assertTrue(any("opacity: 0" in x and "pointer-events: none" in x for x in regras), "escondido, não pega clique")
        self.assertTrue(all(".com-dist-fora" in x for x in regras if "position: absolute" in x), "só flutua onde a margem guardou o lugar dele")
        self.assertTrue(any(":focus-within" in x and "transition: none" in x for x in regras), "com o foco, aparece na hora")
        self.assertFalse(any("display" in x or "visibility" in x for x in regras), "escondido de outro jeito, o Tab pularia o botão")


if __name__ == "__main__":
    unittest.main()
