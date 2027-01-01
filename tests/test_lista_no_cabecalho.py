"""Distribuir com a aba no terminal: a lista da última resposta (co/server.py, /lista) e o botão do cabeçalho (static/distribuir.js)."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import time
import unittest

from tests.fakes import TesteApi, a, escrever_jsonl, u
from tests.test_distribuir_tela import _CASOS, _DOM, JS

from co import chat, estado, sessions

LISTA = "  Dividi assim:\n\n   1. Login\r\n   2. Busca\n\n      - com acento\n   3. Textos  \n"


class ServidorTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.tid = self.abrir()["tid"]
        self.sid = self.app.state.terminais.obter(self.tid).lancamento.session_id
        self.arq = sessions.transcript_esperado(str(self.pasta_hub), self.sid)

    def turno(self, *linhas, acabou=True):
        escrever_jsonl(self.arq, list(linhas), anexar=True)
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
        if acabou:
            self.hook(self.tid, "Stop", self.sid, last_assistant_message="ok")

    def lista(self):
        return self.terminais()[self.tid]["lista"], self.cli.get(f"/api/terminais/{self.tid}/lista").json()

    def test_o_texto_e_o_mesmo_que_o_chat_mostra(self):
        """A memória da lista e o que já foi entregue são achados pelos itens: um espaço de diferença criaria outra lista."""
        grande = LISTA + "x" * chat.TEXTO_MAX
        for n, texto in enumerate((LISTA, grande)):
            self.turno(u("divida"), a(texto, ts=f"2026-09-29T10:0{n}:30Z"))
            em, r = self.lista()
            self.assertEqual((em, r["em"]), (f"2026-09-29T10:0{n}:30Z",) * 2)
            do_chat = [i["texto"] for i in self.cli.get(f"/api/terminais/{self.tid}/chat").json()["itens"] if i["k"] == "texto"][-1]
            self.assertEqual(r["texto"], do_chat)

    def test_vale_o_bloco_da_lista_e_nao_a_resposta_colada(self):
        fala = a("x")
        fala["message"]["content"] = [{"type": "text", "text": "Vi tudo.\n- só um item"}, {"type": "text", "text": LISTA}, {"type": "text", "text": "Qual primeiro?"}]
        self.turno(u("divida"), fala)
        self.assertEqual(self.lista()[1]["texto"], LISTA)

    def test_trabalhando_continua_a_de_antes_e_resposta_nova_troca(self):
        self.turno(u("divida"), a(LISTA, ts="2026-09-29T10:01:00Z"))
        self.assertTrue(self.lista()[0])
        self.turno(u("segue"), acabou=False)
        self.assertEqual(self.lista()[0], "2026-09-29T10:01:00Z", "trabalhando não lê o arquivo, e a lista fica")
        self.turno(a("Feito, sem lista.", ts="2026-09-29T10:02:00Z"))
        self.assertEqual(self.lista(), (None, {"em": None, "texto": None}))

    def test_sem_lista_nao_ha_o_que_mostrar(self):
        self.assertEqual(self.lista()[0], None)
        self.turno(u("oi"), a("Uma só:\n- esta"))
        self.assertEqual(self.lista()[0], None)
        self.assertEqual(self.cli.get("/api/terminais/nada/lista").status_code, 404)

    def test_muitas_linhas_vazias_nao_param_o_servidor(self):
        """Uma resposta com milhares de linhas vazias custava segundos, com todas as abas esperando."""
        vazias = "a" + "\n" * 30_000
        for texto, sim in ((vazias, False), (vazias.replace("\n", " \n"), False), (vazias.replace("\n", "\r"), False), (vazias + "- x\n- y", True)):
            antes = time.perf_counter()
            self.assertEqual(estado.pode_ter_lista(texto), sim)
            self.assertLess(time.perf_counter() - antes, 1.0)

    def test_a_lista_so_conta_ate_onde_a_tela_le(self):
        self.turno(u("divida"), a("- a\n" + "x" * chat.TEXTO_MAX + "\n- b"))
        self.assertEqual(self.lista()[0], None, "o segundo item ficou de fora do texto que a tela recebe")

    def test_a_peneira_deixa_passar_tudo_o_que_a_tela_aceita(self):
        for texto, sim in (("- a\n- b", True), ("* a\n\n+ b", True), ("1) a\n2) b", True), ("• a\n   • b", True), ("- a\n-\n", False), ("um - a\ndois - b", False), ("", False),
                            ("\u00a01.\u00a0a\n\t2. b", True), ("- a\r- b", True), ("- a\r\n\r\n- b", True), ("- \n\na\n- \n\nb", False)):
            self.assertEqual(estado.pode_ter_lista(texto), sim, texto)


@unittest.skipUnless(shutil.which("node"), "sem node")
class MesmasListasTests(unittest.TestCase):
    def test_servidor_e_tela_reconhecem_as_mesmas(self):
        """Toda lista que a tela aceita passa pela peneira do servidor, em textos sorteados com todo tipo de quebra e de espaço."""
        sorte = random.Random(7)
        pedacos = ["- ", "-", "* ", "+ ", "• ", "1. ", "2) ", "12", "1234567890. ", "a", "b c", "\n", "\n", "\n", "\r\n", "\r", " ", "   ", "\t", "\u00a0", "\u2003", "```\n", "# "]
        textos = ["".join(sorte.choice(pedacos) for _ in range(sorte.randint(2, 24))) for _ in range(8000)]
        codigo = JS + f"\nconst x = {json.dumps(textos)};" + "console.log(JSON.stringify(x.map((t) => (globalThis.window || globalThis).Distribuir.puro.listasDoTexto(t).length > 0)));"
        p = subprocess.run(["node", "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        tela = json.loads(p.stdout)
        self.assertGreater(sum(tela), 300, "o sorteio tem de trazer listas")
        self.assertEqual([t for t, sim in zip(textos, tela) if sim and not estado.pode_ter_lista(t)], [])

    def test_a_tela_tambem_nao_para(self):
        codigo = JS + "\nconst f = (globalThis.window || globalThis).Distribuir.puro.listasDoTexto;for (const t of ['a' + '\\n'.repeat(60000), '- a\\n- b' + ' \\n'.repeat(30000), '- ' + ' '.repeat(60000) + 'x', '`'.repeat(60000)]) { const a = performance.now(); f(t); console.log(Math.round(performance.now() - a)); }"
        p = subprocess.run(["node", "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr[-2000:])
        self.assertLess(max(map(int, p.stdout.split())), 1000, p.stdout)


_CABECALHO = r"""
let idas = [], guardadas = null;
const TEXTO = "Dividi:\n\n1. Parte A\n2. Parte B\n3. Parte C";
const andar = api;
const api2 = async (m, rota, corpo) => { idas.push(rota); if (rota.endsWith("/lista")) return { em: "t1", texto: TEXTO }; if (rota.endsWith("/andamento") && guardadas) return guardadas; return andar(m, rota, corpo); };
(async () => {
  const t = estado.terminais.get("a");
  const topo = () => { const b = Distribuir.botaoDoTopo(t); return b && [b.querySelector(".ps-dist-n")?.textContent ?? null, b.querySelector(".ps-dist-c")?.textContent ?? null, !!b.querySelector(".ps-dist-aviso"), b.attrs?.["aria-label"] ?? b.a["aria-label"]]; };
  const sinc = async () => { Distribuir.aoSincronizar(); await tique(); };
  visiveis = [t]; await sinc(); r.semLista = [topo(), idas.length];
  t.info.lista = "t1"; await sinc(); r.comLista = topo(); r.idas = idas.length;
  await sinc(); await sinc(); r.parada = idas.length; // nada mudou: nenhum pedido a mais
  // a janela aberta do cabeçalho e a do Chat são a mesma lista
  dispara(Distribuir.botaoDoTopo(t), "click"); await tique();
  r.janela = dlg().querySelectorAll("textarea").map((x) => x.value);
  escolhe(0, "b"); escolhe(1, "c"); responder = (m, rt, c) => ({ linhas: c.linhas.map((x, i) => ({ chave: x.chave, situacao: i ? "fila" : "falhou", motivo: i ? "ocupada" : "cheia" })) });
  aperta("distEnviar"); await tique(); r.falhou = topo(); dlg().close();
  const doChat = Distribuir.botaoDaMensagem(t, TEXTO); dispara(doChat.querySelector("button") || doChat, "click"); await tique();
  r.noChat = dlg().querySelectorAll("li").map((x) => x.querySelector(".dt-sit")?.textContent || ""); dlg().close();
  // a fila da outra aba andou: entregue, sem abrir a janela
  responder = (m, rt, c) => ({ linhas: c.chaves.map((chave) => ({ chave, situacao: "entregue" })) }); estado.terminais.get("c").info.fila = [{ id: 1, situacao: "enviando" }]; await sinc(); r.entregue = topo();
  // resposta nova sem lista: a começada fica enquanto faltar alguma coisa
  t.info.lista = null; r.outraResposta = !!topo();
  t.info.session_id = "outra"; await sinc(); r.outraConversa = topo();
  // recarregar: o servidor lembra do que foi, sem nada na memória da página
  const c = estado.terminais.get("c"); c.info.lista = "t1"; visiveis = [c];
  guardadas = { i: 0, listas: [[{ n: 0, chave: "k", tid: "b", situacao: "entregue", texto: "Parte A" }]] };
  await sinc(); r.recarregou = Distribuir.botaoDoTopo(c)?.textContent;
  console.log(JSON.stringify(r));
})().catch((e) => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "sem node")
class CabecalhoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = _CASOS.split("(async () =>")[0]
        codigo = _DOM + JS + base + _CABECALHO
        codigo = codigo.replace('icone = () => el("svg")', 'icone = (_n, c = "ic") => el("svg", { class: c })').replace("const api = async", "let api = async").replace("const api2 = ", "api = ")
        p = subprocess.run(["node", "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=60)
        if p.returncode:
            raise AssertionError(p.stderr[-3000:])
        cls.r = json.loads(p.stdout.strip().splitlines()[-1])

    def test_so_aparece_quando_ha_lista(self):
        self.assertEqual(self.r["semLista"], [None, 0], "sem lista: nem botão nem pedido ao servidor")
        self.assertEqual(self.r["comLista"], [None, None, False, "distTitulo"], "lista que ninguém mexeu: só o botão")
        self.assertEqual(self.r["parada"], self.r["idas"], "nada mudou nas filas: nenhum pedido a mais")

    def test_andamento_e_falha_sem_abrir_o_chat(self):
        self.assertEqual(self.r["janela"][-3:], ["Parte A", "Parte B", "Parte C"])
        self.assertEqual(self.r["falhou"], ["distN_espera · distN_falhou · distN_falta", "0/3", True, "distTitulo: distN_espera · distN_falhou · distN_falta"])
        self.assertTrue(self.r["noChat"][0].startswith("distSit_falhou"), "a mesma lista aberta pelo Chat mostra a falha desta janela")
        self.assertEqual(self.r["entregue"][:3], ["distN_entregue · distN_falhou · distN_falta", "1/3", True])

    def test_ate_quando_fica(self):
        self.assertTrue(self.r["outraResposta"], "começada e por acabar: a resposta seguinte não a tira da vista")
        self.assertIsNone(self.r["outraConversa"])
        self.assertIn("distN_entregue · distN_falta", self.r["recarregou"])
