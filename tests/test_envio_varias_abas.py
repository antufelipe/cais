"""Enviar para várias abas (static/compositor.js): o texto só sai da caixa quando todas receberam, e repetir não duplica."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

JS = (Path(__file__).resolve().parent.parent / "static" / "compositor.js").read_text(encoding="utf-8")
FUNCOES = ("porNaFila", "enviarPara", "alvos", "envioDe", "largarParcial", "conferirParcial", "enviar", "mandarPara", "concluirEnvio")

_BASE = r"""
const nada = () => {}, tx = (k) => k, txp = (k, n, v) => (v ? `${k}:${n}:${v.abas}` : k);
const montar = nada, pintarDestino = nada, pintarEnviar = nada, autoAltura = nada, fecharPop = nada, pintarFila = nada, grupoDaAba = () => null, membrosVivos = () => [];
const historico = []; const guardarHistorico = (x) => historico.push(x);
let avisos = []; const toast = (msg, tipo, op) => avisos.push({ msg, op });
const sincronizarTerminais = async () => {};
const estado = { terminais: new Map() };
let rede = {}, servidor = new Map(); // chave → texto: o que o servidor guardou
const dialogos = new Set(), escritos = [], filaLigada = new Set();
const temFila = (t) => filaLigada.has(t.info.tid), ocupado = (t) => filaLigada.has(t.info.tid), dialogoAberto = (t) => dialogos.has(t.info.tid);
const escreverNoPty = (t, texto) => { if (rede[t.info.tid] === "fora") return false; escritos.push(`${t.info.tid}:${texto}`); return true; };
let noMeio = null; // o que a pessoa faz enquanto o servidor responde
async function api(_m, url, corpo) {
  const tid = url.split("/")[3], modo = rede[tid];
  if (noMeio) { const f = noMeio; noMeio = null; await null; f(); }
  if (modo === "recusa") throw Object.assign(new Error("cheia"), { status: 409 });
  const repetida = servidor.has(corpo.chave);
  if (!repetida) { servidor.set(corpo.chave, `${tid}:${corpo.texto}`); escritos.push(`${tid}:${corpo.texto}`); }
  if (modo === "sem_resposta") throw Object.assign(new Error("rede"), { status: 0 });
  return { id: 1, repetida };
}
function aba(tid) {
  const t = { info: { tid, titulo: tid.toUpperCase(), vivo: true, fila: [] } };
  t.cmp = { texto: { value: "", focus: nada }, destinoModo: "aba", destinoTids: [], envio: null, enviandoAgora: false };
  estado.terminais.set(tid, t); return t;
}
function cena(texto, destino = ["a", "b", "c"]) {
  estado.terminais.clear(); rede = {}; servidor = new Map(); dialogos.clear(); filaLigada.clear(); escritos.length = 0; avisos = []; historico.length = 0;
  const a = aba("a"); aba("b"); aba("c");
  a.cmp.texto.value = texto; a.cmp.destinoModo = "lista"; a.cmp.destinoTids = destino;
  return a;
}
const mandar = (t) => enviar(t, { agora: false });
const ver = (t) => ({ caixa: t.cmp.texto.value, modo: t.cmp.destinoModo, faltam: [...t.cmp.destinoTids], escritos: [...escritos] });
"""

_CASOS = r"""
const r = {};
let t = cena("oi"); await mandar(t); r.todas = ver(t); r.voltou = avisos.at(-1).msg;

t = cena("oi"); rede.b = "fora"; await mandar(t); r.parcial = ver(t); r.aviso = avisos.at(-1).msg;
await mandar(t); r.aindaFora = ver(t);
rede.b = null; await mandar(t); r.repetida = ver(t); avisos.at(-1).op.acao.fn(); r.manter = ver(t).faltam;

t = cena("oi"); filaLigada.add("b"); rede.b = "sem_resposta"; await mandar(t); r.incerta = ver(t);
rede.b = null; await mandar(t); r.incertaRepetida = ver(t);

t = cena("oi"); filaLigada.add("b"); rede.b = "recusa"; await mandar(t); r.recusada = ver(t);

t = cena("oi"); rede = { a: "fora", b: "fora", c: "fora" }; await mandar(t); r.nenhuma = ver(t);

t = cena("oi"); dialogos.add("c"); await mandar(t); r.comDialogo = ver(t);
avisos.find((x) => x.op?.acoes).op.acoes[1].fn(); r.mesmoAssim = ver(t);

t = cena("oi"); rede.b = "fora"; await mandar(t); estado.terminais.delete("b"); await mandar(t); r.fechou = ver(t);

t = cena("oi"); rede.b = "fora"; await mandar(t); t.cmp.texto.value = ""; largarParcial(t); r.apagou = ver(t);

t = cena("oi"); rede.b = "fora"; await mandar(t); rede.b = null; t.cmp.texto.value = "oi, corrigido"; await mandar(t); r.editou = ver(t);

t = cena("oi"); rede.b = "fora"; await mandar(t); rede.b = null; t.cmp.destinoTids = ["a", "b", "c"]; await mandar(t); r.escolheuTodas = ver(t);

t = cena("só aqui", ["a"]); dialogos.add("a"); await mandar(t); r.umaComDialogo = ver(t); avisos[0].op.acoes[1].fn(); r.umaMesmoAssim = ver(t);

// a pessoa escreve enquanto o servidor responde (a aba b está na fila: a resposta demora)
const digitar = (t, x) => () => { t.cmp.texto.value = x; if (!x) largarParcial(t); };
const acao = () => avisos.at(-1).op.acao.fn();
t = cena("oi", ["b"]); filaLigada.add("b"); noMeio = digitar(t, "outra coisa"); await mandar(t); r.digitouUma = ver(t); r.digitouUmaHist = [...historico];
t = cena("oi"); filaLigada.add("b"); noMeio = digitar(t, "outra coisa"); await mandar(t); r.digitouTodas = ver(t);
t = cena("oi {{cursor}}!"); filaLigada.add("b"); await mandar(t); r.cursor = ver(t);
t = cena("oi {{cursor}}!"); filaLigada.add("b"); rede.b = "recusa"; await mandar(t); r.cursorParcial = ver(t);
t = cena("oi"); filaLigada.add("b"); rede.b = "recusa"; noMeio = digitar(t, "outra coisa"); await mandar(t); r.digitouParcial = ver(t); r.digitouParcialHist = [...historico];
const repetir = avisos.at(-1).op.acao.fn;
await mandar(t); r.novaSoAqui = ver(t); // o texto novo vai só para esta aba
t.cmp.texto.value = "terceira"; rede.b = null; repetir(); await new Promise((ok) => setTimeout(ok, 5)); r.repetiuPeloAviso = ver(t);
repetir(); await new Promise((ok) => setTimeout(ok, 5)); r.repetiuDeNovo = ver(t);
t = cena("oi"); filaLigada.add("b"); rede.b = "recusa"; noMeio = digitar(t, ""); await mandar(t); r.apagouNoMeio = ver(t); r.apagouNoMeioAviso = avisos.at(-1).msg;
t = cena("oi", ["b"]); filaLigada.add("b"); rede.b = "recusa"; noMeio = digitar(t, "outra coisa"); await mandar(t); r.nadaSaiu = ver(t); r.nadaSaiuHist = [...historico];
// texto trocado pelo app depois de um envio pela metade (histórico, sugestão)
t = cena("oi"); rede.b = "fora"; await mandar(t); t.cmp.texto.value = "antiga"; conferirParcial(t); r.historico = ver(t);
t = cena("oi"); rede.b = "fora"; await mandar(t); conferirParcial(t); r.mesmoTexto = ver(t);
// "mesmo assim" clicado depois de a repetição já ter chegado
t = cena("oi"); dialogos.add("c"); await mandar(t); const forcar = avisos.find((x) => x.op?.acoes).op.acoes[1].fn; dialogos.clear(); await mandar(t); forcar(); r.forcarTarde = ver(t);
console.log(JSON.stringify(r));
"""


@unittest.skipUnless(shutil.which("node"), "sem node")
class EnvioVariasAbasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        partes = [re.search(rf"^  const {f} = .*$", JS, re.M)[0] for f in ("novaChave", "semCursor", "nomesDasAbas")]
        partes += [re.search(rf"^  (?:async )?function {f}\(.*?^  \}}", JS, re.M | re.S)[0] for f in FUNCOES]
        codigo = _BASE + "\n".join(partes) + "\n(async () => {" + _CASOS + "})().catch((e) => { console.error(e); process.exit(1); });"
        p = subprocess.run([shutil.which("node"), "-"], input=codigo, capture_output=True, text=True, encoding="utf-8", timeout=30)
        if p.returncode:
            raise AssertionError(p.stderr)
        cls.r = json.loads(p.stdout)

    def test_todas_receberam_esvazia_a_caixa(self):
        self.assertEqual(self.r["todas"], {"caixa": "", "modo": "aba", "faltam": [], "escritos": ["a:oi", "b:oi", "c:oi"]})
        self.assertEqual(self.r["voltou"], "cmpEnviadoVarias")

    def test_uma_falhou_o_texto_fica_so_para_ela(self):
        self.assertEqual(self.r["parcial"], {"caixa": "oi", "modo": "lista", "faltam": ["b"], "escritos": ["a:oi", "c:oi"]})
        self.assertEqual(self.r["aviso"], "cmpEnviadoFalta:1:B")
        self.assertEqual(self.r["aindaFora"], self.r["parcial"])
        self.assertEqual(self.r["repetida"], {"caixa": "", "modo": "aba", "faltam": [], "escritos": ["a:oi", "c:oi", "b:oi"]})
        self.assertEqual(self.r["manter"], ["a", "b", "c"], "manter o destino volta ao que foi escolhido no começo")

    def test_sem_resposta_do_servidor_repete_sem_duplicar(self):
        self.assertEqual((self.r["incerta"]["caixa"], self.r["incerta"]["faltam"]), ("oi", ["b"]))
        self.assertEqual(self.r["incertaRepetida"]["caixa"], "")
        self.assertEqual(self.r["incertaRepetida"]["escritos"].count("b:oi"), 1)

    def test_recusada_e_nenhuma(self):
        self.assertEqual((self.r["recusada"]["caixa"], self.r["recusada"]["faltam"]), ("oi", ["b"]))
        self.assertEqual((self.r["nenhuma"]["caixa"], self.r["nenhuma"]["faltam"]), ("oi", ["a", "b", "c"]))

    def test_enviar_mesmo_assim_conclui_a_que_faltava(self):
        self.assertEqual((self.r["comDialogo"]["caixa"], self.r["comDialogo"]["faltam"]), ("oi", ["c"]))
        self.assertEqual((self.r["mesmoAssim"]["caixa"], self.r["mesmoAssim"]["escritos"]), ("", ["a:oi", "b:oi", "c:oi"]))
        self.assertEqual((self.r["umaComDialogo"]["caixa"], self.r["umaMesmoAssim"]["caixa"]), ("só aqui", ""))

    def test_a_que_faltava_fechou_nao_manda_para_esta(self):
        self.assertEqual(self.r["fechou"], {"caixa": "oi", "modo": "aba", "faltam": [], "escritos": ["a:oi", "c:oi"]})

    def test_apagar_ou_mudar_o_texto(self):
        self.assertEqual((self.r["apagou"]["modo"], self.r["apagou"]["faltam"]), ("aba", []))
        self.assertEqual(self.r["editou"]["escritos"], ["a:oi", "c:oi", "b:oi, corrigido"])
        self.assertEqual(self.r["escolheuTodas"]["escritos"], ["a:oi", "c:oi", "b:oi"])

    def test_texto_novo_enquanto_o_servidor_responde_fica_na_caixa(self):
        self.assertEqual(self.r["digitouUma"], {"caixa": "outra coisa", "modo": "lista", "faltam": ["b"], "escritos": ["b:oi"]}, "o destino que a pessoa escolheu continua")
        self.assertEqual(self.r["digitouUmaHist"], ["oi"])
        self.assertEqual(self.r["digitouTodas"], {"caixa": "outra coisa", "modo": "aba", "faltam": [], "escritos": ["a:oi", "b:oi", "c:oi"]})
        self.assertEqual(self.r["nadaSaiu"]["caixa"], "outra coisa")
        self.assertEqual(self.r["nadaSaiuHist"], ["oi"], "o texto que não saiu não se perde")

    def test_cursor_do_snippet_nao_conta_como_texto_novo(self):
        self.assertEqual(self.r["cursor"], {"caixa": "", "modo": "aba", "faltam": [], "escritos": ["a:oi !", "b:oi !", "c:oi !"]})
        self.assertEqual((self.r["cursorParcial"]["caixa"], self.r["cursorParcial"]["faltam"]), ("oi {{cursor}}!", ["b"]))

    def test_texto_novo_nao_herda_as_abas_que_faltavam(self):
        self.assertEqual(self.r["digitouParcial"], {"caixa": "outra coisa", "modo": "aba", "faltam": [], "escritos": ["a:oi", "c:oi"]})
        self.assertEqual(self.r["digitouParcialHist"], ["oi"])
        self.assertEqual(self.r["novaSoAqui"]["escritos"], ["a:oi", "c:oi", "a:outra coisa"])
        self.assertEqual((self.r["historico"]["modo"], self.r["historico"]["faltam"]), ("aba", []))
        self.assertEqual(self.r["mesmoTexto"]["faltam"], ["b"])
        self.assertEqual((self.r["apagouNoMeio"]["caixa"], self.r["apagouNoMeio"]["modo"]), ("", "aba"))
        self.assertEqual(self.r["apagouNoMeioAviso"], "cmpEnviadoFalta:1:B", "apagar a caixa não esconde que uma aba não recebeu")

    def test_repetir_pelo_aviso_nao_mexe_na_caixa_nem_duplica(self):
        esperado = {"caixa": "terceira", "modo": "aba", "faltam": [], "escritos": ["a:oi", "c:oi", "a:outra coisa", "b:oi"]}
        self.assertEqual(self.r["repetiuPeloAviso"], esperado)
        self.assertEqual(self.r["repetiuDeNovo"], esperado)
        self.assertEqual(self.r["forcarTarde"]["escritos"], ["a:oi", "b:oi", "c:oi"])


if __name__ == "__main__":
    unittest.main()
