from __future__ import annotations

from fastapi.testclient import TestClient

from tests.base import TesteIsolado
from tests.test_sessions import escrever_transcript

from co import sessions
from co.server import TOKEN_HEADER, criar_app

TOKEN = "segredo"


class ServerTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.app = criar_app(token=TOKEN)
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = TOKEN

    def tearDown(self) -> None:
        self.app.state.store.close()
        super().tearDown()

    def test_sem_token_401(self):
        r = TestClient(self.app).get("/api/hubs")
        self.assertEqual(r.status_code, 401)
        r = TestClient(self.app).get("/api/hubs", headers={TOKEN_HEADER: "errado"})
        self.assertEqual(r.status_code, 401)

    def test_index_nao_exige_token(self):
        self.assertEqual(TestClient(self.app).get("/").status_code, 200)

    def test_crud_hub(self):
        r = self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)})
        self.assertEqual(r.status_code, 200, r.text)
        hid = r.json()["id"]
        self.assertEqual(self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)}).status_code, 409)
        self.assertEqual(self.cli.put(f"/api/hubs/{hid}", json={"nome": "B", "pasta": str(self.pasta_hub)}).json()["nome"], "B")
        self.assertEqual(self.cli.delete(f"/api/hubs/{hid}").status_code, 200)
        self.assertEqual(self.cli.get("/api/hubs").json(), [])

    def test_chamadas_concorrentes_nao_quebram_o_sqlite(self):
        """Rotas síncronas rodam num threadpool: conexão única compartilhada quebrava."""
        from concurrent.futures import ThreadPoolExecutor

        hid = self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)}).json()["id"]
        for i in range(5):
            t = sessions.transcript_esperado(str(self.pasta_hub), f"s{i}")
            escrever_transcript(t, [f"prompt {i}"])
            self.app.state.store.registrar_sessao(f"s{i}", hid, transcript_path=str(t))
        rotas = [f"/api/hubs/{hid}/sessoes", f"/api/hubs/{hid}/grupos", "/api/hubs", "/api/terminais"]

        def chamar(i):
            if i % 7 == 0:
                return self.cli.post(f"/api/hubs/{hid}/grupos", json={"nome": f"g{i}"}).status_code
            return self.cli.get(rotas[i % len(rotas)]).status_code

        with ThreadPoolExecutor(max_workers=12) as ex:
            codigos = list(ex.map(chamar, range(120)))
        self.assertEqual(set(codigos), {200}, codigos)

    def test_nome_automatico_nao_esconde_primeiro_prompt(self):
        hid = self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)}).json()["id"]
        t = sessions.transcript_esperado(str(self.pasta_hub), "s-nome")
        escrever_transcript(t, ["corrigir o relatório"], titulo="A 2026-09-29 19:50")
        self.app.state.store.registrar_sessao("s-nome", hid, nome="A 2026-09-29 19:50", transcript_path=str(t))
        s = [x for x in self.cli.get(f"/api/hubs/{hid}/sessoes").json() if x["session_id"] == "s-nome"][0]
        self.assertEqual(s["titulo"], "corrigir o relatório")

    def test_sessoes_esconde_vazias_e_lista_externas(self):
        hid = self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)}).json()["id"]
        store = self.app.state.store
        store.registrar_sessao("vazia", hid, transcript_path=str(self.tmp / "nao-existe.jsonl"))
        com_conversa = sessions.transcript_esperado(str(self.pasta_hub), "cheia")
        escrever_transcript(com_conversa, ["oi"])
        store.registrar_sessao("cheia", hid, transcript_path=str(com_conversa))
        escrever_transcript(sessions.transcript_esperado(str(self.pasta_hub), "de-fora"), ["externo"])

        lista = self.cli.get(f"/api/hubs/{hid}/sessoes").json()
        ids = {s["session_id"]: s for s in lista}
        self.assertNotIn("vazia", ids)
        self.assertEqual(ids["cheia"]["titulo"], "oi")
        self.assertEqual(ids["de-fora"]["origem"], "externa")

        so_proprias = self.cli.get(f"/api/hubs/{hid}/sessoes?externas=false").json()
        self.assertEqual([s["session_id"] for s in so_proprias], ["cheia"])

    def test_terminal_modo_invalido(self):
        hid = self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)}).json()["id"]
        r = self.cli.post(f"/api/hubs/{hid}/terminais", json={"modo": "resume"})
        self.assertEqual(r.status_code, 400)

    def test_escolher_pasta_indisponivel_no_navegador(self):
        self.assertEqual(self.cli.post("/api/escolher-pasta").status_code, 501)
