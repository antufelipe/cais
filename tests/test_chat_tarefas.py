"""Rodapé de tarefas do modo Chat (co/chat_tarefas.py): workflows e subagentes lidos da pasta da sessão, o
quadro incremental, a conversa (só leitura) de um agente e a rota /api/terminais/{tid}/chat/agente/{id}.

Fixtures fictícias com o formato que o Claude Code grava em disco."""

from __future__ import annotations

import json
import os
import time
import unittest
from pathlib import Path

from tests.base import TesteIsolado
from tests.fakes import TOKEN, TesteApi, escrever_jsonl

from co import chat, chat_tarefas

SCRIPT = """export const meta = {
  name: 'demo-relatorio',
  description: 'Gera um relatório de exemplo',
  phases: [
    { title: 'Coleta', detail: 'lê as fontes' },
    { title: "Escrita", detail: 'redige' },
    { title: 'Revisão', detail: 'confere' },
  ],
}
export default async function () {}
"""


def linha_sub(tipo, conteudo, uid, aid="a1"):
    return {"type": tipo, "isSidechain": True, "agentId": aid, "uuid": uid,
            "message": {"role": tipo, "content": conteudo}}


def uso_sub(tid_uso, nome, entrada, uid, aid="a1"):
    return linha_sub("assistant", [{"type": "tool_use", "id": tid_uso, "name": nome, "input": entrada}], uid, aid)


def notificacao(task_id, status, resumo, uso=None, extra=""):
    partes = [f"<task-id>{task_id}</task-id>"]
    if uso:
        partes.append(f"<tool-use-id>{uso}</tool-use-id>")
    partes += [f"<status>{status}</status>", f"<summary>{resumo}</summary>", f"<result>texto</result>{extra}"]
    return {"type": "user", "uuid": "n-" + task_id + status, "message": {"role": "user", "content":
            "<task-notification>\n" + "\n".join(partes) + "\n</task-notification>"}}


def envelhecer(path: Path, segundos: float) -> None:
    t = time.time() - segundos
    os.utime(path, (t, t))


class TestNormalizarTarefas(unittest.TestCase):
    def test_notificacao_traz_tarefa_estado_uso_e_run(self):
        it = chat.normalizar(notificacao("wabc", "stopped", 'Background workflow "demo" (run wf_0a1b2c3d-4e5) didn\'t finish', uso="toolu_w"))[0]
        self.assertEqual((it["sub"], it["tarefa"], it["estado"], it["uso"], it["run"]),
                         ("notificacao", "wabc", "stopped", "toolu_w", "wf_0a1b2c3d-4e5"))
        it = chat.normalizar(notificacao("a9", "completed", 'Agent "x" is waiting on its own background work'))[0]
        self.assertTrue(it["espera"])
        self.assertNotIn("uso", it, "notificação repetida vem sem tool-use-id")
        it = chat.normalizar(notificacao("w2", "completed", 'Dynamic workflow "y" completed',
                                         extra="<diagnostics>C:/p/subagents/workflows/wf_11112222-333/journal.jsonl</diagnostics>"))[0]
        self.assertEqual(it["run"], "wf_11112222-333", "o runId sai do diagnóstico depois do <result>")

    def test_resultado_do_workflow_traz_run(self):
        d = {"type": "user", "uuid": "r", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_w", "content": "Workflow launched"}]},
             "toolUseResult": {"status": "async_launched", "taskId": "wabc", "taskType": "local_workflow", "runId": "wf_0a1b2c3d-4e5"}}
        it = chat.normalizar(d)[0]
        self.assertEqual((it["run"], it["tarefa"], it["fundo"]), ("wf_0a1b2c3d-4e5", "wabc", True))


class TestTarefas(TesteIsolado):
    def setUp(self):
        super().setUp()
        self.arq = self.tmp / "proj" / "s1.jsonl"
        escrever_jsonl(self.arq, [{"type": "user", "uuid": "u", "message": {"content": "oi"}}])
        self.pasta = self.tmp / "proj" / "s1"
        self.subs = self.pasta / "subagents"
        self.run = "wf_0a1b2c3d-4e5"
        self.wfdir = self.subs / "workflows" / self.run

    def criar_workflow(self):
        (self.pasta / "workflows" / "scripts").mkdir(parents=True)
        (self.pasta / "workflows" / "scripts" / f"demo-relatorio-{self.run}.js").write_text(SCRIPT, encoding="utf-8")
        escrever_jsonl(self.wfdir / "journal.jsonl", [
            {"type": "launched"},
            {"type": "started", "key": "k1", "agentId": "b1", "label": "coleta:fontes", "phase": "Coleta"},
            {"type": "started", "key": "k2", "agentId": "b2", "label": "coleta:extra", "phase": "Coleta"},
        ])
        escrever_jsonl(self.wfdir / "agent-b1.jsonl", [uso_sub("t1", "Read", {"file_path": "C:/x/a.md"}, "1", "b1")])
        escrever_jsonl(self.wfdir / "agent-b2.jsonl", [uso_sub("t2", "Grep", {"pattern": "foo"}, "2", "b2"),
                                                       uso_sub("t3", "Bash", {"command": "ls"}, "3", "b2")])

    def test_workflow_rodando_fases_e_agentes_e_depois_concluido(self):
        self.criar_workflow()
        t = chat_tarefas.Tarefas(self.arq)
        q = t.quadro(inicial=True)
        self.assertTrue(q["todos"])
        (wf,) = q["itens"]
        self.assertEqual((wf["tipo"], wf["nome"], wf["estado"], wf["fase"], wf["ativos"], wf["total"]),
                         ("wf", "demo-relatorio", "rodando", "Coleta", 2, 2))
        self.assertEqual([(f["titulo"], f["estado"]) for f in wf["fases"]],
                         [("Coleta", "atual"), ("Escrita", "futura"), ("Revisão", "futura")])
        self.assertEqual([(a["id"], a["acoes"], a["ultima"]) for a in wf["agentes"]],
                         [("b1", 1, "Read: C:/x/a.md"), ("b2", 2, "Bash: ls")])
        t.proxima = 0
        self.assertIsNone(t.quadro(), "nada mudou: nada vai pelo WebSocket")

        escrever_jsonl(self.wfdir / "journal.jsonl", [
            {"type": "result", "key": "k1", "agentId": "b1", "result": "ok"},
            {"type": "started", "key": "k3", "agentId": "b3", "label": "escrita", "phase": "Escrita"},
        ], anexar=True)
        t.proxima = 0
        (wf,) = t.quadro()["itens"]
        self.assertEqual((wf["fase"], wf["ativos"], wf["total"]), ("Escrita", 2, 3))
        self.assertEqual([a["estado"] for a in wf["agentes"]], ["concluido", "rodando", "rodando"])
        self.assertEqual([f["estado"] for f in wf["fases"]], ["feita", "atual", "futura"])

        (self.pasta / "workflows" / f"{self.run}.json").write_text(json.dumps({
            "runId": self.run, "status": "completed", "workflowName": "demo-relatorio",
            "phases": [{"title": "Coleta"}, {"title": "Escrita"}, {"title": "Revisão"}],
            "workflowProgress": [
                {"type": "workflow_phase", "index": 1, "title": "Coleta"},
                {"type": "workflow_agent", "label": "coleta:fontes", "phaseTitle": "Coleta", "agentId": "b1", "state": "done", "lastToolName": "Read", "toolCalls": 4},
                {"type": "workflow_agent", "label": "escrita", "phaseTitle": "Escrita", "agentId": "b3", "state": "failed", "toolCalls": 1},
            ]}), encoding="utf-8")
        t.proxima = 0
        (wf,) = t.quadro()["itens"]
        self.assertEqual((wf["estado"], wf["total"], wf["ativos"]), ("concluido", 2, 0))
        self.assertEqual([(a["id"], a["estado"], a["acoes"]) for a in wf["agentes"]], [("b1", "concluido", 4), ("b3", "falhou", 1)])
        self.assertTrue(all(f["estado"] == "feita" for f in wf["fases"]))

    def test_workflow_parado_por_notificacao_ou_inatividade(self):
        self.criar_workflow()
        t = chat_tarefas.Tarefas(self.arq)
        t.notar(chat.normalizar(notificacao("wabc", "stopped", f'Background workflow "demo" (run {self.run}) didn\'t finish')))
        (wf,) = t.quadro(inicial=True)["itens"]
        self.assertEqual(wf["estado"], "parado")
        self.assertEqual({a["estado"] for a in wf["agentes"]}, {"parado"})

        t2 = chat_tarefas.Tarefas(self.arq)
        for p in self.wfdir.iterdir():
            envelhecer(p, chat_tarefas.INATIVO_S + 60)
        (wf,) = t2.quadro(inicial=True)["itens"]
        self.assertEqual(wf["estado"], "parado", "sem fim registrado e sem escrita há muito tempo")

        t3 = chat_tarefas.Tarefas(self.arq)
        for p in self.wfdir.iterdir():
            envelhecer(p, chat_tarefas.RECENTE_S + chat_tarefas.INATIVO_S)
        self.assertEqual(t3.quadro(inicial=True)["itens"], [], "parado há muito tempo: some do rodapé")

    def test_aviso_antigo_vale_pela_hora_da_linha(self):
        self.criar_workflow()
        t = chat_tarefas.Tarefas(self.arq)
        antigo = notificacao("wabc", "stopped", f'Background workflow "demo" (run {self.run}) didn\'t finish')
        antigo["timestamp"] = "2026-01-01T00:00:00Z"  # a janela inicial traz avisos de dias atrás
        t.notar(chat.normalizar(antigo))
        (wf,) = t.quadro(inicial=True)["itens"]
        self.assertEqual(wf["estado"], "rodando", "o journal foi escrito depois do aviso: retomado")

    def test_nova_tentativa_com_a_mesma_key_substitui_a_anterior(self):
        self.criar_workflow()
        escrever_jsonl(self.wfdir / "journal.jsonl", [
            {"type": "started", "key": "k2", "agentId": "b9", "label": "coleta:extra", "phase": "Coleta"},
            {"type": "result", "key": "k2", "agentId": "b9", "result": "ok"},
        ], anexar=True)
        (wf,) = chat_tarefas.Tarefas(self.arq).quadro(inicial=True)["itens"]
        self.assertEqual([(a["id"], a["estado"]) for a in wf["agentes"]], [("b1", "rodando"), ("b9", "concluido")])
        self.assertEqual((wf["ativos"], wf["total"]), (1, 2))
        escrever_jsonl(self.wfdir / "agent-b1.jsonl", [linha_sub("user", [{"type": "text", "text": "[Request interrupted by user]"}], "i", "b1")], anexar=True)
        (wf,) = chat_tarefas.Tarefas(self.arq).quadro(inicial=True)["itens"]
        self.assertEqual((wf["agentes"][0]["estado"], wf["ativos"]), ("parado", 0), "agente interrompido não conta como ativo")

    def test_workflow_frio_retomado_volta(self):
        self.criar_workflow()
        final = self.pasta / "workflows" / f"{self.run}.json"
        final.write_text(json.dumps({"status": "completed", "workflowName": "demo-relatorio", "workflowProgress": []}), encoding="utf-8")
        for p in [final, *self.wfdir.iterdir()]:
            envelhecer(p, chat_tarefas.RECENTE_S + 60)
        t = chat_tarefas.Tarefas(self.arq)
        self.assertEqual(t.quadro(inicial=True)["itens"], [], "acabou faz tempo")
        self.assertTrue(t.wfs[self.run].frio)
        escrever_jsonl(self.wfdir / "journal.jsonl", [{"type": "started", "key": "k5", "agentId": "b5", "label": "revisao", "phase": "Revisão"}], anexar=True)
        t.proxima = 0
        (wf,) = t.quadro()["itens"]
        self.assertEqual((wf["estado"], wf["fase"]), ("rodando", "Revisão"), "journal mudou depois do registro de fim: retomado")

    def test_subagente_rodando_concluido_retomado_e_parado(self):
        arq = self.subs / "agent-a1.jsonl"
        meta = self.subs / "agent-a1.meta.json"
        escrever_jsonl(arq, [linha_sub("user", "Pesquise X", "p"), uso_sub("t1", "WebSearch", {"query": "x"}, "q")])
        meta.write_text(json.dumps({"agentType": "general-purpose", "description": "Pesquisa X", "toolUseId": "toolu_a",
                                    "requestShape": "background"}), encoding="utf-8")
        t = chat_tarefas.Tarefas(self.arq)
        (s,) = t.quadro(inicial=True)["itens"]
        self.assertEqual((s["tipo"], s["nome"], s["estado"], s["acoes"], s["ultima"], s["fundo"], s["uso"]),
                         ("sub", "Pesquisa X", "rodando", 1, "WebSearch: x", True, "toolu_a"))

        meta.write_text(json.dumps({"description": "Pesquisa X", "toolUseId": "toolu_a", "requestShape": "background", "finished": True}), encoding="utf-8")
        t.proxima = 0
        q = t.quadro()
        self.assertEqual((q["itens"][0]["estado"], q["removidos"]), ("concluido", []))

        # retomado: o .jsonl volta a crescer bem depois do meta `finished`
        envelhecer(meta, 60)
        escrever_jsonl(arq, [uso_sub("t2", "Read", {"file_path": "C:/y.md"}, "r")], anexar=True)
        t.proxima = 0
        s = t.quadro()["itens"][0]
        self.assertEqual((s["estado"], s["acoes"]), ("rodando", 2))

        t.notar(chat.normalizar(notificacao("a1", "killed", 'Agent "Pesquisa X" was stopped')))
        t.proxima = 0
        self.assertEqual(t.quadro()["itens"][0]["estado"], "parado")

    def test_fim_gravado_no_mesmo_instante_do_relogio(self):
        """O relógio de arquivos do Windows anda em saltos: duas gravações seguidas podem ficar com a mesma hora."""
        escrever_jsonl(self.subs / "agent-a1.jsonl", [uso_sub("t1", "WebSearch", {"query": "x"}, "q")])
        meta, hora = self.subs / "agent-a1.meta.json", time.time()
        meta.write_text(json.dumps({"description": "X"}), encoding="utf-8")
        os.utime(meta, (hora, hora))
        t = chat_tarefas.Tarefas(self.arq)
        self.assertEqual(t.quadro(inicial=True)["itens"][0]["estado"], "rodando")
        meta.write_text(json.dumps({"description": "X", "finished": True}), encoding="utf-8")
        os.utime(meta, (hora, hora))
        t.proxima = 0
        self.assertEqual(((t.quadro() or {}).get("itens") or [{}])[0].get("estado"), "concluido")

    def test_subagente_antigo_some_e_teto(self):
        for i in range(chat_tarefas.MAX_SUBS + 3):
            arq = self.subs / f"agent-c{i}.jsonl"
            escrever_jsonl(arq, [uso_sub("t", "Bash", {"command": "ls"}, "x", f"c{i}")])
            (self.subs / f"agent-c{i}.meta.json").write_text(json.dumps({"description": f"c{i}"}), encoding="utf-8")
        velho = self.subs / "agent-v.jsonl"
        escrever_jsonl(velho, [uso_sub("t", "Bash", {"command": "ls"}, "x", "v")])
        (self.subs / "agent-v.meta.json").write_text(json.dumps({"description": "velho", "finished": True}), encoding="utf-8")
        envelhecer(velho, chat_tarefas.RECENTE_S + 10)
        envelhecer(self.subs / "agent-v.meta.json", chat_tarefas.RECENTE_S + 10)
        itens = chat_tarefas.Tarefas(self.arq).quadro(inicial=True)["itens"]
        self.assertEqual(len(itens), chat_tarefas.MAX_SUBS)
        self.assertNotIn("v", [x["id"] for x in itens])

    def test_conversa_do_agente_janela_desde_e_ids(self):
        arq = self.subs / "agent-a1.jsonl"
        escrever_jsonl(arq, [linha_sub("user", "Pesquise X", "p"), uso_sub("t1", "Bash", {"command": "ls"}, "q"),
                             linha_sub("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "a.txt"}], "r")])
        self.assertEqual(chat_tarefas.caminho_agente(self.arq, "a1"), arq)
        for ruim in ("../a1", "a1/..", "", "a" * 65):
            self.assertIsNone(chat_tarefas.caminho_agente(self.arq, ruim), ruim)
        self.assertIsNone(chat_tarefas.caminho_agente(self.arq, "a1", wf="../x"))
        self.assertIsNone(chat_tarefas.caminho_agente(self.arq, "zz"), "não existe")
        j = chat_tarefas.janela_agente(arq)
        self.assertEqual([x["k"] for x in j["itens"]], ["user", "ferramenta", "resultado"], "linhas isSidechain viram a conversa")
        self.assertEqual(j["inicio"], 0)
        escrever_jsonl(arq, [linha_sub("assistant", [{"type": "text", "text": "pronto"}], "s")], anexar=True)
        d = chat_tarefas.desde_agente(arq, j["fim"])
        self.assertEqual([x.get("texto") for x in d["itens"]], ["pronto"])
        self.assertEqual(chat_tarefas.desde_agente(arq, d["fim"])["itens"], [])
        self.assertTrue(chat_tarefas.desde_agente(arq, d["fim"] + 10_000)["reinicio"])
        pequena = chat_tarefas.janela_agente(arq, max_bytes=40)
        self.assertGreater(pequena["inicio"], 0, "janela por bytes: o resto vem no 'carregar anteriores'")

    def test_meta_do_script(self):
        m = chat_tarefas.meta_do_script(SCRIPT)
        self.assertEqual(m, {"nome": "demo-relatorio", "fases": ["Coleta", "Escrita", "Revisão"]})
        self.assertEqual(chat_tarefas.meta_do_script("nada aqui"), {"nome": None, "fases": []})


class TestRotasTarefas(TesteApi):
    def setUp(self):
        super().setUp()
        self.app.state.chat_tick_s = 0.05
        t = self.abrir()
        self.tid, self.sid = t["tid"], t["session_id"]
        self.arq = self.tmp / "projects" / "x" / f"{self.sid}.jsonl"
        escrever_jsonl(self.arq, [{"type": "user", "uuid": "u1", "message": {"role": "user", "content": "primeiro"}}])
        self.hook(self.tid, "SessionStart", self.sid, source="startup", transcript_path=str(self.arq))
        self.subs = self.arq.parent / self.sid / "subagents"

    def test_ws_manda_quadro_e_mudancas_e_rota_da_conversa(self):
        escrever_jsonl(self.subs / "agent-a1.jsonl", [linha_sub("user", "Pesquise X", "p"), uso_sub("t1", "Bash", {"command": "ls"}, "q")])
        (self.subs / "agent-a1.meta.json").write_text(json.dumps({"description": "Pesquisa X", "requestShape": "background"}), encoding="utf-8")
        chat_tarefas_varrer = chat_tarefas.VARRER_S
        chat_tarefas.VARRER_S = 0.05
        try:
            with self.cli.websocket_connect(f"/ws/chat/{self.tid}?token={TOKEN}") as ws:
                tipos = []
                m = ws.receive_json()
                while m["t"] != "tarefas":
                    tipos.append(m["t"])
                    m = ws.receive_json()
                self.assertIn("inicio", tipos, "o quadro vem depois do inicio")
                self.assertTrue(m["todos"])
                self.assertEqual([(x["id"], x["estado"], x["acoes"]) for x in m["itens"]], [("a1", "rodando", 1)])
                escrever_jsonl(self.subs / "agent-a1.jsonl", [uso_sub("t2", "Read", {"file_path": "C:/z.md"}, "r")], anexar=True)
                m = ws.receive_json()
                while m["t"] != "tarefas":
                    m = ws.receive_json()
                self.assertEqual((m["itens"][0]["acoes"], m["itens"][0]["ultima"], m.get("todos")), (2, "Read: C:/z.md", None))
        finally:
            chat_tarefas.VARRER_S = chat_tarefas_varrer
        r = self.cli.get(f"/api/terminais/{self.tid}/chat/agente/a1").json()
        self.assertEqual([x["k"] for x in r["itens"]], ["user", "ferramenta", "ferramenta"])
        r2 = self.cli.get(f"/api/terminais/{self.tid}/chat/agente/a1?desde={r['fim']}").json()
        self.assertEqual((r2["itens"], r2["fim"]), ([], r["fim"]))
        self.assertEqual(self.cli.get(f"/api/terminais/{self.tid}/chat/agente/nao-existe").status_code, 404)
        self.assertEqual(self.cli.get(f"/api/terminais/{self.tid}/chat/agente/a1?wf=..%2Fx").status_code, 404)
        self.assertEqual(self.cli.get(f"/api/terminais/{self.tid}/chat/agente/a1?desde=-1").status_code, 400)
        self.assertEqual(self.cli.get("/api/terminais/zzz/chat/agente/a1").status_code, 404)


if __name__ == "__main__":
    unittest.main()
