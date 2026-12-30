"""Onda 3: leitor de conversa, checkpoints acionáveis, bifurcar num turno, "precisa de você",
pasta duplicada, nome de grupo dobrado, git sem "HEAD", terminal no grupo, arquivar em lote,
abrir-externo com retorno e saúde."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tests.base import DISCO_IGNORA_CAIXA, TesteIsolado, linha_da_aba, so_windows
from tests.fakes import TesteApi, escrever_jsonl

from co import busca, repo, sessions


NOME = "A 2026-09-29 10:00"  # o -n que o launcher passa vira custom-title (e nome da sessão)


def conversa_real(sid: str, prompts: list[str], cwd: str, titulo_ai: str | None = None, nome: str | None = NOME) -> list[dict]:
    """Transcript no formato do Claude Code 2.1: cadeia por parentUuid, snapshot antes de cada
    prompt, ferramentas, tool_result, meta, subagente e metadados reescritos a cada turno."""
    linhas: list[dict] = []
    ant = None
    n = 0

    def ln(tipo: str, **extra) -> dict:
        nonlocal ant, n
        n += 1
        d = {"type": tipo, "uuid": f"u{n}", "parentUuid": ant, "sessionId": sid, "cwd": cwd,
             "timestamp": f"2026-09-29T10:{n:02d}:00Z", "isSidechain": False, **extra}
        ant = d["uuid"]
        linhas.append(d)
        return d

    if nome:
        linhas.append({"type": "custom-title", "customTitle": nome, "sessionId": sid})
        linhas.append({"type": "agent-name", "agentName": nome, "sessionId": sid})
    for i, p in enumerate(prompts, 1):
        linhas.append({"type": "file-history-snapshot", "messageId": f"u{n + 1}", "snapshot": {}})
        ln("user", message={"role": "user", "content": p}, promptId=f"p{i}")
        ln("user", isMeta=True, message={"content": "<system-reminder>meta</system-reminder>"})
        ln("assistant", session_id=sid, message={"model": "claude-opus-5-5", "content": [
            {"type": "thinking", "thinking": "pensando"},
            {"type": "text", "text": f"Vou olhar ({i})."},
        ]})
        ln("assistant", message={"model": "claude-opus-5-5", "content": [
            {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": "git status\ngit log"}},
        ]})
        ln("user", message={"content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": "SAIDA BRUTA"}]})
        ln("assistant", message={"model": "claude-opus-5-5", "content": [
            {"type": "tool_use", "id": f"e{i}", "name": "Edit",
             "input": {"file_path": os.path.join(cwd, "co", "store.py"), "old_string": "a", "new_string": "b"}},
        ]})
        ln("user", message={"content": [{"type": "tool_result", "tool_use_id": f"e{i}", "content": "ok"}]})
        ln("assistant", isSidechain=True, message={"content": [{"type": "text", "text": "SUBAGENTE"}]})
        ln("assistant", message={"model": "claude-opus-5-5", "content": [{"type": "text", "text": f"Resposta {i}."}]})
        ln("system", subtype="turn_duration", isMeta=True, durationMs=10)
        linhas.append({"type": "last-prompt", "lastPrompt": p, "leafUuid": ant, "sessionId": sid})
        if nome:
            linhas.append({"type": "custom-title", "customTitle": nome, "sessionId": sid})
        if titulo_ai:
            linhas.append({"type": "ai-title", "aiTitle": titulo_ai, "sessionId": sid})
    linhas.append({"type": "cost-state", "totalCostUSD": 0.1, "sessionId": sid})
    return linhas


class ConversaTests(TesteApi):
    def _sessao(self, sid="s1", prompts=("primeiro pedido", "segundo pedido", "terceiro pedido"), **kw):
        t = sessions.transcript_esperado(str(self.pasta_hub), sid)
        escrever_jsonl(t, conversa_real(sid, list(prompts), str(self.pasta_hub), **kw))
        self.store.registrar_sessao(sid, self.hid, nome=NOME, transcript_path=str(t))
        return t

    def get(self, sid, **params):
        return self.cli.get(f"/api/sessoes/{sid}/conversa", params={"hub_id": self.hid, **params})

    def test_turnos_mensagens_e_ferramentas(self):
        self._sessao(titulo_ai="Pedidos em série")
        r = self.get("s1")
        self.assertEqual(r.status_code, 200, r.text)
        c = r.json()
        self.assertEqual((c["session_id"], c["titulo"], c["fonte"], c["total_turnos"]), ("s1", "Pedidos em série", "transcript", 3))
        t1 = [m for m in c["turnos"] if m["turno"] == 1]
        self.assertEqual([m["papel"] for m in t1], ["user", "assistant", "assistant"])
        self.assertEqual(t1[0], {"turno": 1, "ts": t1[0]["ts"], "papel": "user", "texto": "primeiro pedido", "ferramentas": []})
        self.assertEqual(t1[1]["texto"], "Vou olhar (1).")
        self.assertEqual(t1[1]["ferramentas"], [
            {"nome": "Bash", "resumo": "Bash: git status"},
            {"nome": "Edit", "resumo": "Edit: co/store.py"},
        ])
        self.assertEqual((t1[2]["texto"], t1[2]["ferramentas"]), ("Resposta 1.", []))
        bruto = json.dumps(c, ensure_ascii=False)
        for proibido in ("SAIDA BRUTA", "SUBAGENTE", "system-reminder", "pensando"):
            self.assertNotIn(proibido, bruto)

    def test_paginacao(self):
        self._sessao()
        c = self.get("s1", desde_turno=2, limite=1).json()
        self.assertEqual(({m["turno"] for m in c["turnos"]}, c["total_turnos"]), ({2}, 3))
        c = self.get("s1", ate_turno=2).json()
        self.assertEqual({m["turno"] for m in c["turnos"]}, {1, 2})
        self.assertEqual(self.get("s1", desde_turno=9).json()["turnos"], [])
        self.assertEqual(self.get("s1", ate_turno=0).json()["turnos"], [])
        self.assertEqual(self.get("s1", desde_turno=0).status_code, 400)
        self.assertEqual(self.get("s1", limite=0).status_code, 400)

    def test_espelho_externa_e_404(self):
        t = self._sessao()
        espelho = sessions.caminho_espelho("A", "s1")
        sessions.espelhar(t, espelho)
        self.store.atualizar_sessao("s1", espelho_path=str(espelho))
        t.unlink()  # limpeza automática do Claude
        c = self.get("s1").json()
        self.assertEqual((c["fonte"], c["total_turnos"]), ("espelho", 3))

        ext = sessions.transcript_esperado(str(self.pasta_hub), "ext")
        escrever_jsonl(ext, conversa_real("ext", ["de fora"], str(self.pasta_hub), nome=None))
        c = self.get("ext").json()
        self.assertEqual((c["fonte"], c["titulo"], c["total_turnos"]), ("transcript", "de fora", 1))
        self.assertIsNone(self.store.sessao("ext"), "ler não registra a externa")

        self.assertEqual(self.get("nada").status_code, 404)
        self.assertEqual(self.get("..").status_code, 404)
        self.assertEqual(self.cli.get("/api/sessoes/ext/conversa").status_code, 404, "externa sem hub_id")
        self.assertEqual(self.cli.get("/api/sessoes/s1/conversa").status_code, 200, "registrada dispensa hub_id")
        self.assertEqual(self.cli.get("/api/sessoes/s1/conversa", params={"hub_id": 999}).status_code, 404)

    def test_turno_bate_com_a_busca(self):
        t = self._sessao()
        busca.indexar(self.store, "s1", t, self.hid)
        achados = busca.buscar(self.store, "segundo", [self.hid])
        self.assertEqual([r["turno"] for r in achados], [2])
        c = self.get("s1", desde_turno=2, limite=1).json()
        self.assertEqual(c["turnos"][0]["texto"], "segundo pedido")

    @so_windows("caminhos com barra invertida na conversa")
    def test_resumo_de_ferramentas(self):
        base = r"C:\repo"
        casos = [
            ("Read", {"file_path": r"C:\repo\co\x.py"}, "Read: co/x.py"),
            ("Write", {"file_path": r"D:\fora\y.txt"}, r"Write: D:\fora\y.txt"),
            ("Grep", {"pattern": "def x", "path": r"C:\repo\co"}, "Grep: def x em co"),
            ("Glob", {"pattern": "**/*.py"}, "Glob: **/*.py"),
            ("Agent", {"description": "Buscar uso", "prompt": "..."}, "Agent: Buscar uso"),
            ("TodoWrite", {"todos": [1, 2, 3]}, "TodoWrite: 3 itens"),
            ("WebFetch", {"url": "https://x.y", "prompt": "resuma"}, "WebFetch: https://x.y"),
            ("mcp__x__y", {}, "mcp__x__y"),
        ]
        for nome, entrada, esperado in casos:
            with self.subTest(nome):
                self.assertEqual(sessions.resumo_ferramenta(nome, entrada, base), esperado)
        longo = sessions.resumo_ferramenta("Bash", {"command": "echo " + "x" * 500})
        self.assertLessEqual(len(longo), sessions.RESUMO_FERRAMENTA_MAX)


class CheckpointsTests(TesteApi):
    def test_turno_conversa_por_checkpoint(self):
        t = self.abrir()
        sid, tid = t["session_id"], t["tid"]
        transcript = sessions.transcript_esperado(str(self.pasta_hub), sid)
        linhas = conversa_real(sid, ["um", "dois", "três"], str(self.pasta_hub))
        cortes = [i for i, d in enumerate(linhas) if d.get("type") == "last-prompt"]
        self.hook(tid, "SessionStart", sid, source="startup", transcript_path=str(transcript))
        for fim in cortes[:2]:  # dois turnos, um Stop cada
            escrever_jsonl(transcript, linhas[: fim + 1])
            self.hook(tid, "Stop", sid, transcript_path=str(transcript))
        escrever_jsonl(transcript, linhas)  # o terceiro turno já está no arquivo, sem Stop ainda
        cks = self.cli.get(f"/api/sessoes/{sid}/checkpoints").json()
        self.assertEqual([(c["turno"], c["turno_conversa"]) for c in cks], [(1, 1), (2, 2)])
        self.assertEqual(self.cli.get("/api/sessoes/nada/checkpoints").json(), [])

    def test_sem_transcript_vem_none(self):
        self.store.registrar_sessao("s", self.hid)
        self.store.registrar_checkpoint("s", 10, 100, "abc", "p")
        self.assertIsNone(self.cli.get("/api/sessoes/s/checkpoints").json()[0]["turno_conversa"])


class BifurcarEmTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.pai = sessions.transcript_esperado(str(self.pasta_hub), "pai")
        escrever_jsonl(self.pai, conversa_real("pai", ["um", "dois", "três"], str(self.pasta_hub), titulo_ai="Título do pai"))
        self.store.registrar_sessao("pai", self.hid, nome=NOME, transcript_path=str(self.pai))
        self.g = self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": "Assunto"}).json()
        self.cli.post("/api/sessoes/mover", json={"hub_id": self.hid, "session_ids": ["pai"], "grupo_id": self.g["id"]})

    def post(self, turno, sid="pai", **extra):
        return self.cli.post(f"/api/sessoes/{sid}/bifurcar-em", json={"hub_id": self.hid, "turno": turno, **extra})

    def test_corta_no_fim_do_turno_e_abre_resume(self):
        r = self.post(2, cols=90, rows=20)
        self.assertEqual(r.status_code, 200, r.text)
        term = r.json()
        novo = term["session_id"]
        self.assertNotEqual(novo, "pai")
        self.assertEqual((term["modo"], term["vivo"]), ("resume", True))
        self.assertTrue(term["titulo"].startswith("A · Duplicar: Título do pai (turno 2)"), term["titulo"])
        linha = linha_da_aba(self.app.state.terminais.lancados[-1])
        self.assertIn(f"--resume '{novo}'", linha)
        self.assertNotIn("--fork-session", linha)

        arquivo = sessions.transcript_esperado(str(self.pasta_hub), novo)
        dados = [json.loads(x) for x in arquivo.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([sessions.prompt_da_linha(d) for d in dados if sessions.prompt_da_linha(d)], ["um", "dois"])
        self.assertEqual({d["sessionId"] for d in dados if "sessionId" in d}, {novo})
        self.assertEqual({d["session_id"] for d in dados if "session_id" in d}, {novo})
        uuids = {d["uuid"] for d in dados if d.get("uuid")}
        self.assertTrue(all(d.get("parentUuid") in (None, *uuids) for d in dados), "cadeia intacta")
        self.assertTrue(all(d["messageId"] in uuids for d in dados if d["type"] == "file-history-snapshot"))
        self.assertFalse({"custom-title", "ai-title", "agent-name"} & {d["type"] for d in dados})
        self.assertEqual(dados[-1]["type"], "last-prompt", "termina no fim do turno 2")
        self.assertEqual(len(self.pai.read_text(encoding="utf-8").splitlines()), len(conversa_real("pai", ["um", "dois", "três"], "x", "t")), "pai intacto")

        s = self.store.sessao(novo)
        self.assertEqual((s["origem"], s["pai_session_id"], s["grupo_id"]), ("fork", "pai", self.g["id"]))
        lista = {x["session_id"]: x for x in self.cli.get(f"/api/hubs/{self.hid}/sessoes").json()}
        self.assertEqual(lista[novo]["titulo"], "↳ Título do pai (turno 2)", "título do pai não vaza")
        self.assertEqual(lista[novo]["n_prompts"], 2)

        # O hook da aba (resume do ID novo) não desfaz a origem nem o pai.
        self.hook(term["tid"], "SessionStart", novo, source="resume", transcript_path=str(arquivo))
        s = self.store.sessao(novo)
        self.assertEqual((s["origem"], s["pai_session_id"]), ("fork", "pai"))
        self.assertEqual(self.terminais()[term["tid"]]["session_id"], novo)

    def test_ultimo_turno_copia_tudo(self):
        novo = self.post(3).json()["session_id"]
        a = sessions.analisar_conversa(sessions.transcript_esperado(str(self.pasta_hub), novo))
        self.assertEqual(a["total_turnos"], 3)

    def test_erros(self):
        self.assertEqual(self.post(0).status_code, 400)
        self.assertEqual(self.post(4).status_code, 400)
        self.assertEqual(self.post(1, sid="nada").status_code, 404)
        self.assertEqual(self.cli.post("/api/sessoes/pai/bifurcar-em", json={"hub_id": 999, "turno": 1}).status_code, 404)
        self.assertEqual(len(list(sessions.dir_projeto(str(self.pasta_hub)).glob("*.jsonl"))), 1, "nada gravado")

    def test_falha_ao_abrir_nao_deixa_orfao(self):
        def quebra(*a, **k):
            raise RuntimeError("sem ConPTY")

        self.app.state.terminais.abrir = quebra
        r = self.post(1)
        self.assertEqual(r.status_code, 500)
        self.assertEqual([p.name for p in sessions.dir_projeto(str(self.pasta_hub)).glob("*.jsonl")], ["pai.jsonl"])
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM sessoes WHERE origem = 'fork'").fetchone()[0], 0)
        self.assertEqual(self.cli.get("/api/hubs").status_code, 200, "sem transação presa")

    def test_espelho_quando_o_original_sumiu(self):
        espelho = sessions.caminho_espelho("A", "pai")
        sessions.espelhar(self.pai, espelho)
        self.store.atualizar_sessao("pai", espelho_path=str(espelho))
        self.pai.unlink()
        novo = self.post(1).json()["session_id"]
        a = sessions.analisar_conversa(sessions.transcript_esperado(str(self.pasta_hub), novo))
        self.assertEqual(a["total_turnos"], 1)

    @unittest.skipUnless(os.name == "nt", "MAX_PATH é do Windows")
    def test_caminho_longo(self):
        fundo = self.tmp / ("p" * 120) / ("q" * 120)
        destino = fundo / "x.jsonl"
        self.assertGreater(len(str(destino)), 260)
        try:
            sessions.bifurcar_no_turno(self.pai, destino, 1, "novo")
            self.assertEqual(sessions.analisar_conversa(destino)["total_turnos"], 1)
        finally:  # o rmtree do tearDown não passa do MAX_PATH: apaga pelo caminho longo
            shutil.rmtree("\\\\?\\" + os.path.abspath(self.tmp / ("p" * 120)), ignore_errors=True)
        self.assertFalse((self.tmp / ("p" * 120)).exists())


class PrecisaDeVoceTests(TesteApi):
    def test_stop_depois_idle_prompt_fica_concluido(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "SessionStart", sid, source="startup")
        self.hook(tid, "UserPromptSubmit", sid, prompt="faz")
        self.hook(tid, "Stop", sid, last_assistant_message="feito")
        self.hook(tid, "Notification", sid, notification_type="idle_prompt", message="Claude is waiting for your input")
        a = self.terminais()[tid]
        self.assertEqual((a["estado"], a["precisa_de_voce"], a["detalhe"]), ("concluido", False, "feito"))

        self.hook(tid, "UserPromptSubmit", sid, prompt="de novo")
        self.hook(tid, "Notification", sid, notification_type="permission_prompt", message="Permitir Bash?")
        self.hook(tid, "Notification", sid, notification_type="idle_prompt", message="Claude is waiting for your input")
        a = self.terminais()[tid]
        self.assertEqual((a["estado"], a["precisa_de_voce"]), ("aguardando_permissao", True), "idle não apaga a permissão")

        self.hook(tid, "StopFailure", sid, error="overloaded")
        self.assertEqual(self.terminais()[tid]["precisa_de_voce"], True)

        # Aba recém-aberta que só recebeu idle_prompt: ocioso, neutra.
        outra = self.abrir()
        self.hook(outra["tid"], "SessionStart", outra["session_id"], source="startup")
        self.hook(outra["tid"], "Notification", outra["session_id"], notification_type="idle_prompt", message="m")
        b = self.terminais()[outra["tid"]]
        self.assertEqual((b["estado"], b["precisa_de_voce"]), ("ocioso", False))


class HubPastaTests(TesteApi):
    def test_pasta_duplicada_409(self):
        maiuscula = str(self.pasta_hub).upper() if DISCO_IGNORA_CAIXA else str(self.pasta_hub)
        variantes = [maiuscula, str(self.pasta_hub) + os.sep, str(self.pasta_hub / "sub" / "..")]
        (self.pasta_hub / "sub").mkdir()
        for pasta in variantes:
            with self.subTest(pasta=pasta):
                r = self.cli.post("/api/hubs", json={"nome": "Outro", "pasta": pasta})
                self.assertEqual(r.status_code, 409, r.text)
                self.assertEqual(r.json()["hub_existente"], {"id": self.hid, "nome": "A"})
                self.assertIn("A", r.json()["detail"])
        self.assertEqual(len(self.cli.get("/api/hubs").json()), 1)

        pasta_b = self.tmp / "b"
        pasta_b.mkdir()
        hb = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b)}).json()["id"]
        r = self.cli.put(f"/api/hubs/{hb}", json={"nome": "B", "pasta": str(self.pasta_hub)})
        self.assertEqual((r.status_code, r.json()["hub_existente"]["id"]), (409, self.hid))
        r = self.cli.put(f"/api/hubs/{self.hid}", json={"nome": "A2", "pasta": maiuscula})
        self.assertEqual(r.status_code, 200, "o próprio hub pode manter a pasta")
        self.assertEqual(self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(self.tmp)}).status_code, 400, "nome repetido")

    def test_caminho_relativo_400(self):
        for pasta in ("relativa", r"..\scratch", ".", r"\sem-drive" if os.name == "nt" else "sem/barra"):
            with self.subTest(pasta=pasta):
                r = self.cli.post("/api/hubs", json={"nome": "R", "pasta": pasta})
                self.assertEqual(r.status_code, 400)
                self.assertIn("caminho absoluto", r.json()["detail"])


class NomeGrupoTests(TesteApi):
    def test_unico_sem_caixa_nem_acento(self):
        g = self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": "Vigência"}).json()
        for nome in ("vigência", "VIGENCIA", " vigencia ", "Vigencia"):
            with self.subTest(nome=nome):
                r = self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": nome})
                self.assertEqual(r.status_code, 400, r.text)
                self.assertIn("Vigência", r.json()["detail"])
        outro = self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": "Outro"}).json()
        self.assertEqual(self.cli.put(f"/api/grupos/{outro['id']}", json={"nome": "VIGÊNCIA"}).status_code, 400)
        r = self.cli.put(f"/api/grupos/{g['id']}", json={"nome": "VIGÊNCIA"})
        self.assertEqual((r.status_code, r.json()["nome"]), (200, "VIGÊNCIA"), "renomear a si mesmo só na caixa")
        pasta_b = self.tmp / "b"
        pasta_b.mkdir()
        hb = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b)}).json()["id"]
        self.assertEqual(self.cli.post(f"/api/hubs/{hb}/grupos", json={"nome": "vigencia"}).status_code, 200)


class BranchDoTranscriptTests(TesteApi):
    def test_sessao_fora_de_git_nao_mostra_head(self):
        t = sessions.transcript_esperado(str(self.pasta_hub), "s")
        escrever_jsonl(t, [{"type": "user", "gitBranch": "HEAD", "message": {"content": "oi"}}])
        self.store.registrar_sessao("s", self.hid, transcript_path=str(t))
        s = self.cli.get(f"/api/hubs/{self.hid}/sessoes").json()[0]
        self.assertIsNone(s["git_branch"])


class TerminalNoGrupoTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.g = self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": "G"}).json()

    def post(self, **body):
        return self.cli.post(f"/api/hubs/{self.hid}/terminais", json=body)

    def test_novo_resume_e_fork(self):
        t = self.post(modo="novo", grupo_id=self.g["id"]).json()
        self.assertEqual(self.store.sessao(t["session_id"])["grupo_id"], self.g["id"])

        ext = sessions.transcript_esperado(str(self.pasta_hub), "ext")
        escrever_jsonl(ext, conversa_real("ext", ["x"], str(self.pasta_hub)))
        self.post(modo="resume", session_id="ext", grupo_id=self.g["id"])
        self.assertEqual(self.store.sessao("ext")["grupo_id"], self.g["id"])

        f = self.post(modo="fork", session_id="ext", grupo_id=self.g["id"]).json()
        self.assertIsNone(f["session_id"])
        self.hook(f["tid"], "SessionStart", "filha", source="fork")
        self.assertEqual(self.terminais()[f["tid"]]["session_id"], "filha")
        self.assertEqual(self.store.sessao("filha")["grupo_id"], self.g["id"], "aplicado quando o ID chega")
        sem = self.post(modo="novo").json()
        self.assertIsNone(self.store.sessao(sem["session_id"])["grupo_id"])

    def test_validacoes(self):
        pasta_b = self.tmp / "b"
        pasta_b.mkdir()
        hb = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b)}).json()["id"]
        alheio = self.cli.post(f"/api/hubs/{hb}/grupos", json={"nome": "X"}).json()
        n = len(self.app.state.terminais.lancados)
        self.assertEqual(self.post(modo="novo", grupo_id=alheio["id"]).status_code, 400)
        self.assertEqual(self.post(modo="novo", grupo_id=999).status_code, 400)
        self.assertEqual(self.post(modo="shell", grupo_id=self.g["id"]).status_code, 400)
        self.store.registrar_sessao("de-b", hb)
        self.assertEqual(self.post(modo="resume", session_id="de-b", grupo_id=self.g["id"]).status_code, 400)
        self.assertEqual(len(self.app.state.terminais.lancados), n, "nada abriu")


class ArquivarLoteTests(TesteApi):
    def test_arquivar_e_desarquivar(self):
        for sid in ("s1", "s2"):
            t = sessions.transcript_esperado(str(self.pasta_hub), sid)
            escrever_jsonl(t, conversa_real(sid, [sid], str(self.pasta_hub)))
            self.store.registrar_sessao(sid, self.hid, transcript_path=str(t))
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), "ext"), conversa_real("ext", ["e"], str(self.pasta_hub)))
        r = self.cli.post("/api/sessoes/arquivar", json={"hub_id": self.hid, "session_ids": ["s1", "ext", "s1"], "arquivada": True})
        self.assertEqual(r.json(), {"ok": True, "alteradas": 2})
        self.assertEqual({s["session_id"] for s in self.cli.get(f"/api/hubs/{self.hid}/sessoes").json()}, {"s2"})
        self.assertEqual(self.store.sessao("ext")["origem"], "externa")
        r = self.cli.post("/api/sessoes/arquivar", json={"hub_id": self.hid, "session_ids": ["s1", "ext"], "arquivada": False})
        self.assertEqual(r.json()["alteradas"], 2)
        self.assertEqual({s["session_id"] for s in self.cli.get(f"/api/hubs/{self.hid}/sessoes").json()}, {"s1", "s2", "ext"})

    def test_tudo_ou_nada(self):
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), "ext"), conversa_real("ext", ["e"], str(self.pasta_hub)))
        r = self.cli.post("/api/sessoes/arquivar", json={"hub_id": self.hid, "session_ids": ["ext", "nada"], "arquivada": True})
        self.assertEqual(r.status_code, 404)
        self.assertIsNone(self.store.sessao("ext"))
        self.assertEqual(self.cli.post("/api/sessoes/arquivar", json={"hub_id": 999, "session_ids": []}).status_code, 404)


class AbrirExternoSaudeTests(TesteApi):
    def test_retorno_e_erros_legiveis(self):
        r = self.cli.post("/api/abrir-externo", json={"tipo": "pasta", "alvo": str(self.pasta_hub)})
        self.assertEqual(r.json(), {"ok": True, "tipo": "pasta", "alvo": os.path.abspath(str(self.pasta_hub))})

        def sem_code(tipo, alvo):
            raise FileNotFoundError("VS Code (code) não encontrado no PATH.")

        self.app.state.abridor = sem_code
        r = self.cli.post("/api/abrir-externo", json={"tipo": "vscode", "alvo": str(self.pasta_hub)})
        self.assertEqual((r.status_code, r.json()["detail"]), (501, "VS Code (code) não encontrado no PATH."))

        def negado(tipo, alvo):
            raise PermissionError(13, "Acesso negado")

        self.app.state.abridor = negado
        r = self.cli.post("/api/abrir-externo", json={"tipo": "pasta", "alvo": str(self.pasta_hub)})
        self.assertEqual(r.status_code, 500)
        self.assertIn("Acesso negado", r.json()["detail"])

    def test_vscode_ausente_de_verdade(self):
        with mock.patch.object(repo.shutil, "which", return_value=None), mock.patch.object(repo, "CODE_NO_MAC", str(self.tmp / "sem-code")):
            with self.assertRaisesRegex(FileNotFoundError, "VS Code \\(code\\) não encontrado no PATH"):
                repo.abrir("vscode", str(self.pasta_hub))

    def test_saude(self):
        r = self.cli.get("/api/saude")
        self.assertEqual(r.status_code, 200)
        corpo = r.json()
        self.assertEqual((corpo["ok"], corpo["versao"]), (True, __import__("co").__version__))
        self.assertTrue(corpo["inicio"].startswith("20"))
        self.assertEqual(TestClient(self.app).get("/api/saude").status_code, 401)


class PredicadoTurnoTests(TesteIsolado):
    def test_uma_regra_para_todos(self):
        casos = [
            ({"type": "user", "message": {"content": "oi"}}, "oi"),
            ({"type": "user", "message": {"content": [{"type": "text", "text": "com imagem"}, {"type": "image"}]}}, "com imagem"),
            ({"type": "user", "isMeta": True, "message": {"content": "x"}}, None),
            ({"type": "user", "isSidechain": True, "message": {"content": "x"}}, None),
            ({"type": "user", "message": {"content": "<command-name>/clear</command-name>"}}, None),
            ({"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}}, None),
            ({"type": "assistant", "message": {"content": "x"}}, None),
            (None, None),
        ]
        for d, esperado in casos:
            with self.subTest(d=d):
                self.assertEqual(sessions.prompt_da_linha(d), esperado)


if __name__ == "__main__":
    unittest.main()
