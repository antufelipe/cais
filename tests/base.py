"""Base dos testes: data dir e ~/.claude/projects isolados em pasta temporária."""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Variáveis que uma aba do Cais põe no ambiente do agente (co/launcher.py). Rodar a suíte de dentro de uma aba
# herdaria CO_DATA_DIR (a pasta de dados do app real: criar_app() apaga lá os mcp-*.json do túnel cuja porta
# não responde), CO_HOOK_PORTA/CO_HOOK_TOKEN (o app real) e CO_TID (uma aba real). Nenhum teste pode vê-las.
VARIAVEIS_HERDADAS = ("CO_HOOK_PORTA", "CO_HOOK_TOKEN", "CO_TID", "CO_HUB_ID", "CO_ORIGEM", "CO_SESSAO_ALVO")

for _k in VARIAVEIS_HERDADAS:
    os.environ.pop(_k, None)
# rede para quem não herda de TesteIsolado: a pasta de dados padrão nunca é a do app (temporária do processo)
_DADOS_PROCESSO = tempfile.mkdtemp(prefix="cais-testes-")
os.environ["CO_DATA_DIR"] = str(Path(_DADOS_PROCESSO) / "data")
# e a pasta de dados do sistema (config.pasta_de_dados_do_sistema, em qualquer um deles): ali o cais.py procura o banco da versão antiga
os.environ["LOCALAPPDATA"] = str(Path(_DADOS_PROCESSO) / "local")
# pastas dos agentes do OpenBot (kit de boas-vindas, co/membros.py): nunca a ~/OpenBot real
os.environ["OPENBOT_AGENTS_DIR"] = str(Path(_DADOS_PROCESSO) / "openbot-agents")
atexit.register(shutil.rmtree, _DADOS_PROCESSO, True)


WINDOWS = sys.platform == "win32"
DISCO_IGNORA_CAIXA = sys.platform in ("win32", "darwin")


def so_windows(motivo: str):
    """Marca o teste do que só existe no Windows. O motivo diz onde o equivalente é testado, ou por que não há."""
    return unittest.skipUnless(WINDOWS, f"só Windows: {motivo}")


so_powershell = so_windows("texto exato da linha do PowerShell; a do zsh está em test_unix.LinhaTests e AbaTests")


def linha_da_aba(lanc) -> str:
    """O que a aba roda: no Windows, o último argumento do PowerShell; fora dele, a variável que o zsh lê."""
    return lanc.argv[-1] if WINDOWS else lanc.env.get("CO_CMD_INICIAL") or lanc.argv[-1]


def parar_temporizadores(app, limite: float = 10.0) -> None:
    """Chamar antes de fechar o banco. Cancelar não basta: o Timer do túnel que já disparou sai da lista do app, e fechar o
    SQLite com ele no meio de uma leitura derruba o processo. Espera os que estão rodando; um deles pode marcar outro."""
    fim = time.monotonic() + limite
    while True:
        app.state.cancelar_timers_tunel()
        vivos = [x for x in threading.enumerate() if isinstance(x, threading.Timer) and x.function.__module__ == "co.server"]
        if not vivos:
            return
        for x in vivos:
            x.cancel()
            x.join(max(0.0, fim - time.monotonic()))
        if time.monotonic() > fim:
            raise AssertionError(f"temporizadores ainda rodando: {vivos}")


class TesteIsolado(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp = Path(self._tmp.name)
        self._env = dict(os.environ)
        os.environ["CO_DATA_DIR"] = str(self.tmp / "data")
        os.environ["LOCALAPPDATA"] = str(self.tmp / "local")
        os.environ["CO_CLAUDE_PROJECTS"] = str(self.tmp / "projects")
        os.environ["OPENBOT_AGENTS_DIR"] = str(self.tmp / "openbot-agents")
        os.environ["CO_FILA_AUTO"] = "0"  # fila de mensagens: os testes chamam passo(), sem thread
        os.environ["CO_VIGIAS_AUTO"] = "0"  # avisos aos bots: os testes chamam passo_vigias()
        os.environ["CO_TUNEL_AUTO"] = "0"  # entrega automática do túnel (timers): só nos testes que a ligam
        for k in VARIAVEIS_HERDADAS:
            os.environ.pop(k, None)
        self.pasta_hub = self.tmp / "Meu Hub.Teste"
        self.pasta_hub.mkdir()

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        self._tmp.cleanup()
