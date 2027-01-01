"""Distribuir tarefas, a parte da janela (static/distribuir.js): ler a lista, montar o texto de cada aba e decidir o que se repete."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ESTATICO = Path(__file__).resolve().parent.parent / "static"
JS = (ESTATICO / "distribuir.js").read_text(encoding="utf-8")

_CASOS = r"""
const P = globalThis.Distribuir.puro, r = {};
const L = (s) => P.listasDoTexto(s);
r.simples = L("Plano:\n\n- Corrigir login\n- Escrever testes\n* [ ] Revisar textos\n\nQuer que eu comece?");
r.numerada = L("1. Um\n2) Dois\n\n3. Três");
r.subitens = L("1. Login\n   - validar e-mail\n   - limpar erro\n2. Busca\n- filtro\n- ordem\n3. Fim");
r.duas = L("- a\n- b\n\n## Depois\n\n1. c\n2. d");
r.codigo = L("```\n- não\n- é lista\n```\n\n- rodar:\n  ```\n  - x\n  ```\n- fim");
r.cercaNoFim = L("- a\n- b\n```\n- c\n- d\n```");
r.umaSo = L("- só uma"); r.nada = L("texto - com traço\n--\n-sem espaço\n2026. não"); r.vazio = L("");
r.windows = L("- a\r\n- b\r\n");
r.continua = L("- primeira linha\ncontinua aqui\n- outra\n\nparágrafo solto");
r.escrito = P.itensEscritos("corrigir login\n\n  escrever testes  \n- revisar");
r.escritoLista = P.itensEscritos("- a\n  - a1\n- b");
r.compor = [P.compor(" Parte A ", " não publicar nada "), P.compor("Parte B", ""), P.compor("/clear", "x"), P.compor("#12 corrigir", ""), P.compor("!rm", ""), P.compor("  ", "x")];

let n = 0; const chave = () => `chave-${++n}`;
const dA = { tid: "a", sid: "s1", tipo: "fila" }, dB = { tid: "b", sid: "s2", tipo: "fila" };
const novas = () => ["Parte A", "Parte B", "Parte C"].map(P.novaLinha);
let ls = novas(); P.escolher(ls[0], dA); P.escolher(ls[1], dB);
let p = P.pedido(7, P.paraEnviar(ls), "não publicar", chave);
r.pedido = JSON.parse(JSON.stringify(p));
r.duranteOEnvio = [P.paraEnviar(ls).length, P.paraRepetir(ls).length];
P.aplicar(ls[0], { situacao: "fila" }); P.aplicar(ls[1], { situacao: "falhou", motivo: "cheia" });
let rep = P.paraRepetir(ls); r.repetir = rep.map((l) => l.texto);
p = P.pedido(7, rep, "não publicar", chave); r.repetida = p.linhas.map((x) => [x.chave, x.tid, x.texto]);
P.aplicar(ls[1], { situacao: "entregue" }); r.depois = [P.paraRepetir(ls).length, P.paraEnviar(ls).length];

// incerta não entra; sem registro depois de aceita também é incerta; nunca aceita = falhou
const caso = (...rs) => { const l = P.novaLinha("x"); P.escolher(l, dA); P.pedido(7, [l], "", chave); for (const x of rs) P.aplicar(l, x); return [l.sit, l.motivo, P.paraRepetir([l]).length, P.paraEnviar([l]).length]; };
r.incerta = caso({ situacao: "enviando" }, { situacao: "conferir", motivo: "sem_confirmacao" });
r.reiniciou = caso({ situacao: "fila" }, { situacao: "desconhecida" });
r.naoChegou = caso({ situacao: "desconhecida" });

// destino: fechou, outra conversa, outro projeto; título não conta; a entregue não perde o destino
const abas = (o) => new Map(Object.entries(o));
const ver = (mapa, antes = null) => { const l = P.novaLinha("x"); P.escolher(l, { ...dA }); if (antes) l.sit = antes; const mudou = P.conferirDestino(l, mapa, 7); return [mudou, l.sit, l.motivo, P.paraEnviar([l]).length]; };
r.mesma = ver(abas({ a: { sid: "s1", hub: 7 } }));
r.fechada = ver(abas({})); r.outra = ver(abas({ a: { sid: "s9", hub: 7 } })); r.projeto = ver(abas({ a: { sid: "s1", hub: 8 } }));
r.entregue = ver(abas({}), "entregue"); r.falhouEFechou = ver(abas({}), "falhou");

// trocar o destino de uma linha que esteve na fila leva a chave antiga; se nunca entrou, não
let l = P.novaLinha("x"); P.escolher(l, dA); P.pedido(7, [l], "", chave); P.aplicar(l, { situacao: "fila" }); const velha = l.chave;
P.aplicar(l, { situacao: "sem_destino", motivo: "outra_conversa" }); r.semDestino = [l.destino, P.paraEnviar([l]).length];
P.escolher(l, dB); p = P.pedido(7, [l], "", chave); r.troca = [p.linhas[0].anterior === velha, p.linhas[0].chave !== velha];
P.aplicar(l, { situacao: "falhou", motivo: "cheia" }); P.escolher(l, dA); r.trocaDeNovo = P.pedido(7, [l], "", chave).linhas[0].anterior === velha;
P.aplicar(l, { situacao: "entregue", vale: velha }); r.valeAntiga = [l.chave === velha, l.sit, l.destino?.tid];
// outro agente nunca entra no envio
l = P.novaLinha("x"); P.escolher(l, { tid: "c", sid: null, tipo: "manual" }); r.manual = P.paraEnviar([l]).length;
r.contar = P.contar(ls);
console.log(JSON.stringify(r));
"""


@unittest.skipUnless(shutil.which("node"), "sem node")
class DistribuirJsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = subprocess.run([shutil.which("node"), "-"], input=JS + _CASOS, capture_output=True, text=True, encoding="utf-8", timeout=30)
        if p.returncode:
            raise AssertionError(p.stderr)
        cls.r = json.loads(p.stdout)

    def test_le_a_lista(self):
        r = self.r
        self.assertEqual(r["simples"], [["Corrigir login", "Escrever testes", "Revisar textos"]])
        self.assertEqual(r["numerada"], [["Um", "Dois", "Três"]])
        self.assertEqual(r["subitens"], [["Login\n- validar e-mail\n- limpar erro", "Busca\n- filtro\n- ordem", "Fim"]])
        self.assertEqual(r["duas"], [["a", "b"], ["c", "d"]])
        self.assertEqual(r["codigo"], [["rodar:\n```\n- x\n```", "fim"]])
        self.assertEqual(r["cercaNoFim"], [["a", "b"]])
        self.assertEqual((r["umaSo"], r["nada"], r["vazio"]), ([], [], []))
        self.assertEqual(r["windows"], [["a", "b"]])
        self.assertEqual(r["continua"], [["primeira linha\ncontinua aqui", "outra"]])

    def test_lista_escrita_pela_pessoa(self):
        self.assertEqual(self.r["escrito"], ["corrigir login", "escrever testes", "revisar"])
        self.assertEqual(self.r["escritoLista"], ["a\n- a1", "b"])

    def test_texto_de_cada_aba(self):
        self.assertEqual(self.r["compor"], ["Parte A\n\nnão publicar nada", "Parte B", "- /clear\n\nx", "- #12 corrigir", "- !rm", ""])
        self.assertEqual(self.r["pedido"], {"hub_id": 7, "linhas": [
            {"chave": "chave-1", "tid": "a", "session_id": "s1", "texto": "Parte A\n\nnão publicar", "anterior": None},
            {"chave": "chave-2", "tid": "b", "session_id": "s2", "texto": "Parte B\n\nnão publicar", "anterior": None}]})
        self.assertEqual(self.r["duranteOEnvio"], [0, 0])

    def test_repetir_so_a_que_falhou_com_a_mesma_chave(self):
        self.assertEqual(self.r["repetir"], ["Parte B"])
        self.assertEqual(self.r["repetida"], [["chave-2", "b", "Parte B\n\nnão publicar"]])
        self.assertEqual(self.r["depois"], [0, 0])
        self.assertEqual(self.r["contar"], {"total": 3, "destino": 2, "entregue": 1, "espera": 1, "falhou": 0, "conferir": 0, "sem": 0, "inserida": 0})

    def test_incerta_nunca_se_repete(self):
        self.assertEqual(self.r["incerta"], ["conferir", "sem_confirmacao", 0, 0])
        self.assertEqual(self.r["reiniciou"], ["conferir", "sem_registro", 0, 0])
        self.assertEqual(self.r["naoChegou"], ["falhou", "nao_chegou", 1, 0])

    def test_destino_preso_a_conversa(self):
        self.assertEqual(self.r["mesma"], [False, "", None, 1])
        self.assertEqual(self.r["fechada"], [True, "sem_destino", "fechada", 0])
        self.assertEqual(self.r["outra"], [True, "sem_destino", "outra_conversa", 0])
        self.assertEqual(self.r["projeto"], [True, "sem_destino", "outro_projeto", 0])
        self.assertEqual(self.r["entregue"][:2], [False, "entregue"])
        self.assertEqual(self.r["falhouEFechou"][:2], [True, "sem_destino"])

    def test_trocar_de_aba_tira_a_antiga(self):
        self.assertEqual(self.r["semDestino"], [None, 0])
        self.assertEqual((self.r["troca"], self.r["trocaDeNovo"]), ([True, True], True))
        self.assertEqual(self.r["valeAntiga"], [True, "entregue", "a"], "a linha mostra a aba que recebeu, não a nova")
        self.assertEqual(self.r["manual"], 0)


class TextosTests(unittest.TestCase):
    def test_todas_as_chaves_existem_nos_dois_idiomas(self):
        usadas = set(re.findall(r'"(dist[A-Z]\w*)"', JS))
        servidor = (ESTATICO.parent / "co" / "distribuir.py").read_text(encoding="utf-8")
        usadas |= {f"distInserir_{m}" for m in re.findall(r'nao\("(\w+)"\)', servidor)}
        usadas |= {f"distFalhou_{m}" for m in re.findall(r'_r\("falhou", "(\w+)"\)', servidor)} | {"distFalhou_cheia", "distFalhou_grande", "distFalhou_erro"}
        usadas |= {f"distSem_{m}" for m in re.findall(r'_r\("sem_destino", "(\w+)"\)', servidor)} | {"distSem_reaberta", "distSem_removida"}
        usadas |= {f"distSit_{s}" for s in ("mandando", "fila", "enviando", "entregue", "falhou", "conferir", "sem_destino", "inserida")}
        usadas -= {"distFalhou", "distConferir", "distSem"}  # prefixos
        for lingua in ("pt-BR", "en"):
            texto = (ESTATICO / "i18n" / f"{lingua}.js").read_text(encoding="utf-8")
            self.assertEqual([k for k in sorted(usadas) if f'"{k}":' not in texto], [], lingua)


if __name__ == "__main__":
    unittest.main()
