from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from tests.base import TesteIsolado
from tests.test_sessions import escrever_transcript

from co import config, sessions
from co.server import TOKEN_HEADER, criar_app
from co.store import Store

TOKEN = "segredo"

# Schema da v1, congelado: é o que existe nos centro.db já em uso.
SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS hubs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    nome          TEXT NOT NULL UNIQUE,
    pasta         TEXT NOT NULL,
    criado_em     TEXT NOT NULL,
    ultimo_acesso TEXT
);
CREATE TABLE IF NOT EXISTS sessoes (
    session_id       TEXT PRIMARY KEY,
    hub_id           INTEGER REFERENCES hubs(id) ON DELETE SET NULL,
    nome             TEXT,
    titulo           TEXT,
    origem           TEXT NOT NULL DEFAULT 'novo',
    pai_session_id   TEXT,
    transcript_path  TEXT,
    espelho_path     TEXT,
    iniciada_em      TEXT NOT NULL,
    encerrada_em     TEXT,
    motivo_fim       TEXT,
    ultimo_evento_em TEXT
);
CREATE TABLE IF NOT EXISTS eventos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT NOT NULL,
    tipo         TEXT NOT NULL,
    ts           TEXT NOT NULL,
    payload_json TEXT
);
CREATE TABLE IF NOT EXISTS checkpoints (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL,
    turno         INTEGER NOT NULL,
    ts            TEXT NOT NULL,
    linhas        INTEGER NOT NULL,
    bytes         INTEGER NOT NULL,
    sha256        TEXT NOT NULL,
    prompt_resumo TEXT
);
CREATE INDEX IF NOT EXISTS ix_sessoes_hub ON sessoes(hub_id);
CREATE INDEX IF NOT EXISTS ix_checkpoints_sessao ON checkpoints(session_id);
"""


class GruposApiTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.app = criar_app(token=TOKEN)
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = TOKEN
        self.store = self.app.state.store
        self.hid = self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)}).json()["id"]

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def _grupo(self, nome: str, hub_id: int | None = None, **extra) -> dict:
        r = self.cli.post(f"/api/hubs/{hub_id or self.hid}/grupos", json={"nome": nome, **extra})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _sessao(self, sid: str, prompt: str = "oi") -> None:
        t = sessions.transcript_esperado(str(self.pasta_hub), sid)
        escrever_transcript(t, [prompt])
        self.store.registrar_sessao(sid, self.hid, transcript_path=str(t))

    def _externa(self, sid: str, prompt: str = "de fora") -> None:
        escrever_transcript(sessions.transcript_esperado(str(self.pasta_hub), sid), [prompt])

    def _lista(self, **params) -> dict[str, dict]:
        r = self.cli.get(f"/api/hubs/{self.hid}/sessoes", params=params)
        self.assertEqual(r.status_code, 200, r.text)
        ids = [s["session_id"] for s in r.json()]
        self.assertEqual(len(ids), len(set(ids)), f"sessão duplicada: {ids}")
        return {s["session_id"]: s for s in r.json()}

    def test_crud_grupo(self):
        g = self._grupo("Vigência XYZ", cor="#f00")
        self.assertEqual((g["nome"], g["cor"], g["recolhido"], g["n_sessoes"]), ("Vigência XYZ", "#f00", False, 0))
        self.assertEqual(g["hub_id"], self.hid)

        r = self.cli.put(f"/api/grupos/{g['id']}", json={"nome": "Vigência ABC", "recolhido": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["nome"], r.json()["recolhido"], r.json()["cor"]), ("Vigência ABC", True, "#f00"))
        self.assertIsNone(self.cli.put(f"/api/grupos/{g['id']}", json={"cor": None}).json()["cor"])

        self.assertEqual([x["nome"] for x in self.cli.get(f"/api/hubs/{self.hid}/grupos").json()], ["Vigência ABC"])
        self.assertEqual(self.cli.delete(f"/api/grupos/{g['id']}").json(), {"ok": True})
        self.assertEqual(self.cli.get(f"/api/hubs/{self.hid}/grupos").json(), [])
        self.assertEqual(self.cli.delete(f"/api/grupos/{g['id']}").status_code, 404)
        self.assertEqual(self.cli.put(f"/api/grupos/{g['id']}", json={"nome": "x"}).status_code, 404)

    def test_nome_vazio_ou_duplicado_400(self):
        g = self._grupo("X")
        outro = self._grupo("Y")
        self.assertEqual(self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": "  "}).status_code, 400)
        self.assertEqual(self.cli.post(f"/api/hubs/{self.hid}/grupos", json={"nome": "X"}).status_code, 400)
        self.assertEqual(self.cli.put(f"/api/grupos/{outro['id']}", json={"nome": "X"}).status_code, 400)
        self.assertEqual(self.cli.put(f"/api/grupos/{g['id']}", json={"nome": ""}).status_code, 400)
        # Mesmo nome em outro hub pode.
        pasta_b = self.tmp / "b"
        pasta_b.mkdir()
        hb = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b)}).json()["id"]
        self._grupo("X", hub_id=hb)
        self.assertEqual(self.cli.post("/api/hubs/999/grupos", json={"nome": "Z"}).status_code, 404)

    def test_excluir_grupo_mantem_sessoes(self):
        g = self._grupo("X")
        self._sessao("s1")
        self.cli.post("/api/sessoes/mover", json={"hub_id": self.hid, "session_ids": ["s1"], "grupo_id": g["id"]})
        self.assertEqual(self.cli.get(f"/api/hubs/{self.hid}/grupos").json()[0]["n_sessoes"], 1)
        self.cli.delete(f"/api/grupos/{g['id']}")
        s = self._lista()["s1"]
        self.assertIsNone(s["grupo_id"])
        self.assertEqual(s["titulo"], "oi")

    def test_mover_varias_inclusive_externa(self):
        g = self._grupo("X")
        self._sessao("s1")
        self._sessao("s2")
        self._externa("ext")
        self.assertEqual(self._lista()["ext"]["origem"], "externa")
        self.assertIsNone(self.store.sessao("ext"))

        r = self.cli.post(
            "/api/sessoes/mover", json={"hub_id": self.hid, "session_ids": ["s1", "ext", "s2"], "grupo_id": g["id"]}
        )
        self.assertEqual(r.json(), {"ok": True, "movidas": 3})
        registrada = self.store.sessao("ext")
        self.assertEqual((registrada["origem"], registrada["grupo_id"]), ("externa", g["id"]))
        self.assertEqual(registrada["iniciada_em"], "2026-09-29T10:00:00Z")

        lista = self._lista()
        self.assertEqual({sid: s["grupo_id"] for sid, s in lista.items()}, {"s1": g["id"], "s2": g["id"], "ext": g["id"]})
        self.assertEqual([lista[s]["ordem_grupo"] for s in ("s1", "ext", "s2")], [0, 1, 2])
        self.assertEqual(lista["ext"]["titulo"], "de fora")

        r = self.cli.post("/api/sessoes/mover", json={"hub_id": self.hid, "session_ids": ["ext"], "grupo_id": None})
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self._lista()["ext"]["grupo_id"])

    def test_mover_sessao_inexistente_404(self):
        g = self._grupo("X")
        self._externa("ext")
        r = self.cli.post(
            "/api/sessoes/mover", json={"hub_id": self.hid, "session_ids": ["ext", "nada"], "grupo_id": g["id"]}
        )
        self.assertEqual(r.status_code, 404)
        self.assertIsNone(self.store.sessao("nada"))
        self.assertIsNone(self.store.sessao("ext"), "falha em um id não registra os outros")

    def test_grupo_de_outro_hub_400(self):
        pasta_b = self.tmp / "b"
        pasta_b.mkdir()
        hb = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b)}).json()["id"]
        alheio = self._grupo("Alheio", hub_id=hb)
        self._sessao("s1")
        self._externa("ext")
        r = self.cli.post(
            "/api/sessoes/mover", json={"hub_id": self.hid, "session_ids": ["s1", "ext"], "grupo_id": alheio["id"]}
        )
        self.assertEqual(r.status_code, 400)
        self.assertIsNone(self.store.sessao("ext"), "não pode registrar a externa quando o grupo é inválido")
        r = self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "grupo_id": alheio["id"]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "grupo_id": 999}).status_code, 400)
        # Sessão de outro hub também não entra.
        meu = self._grupo("Meu")
        self.store.registrar_sessao("de-b", hb)
        r = self.cli.post("/api/sessoes/mover", json={"hub_id": self.hid, "session_ids": ["de-b"], "grupo_id": meu["id"]})
        self.assertEqual(r.status_code, 400)

    def test_arquivar_e_filtrar(self):
        self._sessao("s1")
        self._sessao("s2")
        self._externa("ext")
        r = self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "arquivada": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIs(r.json()["arquivada"], True)
        r = self.cli.put("/api/sessoes/ext", json={"hub_id": self.hid, "arquivada": True})
        self.assertEqual(r.status_code, 200, r.text)

        padrao = self._lista()
        self.assertEqual(set(padrao), {"s2"})
        self.assertIs(padrao["s2"]["arquivada"], False)
        todas = self._lista(arquivadas="true")
        self.assertEqual(set(todas), {"s1", "s2", "ext"})
        self.assertTrue(todas["ext"]["arquivada"])

        self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "arquivada": False})
        self.assertEqual(set(self._lista()), {"s1", "s2"})

    def test_externa_nao_registrada_vem_sem_grupo(self):
        self._externa("ext")
        s = self._lista()["ext"]
        self.assertEqual((s["grupo_id"], s["arquivada"], s["ordem_grupo"]), (None, False, 0))

    def test_reordenar_grupos(self):
        a, b, c = self._grupo("a"), self._grupo("b"), self._grupo("c")
        self.assertEqual([g["nome"] for g in self.cli.get(f"/api/hubs/{self.hid}/grupos").json()], ["a", "b", "c"])
        r = self.cli.put(f"/api/hubs/{self.hid}/grupos/ordem", json={"ids": [c["id"], a["id"], b["id"]]})
        self.assertEqual(r.json(), {"ok": True})
        self.assertEqual([g["nome"] for g in self.cli.get(f"/api/hubs/{self.hid}/grupos").json()], ["c", "a", "b"])
        r = self.cli.put(f"/api/hubs/{self.hid}/grupos/ordem", json={"ids": [a["id"], 999]})
        self.assertEqual(r.status_code, 400)
        self.assertEqual([g["nome"] for g in self.cli.get(f"/api/hubs/{self.hid}/grupos").json()], ["c", "a", "b"])

    def test_put_parcial_sessao(self):
        g = self._grupo("X")
        self._sessao("s1", prompt="automático")
        self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "grupo_id": g["id"]})

        r = self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "titulo": "Meu título"})
        self.assertEqual(r.json()["titulo"], "Meu título")
        self.assertEqual(r.json()["grupo_id"], g["id"], "grupo_id ausente não mexe")

        r = self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "ordem_grupo": 5})
        self.assertEqual((r.json()["ordem_grupo"], r.json()["grupo_id"]), (5, g["id"]))

        r = self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "grupo_id": None})
        self.assertIsNone(r.json()["grupo_id"], "grupo_id null remove")
        self.assertEqual(r.json()["titulo"], "Meu título")
        self.assertEqual(self._lista()["s1"]["titulo"], "Meu título")

        # Título vazio volta ao automático.
        self.assertEqual(self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "titulo": ""}).json()["titulo"], "automático")
        self.assertEqual(self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "arquivada": None}).status_code, 400)
        self.assertEqual(self.cli.put("/api/sessoes/s1", json={"titulo": "x"}).status_code, 422)
        self.assertEqual(self.cli.put("/api/sessoes/nada", json={"hub_id": self.hid, "titulo": "x"}).status_code, 404)

    def test_remover_hub_apaga_grupos_e_solta_sessoes(self):
        g = self._grupo("X")
        self._sessao("s1")
        self.cli.post("/api/sessoes/mover", json={"hub_id": self.hid, "session_ids": ["s1"], "grupo_id": g["id"]})
        self.cli.delete(f"/api/hubs/{self.hid}")
        self.assertIsNone(self.store.grupo(g["id"]))
        s = self.store.sessao("s1")
        self.assertEqual((s["hub_id"], s["grupo_id"]), (None, None))


class MigracaoTests(TesteIsolado):
    def _banco_v1(self) -> None:
        conn = sqlite3.connect(config.db_path())
        conn.executescript(SCHEMA_V1)
        conn.execute(
            "INSERT INTO hubs (id, nome, pasta, criado_em) VALUES (1, 'Hub', ?, '2026-01-01')", (str(self.pasta_hub),)
        )
        conn.execute(
            "INSERT INTO sessoes (session_id, hub_id, titulo, origem, iniciada_em, espelho_path) "
            "VALUES ('s1', 1, 'Antiga', 'novo', '2026-01-02', 'x.jsonl')"
        )
        conn.execute(
            "INSERT INTO checkpoints (session_id, turno, ts, linhas, bytes, sha256, prompt_resumo) "
            "VALUES ('s1', 1, '2026-01-02', 10, 100, 'abc', 'p')"
        )
        conn.execute("INSERT INTO eventos (session_id, tipo, ts) VALUES ('s1', 'Stop', '2026-01-02')")
        conn.commit()
        conn.close()

    def test_migra_v1_sem_perder_dados(self):
        self._banco_v1()
        for _ in range(2):  # idempotente
            store = Store()
            colunas = {r["name"] for r in store.conn.execute("PRAGMA table_info(sessoes)")}
            self.assertTrue({"grupo_id", "arquivada", "ordem_grupo"} <= colunas)
            s = store.sessao("s1")
            self.assertEqual((s["titulo"], s["hub_id"], s["espelho_path"]), ("Antiga", 1, "x.jsonl"))
            self.assertEqual((s["grupo_id"], s["arquivada"], s["ordem_grupo"]), (None, False, 0))
            self.assertEqual(store.listar_hubs()[0]["nome"], "Hub")
            self.assertEqual(store.checkpoints("s1")[0]["sha256"], "abc")
            self.assertEqual(store.conn.execute("SELECT COUNT(*) FROM eventos").fetchone()[0], 1)
            self.assertEqual([x["session_id"] for x in store.sessoes_do_hub(1)], ["s1"])
            store.close()

    def test_migra_v1_para_onda2(self):
        """Colunas e tabelas da onda 2 (título manual, tid do evento, abas, busca) num banco v1."""
        self._banco_v1()
        for _ in range(2):  # idempotente
            store = Store()
            try:
                self.assertIn("titulo_manual", {r["name"] for r in store.conn.execute("PRAGMA table_info(sessoes)")})
                self.assertIn("tid", {r["name"] for r in store.conn.execute("PRAGMA table_info(eventos)")})
                tabelas = {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master")}
                self.assertTrue({"terminais_abertos", "busca_arquivos", "ix_eventos_tid"} <= tabelas)
                s = store.sessao("s1")
                self.assertEqual((s["titulo"], s["titulo_manual"]), ("Antiga", False))
                evento = store.conn.execute("SELECT tipo, tid FROM eventos").fetchone()
                self.assertEqual(tuple(evento), ("Stop", None))
                store.registrar_evento("s1", "SessionStart", {}, tid="t1")
                self.assertEqual(store.sessao_atual_do_terminal("t1"), "s1")
                store.conn.execute("DELETE FROM eventos WHERE tid = 't1'")
                store.conn.commit()
            finally:
                store.close()

    def test_fk_das_colunas_migradas(self):
        self._banco_v1()
        store = Store()
        try:
            g = store.criar_grupo(1, "X")
            store.mover_sessoes(1, ["s1"], g["id"])
            self.assertEqual(store.sessao("s1")["grupo_id"], g["id"])
            # ON DELETE SET NULL da coluna criada por ALTER TABLE.
            store.conn.execute("DELETE FROM grupos WHERE id = ?", (g["id"],))
            store.conn.commit()
            self.assertIsNone(store.sessao("s1")["grupo_id"])
            self.assertEqual(store.checkpoints("s1")[0]["turno"], 1)
        finally:
            store.close()
