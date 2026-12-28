"""Snap-out: POST/GET/DELETE /api/janelas com e sem a janela nativa (callback do app.py)."""

from __future__ import annotations

import time
from urllib.parse import parse_qs, urlparse

from tests.fakes import TOKEN, TesteApi

from co import i18n


class JanelaFalsa:
    def __init__(self, titulo, url, ao_fechar):
        self.titulo, self.url, self.ao_fechar = titulo, url, ao_fechar
        self.focos = 0
        self.fechada = False

    def focar(self):
        self.focos += 1

    def renomear(self, titulo):
        self.titulo = titulo

    def fechar(self):
        self.fechada = True
        self.ao_fechar()  # como o pywebview: destroy() dispara events.closed


class JanelasNavegadorTests(TesteApi):
    def test_sem_callback_devolve_url_para_window_open(self):
        self.app.state.janela_graca_s = 0  # sem carência: o beacon "fechada" devolve na hora
        t = self.abrir()
        g = self.cli.post("/api/grupos-abas", json={"nome": "Front", "membros": [{"tid": t["tid"], "posicao": 0}]}).json()
        r = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]})
        self.assertEqual(r.status_code, 200, r.text)
        corpo = r.json()
        self.assertEqual((corpo["modo"], corpo["ja_aberta"]), ("navegador", False))
        q = parse_qs(urlparse(corpo["url"]).query)
        self.assertEqual((q["grupo"], q["janela"]), ([str(g["id"])], [corpo["janela"]["id"]]))
        self.assertNotIn(TOKEN, corpo["url"], "no navegador o endereço fica no histórico")
        pagina = "/?" + urlparse(corpo["url"]).query
        self.assertIn(f'<meta name="co-chave" content="{TOKEN}">', self.cli.get(pagina).text)
        self.assertNotIn(TOKEN, self.cli.get(pagina).text, "o código vale uma vez")
        de_novo = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]}).json()
        self.assertTrue(de_novo["ja_aberta"])
        self.assertIn(TOKEN, self.cli.get("/?" + urlparse(de_novo["url"]).query).text, "reaberta: código novo")
        self.app.state.entradas["vencido"] = 0
        self.assertNotIn(TOKEN, self.cli.get("/?entrada=vencido").text)
        self.assertEqual(corpo["janela"]["titulo"], "Cais — Front")
        self.assertTrue(self.cli.get("/api/grupos-abas").json()["grupos"][0]["destacado"])
        self.assertEqual(self.cli.get("/api/grupos-abas").json()["grupos"][0]["janela_id"], corpo["janela"]["id"])
        lista = self.cli.get("/api/janelas").json()
        self.assertEqual((lista["nativo"], [j["id"] for j in lista["janelas"]]), (False, [corpo["janela"]["id"]]))

        # de novo: a mesma janela
        de_novo = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]}).json()
        self.assertEqual((de_novo["ja_aberta"], de_novo["janela"]["id"]), (True, corpo["janela"]["id"]))

        # a janela avisa que fechou (sendBeacon com ?token=, sem header)
        jid = corpo["janela"]["id"]
        self.cli.headers.pop("X-CO-Token")
        self.assertEqual(self.cli.post(f"/api/janelas/{jid}/fechada?token={TOKEN}").json(), {"ok": True})
        self.cli.headers["X-CO-Token"] = TOKEN
        self.assertFalse(self.cli.get("/api/grupos-abas").json()["grupos"][0]["destacado"])
        self.assertEqual(self.cli.get("/api/janelas").json()["janelas"], [])
        self.assertEqual(self.cli.post(f"/api/janelas/{jid}/fechada").json(), {"ok": True}, "idempotente")

    def test_aba_solta_e_validacoes(self):
        t = self.abrir()
        r = self.cli.post("/api/janelas", json={"tid": t["tid"]}).json()
        self.assertEqual(parse_qs(urlparse(r["url"]).query)["aba"], [t["tid"]])
        self.assertEqual((r["janela"]["tid"], r["janela"]["grupo_aba_id"]), (t["tid"], None))
        self.assertEqual(self.terminais()[t["tid"]]["janela_id"], r["janela"]["id"])
        # fechar a aba fecha a janela dela
        self.cli.delete(f"/api/terminais/{t['tid']}")
        self.assertEqual(self.cli.get("/api/janelas").json()["janelas"], [])

        self.assertEqual(self.cli.post("/api/janelas", json={}).status_code, 400)
        self.assertEqual(self.cli.post("/api/janelas", json={"grupo_aba_id": 1, "tid": "x"}).status_code, 400)
        self.assertEqual(self.cli.post("/api/janelas", json={"grupo_aba_id": 999}).status_code, 404)
        r = self.cli.post("/api/janelas", json={"tid": "nao-existe"}, headers={i18n.HEADER: "en"})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["detail"], "Tab not found.")
        self.assertEqual(self.cli.delete("/api/janelas/nao-existe").status_code, 404)


class JanelaRecarregadaTests(TesteApi):
    """F5 na janela destacada: o pagehide manda "fechada", a página recarregada se apresenta e o grupo fica."""

    def setUp(self) -> None:
        super().setUp()
        t = self.abrir()
        self.g = self.cli.post("/api/grupos-abas", json={"nome": "Front", "membros": [{"tid": t["tid"], "posicao": 0}]}).json()
        self.jid = self.cli.post("/api/janelas", json={"grupo_aba_id": self.g["id"]}).json()["janela"]["id"]

    def grupo(self):
        return self.cli.get("/api/grupos-abas").json()["grupos"][0]

    def test_f5_se_reapresenta_e_o_grupo_fica(self):
        self.app.state.janela_graca_s = 0.3
        self.assertEqual(self.cli.post(f"/api/janelas/{self.jid}/fechada").json(), {"ok": True})
        self.assertTrue(self.grupo()["destacado"], "na carência o grupo continua destacado")
        r = self.cli.post(f"/api/janelas/{self.jid}/presente")
        self.assertEqual((r.status_code, r.json()["janela"]["id"]), (200, self.jid))
        time.sleep(0.5)
        self.assertEqual((self.grupo()["destacado"], self.grupo()["janela_id"]), (True, self.jid))
        self.assertEqual([j["id"] for j in self.cli.get("/api/janelas").json()["janelas"]], [self.jid])

    def test_beacon_do_f5_depois_do_presente_nao_fecha(self):
        """Corrida do F5: o "presente" da página nova chega antes do "fechada" da velha."""
        self.app.state.janela_graca_s = 0.2
        self.assertEqual(self.cli.post(f"/api/janelas/{self.jid}/presente").status_code, 200)
        self.assertEqual(self.cli.post(f"/api/janelas/{self.jid}/fechada").json(), {"ok": True})
        self.assertEqual(self.app.state.janelas_fechando, {}, "nenhum fechamento armado")
        time.sleep(0.4)
        self.assertEqual((self.grupo()["destacado"], self.grupo()["janela_id"]), (True, self.jid))

    def test_fechada_bem_depois_do_presente_ainda_fecha(self):
        self.app.state.janela_graca_s = 0.2
        self.app.state.janela_presenca_folga_s = 0.1
        self.cli.post(f"/api/janelas/{self.jid}/presente")
        time.sleep(0.15)
        self.cli.post(f"/api/janelas/{self.jid}/fechada")
        prazo = time.time() + 3
        while self.grupo()["destacado"] and time.time() < prazo:
            time.sleep(0.05)
        self.assertFalse(self.grupo()["destacado"])
        self.assertEqual(self.app.state.janelas_presenca, {})

    def test_fechou_de_verdade_devolve_depois_da_carencia(self):
        self.app.state.janela_graca_s = 0.2
        self.cli.post(f"/api/janelas/{self.jid}/fechada")
        self.cli.post(f"/api/janelas/{self.jid}/fechada")  # repetido: um fechamento só
        prazo = time.time() + 3
        while self.grupo()["destacado"] and time.time() < prazo:
            time.sleep(0.05)
        self.assertFalse(self.grupo()["destacado"])
        self.assertEqual(self.cli.get("/api/janelas").json()["janelas"], [])
        r = self.cli.post(f"/api/janelas/{self.jid}/presente", headers={i18n.HEADER: "en"})
        self.assertEqual((r.status_code, r.json()["detail"]), (404, "Window not found."))

    def test_trazer_de_volta_na_carencia_cancela_o_adiado(self):
        self.app.state.janela_graca_s = 0.2
        self.cli.post(f"/api/janelas/{self.jid}/fechada")
        self.assertEqual(self.cli.delete(f"/api/janelas/{self.jid}").status_code, 200)
        self.assertEqual(self.app.state.janelas_fechando, {})
        # destacado de novo logo depois: o Timer velho não derruba a janela nova
        jid2 = self.cli.post("/api/janelas", json={"grupo_aba_id": self.g["id"]}).json()["janela"]["id"]
        time.sleep(0.35)
        self.assertEqual((self.grupo()["destacado"], self.grupo()["janela_id"]), (True, jid2))


class JanelasNativasTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.criadas: list[JanelaFalsa] = []

        def abrir_janela(titulo, url, ao_fechar):
            j = JanelaFalsa(titulo, url, ao_fechar)
            self.criadas.append(j)
            return j

        self.app.state.abrir_janela = abrir_janela

    def _grupo(self, nome="Backend"):
        t = self.abrir()
        return self.cli.post("/api/grupos-abas", json={"nome": nome, "membros": [{"tid": t["tid"], "posicao": 0}]}).json()

    def test_abre_nativa_foca_se_ja_aberta_e_evento_closed_devolve(self):
        g = self._grupo()
        r = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]}).json()
        self.assertEqual(r["modo"], "nativo")
        self.assertEqual(len(self.criadas), 1)
        nativa = self.criadas[0]
        self.assertEqual(nativa.titulo, "Cais — Backend")
        self.assertIn(f"janela={r['janela']['id']}", nativa.url)
        self.assertIn(f"grupo={g['id']}", nativa.url)
        self.assertTrue(self.cli.get("/api/janelas").json()["nativo"])

        self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]})
        self.assertEqual((len(self.criadas), nativa.focos), (1, 1), "não abre outra; foca a que existe")

        self.cli.put(f"/api/grupos-abas/{g['id']}", json={"nome": "Servidor"})
        self.assertEqual(nativa.titulo, "Cais — Servidor")

        nativa.ao_fechar()  # usuário fechou a janela (events.closed)
        grupo = self.cli.get("/api/grupos-abas").json()["grupos"][0]
        self.assertEqual((grupo["destacado"], grupo["janela_id"]), (False, None))
        self.assertEqual(self.cli.get("/api/janelas").json()["janelas"], [])

    def test_trazer_de_volta_fecha_a_nativa_e_remover_grupo_tambem(self):
        g = self._grupo()
        jid = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]}).json()["janela"]["id"]
        r = self.cli.delete(f"/api/janelas/{jid}")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(self.criadas[0].fechada)
        self.assertFalse(self.cli.get("/api/grupos-abas").json()["grupos"][0]["destacado"])

        self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]})
        self.cli.delete(f"/api/grupos-abas/{g['id']}")
        self.assertTrue(self.criadas[1].fechada)
        self.assertEqual(self.cli.get("/api/janelas").json()["janelas"], [])

    def test_falha_ou_none_na_criacao_nao_deixa_grupo_destacado(self):
        g = self._grupo()
        self.app.state.abrir_janela = lambda **_: None
        r = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]})
        self.assertEqual(r.status_code, 500)

        def explode(**_):
            raise RuntimeError("sem GUI")

        self.app.state.abrir_janela = explode
        r = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]}, headers={i18n.HEADER: "en"})
        self.assertEqual(r.status_code, 500)
        self.assertIn("Couldn't open the window", r.json()["detail"])
        self.assertFalse(self.cli.get("/api/grupos-abas").json()["grupos"][0]["destacado"])
        self.assertEqual(self.cli.get("/api/janelas").json()["janelas"], [])

    def test_partida_nova_zera_destacado(self):
        from co.server import criar_app

        g = self._grupo()
        self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]})
        self.assertTrue(self.store.grupo_aba(g["id"])["destacado"])
        criar_app(token=TOKEN, store=self.store)
        self.assertFalse(self.store.grupo_aba(g["id"])["destacado"])
