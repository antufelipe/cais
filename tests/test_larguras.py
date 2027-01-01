"""Largura dos emojis no terminal (static/larguras.js), conferida no xterm que vai com o Cais."""
import json
import shutil
import subprocess
import unicodedata
import unittest
from pathlib import Path

ESTATICO = Path(__file__).resolve().parent.parent / "static"

_CASOS = r"""
;(async () => {
const X = module.exports.Terminal ? module.exports : globalThis;
const novo = (usar) => { const t = new X.Terminal({ cols: 60, rows: 6, allowProposedApi: true }); const ok = usar && Larguras.usar(t); return { t, ok, w: (s) => new Promise((r) => t.write(s, r)) }; };
const { t, ok, w } = novo(true);
const larg = {};
// tudo na fila do xterm de uma vez: o aviso de cada escrita chega logo depois dela, antes da seguinte
await Promise.all(CARACTERES.map((e) => new Promise((r) => t.write("\x1b[H\x1b[2J" + e, () => { larg[e] = t.buffer.active.cursorX; r(); }))));
// o agente reescreve só um pedaço da linha, contando 2 colunas para o emoji
const redesenho = async (x) => { await x.w("\x1b[H\x1b[2J✨ Pensando muito\x1b[1;4HFeito\x1b[K"); return x.t.buffer.active.getLine(0).translateToString(true); };
// o emoji chega partido em dois pedaços
await w("\x1b[H\x1b[2J👩\u200d"); await w("💻|"); const partido = t.buffer.active.cursorX;
console.log(JSON.stringify({ ok, larg, depois: await redesenho({ t, w }), antes: await redesenho(novo(false)), partido }));
process.exit(0);
})().catch((e) => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "sem node")
class LargurasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.largos = [chr(c) for c in (*range(0x2100, 0x2E80), *range(0x1F000, 0x1FB00)) if unicodedata.east_asian_width(chr(c)) in "WF"]
        cls.um = list("aç─●✳✻⏺⚠é") + ["e\u0301"]
        cls.dois = ["漢", "⚠\ufe0f", "❤\ufe0f", "👍🏽", "👩\u200d💻", "❤\ufe0f\u200d🔥", "🇧🇷", "1\ufe0f\u20e3"]
        js = "globalThis.self = globalThis; globalThis.window = globalThis;\n" + (ESTATICO / "larguras.js").read_text(encoding="utf-8") + "\n"
        js += (ESTATICO / "vendor" / "xterm.js").read_text(encoding="utf-8")
        js += f"\n;const CARACTERES = {json.dumps(cls.um + cls.dois + cls.largos)};" + _CASOS
        p = subprocess.run([shutil.which("node"), "-"], input=js, capture_output=True, text=True, encoding="utf-8", timeout=60)
        if p.returncode:
            raise AssertionError(p.stderr[-3000:])
        cls.r = json.loads(p.stdout)

    def test_o_xterm_aceita_a_tabela(self):
        self.assertTrue(self.r["ok"], "o xterm mudou por dentro: larguras.js não acha mais a tabela dele")

    def test_largura_de_cada_um(self):
        larg = self.r["larg"]
        self.assertEqual({c: larg[c] for c in self.um if larg[c] != 1}, {})
        self.assertEqual({c: larg[c] for c in self.dois + self.largos if larg[c] != 2}, {})
        self.assertEqual(self.r["partido"], 3, "emoji composto que chega em dois pedaços")

    def test_redesenho_parcial_nao_deixa_letra_solta(self):
        self.assertEqual(self.r["depois"], "✨ Feito")
        self.assertNotEqual(self.r["antes"], "✨ Feito", "sem a tabela sobra letra: se isto mudar, larguras.js pode sair")


if __name__ == "__main__":
    unittest.main()
