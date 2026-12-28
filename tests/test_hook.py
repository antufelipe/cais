from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from tests.base import TesteIsolado
from tests.test_sessions import escrever_transcript

from co import config, hook
from co.store import Store

RAIZ = Path(__file__).resolve().parents[1]


class HookTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()
        self.store.definir_preferencia(hook.PREF_COPIA, True)
        self.hub = self.store.adicionar_hub("Hub", str(self.pasta_hub))
        self.transcript = self.tmp / "projects" / "x" / "sid.jsonl"
        escrever_transcript(self.transcript, ["primeiro"])

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def ev(self, tipo, sid="sid", **extra):
        base = {
            "session_id": sid,
            "hook_event_name": tipo,
            "cwd": str(self.pasta_hub),
            "transcript_path": str(self.transcript),
        }
        base.update(extra)
        hook.processar(base, self.store)

    def test_ciclo_completo(self):
        self.ev("SessionStart", source="startup")
        s = self.store.sessao("sid")
        self.assertEqual(s["hub_id"], self.hub["id"])
        self.assertEqual(s["origem"], "novo")

        self.ev("UserPromptSubmit", prompt="<command-name>/clear</command-name>")
        self.assertIsNone(self.store.sessao("sid")["titulo"])
        self.ev("UserPromptSubmit", prompt="Corrigir o bug do relatório")
        self.ev("UserPromptSubmit", prompt="outro")
        self.assertEqual(self.store.sessao("sid")["titulo"], "Corrigir o bug do relatório")

        self.ev("Stop")
        cks = self.store.checkpoints("sid")
        self.assertEqual(len(cks), 1)
        self.assertEqual(cks[0]["prompt_resumo"], "outro")
        espelho = Path(self.store.sessao("sid")["espelho_path"])
        self.assertEqual(espelho.read_bytes(), self.transcript.read_bytes())
        self.assertTrue(str(espelho).startswith(str(config.espelhos_dir())))

        self.ev("Stop")  # nada mudou: sem checkpoint novo
        self.assertEqual(len(self.store.checkpoints("sid")), 1)

        escrever_transcript(self.transcript, ["primeiro", "segundo"])
        self.ev("Stop")
        self.assertEqual(len(self.store.checkpoints("sid")), 2)

        self.ev("SessionEnd", reason="prompt_input_exit")
        s = self.store.sessao("sid")
        self.assertIsNotNone(s["encerrada_em"])
        self.assertEqual(s["motivo_fim"], "prompt_input_exit")

    def test_fork_liga_ao_pai(self):
        env = {"CO_ORIGEM": "fork", "CO_SESSAO_ALVO": "pai", "CO_HUB_ID": str(self.hub["id"])}
        with mock.patch.dict(os.environ, env):
            self.ev("SessionStart", sid="filha", source="resume")
        s = self.store.sessao("filha")
        self.assertEqual(s["origem"], "fork")
        self.assertEqual(s["pai_session_id"], "pai")

    def test_fork_pelo_source(self):
        with mock.patch.dict(os.environ, {"CO_SESSAO_ALVO": "pai"}):
            self.ev("SessionStart", sid="filha2", source="fork")
        self.assertEqual(self.store.sessao("filha2")["origem"], "fork")
        self.assertEqual(self.store.sessao("filha2")["pai_session_id"], "pai")

    def test_resume_mesma_sessao(self):
        with mock.patch.dict(os.environ, {"CO_ORIGEM": "resume", "CO_SESSAO_ALVO": "sid"}):
            self.ev("SessionStart", source="resume")
        self.assertEqual(self.store.sessao("sid")["origem"], "resume")

    def test_cwd_fora_de_hub(self):
        hook.processar({"session_id": "z", "hook_event_name": "SessionStart", "cwd": str(self.tmp)}, self.store)
        self.assertIsNone(self.store.sessao("z")["hub_id"])

    def test_payloads_novos_e_tid(self):
        with mock.patch.dict(os.environ, {"CO_TID": "aba1"}):
            self.ev("SessionStart", source="startup", model="claude-opus-5-5")
            self.ev("Notification", notification_type="permission_prompt", message="Permitir " + "b" * 400, title="t")
            self.ev("Stop", last_assistant_message="Feito. " + "y" * 400, stop_hook_active=False)
            self.ev("StopFailure", error="rate_limit", error_details="429 " + "z" * 400)
        eventos = self.store.eventos_do_terminal("aba1")
        self.assertEqual([e["tipo"] for e in eventos], ["StopFailure", "Stop", "Notification", "SessionStart"])
        falha, stop, notif, inicio = (e["payload"] for e in eventos)
        self.assertEqual(inicio["model"], "claude-opus-5-5")
        self.assertEqual(notif["notification_type"], "permission_prompt")
        self.assertLessEqual(len(notif["message"]), hook.RESUMO_EVENTO)
        self.assertTrue(stop["last_assistant_message"].startswith("Feito.") and len(stop["last_assistant_message"]) <= 300)
        self.assertEqual(falha["error"], "rate_limit")
        self.assertLessEqual(len(falha["error_details"]), 300)
        self.assertEqual(self.store.sessao_atual_do_terminal("aba1"), "sid")
        self.ev("UserPromptSubmit", prompt="sem aba")  # sem CO_TID: evento sem tid
        self.assertEqual(len(self.store.eventos_do_terminal("aba1")), 4)

    def _rodar_entry(self, stdin: bytes) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(RAIZ / "hook_entry.py"), "--data-dir", os.environ["CO_DATA_DIR"]],
            input=stdin,
            capture_output=True,
            env=dict(os.environ),
            timeout=30,
        )

    def test_entrada_real_nunca_falha_nem_imprime(self):
        """Roda o hook_entry.py como o Claude roda: stdin JSON, stdout vazio, exit 0."""
        dado = {"session_id": "e2e", "hook_event_name": "SessionStart", "cwd": str(self.pasta_hub), "source": "startup"}
        r = self._rodar_entry(json.dumps(dado).encode("utf-8"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"")
        outro = Store()
        try:
            self.assertIsNotNone(outro.sessao("e2e"))
        finally:
            outro.close()

        # Stop real: espelho + checkpoint + busca, rápido e calado.
        t = self.tmp / "projects" / "y" / "e2e.jsonl"
        escrever_transcript(t, [f"prompt {i} " + "x" * 2000 for i in range(9)])
        dado = {"session_id": "e2e", "hook_event_name": "Stop", "cwd": str(self.pasta_hub),
                "transcript_path": str(t), "last_assistant_message": "ok"}
        inicio = time.perf_counter()
        r = self._rodar_entry(json.dumps(dado).encode("utf-8"))
        duracao = time.perf_counter() - inicio
        self.assertEqual((r.returncode, r.stdout), (0, b""), r.stderr)
        self.assertLess(duracao, 3.0, "o hook atrasa o Claude")  # inclui a partida do Python
        outro = Store()
        try:
            self.assertEqual(outro.conn.execute("SELECT n_prompts FROM busca_arquivos WHERE session_id='e2e'").fetchone()[0], 9)
        finally:
            outro.close()
        self.assertFalse(config.hook_log_path().exists(), "sem erro no hook.log")

        r = self._rodar_entry(b"isso nao e json")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, b"")
        self.assertIn("JSONDecodeError", config.hook_log_path().read_text(encoding="utf-8"))
