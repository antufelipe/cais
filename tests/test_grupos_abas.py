"""Grupos de abas (faixa do topo), cor do Projeto e a migração sobre um centro.db antigo."""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from tests.base import TesteIsolado
from tests.fakes import TOKEN, GerenciadorFalso, TesteApi, escrever_jsonl, u

from co import i18n, sessions
from co.server import TOKEN_HEADER, criar_app
from co.store import CORES_PROJETO, Store, contraste, cor_padrao

# Schema de antes do lote (sem grupos_abas, sem hubs.cor, sem grupo_aba_id/posicao).
SCHEMA_ANTIGO = """
CREATE TABLE hubs (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL UNIQUE, pasta TEXT NOT NULL,
                   criado_em TEXT NOT NULL, ultimo_acesso TEXT, repo_github TEXT, pasta_base TEXT, cli_padrao TEXT);
CREATE TABLE terminais_abertos (tid TEXT PRIMARY KEY, execucao TEXT NOT NULL, hub_id INTEGER, modo TEXT NOT NULL,
                   session_id TEXT, alvo TEXT, ordem INTEGER NOT NULL DEFAULT 0, aberto_em TEXT NOT NULL,
                   fechado_em TEXT, fechado_por TEXT, cli TEXT NOT NULL DEFAULT 'claude');
INSERT INTO hubs (nome, pasta, criado_em) VALUES ('Velho', 'C:\\x', '2026-11-01T00:00:00+00:00');
INSERT INTO terminais_abertos (tid, execucao, hub_id, modo, aberto_em)
       VALUES ('t-velho', 'exec-antiga', 1, 'novo', '2099-01-01T00:00:00+00:00');
"""


class MigracaoTests(TesteIsolado):
    def test_migra_db_antigo_sem_perder_dados_e_e_idempotente(self):
        caminho = self.tmp / "antigo.db"
        conn = sqlite3.connect(caminho)
        conn.executescript(SCHEMA_ANTIGO)
        conn.commit()
        conn.close()

        for _ in range(3):  # três partidas seguidas no mesmo banco
            store = Store(caminho)
            cols_hub = {r["name"] for r in store.conn.execute("PRAGMA table_info(hubs)")}
            cols_term = {r["name"] for r in store.conn.execute("PRAGMA table_info(terminais_abertos)")}
            cols_grupo = {r["name"] for r in store.conn.execute("PRAGMA table_info(grupos_abas)")}
            self.assertIn("cor", cols_hub)
            self.assertTrue({"grupo_aba_id", "posicao"} <= cols_term)
            self.assertEqual(cols_grupo, {"id", "nome", "layout", "ordem", "criado_em", "destacado", "execucao"})
            self.assertEqual(store.hub(1)["nome"], "Velho")
            self.assertIsNone(store.hub(1)["cor"])
            self.assertEqual(store.grupo_aba_do_terminal("t-velho"), (None, None))
            store.close()


class CorProjetoTests(TesteApi):
    def test_paleta_tem_contraste_e_fica_longe_das_cores_reservadas(self):
        def lab(h):
            c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            c = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            r, g, b = c
            x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
            y = 0.2126 * r + 0.7152 * g + 0.0722 * b
            z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
            f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116  # noqa: E731
            return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))

        def delta(a, b):
            return sum((p - q) ** 2 for p, q in zip(lab(a), lab(b))) ** 0.5

        # alerta, erro, ok, ativo/foco e as cores de agente (static/app.css, tema escuro)
        reservadas = ["#ffb020", "#ef5b5b", "#3ec27a", "#6aa8ff", "#d97757", "#10a37f", "#4c8df6", "#c9ced6", "#8a94a3"]
        # o mesmo no tema claro (static/app.css, :root[data-theme="light"])
        reservadas_claro = ["#e09a00", "#c42b2b", "#17794a", "#2058c9", "#b4561f", "#0b7a5e", "#1a61d6", "#3b4350", "#56606d"]
        for chave, _escuro, claro in CORES_PROJETO:
            for r in reservadas_claro:
                self.assertGreaterEqual(delta(claro, r), 15, f"{chave} (claro) perto de {r}")
        self.assertEqual(len(CORES_PROJETO), 10)
        self.assertEqual(len({c[0] for c in CORES_PROJETO}), 10)
        for chave, escuro, claro in CORES_PROJETO:
            self.assertGreaterEqual(contraste(escuro, "#12161c"), 3.0, chave)
            self.assertGreaterEqual(contraste(claro, "#eaecf0"), 3.0, chave)
            for r in reservadas:
                self.assertGreaterEqual(delta(escuro, r), 20, f"{chave} perto de {r}")
            for outra, hex_outra, _ in CORES_PROJETO:
                if outra != chave:
                    self.assertGreaterEqual(delta(escuro, hex_outra), 17, f"{chave} perto de {outra}")

    def test_rota_da_paleta_traduz_os_nomes(self):
        pt = self.cli.get("/api/cores-projeto").json()
        en = self.cli.get("/api/cores-projeto", headers={i18n.HEADER: "en"}).json()
        self.assertEqual([c["chave"] for c in pt], [c[0] for c in CORES_PROJETO])
        self.assertEqual(set(pt[0]), {"chave", "nome", "hex", "hex_claro"})
        self.assertEqual((pt[0]["nome"], en[0]["nome"]), ("Verde-água", "Teal"))

    def test_padrao_deterministico_e_cor_escolhida(self):
        h = self.cli.get("/api/hubs").json()[0]
        chave = cor_padrao(h["id"])
        self.assertEqual((h["cor_chave"], h["cor_definida"]), (chave, False))
        self.assertEqual(h["cor"], dict((c[0], c[1]) for c in CORES_PROJETO)[chave])
        self.assertTrue(h["cor_claro"].startswith("#"))

        pasta_b = self.tmp / "b"
        pasta_b.mkdir()
        b = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b), "cor": "magenta"}).json()
        self.assertEqual((b["cor_chave"], b["cor"], b["cor_definida"]), ("magenta", "#e85fc8", True))

        # PUT sem `cor` não mexe; hex livre com contraste vale; null volta ao padrão.
        r = self.cli.put(f"/api/hubs/{b['id']}", json={"nome": "B", "pasta": str(pasta_b)}).json()
        self.assertEqual(r["cor_chave"], "magenta")
        r = self.cli.put(f"/api/hubs/{b['id']}", json={"nome": "B", "pasta": str(pasta_b), "cor": "#FFCC99"}).json()
        self.assertEqual((r["cor"], r["cor_chave"], r["cor_definida"]), ("#ffcc99", None, True))
        self.assertGreaterEqual(contraste(r["cor_claro"], "#eaecf0"), 3.0)
        r = self.cli.put(f"/api/hubs/{b['id']}", json={"nome": "B", "pasta": str(pasta_b), "cor": None}).json()
        self.assertEqual((r["cor_chave"], r["cor_definida"]), (cor_padrao(b["id"]), False))
        # a cor do Projeto também vai em cada aba
        t = self.abrir()
        self.assertEqual(t["hub_cor_chave"], cor_padrao(self.hid))

    def test_cor_invalida_400_nos_dois_idiomas(self):
        pasta_b = self.tmp / "b"
        pasta_b.mkdir()
        for cor in ("vermelho", "#12345", "#zzzzzz"):
            r = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b), "cor": cor})
            self.assertEqual(r.status_code, 400, cor)
            self.assertIn("Cor inválida", r.json()["detail"])
        r = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta_b), "cor": "#1a1a1a"},
                          headers={i18n.HEADER: "en"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("too faint", r.json()["detail"])
        self.assertEqual(len(self.cli.get("/api/hubs").json()), 1, "nada foi criado")


class GruposAbasTests(TesteApi):
    def test_crud_e_membros(self):
        t1, t2, t3 = self.abrir(), self.abrir(), self.abrir()
        r = self.cli.post("/api/grupos-abas", json={
            "nome": "Backend", "layout": "2", "membros": [{"tid": t1["tid"], "posicao": 0}, {"tid": t2["tid"], "posicao": 1}],
        })
        self.assertEqual(r.status_code, 200, r.text)
        g = r.json()
        self.assertEqual((g["nome"], g["layout"], g["ordem"], g["destacado"], g["janela_id"]), ("Backend", "2", 0, False, None))
        self.assertEqual(g["membros"], [{"tid": t1["tid"], "posicao": 0}, {"tid": t2["tid"], "posicao": 1}])
        self.assertNotIn("execucao", g)

        auto = self.cli.post("/api/grupos-abas", json={}).json()
        self.assertEqual((auto["nome"], auto["layout"], auto["ordem"]), ("Grupo 2", "1", 1))
        en = self.cli.post("/api/grupos-abas", json={}, headers={i18n.HEADER: "en"}).json()
        self.assertEqual(en["nome"], "Group 3")

        ts = self.terminais()
        self.assertEqual((ts[t1["tid"]]["grupo_aba_id"], ts[t1["tid"]]["posicao"]), (g["id"], 0))
        self.assertEqual((ts[t3["tid"]]["grupo_aba_id"], ts[t3["tid"]]["posicao"]), (None, None))

        # PUT parcial
        r = self.cli.put(f"/api/grupos-abas/{g['id']}", json={"layout": "2x3"}).json()
        self.assertEqual((r["nome"], r["layout"]), ("Backend", "2x3"))
        r = self.cli.put(f"/api/grupos-abas/{g['id']}", json={"nome": "  Back  end "}).json()
        self.assertEqual(r["nome"], "Back end")
        self.assertEqual(self.cli.put(f"/api/grupos-abas/{g['id']}", json={"layout": "4x4"}).status_code, 400)
        self.assertEqual(self.cli.put(f"/api/grupos-abas/{g['id']}", json={"nome": " "}).status_code, 400)
        self.assertEqual(self.cli.put(f"/api/grupos-abas/{g['id']}", json={"nome": None}).status_code, 400)
        self.assertEqual(self.cli.put("/api/grupos-abas/999", json={"nome": "x"}).status_code, 404)

        # membros: substitui; aba de outro grupo muda; a que saiu fica solta; várias abas no mesmo painel
        self.cli.put(f"/api/grupos-abas/{auto['id']}/membros", json=[{"tid": t3["tid"], "posicao": 0}])
        r = self.cli.put(f"/api/grupos-abas/{g['id']}/membros",
                         json=[{"tid": t3["tid"], "posicao": 0}, {"tid": t1["tid"], "posicao": 0}])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual({m["tid"] for m in r.json()["membros"]}, {t1["tid"], t3["tid"]})
        self.assertEqual(self.cli.get("/api/grupos-abas").json()["grupos"][1]["membros"], [])
        self.assertIsNone(self.terminais()[t2["tid"]]["grupo_aba_id"])

        for ruim in ([{"tid": "nao-existe", "posicao": 0}], [{"tid": t1["tid"], "posicao": -1}],
                     [{"tid": t1["tid"]}, {"tid": t1["tid"]}]):
            self.assertEqual(self.cli.put(f"/api/grupos-abas/{g['id']}/membros", json=ruim).status_code, 400, ruim)

        # aba fechada sai do grupo
        self.cli.delete(f"/api/terminais/{t1['tid']}")
        self.assertEqual([m["tid"] for m in self.cli.get("/api/grupos-abas").json()["grupos"][0]["membros"]], [t3["tid"]])

        # ordem
        lista = self.cli.get("/api/grupos-abas").json()
        self.assertEqual(lista["layouts"], ["1", "2", "2x2", "3", "2x3"])
        ids = [x["id"] for x in lista["grupos"]]
        self.assertEqual(self.cli.put("/api/grupos-abas/ordem", json={"ids": ids[::-1]}).json(), {"ok": True})
        self.assertEqual([x["id"] for x in self.cli.get("/api/grupos-abas").json()["grupos"]], ids[::-1])
        self.assertEqual(self.cli.put("/api/grupos-abas/ordem", json={"ids": [999]}).status_code, 400)

        # DELETE desagrupa sem fechar a aba
        self.assertEqual(self.cli.delete(f"/api/grupos-abas/{g['id']}").json(), {"ok": True})
        ts = self.terminais()
        self.assertIn(t3["tid"], ts)
        self.assertTrue(ts[t3["tid"]]["vivo"])
        self.assertIsNone(ts[t3["tid"]]["grupo_aba_id"])
        self.assertEqual(self.cli.delete(f"/api/grupos-abas/{g['id']}").status_code, 404)

    def test_layout_invalido_e_mensagem_em_ingles(self):
        r = self.cli.post("/api/grupos-abas", json={"nome": "X", "layout": "5"}, headers={i18n.HEADER: "en"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("layout", r.json()["detail"])
        self.assertIn("2x3", r.json()["detail"])


class ReabrirGruposTests(TesteApi):
    def _com_conversa(self, t: dict, prompt: str) -> None:
        transcript = sessions.transcript_esperado(str(self.pasta_hub), t["session_id"])
        escrever_jsonl(transcript, [u(prompt)])
        self.hook(t["tid"], "SessionStart", t["session_id"], source="startup", transcript_path=str(transcript))
        self.hook(t["tid"], "UserPromptSubmit", t["session_id"], prompt=prompt)
        self.hook(t["tid"], "Stop", t["session_id"], transcript_path=str(transcript))

    def _reiniciar_app(self) -> None:
        self.app.state.terminais.fechar_todos()
        self.app = criar_app(token=TOKEN, store=self.store)
        self.app.state.terminais = GerenciadorFalso()
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = TOKEN

    def test_reabrir_restaura_grupos_e_posicoes_com_os_tids_novos(self):
        abas = [self.abrir() for _ in range(4)]
        for i, t in enumerate(abas):
            self._com_conversa(t, f"assunto {i}")
        g1 = self.cli.post("/api/grupos-abas", json={"nome": "Backend", "layout": "2x2", "membros": [
            {"tid": abas[0]["tid"], "posicao": 1}, {"tid": abas[1]["tid"], "posicao": 3}]}).json()
        g2 = self.cli.post("/api/grupos-abas", json={"nome": "Docs", "layout": "1", "membros": [
            {"tid": abas[2]["tid"], "posicao": 0}]}).json()
        self.cli.put("/api/grupos-abas/ordem", json={"ids": [g2["id"], g1["id"]]})
        self.store.editar_grupo_aba(g1["id"], destacado=True)  # estava destacado quando o app fechou

        self._reiniciar_app()
        self.assertEqual(self.cli.get("/api/grupos-abas").json()["grupos"], [], "grupos antigos só voltam no reabrir")
        ant = {x["session_id"]: x for x in self.cli.get("/api/terminais/anteriores").json()}
        a0 = ant[abas[0]["session_id"]]
        self.assertEqual((a0["grupo_aba_id"], a0["posicao"], a0["grupo_nome"], a0["grupo_layout"]),
                         (g1["id"], 1, "Backend", "2x2"))
        self.assertIsNone(ant[abas[3]["session_id"]]["grupo_aba_id"])

        # Reabre em duas levas: o grupo não duplica.
        sids = [t["session_id"] for t in abas]
        r1 = self.cli.post("/api/terminais/reabrir", json={"session_ids": sids[:1]}).json()
        # Mexer nos membros entre as levas não tira o grupo das abas que ainda vão reabrir.
        novo0 = r1["abertos"][0]["tid"]
        self.cli.put(f"/api/grupos-abas/{g1['id']}/membros", json=[{"tid": novo0, "posicao": 1}])
        r2 = self.cli.post("/api/terminais/reabrir", json={"session_ids": sids[1:]}).json()
        self.assertEqual([g["id"] for g in r1["grupos"]], [g1["id"]])
        self.assertEqual(sorted(g["id"] for g in r2["grupos"]), sorted([g1["id"], g2["id"]]))
        novos = {t["session_id"]: t for t in r1["abertos"] + r2["abertos"]}
        self.assertEqual((novos[sids[0]]["grupo_aba_id"], novos[sids[0]]["posicao"]), (g1["id"], 1))
        self.assertIsNone(novos[sids[3]]["grupo_aba_id"])

        grupos = self.cli.get("/api/grupos-abas").json()["grupos"]
        self.assertEqual([g["id"] for g in grupos], [g2["id"], g1["id"]], "ordem preservada")
        back = grupos[1]
        self.assertEqual((back["nome"], back["layout"], back["destacado"]), ("Backend", "2x2", False))
        self.assertEqual(back["membros"], [
            {"tid": novos[sids[0]]["tid"], "posicao": 1}, {"tid": novos[sids[1]]["tid"], "posicao": 3}])
        self.assertNotIn(abas[0]["tid"], [m["tid"] for m in back["membros"]], "tid antigo não é membro")
