"""Estado "aguardando subagentes" e a tabela de subagentes casada pelo agent_id.

As sequências reproduzem os logs reais do Claude Code 2.1.332 (cenários B, C, D e E da análise
análise de estado das conversas): Stop com background_tasks, PostToolUse async_launched,
SubagentStart/SubagentStop com agent_id e a reinvocação por <task-notification>.
"""

from __future__ import annotations

import time

from co import estado, hook, launcher
from co.store import Store
from tests.base import TesteIsolado

TID, SID = "aba1", "s1"


def bg(*itens):
    return [{"id": i, "type": t, "status": "running", "description": f"d-{i}",
             **({"agent_type": "general-purpose"} if t == "subagent" else {"command": "npm run dev"})}
            for i, t in itens]


class Base(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def ev(self, tipo, **extra):
        ctx = hook.Contexto(tid=TID, hub_id=None, cli="claude")
        return hook.processar({"session_id": SID, "hook_event_name": tipo, "cwd": str(self.pasta_hub), **extra},
                              self.store, ctx)

    def estado(self):
        return estado.calcular(self.store.eventos_do_terminal(TID), vivo=True, criado_em=time.time() - 60)

    def ativos(self):
        return [(x["subagent_type"], x["agent_id"], x["background"])
                for x in self.store.subagentes_do_terminal(TID, ativos=True)]


class EstadoTests(Base):
    def test_stop_com_subagente_de_fundo_aguarda(self):
        self.ev("UserPromptSubmit", prompt="faça X em segundo plano")
        self.ev("Stop", stop_hook_active=False, background_tasks=bg(("a1", "subagent")))
        e = self.estado()
        self.assertEqual(e["estado"], "aguardando_subagentes")
        self.assertFalse(e["precisa_de_voce"])
        self.assertEqual(e["segundo_plano"]["subagentes"], 1)
        self.assertEqual(e["segundo_plano"]["itens"][0]["description"], "d-a1")

    def test_shell_sozinho_conclui_com_contagem(self):
        self.ev("UserPromptSubmit", prompt="suba o servidor")
        self.ev("Stop", background_tasks=bg(("b1", "shell")))
        e = self.estado()
        self.assertEqual(e["estado"], "concluido", "servidor de dev nunca termina: não segura a aba")
        self.assertEqual((e["segundo_plano"]["subagentes"], e["segundo_plano"]["shells"]), (0, 1))

    def test_stop_ignora_itens_que_nao_estao_running(self):
        self.ev("UserPromptSubmit", prompt="x")
        self.ev("Stop", background_tasks=[{"id": "a", "type": "subagent", "status": "completed"}])
        e = self.estado()
        self.assertEqual(e["estado"], "concluido")
        self.assertIsNone(e["segundo_plano"])

    def test_sequencia_log_e_dois_de_fundo(self):
        """Stop[2] → task-notification → Stop[1] → task-notification → Stop[]."""
        linha = []
        self.ev("UserPromptSubmit", prompt="lance dois agentes em segundo plano")
        linha.append(self.estado()["estado"])
        self.ev("Stop", background_tasks=bg(("a1", "subagent"), ("a2", "subagent")))
        linha.append(self.estado()["estado"])
        self.ev("UserPromptSubmit", prompt="<task-notification>\n<task-id>a1</task-id>\n<summary>Agente a1 terminou</summary>\n</task-notification>")
        e = self.estado()
        linha.append(e["estado"])
        self.assertEqual(e["detalhe"], "Agente a1 terminou")
        self.assertIsNone(e["segundo_plano"])
        self.ev("Stop", background_tasks=bg(("a2", "subagent")))
        linha.append(self.estado()["estado"])
        self.ev("UserPromptSubmit", prompt="<task-notification><task-id>a2</task-id></task-notification>")
        linha.append(self.estado()["estado"])
        self.ev("Stop", background_tasks=[])
        linha.append(self.estado()["estado"])
        self.assertEqual(linha, ["trabalhando", "aguardando_subagentes", "trabalhando", "aguardando_subagentes",
                                 "trabalhando", "concluido"])

    def test_otimista_e_saida_vencem(self):
        self.ev("UserPromptSubmit", prompt="x")
        self.ev("Stop", background_tasks=bg(("a1", "subagent")))
        evs = self.store.eventos_do_terminal(TID)
        e = estado.calcular(evs, vivo=True, criado_em=time.time() - 60, otimista_desde=time.time())
        self.assertEqual(e["estado"], "trabalhando")
        e = estado.calcular(evs, vivo=False, criado_em=time.time() - 60, encerrado_em=time.time())
        self.assertEqual(e["estado"], "encerrado")
        self.assertIsNone(e["segundo_plano"])

    def test_payload_resumido(self):
        p = hook._payload("Stop", {"background_tasks": bg(*[(f"a{i}", "subagent") for i in range(15)])
                                   + [{"id": "z", "type": "shell", "status": "killed"}]})
        self.assertEqual(len(p["background_tasks"]), hook.MAX_SEGUNDO_PLANO)
        self.assertEqual(set(p["background_tasks"][0]), {"id", "type", "description", "agent_type"})
        self.assertNotIn("background_tasks", hook._payload("Stop", {"background_tasks": []}))
        self.assertIsNone(hook.resumo_notificacao("oi"))
        self.assertEqual(hook.resumo_notificacao("<task-notification>sem resumo</task-notification>"), "")


class TabelaSubagentesTests(Base):
    def test_log_b_fundo_nao_fecha_no_lancamento(self):
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu1",
                tool_input={"description": "dormir", "run_in_background": True})
        self.ev("PostToolUse", tool_name="Agent", tool_use_id="tu1", tool_input={},
                tool_response={"isAsync": True, "status": "async_launched", "agentId": "a1"})
        self.ev("SubagentStart", agent_id="a1", agent_type="general-purpose")
        self.assertEqual(self.ativos(), [("general-purpose", "a1", 1)], "async_launched não fecha")
        self.ev("Stop", background_tasks=bg(("a1", "subagent")))
        self.assertEqual(self.ativos(), [("general-purpose", "a1", 1)], "Stop com a1 running mantém")
        # ferramentas de dentro do subagente não mexem na tabela
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu9", agent_id="a1", tool_input={})
        self.assertEqual(len(self.ativos()), 1)
        self.ev("SubagentStop", agent_id="a1", agent_type="general-purpose", background_tasks=bg(("a1", "subagent")))
        self.assertEqual(self.ativos(), [])

    def test_log_d_paralelos_fecham_pelo_agent_id(self):
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu1", tool_input={"description": "um"})
        self.ev("SubagentStart", agent_id="a1", agent_type="general-purpose")
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu2", tool_input={"description": "dois"})
        self.ev("SubagentStart", agent_id="a2", agent_type="general-purpose")
        self.ev("SubagentStop", agent_id="a2", agent_type="general-purpose")  # o mais novo termina antes
        linhas = self.store.subagentes_do_terminal(TID, ativos=True)
        self.assertEqual([x["descricao"] for x in linhas], ["um"], "fechou o certo, não o mais antigo")
        self.ev("PostToolUse", tool_name="Agent", tool_use_id="tu2", tool_input={},
                tool_response={"status": "completed", "agentId": "a2"})
        self.ev("SubagentStop", agent_id="a1", agent_type="general-purpose")
        self.ev("PostToolUse", tool_name="Agent", tool_use_id="tu1", tool_input={},
                tool_response={"status": "completed", "agentId": "a1"})
        self.assertEqual(self.ativos(), [])

    def test_start_casado_errado_e_corrigido_pelo_post(self):
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu1", tool_input={"run_in_background": True})
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu2", tool_input={"run_in_background": True})
        self.ev("SubagentStart", agent_id="a2", agent_type="general-purpose")  # casa com tu1 (mais antigo)
        self.ev("PostToolUse", tool_name="Agent", tool_use_id="tu2", tool_input={},
                tool_response={"status": "async_launched", "agentId": "a2"})
        self.ev("PostToolUse", tool_name="Agent", tool_use_id="tu1", tool_input={},
                tool_response={"status": "async_launched", "agentId": "a1"})
        por_tu = {x["tool_use_id"]: x["agent_id"] for x in self.store.subagentes_do_terminal(TID, ativos=True)}
        self.assertEqual(por_tu, {"tu1": "a1", "tu2": "a2"})

    def test_stop_sem_casamento_nao_fecha_nada_e_stop_reconcilia(self):
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu1", tool_input={"subagent_type": "x:Rev"})
        self.ev("SubagentStop", agent_id="zz", agent_type="general-purpose")
        self.assertEqual(len(self.ativos()), 1, "SubagentStop de outro tipo não fecha o mais antigo")
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu2", tool_input={"run_in_background": True})
        self.ev("PostToolUse", tool_name="Agent", tool_use_id="tu2", tool_input={},
                tool_response={"status": "async_launched", "agentId": "a2"})
        self.ev("Stop", background_tasks=[])
        hist = {x["tool_use_id"]: x["motivo_fim"] for x in self.store.subagentes_do_terminal(TID)}
        self.assertEqual(hist, {"tu1": "turno", "tu2": "stop_lista"})

    def test_stop_sem_background_tasks_nao_fecha_os_de_fundo(self):
        """CLI anterior ao campo background_tasks: ausente != lista vazia."""
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu1", tool_input={"description": "frente"})
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu2", tool_input={"run_in_background": True})
        self.ev("PostToolUse", tool_name="Agent", tool_use_id="tu2", tool_input={},
                tool_response={"status": "async_launched", "agentId": "a2"})
        self.ev("Stop", stop_hook_active=False)
        hist = {x["tool_use_id"]: (x["fim"] is None, x["motivo_fim"]) for x in self.store.subagentes_do_terminal(TID)}
        self.assertEqual(hist, {"tu1": (False, "turno"), "tu2": (True, None)}, "o de fundo fica para o SubagentStop")
        self.ev("SubagentStop", agent_id="a2", agent_type="general-purpose")
        self.assertEqual(self.ativos(), [])

    def test_stop_continuado_pelo_tunel_tambem_reconcilia(self):
        """stop_hook_active=true: é o Stop que encerra o turno continuado; os de 1º plano já acabaram."""
        self.ev("PreToolUse", tool_name="Agent", tool_use_id="tu1", tool_input={"description": "frente"})
        self.ev("Stop", stop_hook_active=True, background_tasks=[])
        hist = {x["tool_use_id"]: x["motivo_fim"] for x in self.store.subagentes_do_terminal(TID)}
        self.assertEqual(hist, {"tu1": "turno"})

    def test_subagent_start_sem_pre_abre_linha(self):
        self.ev("SubagentStart", agent_id="w1", agent_type="workflow-agent")
        self.assertEqual(self.ativos(), [("workflow-agent", "w1", 0)])
        self.ev("SubagentStop", agent_id="w1", agent_type="workflow-agent")
        self.assertEqual(self.ativos(), [])

    def test_launcher_assina_subagent_start_sem_matcher(self):
        hooks = launcher.hook_settings(porta=8123, modo="http")["hooks"]
        self.assertIn("SubagentStart", hooks)
        self.assertNotIn("matcher", hooks["SubagentStart"][0])
        self.assertEqual(hooks["PreToolUse"][0]["matcher"], hook.MATCHER_SUBAGENTE)
