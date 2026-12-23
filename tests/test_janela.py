"""Tamanho e posição da janela principal (co/janela.py)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from co import janela


class JanelaTests(unittest.TestCase):
    def test_arquivo_ruim_ou_janela_minuscula_vale_como_nenhum(self):
        arq = Path(tempfile.mkdtemp()) / "janela.json"
        self.assertIsNone(janela.ler(arq))
        for ruim in ("{", "[]", '{"normal": [1, 2]}', '{"normal": [0, 0, 160, 28]}', '{"normal": ["a", 0, 900, 900]}'):
            arq.write_text(ruim, encoding="utf-8")
            self.assertIsNone(janela.ler(arq), ruim)
        arq.write_text(json.dumps({"normal": [-1200, 40, 100, 900], "maximizada": True}), encoding="utf-8")
        self.assertEqual(janela.ler(arq), {"normal": [-1200, 40, 100, 900], "maximizada": True})  # monitor à esquerda: x negativo


if __name__ == "__main__":
    unittest.main()
