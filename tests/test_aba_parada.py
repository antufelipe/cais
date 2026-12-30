"""Aba parada: na partida, a aba de agente que não retoma conversa volta no lugar dela sem abrir processo nenhum; quem abre é a pessoa."""

from __future__ import annotations

import threading
from unittest import mock

from fastapi.testclient import TestClient

from tests.fakes import TOKEN, GerenciadorFalso, TesteApi

from co import tunel
from co.pty_bridge import GerenciadorTerminais
from co.server import RESTAURACAO_LOTE_MAX, TOKEN_HEADER, criar_app


class AbaParadaTests(TesteApi):
    def _abrir(self, **corpo) -> dict:
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json=corpo)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _reiniciar_app(self, gerenciador=GerenciadorFalso) -> None:
        self.app.state.terminais.fechar_todos()
        self.app.state.cancelar_timers_tunel()
        self.app = criar_app(token=TOKEN, store=self.store)
        self.app.state.terminais = gerenciador()
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = TOKEN

    def _restaurar(self) -> dict:
        """Todas as levas somadas; `mapa` diz qual aba nova é a de antes."""
        soma: dict = {"abertos": [], "avisos": [], "mapa": {}, "grupos": []}
        for _ in range(20):
            r = self.cli.post("/api/restauracao/proximos", json={"n": RESTAURACAO_LOTE_MAX}).json()
            for k in ("abertos", "avisos", "grupos"):
                soma[k] += r[k]
            soma["mapa"].update(r["mapa"])
            if not r["restam"]:
                return soma
        raise AssertionError("a restauração não terminou")

    def _abas(self) -> dict[str, dict]:
        return {t["tid"]: t for t in self.cli.get("/api/terminais").json()}

    def _abrir_parada(self, tid: str):
        return self.cli.post(f"/api/terminais/{tid}/abrir", json={"cols": 100, "rows": 30})

    # ------------------------------------------------------------------ nada nasce sozinho

    def test_oito_abas_de_cursor_nao_criam_processo_e_o_clique_cria_um(self):
        for _ in range(8):
            self._abrir(modo="novo", cli="cursor-agent")
        with mock.patch("co.pty_bridge.PtyProcess") as pty:  # o gerenciador de verdade, sem abrir nada na máquina
            pty.spawn.return_value.read.side_effect = EOFError
            self._reiniciar_app(GerenciadorTerminais)
            r = self._restaurar()
            self.assertEqual((len(r["abertos"]), r["avisos"]), (8, []))
            self.assertEqual(pty.spawn.call_count, 0, "a partida não abre agente que ninguém pediu")
            tid = list(r["mapa"].values())[3]
            self.assertEqual(self._abrir_parada(tid).status_code, 200)
            self.assertEqual(pty.spawn.call_count, 1)
            self.assertEqual(sum(t["parada"] for t in self._abas().values()), 7, "só a clicada abriu")

    def test_vale_para_todo_agente_que_nao_retoma(self):
        pid = self.store.salvar_cli_personalizado("Meu agente", "meu-agente")["id"]
        clis = ["codex", "cursor-agent", "gemini", f"personalizado-{pid}"]
        for c in clis:
            self._abrir(modo="novo", cli=c)
        self._reiniciar_app()
        abertos = self._restaurar()["abertos"]
        self.assertEqual([x["terminal"]["cli"] for x in abertos], clis)
        self.assertTrue(all(x["terminal"]["parada"] for x in abertos))
        self.assertEqual(self.app.state.terminais.lancados, [])

    def test_claude_e_terminal_continuam_voltando(self):
        self._abrir(modo="novo")
        self._abrir(modo="shell")
        self._reiniciar_app()
        r = self._restaurar()
        self.assertEqual([x["terminal"]["parada"] for x in r["abertos"]], [False, False])
        self.assertEqual(len(self.app.state.terminais.lancados), 2)

    # ------------------------------------------------------------------ nem trabalhando nem erro

    def test_parada_nao_trabalha_nao_erra_e_nao_pede_nada(self):
        self._abrir(modo="novo", cli="codex")
        self._reiniciar_app()
        tid = self._restaurar()["abertos"][0]["terminal"]["tid"]
        t = self._abas()[tid]
        self.assertEqual((t["vivo"], t["estado"], t["precisa_de_voce"], t["claude_ativo"], t["abrindo"]),
                         (False, "encerrado", False, False, False))
        self.assertEqual(self.app.state.terminais.vigiar(), False, "nada a vigiar")
        self.assertEqual(self.cli.get("/api/hubs").json()[0].get("terminais_abertos", 0), 0)
        self.assertEqual({s["k"] for s in self.cli.get("/api/torre").json()["abas"][tid]["segmentos"]} - {"fim", "livre"}, set())
        self.app.state.terminais.fechar_todos()  # sair do Cais com aba parada: nenhum processo para encerrar

    # ------------------------------------------------------------------ o lugar da aba

    def test_grupo_ordem_e_canal_ficam_antes_e_depois_de_abrir(self):
        a1, a2, solta = self._abrir(modo="novo"), self._abrir(modo="novo", cli="cursor-agent"), self._abrir(modo="novo", cli="gemini")
        g = self.cli.post("/api/grupos-abas", json={
            "nome": "Par", "layout": "2", "membros": [{"tid": a1["tid"], "posicao": 1}, {"tid": a2["tid"], "posicao": 0}]}).json()
        manual = tunel.Tunel(self.store, self.app.state.execucao).criar_manual("Ponte", [a1["tid"], solta["tid"]], "C")
        self._reiniciar_app()
        mapa = self._restaurar()["mapa"]
        ordem = [mapa[x["tid"]] for x in (a1, a2, solta)]

        def conferir():
            linhas = self.store._all("SELECT tid FROM terminais_abertos WHERE execucao = ? ORDER BY ordem", (self.app.state.execucao,))
            self.assertEqual([x["tid"] for x in linhas], ordem)
            membros = self.cli.get("/api/grupos-abas").json()["grupos"][0]["membros"]
            self.assertEqual({m["tid"]: m["posicao"] for m in membros}, {ordem[0]: 1, ordem[1]: 0})
            t = tunel.Tunel(self.store, self.app.state.execucao)
            self.assertEqual(set(t.membros(t.canal(manual["id"]))), {ordem[0], ordem[2]})
            self.assertEqual(self._abas()[ordem[1]]["grupo_aba_id"], g["id"])

        conferir()
        pares = self.cli.get("/api/tunel/eu/pares", headers={"X-CO-Tid": ordem[0]}).json()["canais"]
        self.assertEqual({m["estado"] for c in pares for m in c["membros"] if m["tid"] != ordem[0]}, {"parada"})
        for tid in ordem[1:]:
            r = self._abrir_parada(tid)
            self.assertEqual((r.status_code, r.json()["tid"], r.json()["parada"], r.json()["vivo"]), (200, tid, False, True))
        conferir()
        lanc = self.app.state.terminais.lancados
        self.assertEqual([(x.cli, x.modo, x.cwd, x.env["CO_TID"]) for x in lanc[1:]],
                         [("cursor-agent", "novo", str(self.pasta_hub), ordem[1]), ("gemini", "novo", str(self.pasta_hub), ordem[2])])

    def test_sem_clicar_ela_volta_parada_outra_vez_e_fechada_nao_volta(self):
        self._abrir(modo="novo", cli="cursor-agent")
        self._abrir(modo="novo", cli="gemini")
        for _ in range(3):  # abrir e fechar o Cais sem clicar nela
            self._reiniciar_app()
            abertos = self._restaurar()["abertos"]
            self.assertEqual([(x["terminal"]["cli"], x["terminal"]["parada"]) for x in abertos], [("cursor-agent", True), ("gemini", True)])
        self.assertEqual(self.cli.delete(f"/api/terminais/{abertos[0]['terminal']['tid']}").status_code, 200)
        self.assertEqual(len(self._abas()), 1)
        self._reiniciar_app()
        self.assertEqual([x["terminal"]["cli"] for x in self._restaurar()["abertos"]], ["gemini"])

    # ------------------------------------------------------------------ abrir

    def test_abrir_duas_vezes_cria_um_processo_so(self):
        self._abrir(modo="novo", cli="cursor-agent")
        self._reiniciar_app()
        tid = self._restaurar()["abertos"][0]["terminal"]["tid"]
        codigos: list[int] = []
        ths = [threading.Thread(target=lambda: codigos.append(self._abrir_parada(tid).status_code)) for _ in range(4)]
        for th in ths:
            th.start()
        for th in ths:
            th.join()
        self.assertEqual(codigos, [200] * 4)
        self.assertEqual(len(self.app.state.terminais.lancados), 1)

    def test_falha_ao_abrir_deixa_a_aba_parada(self):
        self._abrir(modo="novo", cli="cursor-agent")
        self._reiniciar_app()
        tid = self._restaurar()["abertos"][0]["terminal"]["tid"]
        with mock.patch.object(self.app.state.terminais, "abrir", side_effect=OSError("sem memória")):
            self.assertEqual(self._abrir_parada(tid).status_code, 500)
        self.assertTrue(self._abas()[tid]["parada"])
        self.assertEqual(self._abrir_parada(tid).status_code, 200, "dá para tentar de novo")

    def test_aba_que_nao_existe_ou_ja_terminou(self):
        self.assertEqual(self._abrir_parada("000000000000").status_code, 404)
        t = self._abrir(modo="novo", cli="cursor-agent")
        term = self.app.state.terminais.obter(t["tid"])
        term.encerrado = True
        self.assertEqual(self._abrir_parada(t["tid"]).status_code, 409, "aba que terminou não é aba parada")
