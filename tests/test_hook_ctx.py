"""Hook V2 (lote L2): Contexto, processar/pos_processar, --cli, checkpoint incremental, imports."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

from tests.base import TesteIsolado
from tests.test_sessions import escrever_transcript

from co import config, estado, hook, sessions
from co.store import Store

RAIZ = Path(__file__).resolve().parents[1]


class ContextoTests(TesteIsolado):
    def test_do_ambiente_e_coercao(self):
        env = {"CO_TID": "aba9", "CO_HUB_ID": "12", "CO_ORIGEM": "fork", "CO_SESSAO_ALVO": "pai", "CO_CLI": "Codex"}
        ctx = hook.Contexto.do_ambiente(env)
        self.assertEqual(ctx, hook.Contexto("aba9", 12, "fork", "pai", "codex"))
        vazio = hook.Contexto.do_ambiente({})
        self.assertEqual((vazio.tid, vazio.hub_id, vazio.origem, vazio.alvo, vazio.cli),
                         (None, None, "novo", None, "claude"))
        headers = hook.Contexto(tid="", hub_id="abc", origem="", alvo=" ", cli="")
        self.assertEqual((headers.tid, headers.hub_id, headers.origem, headers.alvo, headers.cli),
                         (None, None, "novo", None, "claude"))
        with mock.patch.dict(os.environ, {"CO_TID": "t1", "CO_CLI": "gemini"}):
            self.assertEqual(hook.Contexto.do_ambiente().cli, "gemini")

    def test_resumo_prompt_igual_ao_do_titulo(self):
        from co import titulo

        self.assertEqual(hook.RESUMO_PROMPT, titulo.MAX_PROMPT)

    def test_normalizar_evento(self):
        ev = {"session_id": "s", "hook_event_name": "PermissionRequest", "tool_name": "Bash",
              "tool_input": {"command": "rm -rf build"}}
        n = hook.normalizar_evento(ev, "codex")
        self.assertEqual((n["hook_event_name"], n["notification_type"]), ("Notification", "permission_prompt"))
        self.assertEqual(n["message"], "Bash: rm -rf build")
        self.assertEqual(ev["hook_event_name"], "PermissionRequest", "não altera o original")
        self.assertEqual(hook.normalizar_evento(n), n)  # idempotente
        camel = hook.normalizar_evento({"sessionId": "x", "hookEventName": "Stop"})
        self.assertEqual((camel["session_id"], camel["hook_event_name"]), ("x", "Stop"))
        self.assertEqual(hook.normalizar_evento("lixo"), {})

    def test_permissoes(self):
        self.assertIs(hook.permissoes("claude"), hook.TUDO)
        self.assertIs(hook.permissoes(None), hook.TUDO)
        p = hook.permissoes("codex")
        self.assertFalse(p.espelho or p.busca or p.titulo)
        self.assertIs(hook.permissoes("nao-existe"), hook.NADA)


class ProcessarCtxTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()
        self.store.definir_preferencia(hook.PREF_COPIA, True)
        self.hub = self.store.adicionar_hub("Hub", str(self.pasta_hub))
        self.transcript = self.tmp / "projects" / "x" / "sid.jsonl"
        escrever_transcript(self.transcript, ["primeiro"])

    def tearDown(self) -> None:
        self.store.close()
        sessions.fechar_cache_persistente()
        super().tearDown()

    def ev(self, tipo, sid="sid", **extra):
        base = {"session_id": sid, "hook_event_name": tipo, "cwd": str(self.tmp),
                "transcript_path": str(self.transcript)}
        base.update(extra)
        return base

    def test_ctx_explicito_ignora_o_ambiente(self):
        ctx = hook.Contexto(tid="aba-ctx", hub_id=self.hub["id"], origem="fork", alvo="pai")
        with mock.patch.dict(os.environ, {"CO_TID": "aba-env", "CO_HUB_ID": "999", "CO_ORIGEM": "novo"}):
            hook.processar(self.ev("SessionStart", source="startup"), self.store, ctx)
        s = self.store.sessao("sid")
        self.assertEqual((s["hub_id"], s["origem"], s["pai_session_id"]), (self.hub["id"], "fork", "pai"))
        self.assertEqual(len(self.store.eventos_do_terminal("aba-ctx")), 1)
        self.assertEqual(self.store.eventos_do_terminal("aba-env"), [])

    def test_adiar_pesado_e_pos_processar(self):
        ctx = hook.Contexto(tid="a1", hub_id=self.hub["id"])
        hook.processar(self.ev("SessionStart", source="startup"), self.store, ctx)
        hook.processar(self.ev("UserPromptSubmit", prompt="faz x"), self.store, ctx)
        stop = self.ev("Stop", last_assistant_message="Feito.\n\nTítulo da sessão: Nome do Claude")
        self.assertIsNone(hook.processar(stop, self.store, ctx, adiar_pesado=True))
        s = self.store.sessao("sid")
        self.assertEqual(self.store.checkpoints("sid"), [])
        self.assertIsNone(s["espelho_path"])
        self.assertEqual(self.store.eventos_do_terminal("a1")[0]["tipo"], "Stop", "o evento já conta para o estado")
        hook.pos_processar(stop, self.store, ctx)
        s = self.store.sessao("sid")
        self.assertEqual(len(self.store.checkpoints("sid")), 1)
        self.assertEqual(Path(s["espelho_path"]).read_bytes(), self.transcript.read_bytes())
        self.assertEqual(s["titulo"], "Nome do Claude")
        n = self.store.conn.execute("SELECT n_prompts FROM busca_arquivos WHERE session_id='sid'").fetchone()
        self.assertEqual(n[0], 1)
        # SessionEnd adiado: encerra já; o espelho final vem no pos_processar
        fim = self.ev("SessionEnd", reason="other")
        hook.processar(fim, self.store, ctx, adiar_pesado=True)
        self.assertIsNotNone(self.store.sessao("sid")["encerrada_em"])
        hook.pos_processar(fim, self.store, ctx)
        hook.pos_processar({"hook_event_name": "Notification"}, self.store, ctx)  # ignora, não levanta

    def test_pos_processar_nunca_levanta(self):
        with mock.patch.object(hook, "_pesado", side_effect=RuntimeError("x")):
            hook.pos_processar(self.ev("Stop"), self.store, hook.Contexto())
        self.assertIn("RuntimeError", config.hook_log_path().read_text(encoding="utf-8"))

    def test_cli_basico_so_registra(self):
        ctx = hook.Contexto(tid="cx", hub_id=self.hub["id"], cli="codex")
        hook.processar(self.ev("SessionStart", source="startup"), self.store, ctx)
        self.store.atualizar_sessao("sid", titulo="Manual", titulo_manual=1)
        self.assertIsNone(hook.processar(self.ev("UserPromptSubmit", prompt="oi"), self.store, ctx),
                          "sem sessionTitle para quem não é Claude")
        hook.processar(self.ev("Stop"), self.store, ctx)
        self.assertEqual(self.store.checkpoints("sid"), [])
        self.assertIsNone(self.store.sessao("sid")["espelho_path"])
        perm = {"session_id": "sid", "hook_event_name": "PermissionRequest", "tool_name": "Bash",
                "tool_input": {"command": "ls"}}
        hook.processar(perm, self.store, ctx)
        eventos = self.store.eventos_do_terminal("cx")
        self.assertEqual(eventos[0]["tipo"], "Notification")
        self.assertEqual(estado.de_eventos(eventos)["estado"], "aguardando_permissao")

    def test_checkpoint_incremental_conta_linhas_exatas(self):
        ctx = hook.Contexto(tid="a", hub_id=self.hub["id"])
        hook.processar(self.ev("SessionStart", source="startup"), self.store, ctx)
        hook.processar(self.ev("Stop"), self.store, ctx)
        hook.processar(self.ev("Stop"), self.store, ctx)  # nada mudou
        self.assertEqual(len(self.store.checkpoints("sid")), 1)

        def acrescentar(texto):
            with open(self.transcript, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps({"type": "user", "message": {"content": texto}}) + "\n")
                fh.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}]}}) + "\n")

        acrescentar("segundo")
        hook.processar(self.ev("SessionEnd", reason="clear"), self.store, ctx)  # espelha sem checkpoint
        acrescentar("terceiro")
        hook.processar(self.ev("Stop"), self.store, ctx)
        cks = self.store.checkpoints("sid")
        self.assertEqual(len(cks), 2)
        dados = self.transcript.read_bytes()
        self.assertEqual((cks[-1]["linhas"], cks[-1]["bytes"]), (dados.count(b"\n"), len(dados)))
        self.assertTrue(cks[-1]["sha256"].startswith("size:"))
        espelho = Path(self.store.sessao("sid")["espelho_path"])
        self.assertEqual(sessions.digest(espelho)[0], sessions.digest(self.transcript)[0])

    def test_checkpoint_legado_nao_duplica(self):
        hook.processar(self.ev("SessionStart", source="startup"), self.store, hook.Contexto(hub_id=self.hub["id"]))
        sha, linhas, tamanho = sessions.digest(self.transcript)
        espelho = sessions.caminho_espelho("Hub", "sid")
        sessions.espelhar(self.transcript, espelho)
        self.store.atualizar_sessao("sid", espelho_path=str(espelho))
        self.store.registrar_checkpoint("sid", linhas, tamanho, sha, "v1")
        hook.processar(self.ev("Stop"), self.store, hook.Contexto(hub_id=self.hub["id"]))
        self.assertEqual(len(self.store.checkpoints("sid")), 1, "checkpoint da v1 com sha256 continua valendo")


class EntradaCliTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()
        self.store.definir_preferencia(hook.PREF_COPIA, True)
        self.hub = self.store.adicionar_hub("Hub", str(self.pasta_hub))

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def rodar(self, dado: dict, *args: str, importtime: bool = False) -> subprocess.CompletedProcess:
        cmd = [sys.executable] + (["-X", "importtime"] if importtime else []) + [
            str(RAIZ / "hook_entry.py"), "--data-dir", os.environ["CO_DATA_DIR"], *args]
        return subprocess.run(cmd, input=json.dumps(dado).encode(), capture_output=True,
                              env=dict(os.environ), timeout=30)

    def test_cli_nao_claude_tem_stdout_vazio(self):
        base = {"session_id": "s1", "cwd": str(self.pasta_hub)}
        self.assertEqual(self.rodar({**base, "hook_event_name": "SessionStart", "source": "startup"}).returncode, 0)
        self.store.atualizar_sessao("s1", titulo="Nome manual", titulo_manual=1)
        claude = self.rodar({**base, "hook_event_name": "UserPromptSubmit", "prompt": "x"})
        self.assertEqual(json.loads(claude.stdout)["hookSpecificOutput"]["sessionTitle"], "Nome manual")
        codex = self.rodar({**base, "hook_event_name": "UserPromptSubmit", "prompt": "x"}, "--cli", "codex")
        self.assertEqual((codex.returncode, codex.stdout), (0, b""), codex.stderr)
        perm = self.rodar({**base, "hook_event_name": "PermissionRequest", "tool_name": "Bash"}, "--cli", "codex")
        self.assertEqual((perm.returncode, perm.stdout), (0, b""))
        self.assertEqual(self.store.conn.execute(
            "SELECT tipo FROM eventos ORDER BY id DESC LIMIT 1").fetchone()[0], "Notification")
        self.assertFalse(config.hook_log_path().exists(), "sem erro no hook.log")

    def test_notification_nao_importa_titulo_nem_traceback(self):
        """`python -X importtime hook_entry.py` com Notification: o caminho leve.

        co.busca ainda entra via co/store.py (import no topo, lote L4) — pendência.
        """
        r = self.rodar({"session_id": "s1", "hook_event_name": "Notification", "cwd": str(self.pasta_hub),
                        "notification_type": "idle_prompt"}, importtime=True)
        self.assertEqual(r.returncode, 0)
        modulos = {ln.rsplit("|", 1)[-1].strip() for ln in r.stderr.decode(errors="replace").splitlines()
                   if ln.startswith("import time:")}
        self.assertIn("co.hook", modulos)
        for proibido in ("co.titulo", "traceback", "co.clis", "subprocess", "hashlib", "shutil"):
            self.assertNotIn(proibido, modulos)
