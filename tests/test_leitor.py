"""Leitor: a conversa aberta acompanha os turnos novos, também os que chegam com uma busca aberta ou no meio de uma página."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

APP_JS = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
FUNCOES = ("acompanharLeitor", "carregarPaginaLeitor", "carregarProximaLeitor", "carregarAnterioresLeitor", "carregarTudoLeitor",
           "buscarNoLeitor")

_BASE = r"""
const LEITOR_PAGINA = 2;
let conversa, pedidos, falhar, noMeio, marca;
const nada = () => {}, corpo = { replaceChildren: nada, scrollHeight: 0, scrollTop: 0 };
const pintarSentinela = nada, pintarCabecalhoLeitor = nada, pintarVazioLeitor = nada, pintarErroLeitor = nada, renderTurnoLeitor = nada, toast = nada;
const pintarContagemBusca = nada, limparMarcasLeitor = nada, irParaMarca = nada, marcarTermosLeitor = () => [], corpoLeitor = () => corpo;
const normalizar = (s) => s, tx = (k) => k, acharSessao = () => ({ titulo: "t", n_prompts: marca, n_checkpoints: marca });
async function api(_m, url) {
  const q = new URL(url, "http://x").searchParams, de = Number(q.get("desde_turno"));
  pedidos.push(de);
  if (pedidos.length > 50) throw new Error("laço");
  const total = conversa, turnos = [];
  for (let t = de; t <= Math.min(total, de + LEITOR_PAGINA - 1); t++) turnos.push({ turno: t, texto: `m${t}` });
  await null;
  noMeio?.(pedidos.length);
  if (falhar) throw new Error("fora");
  return { total_turnos: total, turnos };
}
const assentar = async () => { for (let i = 0; i < 400; i++) await null; };
const novoTurno = () => { conversa++; marca++; acompanharLeitor(); };
let leitor;
async function abrir(total, desde = 1) {
  conversa = marca = total; pedidos = []; falhar = false; noMeio = null;
  leitor = { aberto: true, sid: "s", hubId: 1, req: 1, turnos: new Map(), total: null, fonte: null, ate: null, min: null, max: null, fim: false,
    carregando: false, semProgresso: false, erro: null, marca: `${total}|${total}`, busca: { termo: "", marcas: [], atual: -1, req: 0 } };
  await carregarPaginaLeitor(desde); await assentar();
}
const ver = () => ({ turnos: [...leitor.turnos.keys()].sort((a, b) => a - b), pedidos: pedidos.length, carregando: leitor.carregando });
"""

_CASOS = r"""
const r = {};
await abrir(2);
await buscarNoLeitor("m1"); novoTurno(); await assentar(); r.comBusca = ver();
await buscarNoLeitor(""); await assentar(); r.buscaLimpa = ver();
await buscarNoLeitor(""); await assentar(); r.semNovidade = ver();

await abrir(2);
noMeio = (n) => { if (n === 2) novoTurno(); }; // outro turno chega enquanto a página do anterior está a caminho
novoTurno(); await assentar(); r.duranteAPagina = ver();

await abrir(2);
falhar = true; novoTurno(); await assentar(); acompanharLeitor(); await assentar(); r.comErro = ver();
falhar = false; novoTurno(); await carregarProximaLeitor(); await assentar(); await carregarProximaLeitor(); await assentar(); r.depoisDoErro = ver();

await abrir(8, 7); // aberta no fim: copiar em Markdown busca o começo, e um turno novo chega no meio
noMeio = (n) => { if (n === 2) novoTurno(); };
r.loteInteiro = await carregarTudoLeitor(); r.noLote = ver().turnos.slice(0, 8); await assentar(); r.depoisDoLote = ver();
console.log(JSON.stringify(r));
"""


@unittest.skipUnless(shutil.which("node"), "sem node")
class LeitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        partes = [re.search(r"^const marcaDoLeitor = .*$", APP_JS, re.M)[0]]
        partes += [re.search(rf"^(?:async )?function {f}\(.*?^\}}", APP_JS, re.M | re.S)[0] for f in FUNCOES]
        js = _BASE + "\n".join(partes) + _CASOS
        r = subprocess.run(["node", "--input-type=module", "-"], input=js, capture_output=True, text=True, encoding="utf-8", timeout=30)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        cls.d = json.loads(r.stdout)

    def test_turno_que_chegou_durante_a_busca_aparece_ao_limpar(self):
        self.assertEqual(self.d["comBusca"], {"turnos": [1, 2], "pedidos": 1, "carregando": False}, "com a busca aberta, as marcas ficam")
        self.assertEqual(self.d["buscaLimpa"], {"turnos": [1, 2, 3], "pedidos": 2, "carregando": False})
        self.assertEqual(self.d["semNovidade"], self.d["buscaLimpa"], "sem novidade não busca de novo")

    def test_turno_que_chegou_durante_uma_pagina_aparece_no_fim_dela(self):
        self.assertEqual(self.d["duranteAPagina"], {"turnos": [1, 2, 3, 4], "pedidos": 3, "carregando": False})

    def test_erro_nao_se_repete_sozinho(self):
        self.assertEqual(self.d["comErro"], {"turnos": [1, 2], "pedidos": 2, "carregando": False})
        self.assertEqual(self.d["depoisDoErro"]["turnos"], [1, 2, 3, 4], "e a conversa volta a andar")

    def test_turno_novo_nao_corta_a_conversa_inteira(self):
        self.assertTrue(self.d["loteInteiro"])
        self.assertEqual(self.d["noLote"], list(range(1, 9)), "copiar em Markdown leva desde o começo")
        self.assertEqual((self.d["depoisDoLote"]["turnos"], self.d["depoisDoLote"]["carregando"]), (list(range(1, 10)), False))


if __name__ == "__main__":
    unittest.main()
