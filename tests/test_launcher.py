from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from tests.base import TesteIsolado, so_powershell

from co import launcher


class LauncherTests(TesteIsolado):
    def hub(self):
        return {"id": 7, "nome": "Hub d'Água", "pasta": str(self.pasta_hub)}

    @so_powershell
    def test_ps_quote_escapa_aspas_simples(self):
        self.assertEqual(launcher.ps_quote("a'b"), "'a''b'")

    @so_powershell
    def test_ps_quote_escapa_todas_as_aspas_simples_unicode(self):
        # o PowerShell fecha '…' também com U+2018–U+201B; nenhuma pode sobrar crua dentro do literal
        for q in ("‘", "’", "‚", "‛"):
            saida = launcher.ps_quote(f"oi {q}; Write-Output X; {q}")
            self.assertNotIn(q, saida)
            self.assertEqual(saida, "'oi ''; Write-Output X; '''")

    @so_powershell
    def test_novo_gera_session_id_e_nome(self):
        lanc = launcher.montar(
            self.hub(), "novo", settings=Path(r"C:\x y\s.json"), agora=datetime(2026, 9, 29, 18, 5)
        )
        self.assertEqual(len(lanc.session_id), 36)
        self.assertEqual(lanc.nome, "Hub d'Água 2026-09-29 18:05")
        self.assertEqual(lanc.argv[:3], ["powershell.exe", "-NoLogo", "-NoExit"])
        linha = lanc.linha
        self.assertEqual(lanc.argv[3], "-Command")
        self.assertEqual(lanc.argv[4], lanc.comando)
        self.assertEqual(lanc.comando, f"{launcher.DEFINICAO_FIM}; {linha}; {launcher.FUNCAO_FIM}")
        self.assertTrue(linha.startswith("& 'claude' "))
        self.assertIn(f"--session-id '{lanc.session_id}'", linha)
        self.assertIn("-n 'Hub d''Água 2026-09-29 18:05'", linha)
        self.assertIn(r"--settings 'C:\x y\s.json'", linha)
        self.assertEqual(lanc.cwd, str(self.pasta_hub))
        self.assertEqual(lanc.env["CO_HUB_ID"], "7")
        self.assertEqual(lanc.env["CO_ORIGEM"], "novo")
        self.assertNotIn("CO_SESSAO_ALVO", lanc.env)

    def test_resume_e_fork(self):
        r = launcher.montar(self.hub(), "resume", "abc")
        self.assertIn("--resume 'abc'", r.linha)
        self.assertNotIn("--fork-session", r.linha)
        self.assertEqual(r.session_id, "abc")
        f = launcher.montar(self.hub(), "fork", "abc")
        self.assertIn("--resume 'abc' --fork-session", f.linha)
        self.assertIsNone(f.session_id)
        self.assertEqual(f.env["CO_SESSAO_ALVO"], "abc")
        self.assertEqual(f.extra["alvo"], "abc")

    def test_shell_sem_claude(self):
        s = launcher.montar(self.hub(), "shell")
        self.assertNotIn("-Command", s.argv)
        self.assertIsNone(s.linha)

    def test_validacoes(self):
        with self.assertRaises(ValueError):
            launcher.montar(self.hub(), "resume")
        with self.assertRaises(ValueError):
            launcher.montar(self.hub(), "xpto")

    def test_tid_no_ambiente(self):
        lanc = launcher.montar(self.hub(), "novo")
        self.assertEqual(len(lanc.tid), 12)
        self.assertEqual(lanc.env["CO_TID"], lanc.tid)
        self.assertNotEqual(launcher.montar(self.hub(), "novo").tid, lanc.tid)

    @so_powershell
    def test_prompt_posicional_so_em_sessao_nova(self):
        sem = launcher.montar(self.hub(), "novo", settings=Path(r"C:\s.json"))
        self.assertTrue(sem.linha.endswith(r"--settings 'C:\s.json'"), "sem prompt: linha de sempre")
        com = launcher.montar(
            self.hub(), "novo", settings=Path(r"C:\s.json"),
            prompt='-Leia "C:\\x y\\ctx.md"\ne retome d\'Água\\',
        )
        self.assertTrue(com.linha.endswith(r"--settings 'C:\s.json' 'Leia ''C:\x y\ctx.md'' e retome d''Água'"), com.linha)
        self.assertEqual(com.argv[4], com.comando)
        self.assertIn(com.linha, com.comando)
        with self.assertRaises(ValueError):
            launcher.montar(self.hub(), "resume", "abc", prompt="x")

    @so_powershell
    def test_hook_settings_usa_powershell_com_call_operator(self):
        path = launcher.escrever_hook_settings(modo="powershell")
        cfg = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(cfg["hooks"]), set(launcher.EVENTOS_HOOK))
        self.assertTrue({"Notification", "StopFailure", "SessionStart", "UserPromptSubmit", "Stop", "SessionEnd"} <= set(cfg["hooks"]))
        self.assertEqual(
            cfg["hooks"]["Notification"][0]["matcher"], "permission_prompt|agent_needs_input|elicitation_dialog"
        )
        self.assertNotIn("matcher", cfg["hooks"]["StopFailure"][0])
        for evento in cfg["hooks"]:
            self.assertNotIn("async", cfg["hooks"][evento][0]["hooks"][0], "síncrono: a ordem dos eventos importa")
        h = cfg["hooks"]["Stop"][0]["hooks"][0]
        self.assertEqual(h["shell"], "powershell")
        self.assertTrue(h["command"].startswith("& '"))
        self.assertIn("hook_entry.py", h["command"])
        self.assertIn(f"--data-dir '{os.environ['CO_DATA_DIR']}'", h["command"])


# Golden do modo powershell: texto exato que a v1 gerava (capturado do código da v1).
def _golden_ps(python: str, data_dir: str) -> dict:
    cmd = f"& '{python}' '{launcher.HOOK_ENTRY}' --data-dir '{data_dir}'"
    entrada = {"type": "command", "shell": "powershell", "command": cmd, "timeout": 15}
    hooks = {}
    for ev in ("SessionStart", "UserPromptSubmit", "Stop", "SessionEnd", "Notification", "StopFailure"):
        grupo = {"hooks": [dict(entrada)]}
        if ev == "Notification":
            grupo = {"matcher": "permission_prompt|agent_needs_input|elicitation_dialog", **grupo}
        hooks[ev] = [grupo]
    return {"hooks": hooks, "crossSessionInbound": "refuse"}


class ModosDoHookTests(TesteIsolado):
    """C1: CO_HOOK_MODO = http (padrão) | exec | powershell."""

    def setUp(self):
        super().setUp()
        os.environ.pop(launcher.ENV_HOOK_MODO, None)
        os.environ.pop(launcher.ENV_MENSAGENS, None)

    @so_powershell
    def test_powershell_reproduz_a_v1(self):
        cfg = launcher.hook_settings(r"C:\py\python.exe", Path(r"C:\dd"), modo="powershell")
        self.assertEqual(cfg, _golden_ps(r"C:\py\python.exe", r"C:\dd"))
        self.assertEqual(list(cfg["hooks"]), list(launcher.EVENTOS_HOOK), "mesma ordem de chaves no arquivo")
        os.environ[launcher.ENV_HOOK_MODO] = "POWERSHELL"
        self.assertEqual(launcher.hook_settings(r"C:\py\python.exe", Path(r"C:\dd"), porta=9000),
                         _golden_ps(r"C:\py\python.exe", r"C:\dd"))

    def test_padrao_http_e_sem_porta_cai_para_exec(self):
        self.assertEqual(launcher.resolver_modo_hook(None, 8123), "http")
        self.assertEqual(launcher.resolver_modo_hook(None, None), "exec")
        self.assertEqual(launcher.resolver_modo_hook("talvez", 8123), "http", "inválido volta ao padrão")
        os.environ[launcher.ENV_HOOK_MODO] = "exec"
        self.assertEqual(launcher.resolver_modo_hook(None, 8123), "exec")

    def test_exec_sem_shell_com_python_base(self):
        cfg = launcher.hook_settings(data_dir=Path(r"C:\dd"), modo="exec")
        for ev in launcher.EVENTOS_HOOK:
            h = cfg["hooks"][ev][0]["hooks"][0]
            self.assertEqual(set(h), {"type", "command", "args", "timeout"})
            self.assertNotIn("async", h)
        h = cfg["hooks"]["Stop"][0]["hooks"][0]
        self.assertEqual(h["type"], "command")
        self.assertEqual(h["command"], launcher.python_base())
        self.assertTrue(Path(h["command"]).is_file())
        self.assertNotIn(r"\.venv\Scripts", h["command"], "Python base, não o redirecionador do venv")
        self.assertEqual(h["args"], [str(launcher.HOOK_ENTRY), "--data-dir", r"C:\dd", "--cli", "claude"])
        self.assertEqual(cfg["hooks"]["Notification"][0]["matcher"], launcher.MATCHERS["Notification"])
        self.assertEqual(cfg["crossSessionInbound"], "refuse")

    def test_http_com_headers_do_ambiente(self):
        cfg = launcher.hook_settings(porta=8123)
        h = cfg["hooks"]["UserPromptSubmit"][0]["hooks"][0]
        self.assertEqual(h["type"], "http")
        self.assertEqual(h["url"], "http://127.0.0.1:8123/api/hook")
        self.assertEqual(h["timeout"], 15)
        self.assertNotIn("async", h)
        self.assertEqual(h["headers"], {
            "X-CO-Token": "$CO_HOOK_TOKEN", "X-CO-Tid": "$CO_TID", "X-CO-Hub": "$CO_HUB_ID",
            "X-CO-Origem": "$CO_ORIGEM", "X-CO-Alvo": "$CO_SESSAO_ALVO", "X-CO-Cli": "$CO_CLI",
        })
        self.assertEqual(set(h["allowedEnvVars"]),
                         {"CO_HOOK_TOKEN", "CO_TID", "CO_HUB_ID", "CO_ORIGEM", "CO_SESSAO_ALVO", "CO_CLI"})
        self.assertEqual(cfg["hooks"]["Notification"][0]["matcher"], launcher.MATCHERS["Notification"])

    def test_http_estado_por_http_e_sessionstart_em_exec(self):
        """Notification e StopFailure por http (2.1.332 aceita); SessionStart segue em exec (o Claude descarta http)."""
        os.environ.pop(launcher.ENV_HOOK_ESTADO_EXEC, None)
        cfg = launcher.hook_settings(data_dir=Path(r"C:\dd"), porta=8123)
        for ev in ("Notification", "StopFailure", "UserPromptSubmit", "Stop", "SessionEnd"):
            self.assertEqual(cfg["hooks"][ev][0]["hooks"][0]["type"], "http", ev)
        self.assertEqual(cfg["hooks"]["Notification"][0]["matcher"], launcher.MATCHERS["Notification"])
        h = cfg["hooks"]["SessionStart"][0]["hooks"][0]
        self.assertEqual((h["type"], h["command"]), ("command", launcher.python_base()))
        # válvula: os dois voltam ao exec
        os.environ[launcher.ENV_HOOK_ESTADO_EXEC] = "1"
        try:
            cfg = launcher.hook_settings(data_dir=Path(r"C:\dd"), porta=8123)
        finally:
            os.environ.pop(launcher.ENV_HOOK_ESTADO_EXEC, None)
        for ev in ("Notification", "StopFailure", "SessionStart"):
            self.assertEqual(cfg["hooks"][ev][0]["hooks"][0]["type"], "command", ev)
        self.assertEqual(cfg["hooks"]["Notification"][0]["matcher"], launcher.MATCHERS["Notification"])
        self.assertEqual(cfg["hooks"]["Stop"][0]["hooks"][0]["type"], "http")

    def test_escrever_em_data_dir_com_porta(self):
        dd = self.tmp / "outro"
        path = launcher.escrever_hook_settings(dd, porta=8123)
        self.assertEqual(path, dd / "hook-settings.json")
        cfg = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(cfg["hooks"]["Stop"][0]["hooks"][0]["type"], "http")
        mtime = path.stat().st_mtime_ns
        launcher.escrever_hook_settings(dd, porta=8123)
        self.assertEqual(path.stat().st_mtime_ns, mtime, "só regrava se mudou")
        path = launcher.escrever_hook_settings(dd, modo="exec")
        h = json.loads(path.read_text(encoding="utf-8"))["hooks"]["Stop"][0]["hooks"][0]
        self.assertIn(str(dd), h["args"])
        # compat v1: caminho .json no primeiro argumento
        alvo = self.tmp / "x" / "s.json"
        self.assertEqual(launcher.escrever_hook_settings(alvo, modo="powershell"), alvo)
        self.assertTrue(alvo.is_file())
        # sem argumentos: o caminho de sempre, em exec (servidor ainda sem porta)
        cfg = json.loads(launcher.escrever_hook_settings().read_text(encoding="utf-8"))
        self.assertEqual(cfg["hooks"]["Stop"][0]["hooks"][0]["type"], "command")
        self.assertNotIn("shell", cfg["hooks"]["Stop"][0]["hooks"][0])


class MontarGoldenTests(TesteIsolado):
    """Com cli="claude", argv/linha idênticos aos da v1."""

    def hub(self):
        return {"id": 7, "nome": "Hub d'Água", "pasta": r"C:\p"}

    @so_powershell
    def test_linhas_identicas_a_v1(self):
        import uuid
        from unittest import mock

        fixo = uuid.UUID("12345678-1234-5678-1234-567812345678")
        s = Path(r"C:\s.json")
        tk = f" --plugin-dir '{launcher.TOOLKIT}'" if launcher.pasta_toolkit() else ""
        with mock.patch.object(launcher.uuid, "uuid4", return_value=fixo):
            n = launcher.montar(self.hub(), "novo", settings=s, agora=datetime(2026, 9, 29, 18, 5))
            p = launcher.montar(self.hub(), "novo", settings=s, agora=datetime(2026, 9, 29, 18, 5), prompt='oi "x"')
        self.assertEqual(n.linha, f"& 'claude' --session-id '{fixo}' -n 'Hub d''Água 2026-09-29 18:05'{tk} --settings 'C:\\s.json'")
        self.assertEqual(p.linha, n.linha + " 'oi ''x'''")
        self.assertEqual(n.argv, ["powershell.exe", "-NoLogo", "-NoExit", "-Command", n.comando])
        r = launcher.montar(self.hub(), "resume", "abc", settings=s)
        self.assertEqual(r.linha, f"& 'claude' --resume 'abc'{tk} --settings 'C:\\s.json'")
        f = launcher.montar(self.hub(), "fork", "abc", settings=s)
        self.assertEqual(f.linha, f"& 'claude' --resume 'abc' --fork-session{tk} --settings 'C:\\s.json'")
        self.assertEqual(launcher.linha_retomar("abc", s), f"{r.linha}; {launcher.FUNCAO_FIM}")
        self.assertEqual(launcher.montar(self.hub(), "shell").argv, ["powershell.exe", "-NoLogo", "-NoExit"])
        for lanc in (n, r, f):
            self.assertEqual((lanc.cli, lanc.env["CO_CLI"]), ("claude", "claude"))

    @so_powershell
    def test_nome_do_projeto_no_n(self):
        lanc = launcher.montar({"id": 1, "nome": "", "pasta": r"C:\proj\Minha Pasta"}, "novo",
                               agora=datetime(2026, 1, 2, 3, 4))
        self.assertEqual(lanc.nome, "Minha Pasta 2026-01-02 03:04")

    def test_token_do_hook_no_ambiente(self):
        os.environ.pop(launcher.ENV_HOOK_TOKEN, None)
        launcher.definir_token_hook(None)
        self.assertNotIn("CO_HOOK_TOKEN", launcher.montar(self.hub(), "novo").env)
        self.assertEqual(launcher.montar(self.hub(), "novo", hook_token="t1").env["CO_HOOK_TOKEN"], "t1")
        launcher.definir_token_hook("t2")
        try:
            lanc = launcher.montar(self.hub(), "novo", hook_porta=8123)
            self.assertEqual((lanc.env["CO_HOOK_TOKEN"], lanc.env["CO_HOOK_PORTA"]), ("t2", "8123"))
        finally:
            launcher.definir_token_hook(None)
        os.environ["CO_HOOK_TOKEN"] = "t3"
        self.assertEqual(launcher.montar(self.hub(), "novo").env["CO_HOOK_TOKEN"], "t3")

    def test_limpa_variaveis_de_sessao_do_claude(self):
        os.environ["CLAUDECODE"] = "1"
        os.environ["CLAUDE_CODE_SESSION_ID"] = "x"
        for cli in ("claude", "codex"):
            env = launcher.montar(self.hub(), "novo", cli=cli).env
            self.assertNotIn("CLAUDECODE", env)
            self.assertNotIn("CLAUDE_CODE_SESSION_ID", env)


class MensagensEntreSessoesTests(TesteIsolado):
    """Abas do app não recebem mensagens de outras sessões locais (crossSessionInbound)."""

    def test_padrao_recusa(self):
        os.environ.pop(launcher.ENV_MENSAGENS, None)
        self.assertEqual(launcher.hook_settings()["crossSessionInbound"], "refuse")

    def test_hold_e_accept(self):
        os.environ[launcher.ENV_MENSAGENS] = "HOLD"
        self.assertEqual(launcher.hook_settings()["crossSessionInbound"], "hold")
        os.environ[launcher.ENV_MENSAGENS] = "accept"
        self.assertNotIn("crossSessionInbound", launcher.hook_settings(), "accept: vale a configuração do usuário")

    def test_valor_invalido_volta_ao_padrao(self):
        os.environ[launcher.ENV_MENSAGENS] = "talvez"
        self.assertEqual(launcher.hook_settings()["crossSessionInbound"], "refuse")

    def test_vai_no_arquivo_injetado(self):
        os.environ.pop(launcher.ENV_MENSAGENS, None)
        cfg = json.loads(launcher.escrever_hook_settings().read_text(encoding="utf-8"))
        self.assertEqual(cfg["crossSessionInbound"], "refuse")
        self.assertIn("hooks", cfg)
