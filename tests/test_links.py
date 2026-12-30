"""Links do Cais: sempre no navegador padrão, com o endereço inteiro, e texto selecionável na janela nativa."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
APP_JS = (RAIZ / "static" / "app.js").read_text(encoding="utf-8")


class TestLinks(unittest.TestCase):
    def test_link_pronto_do_agente_tem_tratador(self):
        # sem linkHandler o xterm abre "about:blank" e o Windows oferece a loja
        self.assertRegex(APP_JS, r"linkHandler: \{ activate: \(_ev, url\) => abrirExterno\(\"url\", url\) \}")
        self.assertNotIn("allowNonHttpProtocols: true", APP_JS)

    def test_janelas_nativas_deixam_selecionar(self):
        fonte = (RAIZ / "app.py").read_text(encoding="utf-8")
        self.assertEqual(fonte.count("webview.create_window("), fonte.count("text_select=True"))

    @unittest.skipUnless(shutil.which("node"), "sem node")
    def test_url_quebrada_em_varias_linhas(self):
        partes = [re.search(r"^const RE_URL = .*$", APP_JS, re.M)[0], re.search(r"^const LINHAS_URL = .*$", APP_JS, re.M)[0],
                  re.search(r"^function urlsDaLinha\(.*?^\}", APP_JS, re.M | re.S)[0]]
        js = "\n".join(partes) + r"""
const COLS = 20;
function tela(linhas) { // [texto, quebrada]; emoji ocupa duas células
  const ls = linhas.map(([s, w]) => {
    const cel = [];
    for (const c of s) { const l = c.codePointAt(0) > 0xffff ? 2 : 1; cel.push([c, l]); if (l === 2) cel.push(["", 0]); }
    while (cel.length < COLS) cel.push(["", 1]);
    return { isWrapped: w, length: COLS, getCell: (i) => ({ getChars: () => cel[i][0], getWidth: () => cel[i][1] }) };
  });
  return { getLine: (y) => ls[y] };
}
const b = tela([["veja https://exemplo", false], [".com/um/caminho/long", true], ["o fim", true], ["🚀 http://a.com/x.", false]]);
console.log(JSON.stringify([1, 2, 3, 4, 5].map((y) => urlsDaLinha(b, y))));
"""
        r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        l1, l2, l3, l4, l5 = json.loads(r.stdout)
        inteira = {"text": "https://exemplo.com/um/caminho/longo", "range": {"start": {"x": 6, "y": 1}, "end": {"x": 1, "y": 3}}}
        self.assertEqual([l1, l2, l3], [[inteira]] * 3)
        self.assertEqual(l4, [{"text": "http://a.com/x", "range": {"start": {"x": 4, "y": 4}, "end": {"x": 17, "y": 4}}}])
        self.assertEqual(l5, [])


if __name__ == "__main__":
    unittest.main()
