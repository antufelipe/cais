"""Base dos testes: data dir e ~/.claude/projects isolados em pasta temporária."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class TesteIsolado(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp = Path(self._tmp.name)
        self._env = dict(os.environ)
        os.environ["CO_DATA_DIR"] = str(self.tmp / "data")
        os.environ["CO_CLAUDE_PROJECTS"] = str(self.tmp / "projects")
        os.environ["CO_TUNEL_AUTO"] = "0"  # entrega automática do túnel (timers): só nos testes que a ligam
        for k in ("CO_HUB_ID", "CO_ORIGEM", "CO_SESSAO_ALVO"):
            os.environ.pop(k, None)
        self.pasta_hub = self.tmp / "Meu Hub.Teste"
        self.pasta_hub.mkdir()

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()
