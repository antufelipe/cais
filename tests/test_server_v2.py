"""V2 (Cais) no servidor: hook HTTP, perfis de agente nas abas, /api/clis e rotas que saíram."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from tests.base import TesteIsolado
from tests.fakes import TOKEN, TesteApi, a, escrever_jsonl, u

from co import chaves, config, hook, launcher, sessions
from co.server import TOKEN_HEADER, contexto_dos_headers, criar_app, valor_header


class HookHttpTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.store.definir_preferencia(hook.PREF_COPIA, True)
        self.sid = "s-http"
        self.transcript = sessions.transcript_esperado(str(self.pasta_hub), self.sid)
        escrever_jsonl(self.transcript, [u("primeiro pedido"), a("feito")])

    def post_hook(self, tipo: str, headers: dict | None = None, token: str | None = TOKEN, **extra):
        evento = {
            "session_id": self.sid,
            "hook_event_name": tipo,
            "cwd": str(self.pasta_hub),
            "transcript_path": str(self.transcript),
            **extra,
        }
        h = {"X-CO-Hub": str(self.hid), "X-CO-Tid": "aba1", "X-CO-Origem": "novo", "X-CO-Cli": "claude"}
        h.update(headers or {})
        if token is not None:
            h[TOKEN_HEADER] = token
        return TestClient(self.app).post("/api/hook", content=json.dumps(evento), headers=h)

    def test_exige_token(self):
        self.assertEqual(self.post_hook("SessionStart", token=None).status_code, 401)
        self.assertEqual(self.post_hook("SessionStart", token="errado").status_code, 401)
        self.assertIsNone(self.store.sessao(self.sid))

    def test_ciclo_registra_em_ordem_e_stop_vai_para_a_fila(self):
        r = self.post_hook("SessionStart", source="startup")
        self.assertEqual((r.status_code, r.json()), (200, {}))
        self.post_hook("UserPromptSubmit", prompt="Corrigir o bug")
        r = self.post_hook("Stop")
        self.assertEqual(r.json(), {})
        self.assertTrue(self.app.state.pos_hook.esperar(timeout=10))
        s = self.store.sessao(self.sid)
        self.assertEqual((s["hub_id"], s["titulo"], s["cli"]), (self.hid, "Corrigir o bug", "claude"))
        tipos = [e["tipo"] for e in reversed(self.store.eventos_do_terminal("aba1"))]
        self.assertEqual(tipos, ["SessionStart", "UserPromptSubmit", "Stop"])
        self.assertEqual(len(self.store.checkpoints(self.sid)), 1, "pos_processar rodou na fila")
        self.assertEqual(Path(s["espelho_path"]).read_bytes(), self.transcript.read_bytes())

    def test_notification_e_stopfailure_por_http_mudam_o_estado(self):
        """Caminho de produção desde o lote Estados (launcher.EVENTOS_SO_COMMAND só tem SessionStart)."""
        from co import estado

        self.post_hook("SessionStart", source="startup")
        self.post_hook("UserPromptSubmit", prompt="apague a pasta dist")
        r = self.post_hook("Notification", notification_type="permission_prompt", message="Permitir Bash?")
        self.assertEqual((r.status_code, r.json()), (200, {}))
        res = estado.de_eventos(self.store.eventos_do_terminal("aba1"))
        self.assertEqual((res["estado"], res["detalhe"]), ("aguardando_permissao", "Permitir Bash?"))
        r = self.post_hook("StopFailure", error="overloaded", error_details="529")
        self.assertEqual((r.status_code, r.json()), (200, {}))
        res = estado.de_eventos(self.store.eventos_do_terminal("aba1"))
        self.assertEqual((res["estado"], res["detalhe"]), ("erro", "overloaded — 529"))

    def test_devolve_session_title(self):
        self.post_hook("SessionStart", source="startup")
        self.cli.put(f"/api/sessoes/{self.sid}", json={"hub_id": self.hid, "titulo": "Nome dado"})
        r = self.post_hook("UserPromptSubmit", prompt="mais um")
        self.assertEqual(
            r.json(), {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "sessionTitle": "Nome dado"}}
        )

    def test_header_nao_interpolado_conta_como_ausente(self):
        # Conversa nova: CO_SESSAO_ALVO não existe no ambiente; o agente pode mandar "$CO_SESSAO_ALVO".
        r = self.post_hook("SessionStart", headers={"X-CO-Alvo": "$CO_SESSAO_ALVO", "X-CO-Cli": "$CO_CLI"},
                           source="startup")
        self.assertEqual(r.status_code, 200)
        self.post_hook("Stop", headers={"X-CO-Cli": "$CO_CLI"})
        self.app.state.pos_hook.esperar(timeout=10)
        self.assertEqual(len(self.store.checkpoints(self.sid)), 1, "cli literal não desliga o espelho")

    def test_agente_basico_nao_recebe_saida_nem_espelho(self):
        self.post_hook("SessionStart", headers={"X-CO-Cli": "codex"}, source="startup")
        self.cli.put(f"/api/sessoes/{self.sid}", json={"hub_id": self.hid, "titulo": "Nome dado"})
        r = self.post_hook("UserPromptSubmit", headers={"X-CO-Cli": "codex"}, prompt="oi")
        self.assertEqual(r.json(), {})
        self.post_hook("Stop", headers={"X-CO-Cli": "codex"})
        self.app.state.pos_hook.esperar(timeout=10)
        self.assertEqual(self.store.checkpoints(self.sid), [])

    def test_corpo_invalido_responde_vazio(self):
        r = TestClient(self.app).post("/api/hook", content=b"{nao json", headers={TOKEN_HEADER: TOKEN})
        self.assertEqual((r.status_code, r.json()), (200, {}))
        r = TestClient(self.app).post("/api/hook", content=b"[1]", headers={TOKEN_HEADER: TOKEN})
        self.assertEqual(r.json(), {})

    def test_contexto_dos_headers(self):
        ctx = contexto_dos_headers({"X-CO-Tid": "t", "X-CO-Hub": "7", "X-CO-Origem": "", "X-CO-Alvo": "$X"})
        self.assertEqual((ctx.tid, ctx.hub_id, ctx.origem, ctx.alvo, ctx.cli), ("t", 7, "novo", None, "claude"))
        self.assertIsNone(valor_header("  "))
        self.assertEqual(valor_header(" abc "), "abc")


class HookSettingsTests(TesteIsolado):
    def test_sem_porta_exec_com_porta_http(self):
        app = criar_app(token=TOKEN)
        try:
            dados = json.loads(Path(app.state.hook_settings).read_text(encoding="utf-8"))
            entrada = dados["hooks"]["Stop"][0]["hooks"][0]
            self.assertEqual(entrada["type"], "command")
        finally:
            app.state.store.close()
        app = criar_app(token=TOKEN, porta=43210)
        try:
            self.assertEqual(Path(app.state.hook_settings), config.hook_settings_path())
            entrada = json.loads(config.hook_settings_path().read_text(encoding="utf-8"))["hooks"]["Stop"][0]["hooks"][0]
            self.assertEqual((entrada["type"], entrada["url"]), ("http", "http://127.0.0.1:43210/api/hook"))
            self.assertEqual(entrada["headers"]["X-CO-Token"], "$CO_HOOK_TOKEN")
            self.assertNotIn("async", entrada)
            dados = json.loads(config.hook_settings_path().read_text(encoding="utf-8"))
            inicio = dados["hooks"]["SessionStart"][0]["hooks"][0]
            self.assertEqual(inicio["type"], "command", "SessionStart http não é chamado pelo Claude Code")
            self.assertNotIn("shell", inicio)
        finally:
            app.state.store.close()


class PerfisNasAbasTests(TesteApi):
    def test_claude_padrao_leva_token_e_caps(self):
        t = self.abrir()
        lanc = self.app.state.terminais.lancados[-1]
        self.assertEqual(lanc.env[launcher.ENV_HOOK_TOKEN], chaves.da_aba(TOKEN, lanc.tid))
        self.assertEqual(lanc.env[launcher.ENV_CLI], "claude")
        self.assertEqual((t["cli"], t["cli_nome"], t["caps"]["hooks"]), ("claude", "Claude Code", "completo"))
        self.assertEqual(t["titulo"], "A · Claude Code")
        self.assertEqual(self.store.sessao(t["session_id"])["cli"], "claude")
        listado = self.terminais()[t["tid"]]
        self.assertEqual((listado["cli"], listado["caps"]["retomar"]), ("claude", True))

    def test_codex_abre_sem_registrar_conversa(self):
        antes = len(self.store.sessoes_do_hub(self.hid))
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "cli": "codex"})
        self.assertEqual(r.status_code, 200, r.text)
        t = r.json()
        self.assertEqual((t["cli"], t["cli_nome"], t["caps"]["hooks"], t["session_id"]), ("codex", "Codex CLI", "turno", None))
        self.assertEqual(t["titulo"], "A · Codex CLI")
        self.assertEqual(len(self.store.sessoes_do_hub(self.hid)), antes)
        self.assertEqual(self.app.state.terminais.lancados[-1].env[launcher.ENV_CLI], "codex")
        row = self.store.conn.execute("SELECT cli FROM terminais_abertos WHERE tid = ?", (t["tid"],)).fetchone()
        self.assertEqual(row[0], "codex")
        # Sem hooks completos: o "trabalhando" otimista não é marcado; retomar aqui não existe.
        r = self.cli.post(f"/api/terminais/{t['tid']}/estado", json={"estado": "trabalhando"})
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self.app.state.terminais.obter(t["tid"]).otimista)
        self.assertEqual(self.cli.post(f"/api/terminais/{t['tid']}/retomar-aqui").status_code, 400)

    def test_modo_ou_agente_invalido_400(self):
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "resume", "session_id": "x", "cli": "codex"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("retomar", r.json()["detail"])
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"cli": "nao-existe"})
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "Agente desconhecido: nao-existe"))

    def test_agente_padrao_do_projeto(self):
        r = self.cli.put(f"/api/hubs/{self.hid}", json={"nome": "A", "pasta": str(self.pasta_hub), "cli_padrao": "gemini"})
        self.assertEqual((r.status_code, r.json()["cli_padrao"]), (200, "gemini"))
        self.assertEqual(self.abrir()["cli"], "gemini")
        self.assertEqual(self.abrir("shell")["cli"], "claude", "terminal não usa o agente padrão")
        r = self.cli.put(f"/api/hubs/{self.hid}", json={"nome": "A", "pasta": str(self.pasta_hub), "cli_padrao": "xyz"})
        self.assertEqual(r.status_code, 400)

    def test_personalizado_crud_e_abertura(self):
        r = self.cli.post("/api/clis/personalizados", json={"nome": "Meu", "comando": "cmd /c echo oi", "processos": ""})
        self.assertEqual(r.status_code, 200, r.text)
        c = r.json()
        self.assertEqual(c["perfil_id"], f"personalizado-{c['id']}")
        ids = [x["id"] for x in self.cli.get("/api/clis").json()]
        self.assertEqual(ids[:4], ["claude", "codex", "cursor-agent", "gemini"])
        self.assertIn(c["perfil_id"], ids)
        t = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"cli": c["perfil_id"]}).json()
        self.assertEqual((t["cli"], t["cli_nome"]), (c["perfil_id"], "Meu"))
        r = self.cli.put(f"/api/clis/personalizados/{c['id']}", json={"nome": "Outro", "comando": "cmd"})
        self.assertEqual(r.json()["nome"], "Outro")
        self.assertEqual(self.cli.put("/api/clis/personalizados/999", json={"nome": "x", "comando": "y"}).status_code, 404)
        self.assertEqual(self.cli.post("/api/clis/personalizados", json={"nome": "", "comando": "y"}).status_code, 400)
        r = self.cli.put(f"/api/hubs/{self.hid}", json={"nome": "A", "pasta": str(self.pasta_hub), "cli_padrao": c["perfil_id"]})
        self.assertEqual(r.json()["cli_padrao"], c["perfil_id"])
        self.assertEqual(self.cli.delete(f"/api/clis/personalizados/{c['id']}").status_code, 200)
        self.assertEqual(self.abrir()["cli"], "claude", "padrão removido volta ao claude")
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"cli": c["perfil_id"]})
        self.assertEqual(r.status_code, 400, "pedido explícito de agente removido continua 400")
        self.assertEqual(self.cli.delete(f"/api/clis/personalizados/{c['id']}").status_code, 404)
        # A aba aberta com o agente removido continua listando (perfil guardado na abertura).
        self.assertEqual(self.terminais()[t["tid"]]["cli_nome"], "Meu")

    def test_comando_avulso(self):
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"comando": "cmd /c exit 0"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["caps"]["hooks"], "basico")

    def test_sessoes_trazem_cli(self):
        t = sessions.transcript_esperado(str(self.pasta_hub), "s1")
        escrever_jsonl(t, [u("oi")])
        self.store.registrar_sessao("s1", self.hid, transcript_path=str(t))
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), "fora"), [u("de fora")])
        lista = {s["session_id"]: s for s in self.cli.get(f"/api/hubs/{self.hid}/sessoes").json()}
        self.assertEqual((lista["s1"]["cli"], lista["fora"]["cli"]), ("claude", "claude"))


class RotasV2Tests(TesteApi):
    def test_saude_tem_produto(self):
        self.assertEqual(self.cli.get("/api/saude").json()["produto"], "Cais")

    def test_esteira_relatorio_e_git_sairam(self):
        for rota in ("/api/esteira", "/api/esteira/repos", f"/api/hubs/{self.hid}/esteira", f"/api/hubs/{self.hid}/git"):
            self.assertEqual(self.cli.get(rota).status_code, 404, rota)
        self.assertIn(self.cli.post("/api/esteira/relatorio", json={"html": "x"}).status_code, (404, 405))

    def test_copy_do_glossario(self):
        self.assertEqual(self.cli.get("/api/hubs/999/sessoes").json()["detail"], "Projeto não encontrado.")
