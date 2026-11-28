from __future__ import annotations

import os
from unittest import mock

from tests.fakes import TesteApi, a, escrever_jsonl, tool_result, u

from co import busca, sessions
from co.store import Store

MARCADOR = "zebraquantica"


class BuscaMixin:
    def _transcripts(self):
        self.proprio = sessions.transcript_esperado(str(self.pasta_hub), "propria")
        escrever_jsonl(self.proprio, [
            u(f"Como anda o {MARCADOR} da vigência?", "2026-09-29T10:00:00Z"),
            a("Resposta sem o termo.", "2026-09-29T10:00:30Z"),
            tool_result(f"saída de ferramenta com {MARCADOR}-secreto"),
            u(f"<command-name>/x {MARCADOR}-comando</command-name>", "2026-09-29T10:01:00Z"),
        ])
        self.store.registrar_sessao("propria", self.hid, transcript_path=str(self.proprio))
        self.store.atualizar_sessao("propria", titulo="Sessão própria")
        externo = sessions.transcript_esperado(str(self.pasta_hub), "de-fora")
        escrever_jsonl(externo, [
            u("pergunta externa", "2026-09-29T11:00:00Z"),
            a(f"O {MARCADOR} está resolvido na Vigência nova.", "2026-09-29T11:00:30Z"),
            u(f"meta {MARCADOR}-meta", "2026-09-29T11:01:00Z", isMeta=True),
            a(f"subagente {MARCADOR}-sidechain", "2026-09-29T11:02:00Z", isSidechain=True),
        ])

    def _buscar(self, q, **params):
        r = self.cli.get("/api/busca", params={"q": q, **params})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_acha_prompts_e_respostas_de_proprias_e_externas(self):
        self._transcripts()
        corpo = self._buscar(MARCADOR, hub_id=self.hid)
        self.assertEqual(corpo["modo"], self.modo)
        res = corpo["resultados"]
        self.assertEqual([(r["session_id"], r["papel"]) for r in res], [("de-fora", "assistant"), ("propria", "user")])
        propria = res[1]
        self.assertEqual((propria["titulo"], propria["origem"], propria["turno"]), ("Sessão própria", "novo", 1))
        self.assertEqual(propria["ts"], "2026-09-29T10:00:00Z")
        self.assertIn(f"«{MARCADOR}»", propria["trecho"])
        self.assertEqual((res[0]["titulo"], res[0]["origem"]), ("pergunta externa", "externa"))

        # tool_result, isMeta, sidechain e tags de comando ficam fora do índice
        for sufixo in ("secreto", "meta", "sidechain", "comando"):
            self.assertEqual(self._buscar(f"{MARCADOR}-{sufixo}")["resultados"], [], sufixo)
            self.assertFalse(
                any(f"{MARCADOR}-{sufixo}" in r["trecho"] for r in self._buscar(MARCADOR)["resultados"]), sufixo
            )

    def test_acento_caixa_e_varios_termos(self):
        self._transcripts()
        res = self._buscar("VIGENCIA " + MARCADOR[:6])["resultados"]
        self.assertEqual({r["session_id"] for r in res}, {"propria", "de-fora"})
        self.assertTrue(any("«Vigência»" in r["trecho"] for r in res), [r["trecho"] for r in res])
        self.assertEqual(self._buscar("vigencia inexistentexyz")["resultados"], [])
        self.assertEqual(self._buscar("   ")["resultados"], [])
        self.assertEqual(self._buscar('"(*')["resultados"], [])  # sintaxe estranha não derruba

    def test_escopo_e_limite(self):
        self._transcripts()
        pasta_b = self.tmp / "b"
        pasta_b.mkdir()
        hb = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b)}).json()["id"]
        escrever_jsonl(sessions.transcript_esperado(str(pasta_b), "sb"), [u(f"{MARCADOR} no hub B")])
        self.assertEqual({r["session_id"] for r in self._buscar(MARCADOR, hub_id=hb)["resultados"]}, {"sb"})
        self.assertEqual(len(self._buscar(MARCADOR, hub_id="todos")["resultados"]), 3)
        self.assertEqual(len(self._buscar(MARCADOR)["resultados"]), 3)
        self.assertEqual(len(self._buscar(MARCADOR, limite=1)["resultados"]), 1)
        self.assertEqual(self.cli.get("/api/busca", params={"q": "x", "hub_id": "abc"}).status_code, 400)
        self.assertEqual(self.cli.get("/api/busca", params={"q": "x", "hub_id": 999}).status_code, 404)

    def test_incremental_e_linha_incompleta(self):
        self._transcripts()
        self._buscar(MARCADOR)
        tabela = busca._tabela(self.store.modo_busca)
        n = self.store.conn.execute(f"SELECT COUNT(*) FROM {tabela} WHERE session_id = 'propria'").fetchone()[0]
        self.assertEqual(n, 2)
        # Sem mudança: nada reindexado.
        self.assertEqual(busca.indexar(self.store, "propria", self.proprio, self.hid), 0)
        # Linha nova + uma pela metade (o Claude ainda escrevendo).
        escrever_jsonl(self.proprio, [a("novidade girafa", "2026-09-29T12:00:00Z")], anexar=True)
        with open(self.proprio, "a", encoding="utf-8") as fh:
            fh.write('{"type": "user", "message": {"content": "girafa pela met')
        self.assertEqual(busca.indexar(self.store, "propria", self.proprio, self.hid), 1)
        self.assertEqual([r["turno"] for r in self._buscar("girafa")["resultados"]], [1])
        with open(self.proprio, "a", encoding="utf-8") as fh:
            fh.write('ade", "role": "user"}, "timestamp": "2026-09-29T12:01:00Z"}\n')
        res = self._buscar("girafa")["resultados"]
        self.assertEqual([(r["papel"], r["turno"]) for r in res], [("user", 2), ("assistant", 1)])
        n = self.store.conn.execute(f"SELECT COUNT(*) FROM {tabela} WHERE session_id = 'propria'").fetchone()[0]
        self.assertEqual(n, 4, "sem duplicar o que já estava indexado")
        # Transcript sumiu e a sessão passou a vir do espelho: reindexa do zero, sem duplicar.
        espelho = sessions.caminho_espelho("A", "propria")
        sessions.espelhar(self.proprio, espelho)
        self.store.atualizar_sessao("propria", espelho_path=str(espelho))
        self.proprio.unlink()
        self.assertEqual(len(self._buscar("girafa")["resultados"]), 2)

    def test_prazo_de_indexacao_devolve_pendentes(self):
        self._transcripts()
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), "terceira"), [u(f"{MARCADOR} três")])
        self.app.state.prazo_indexacao = 0  # estourado: uma sessão por chamada
        pendentes = [self._buscar(MARCADOR)["pendentes"] for _ in range(4)]
        self.assertEqual(pendentes, [2, 1, 0, 0])
        self.assertEqual(len(self._buscar(MARCADOR)["resultados"]), 3)

    def test_stop_do_hook_indexa(self):
        t = self.abrir()
        sid = t["session_id"]
        transcript = sessions.transcript_esperado(str(self.pasta_hub), sid)
        escrever_jsonl(transcript, [u("pergunta"), a(f"resposta com {MARCADOR}")])
        self.hook(t["tid"], "Stop", sid, transcript_path=str(transcript), last_assistant_message="x")
        linha = self.store._one("SELECT offset, n_prompts FROM busca_arquivos WHERE session_id = ?", (sid,))
        self.assertEqual((linha["offset"], linha["n_prompts"]), (transcript.stat().st_size, 1))
        # Busca direto no índice, sem a indexação preguiçosa da rota.
        self.assertEqual([r["session_id"] for r in busca.buscar(self.store, MARCADOR, [self.hid])], [sid])


class BuscaFtsTests(BuscaMixin, TesteApi):
    modo = "fts"


class BuscaLikeTests(BuscaMixin, TesteApi):
    """Mesmo contrato com o SQLite sem FTS5 (fallback forçado)."""

    modo = "like"

    def setUp(self) -> None:
        self._sem_fts = mock.patch.dict(os.environ, {"CO_BUSCA_SEM_FTS": "1"})
        self._sem_fts.start()
        super().setUp()

    def tearDown(self) -> None:
        super().tearDown()
        self._sem_fts.stop()

    def test_modo_like_de_verdade(self):
        outro = Store()
        self.assertEqual(outro.modo_busca, "like")
        outro.close()
        nomes = {r[0] for r in self.store.conn.execute("SELECT name FROM sqlite_master")}
        self.assertIn("busca_txt", nomes)
        self.assertNotIn("busca_fts", nomes)
