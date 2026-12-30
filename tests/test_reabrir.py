from __future__ import annotations

import shlex
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from tests.base import WINDOWS, linha_da_aba
from tests.fakes import TOKEN, GerenciadorFalso, TesteApi, a, escrever_jsonl, u

from co import hook, sessions
from co.server import TOKEN_HEADER, criar_app


class ReabrirTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.store.definir_preferencia(hook.PREF_COPIA, True)

    def _com_conversa(self, t: dict, prompt: str) -> None:
        transcript = sessions.transcript_esperado(str(self.pasta_hub), t["session_id"])
        escrever_jsonl(transcript, [u(prompt)])
        self.hook(t["tid"], "SessionStart", t["session_id"], source="startup", transcript_path=str(transcript))
        self.hook(t["tid"], "UserPromptSubmit", t["session_id"], prompt=prompt)
        self.hook(t["tid"], "Stop", t["session_id"], transcript_path=str(transcript))

    def _reiniciar_app(self) -> None:
        """Fecha o app como o app.py faz (fechar_todos) e sobe outra execução no mesmo banco."""
        self.app.state.terminais.fechar_todos()
        self.app = criar_app(token=TOKEN, store=self.store)
        self.app.state.terminais = GerenciadorFalso()
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = TOKEN

    def test_reabre_as_abertas_na_ordem_e_pula_as_fechadas_pelo_usuario(self):
        abas = [self.abrir() for _ in range(4)]
        for i, t in enumerate(abas):
            self._com_conversa(t, f"assunto {i}")
        vazia = self.abrir()  # nunca teve prompt: nada a retomar
        self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "shell"})
        self.cli.delete(f"/api/terminais/{abas[1]['tid']}")  # ✕ do usuário
        self.assertEqual(self.cli.get("/api/terminais/anteriores").json(), [], "nada de execução anterior ainda")

        self._reiniciar_app()
        ant = self.cli.get("/api/terminais/anteriores").json()
        esperados = [abas[i]["session_id"] for i in (0, 2, 3)]
        self.assertEqual([x["session_id"] for x in ant], esperados)
        self.assertNotIn(vazia["session_id"], [x["session_id"] for x in ant])
        self.assertEqual((ant[0]["titulo"], ant[0]["hub_nome"], ant[0]["disponivel"], ant[0]["motivo"]), ("assunto 0", "A", True, None))

        r = self.cli.post("/api/terminais/reabrir", json={"session_ids": esperados, "cols": 100, "rows": 20})
        self.assertEqual(r.status_code, 200, r.text)
        corpo = r.json()
        self.assertEqual(corpo["avisos"], [])
        self.assertEqual([t["session_id"] for t in corpo["abertos"]], esperados)
        self.assertEqual({t["modo"] for t in corpo["abertos"]}, {"resume"})
        linhas = [linha_da_aba(l) for l in self.app.state.terminais.lancados]
        for sid, linha in zip(esperados, linhas):
            self.assertIn(f"--resume '{sid}'", linha)
        self.assertEqual(self.cli.get("/api/terminais/anteriores").json(), [], "reabertas saem da oferta")

        # Na partida seguinte, só o que ficou aberto nesta execução volta.
        self.cli.delete(f"/api/terminais/{corpo['abertos'][0]['tid']}")
        self._reiniciar_app()
        self.assertEqual([x["session_id"] for x in self.cli.get("/api/terminais/anteriores").json()], esperados[1:])

    def test_restaura_do_espelho_e_pula_hub_removido(self):
        t = self.abrir()
        self._com_conversa(t, "vai sumir")
        original = sessions.transcript_esperado(str(self.pasta_hub), t["session_id"])
        self.assertIsNotNone(self.store.sessao(t["session_id"])["espelho_path"])
        original.unlink()  # limpeza automática do Claude

        pasta_b = self.tmp / "b"
        pasta_b.mkdir()
        hb = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b)}).json()["id"]
        tb = self.cli.post(f"/api/hubs/{hb}/terminais", json={"modo": "novo"}).json()
        escrever_jsonl(sessions.transcript_esperado(str(pasta_b), tb["session_id"]), [u("do hub B")])

        self._reiniciar_app()
        shutil.rmtree(pasta_b)
        ant = {x["session_id"]: x for x in self.cli.get("/api/terminais/anteriores").json()}
        self.assertEqual(set(ant), {t["session_id"], tb["session_id"]})
        self.assertTrue(ant[t["session_id"]]["disponivel"])
        self.assertEqual(ant[tb["session_id"]]["disponivel"], False)
        self.assertTrue(ant[tb["session_id"]]["motivo"].startswith("pasta do Projeto não existe mais"))

        self.cli.delete(f"/api/hubs/{hb}")
        r = self.cli.post("/api/terminais/reabrir", json={"session_ids": [tb["session_id"], t["session_id"]]}).json()
        self.assertEqual([x["session_id"] for x in r["abertos"]], [t["session_id"]])
        self.assertEqual(r["avisos"], [{"session_id": tb["session_id"], "motivo": "Projeto removido"}])
        self.assertTrue(original.exists(), "restaurou do espelho antes do --resume")
        self.assertEqual(original.read_text(encoding="utf-8").count("vai sumir"), 1)

    def test_pasta_inexistente_vira_aviso(self):
        t = self.abrir()
        self._com_conversa(t, "x")
        self._reiniciar_app()
        pasta = self.store.hub(self.hid)["pasta"]
        self.store.conn.execute("UPDATE hubs SET pasta = ? WHERE id = ?", (pasta + "-sumiu", self.hid))
        self.store.conn.commit()
        self.store.atualizar_sessao(t["session_id"], transcript_path=None)  # só o espelho sobrou
        ant = self.cli.get("/api/terminais/anteriores").json()
        self.assertEqual((ant[0]["disponivel"], ant[0]["motivo"].startswith("pasta do Projeto")), (False, True))
        r = self.cli.post("/api/terminais/reabrir", json={"session_ids": [t["session_id"]]}).json()
        self.assertEqual(r["abertos"], [])
        self.assertTrue(r["avisos"][0]["motivo"].startswith("Pasta do Projeto não existe mais"))
        self.assertEqual(self.cli.get("/api/terminais/anteriores").json(), [], "pulada com aviso não insiste")

    def test_descartar_limpa_a_oferta(self):
        abas = [self.abrir() for _ in range(2)]
        for t in abas:
            self._com_conversa(t, "y")
        self._reiniciar_app()
        self.assertEqual(len(self.cli.get("/api/terminais/anteriores").json()), 2)
        r = self.cli.post("/api/terminais/anteriores/descartar", json={}).json()
        self.assertEqual(r, {"ok": True, "descartadas": 2})
        self.assertEqual(self.cli.get("/api/terminais/anteriores").json(), [])
        self._reiniciar_app()
        self.assertEqual(self.cli.get("/api/terminais/anteriores").json(), [], "não reaparece na partida seguinte")

    def test_fork_reaberto_pelo_id_novo_e_ordem(self):
        pai = sessions.transcript_esperado(str(self.pasta_hub), "pai")
        escrever_jsonl(pai, [u("pai")])
        self.store.registrar_sessao("pai", self.hid, transcript_path=str(pai))
        t1 = self.abrir()
        self._com_conversa(t1, "primeira")
        f = self.abrir("fork", "pai")
        filho = sessions.transcript_esperado(str(self.pasta_hub), "filha")
        escrever_jsonl(filho, [u("pai"), a("ok")])
        self.hook(f["tid"], "SessionStart", "filha", source="fork", transcript_path=str(filho))
        # Usuário arrastou o fork para antes.
        self.assertEqual(self.cli.put("/api/terminais/ordem", json={"tids": [f["tid"], t1["tid"]]}).json(), {"ok": True})
        self._reiniciar_app()  # o app caiu antes de listar: session_id do fork vem do SessionStart
        self.assertEqual([x["session_id"] for x in self.cli.get("/api/terminais/anteriores").json()], ["filha", t1["session_id"]])


class ContinuarTests(TesteApi):
    def _sessao(self, sid, linhas, grupo_id, quando):
        t = sessions.transcript_esperado(str(self.pasta_hub), sid)
        escrever_jsonl(t, linhas)
        self.store.registrar_sessao(sid, self.hid, transcript_path=str(t))
        self.store.atualizar_sessao(sid, ultimo_evento_em=quando)
        self.store.mover_sessoes(self.hid, [sid], grupo_id)

    def test_gera_contexto_e_abre_sessao_no_grupo(self):
        g = self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": 'Vigência "XYZ"'}).json()
        self._sessao("antiga", [u("pergunta antiga"), a("resposta antiga"), {"type": "ai-title", "aiTitle": "Sessão antiga"}],
                     g["id"], "2026-09-01T00:00:00+00:00")
        self._sessao("nova", [u("pergunta nova"), a("resposta nova")], g["id"], "2026-09-20T00:00:00+00:00")
        self._sessao("fora", [u("de outro assunto")], None, "2026-09-25T00:00:00+00:00")

        r = self.cli.post(f"/api/grupos/{g['id']}/continuar", json={"cols": 90, "rows": 25, "instrucao": "Foque no teste."})
        self.assertEqual(r.status_code, 200, r.text)
        corpo = r.json()
        self.assertEqual((corpo["n_sessoes"], corpo["n_mensagens"], corpo["modo"]), (2, 4, "novo"))
        md = Path(corpo["contexto_path"]).read_text(encoding="utf-8")
        self.assertIn("Foque no teste.", md)
        self.assertLess(md.index("pergunta nova"), md.index("Sessão antiga"), "mais recentes primeiro")
        self.assertNotIn("de outro assunto", md)
        self.assertEqual(corpo["bytes"], len(md.encode("utf-8")))

        lanc = self.app.state.terminais.lancados[-1]
        linha = linha_da_aba(lanc)
        self.assertEqual(linha, lanc.comando)
        self.assertIn(lanc.linha, linha)
        linha = lanc.linha  # a chamada do claude; o comando só acrescenta o marcador de fim
        self.assertTrue(linha.endswith("confirme comigo antes de agir.'"), linha)
        self.assertIn(f"--settings '", linha)
        self.assertIn(corpo["contexto_path"], linha)
        if WINDOWS:
            prompt = linha[linha.index("--settings"):]
            self.assertNotIn('"', prompt, "PowerShell 5.1 não repassa aspas duplas ao exe")
            self.assertIn("Tópico ''Vigência ''XYZ''''", prompt, "aspas duplas viram simples, escapadas pelo ps_quote")
        else:
            prompt = shlex.split(linha)[-1]
            self.assertIn("Tópico 'Vigência 'XYZ''", prompt)
            self.assertNotIn('"', prompt)

        nova = self.store.sessao(corpo["session_id"])
        self.assertEqual((nova["grupo_id"], nova["titulo"]), (g["id"], 'Continuação: Vigência "XYZ"'))
        self.assertEqual(self.cli.get(f"/api/hubs/{self.hid}/grupos").json()[0]["n_sessoes"], 3)

    def test_orcamento_divide_entre_sessoes(self):
        from co import contexto

        g = self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": "G"}).json()
        enorme = [x for i in range(200) for x in (u(f"pedido {i} " + "p" * 500), a(f"resposta {i} " + "r" * 3000))]
        self._sessao("grande", enorme, g["id"], "2026-09-20T00:00:00+00:00")
        self._sessao("pequena", [u("pequena pergunta"), a("pequena resposta")], g["id"], "2026-09-01T00:00:00+00:00")
        itens = [(s, sessions.transcript_esperado(str(self.pasta_hub), s["session_id"]), s["session_id"])
                 for s in self.store.sessoes_do_grupo(g["id"])]
        texto, stats = contexto.gerar(g, self.store.hub(self.hid), itens, limite=60_000)
        self.assertLessEqual(stats["bytes"], 60_000)
        self.assertIn("pequena resposta", texto, "sessão antiga e curta não some")
        self.assertIn("resposta 199", texto, "da longa ficam as mais recentes")
        self.assertNotIn("pedido 0 ", texto)
        self.assertIn("mensagens mais antigas omitidas", texto)

    def test_grupo_sem_conversa_e_inexistente(self):
        g = self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": "Vazio"}).json()
        self.assertEqual(self.cli.post(f"/api/grupos/{g['id']}/continuar", json={}).status_code, 400)
        self.assertEqual(self.cli.post("/api/grupos/999/continuar", json={}).status_code, 404)
        self.assertEqual(self.app.state.terminais.lancados, [])
