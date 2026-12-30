"""Restauração automática na partida: as abas da última execução voltam sozinhas (por tipo), com grupos,
painéis, canais do túnel e o estado da interface; em levas pequenas; o estado vem do banco (crash também)."""

from __future__ import annotations

import json
import time

from fastapi.testclient import TestClient

from tests.base import linha_da_aba
from tests.fakes import TOKEN, GerenciadorFalso, TesteApi, a, escrever_jsonl, u

from co import estado, sessions, tunel
from co.server import PREF_RESTAURACAO_PENDENTE, RESTAURACAO_LOTE_MAX, TOKEN_HEADER, criar_app


def _linha(lanc) -> str:
    return linha_da_aba(lanc) if "-Command" in lanc.argv or lanc.env.get("CO_CMD_INICIAL") else ""


class RestauracaoTests(TesteApi):
    def _com_conversa(self, t: dict, prompt: str) -> None:
        transcript = sessions.transcript_esperado(str(self.pasta_hub), t["session_id"])
        escrever_jsonl(transcript, [u(prompt)])
        self.hook(t["tid"], "SessionStart", t["session_id"], source="startup", transcript_path=str(transcript))
        self.hook(t["tid"], "UserPromptSubmit", t["session_id"], prompt=prompt)

    def _reiniciar_app(self, fechar: bool = True) -> None:
        """Saída normal (fechar_todos) ou crash (fechar=False: nada roda) e outra execução no mesmo banco."""
        if fechar:
            self.app.state.terminais.fechar_todos()
        self.app.state.cancelar_timers_tunel()
        self.app = criar_app(token=TOKEN, store=self.store)
        self.app.state.terminais = GerenciadorFalso()
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = TOKEN

    def _abrir(self, **corpo) -> dict:
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json=corpo)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _restaurar_tudo(self, n: int | None = None) -> list[dict]:
        levas = []
        for _ in range(20):
            r = self.cli.post("/api/restauracao/proximos", json={"cols": 100, "rows": 30, "n": n})
            self.assertEqual(r.status_code, 200, r.text)
            levas.append(r.json())
            if not levas[-1]["restam"]:
                break
        return levas

    # ------------------------------------------------------------------ tipos de aba

    def test_pergunta_dispensada_nao_volta_no_reinicio(self):
        c = self._abrir(modo="novo")
        self._com_conversa(c, "primeira")
        agora = estado.iso(time.time())
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), c["session_id"]),
                       [{**u("limpa"), "timestamp": agora}, {**a("Mando para a Lixeira?"), "timestamp": agora}])
        self._reiniciar_app()
        self._restaurar_tudo(n=RESTAURACAO_LOTE_MAX)
        aba = self.cli.get("/api/terminais").json()[0]
        self.assertEqual(aba["pergunta"]["texto"], "Mando para a Lixeira?")
        self.cli.post(f"/api/terminais/{aba['tid']}/dispensado", json={"estado_desde": aba["estado_desde"]})
        self._reiniciar_app()
        self._restaurar_tudo(n=RESTAURACAO_LOTE_MAX)
        self.assertIsNone(self.cli.get("/api/terminais").json()[0]["pergunta"])

    def test_aviso_pedido_por_um_bot_acompanha_a_conversa(self):
        c = self._abrir(modo="novo")
        self._com_conversa(c, "primeira")
        self.store.conn.execute("INSERT INTO bot_vigias (membro_id, eventos, tid, criado_em, ate) VALUES (1, '[]', ?, 'x', 'z')", (c["tid"],))
        self.store.conn.commit()
        self._reiniciar_app()
        novo = self._restaurar_tudo(n=RESTAURACAO_LOTE_MAX)[0]["abertos"][0]
        tid = self.store._all("SELECT tid FROM bot_vigias")[0]["tid"]
        self.assertNotEqual(tid, c["tid"])
        self.assertEqual(tid, self.app.state.terminais.listar()[0].tid, novo)

    def test_restaura_cada_tipo_na_ordem_e_pula_as_fechadas(self):
        c1 = self._abrir(modo="novo")
        self._com_conversa(c1, "primeira")
        sh = self._abrir(modo="shell")
        cx = self._abrir(modo="novo", cli="codex")
        vazia = self._abrir(modo="novo")  # Claude sem prompt: nada a retomar, volta como conversa nova
        fechada = self._abrir(modo="novo")
        self._com_conversa(fechada, "fechei no x")
        self.cli.delete(f"/api/terminais/{fechada['tid']}")

        self._reiniciar_app()
        plano = self.cli.get("/api/restauracao").json()
        self.assertTrue(plano["ligada"], "ligada por padrão")
        self.assertEqual([i["chave"] for i in plano["itens"]], [c1["tid"], sh["tid"], cx["tid"], vazia["tid"]])
        self.assertEqual([i["tipo"] for i in plano["itens"]], ["claude", "terminal", "agente", "claude"])
        self.assertEqual(plano["itens"][0]["titulo"], "primeira")
        self.assertEqual(plano["itens"][2]["titulo"], "Codex CLI")

        levas = self._restaurar_tudo(n=RESTAURACAO_LOTE_MAX)
        self.assertEqual(len(levas), 1)
        r = levas[0]
        self.assertEqual(r["avisos"], [])
        self.assertEqual([a["chave"] for a in r["abertos"]], [c1["tid"], sh["tid"], cx["tid"], vazia["tid"]])
        lanc = self.app.state.terminais.lancados
        self.assertEqual([l.modo for l in lanc], ["resume", "shell", "novo", "novo"])
        self.assertIn(f"--resume '{c1['session_id']}'", _linha(lanc[0]))
        self.assertEqual(lanc[1].cwd, str(self.pasta_hub), "Terminal volta na mesma pasta")
        self.assertEqual((lanc[2].cli, lanc[3].cli), ("codex", "claude"))
        notas = [a["nota"] for a in r["abertos"]]
        self.assertEqual(notas[:2], [None, None])
        self.assertIn("Codex CLI abriu de novo na mesma pasta", notas[2])
        self.assertEqual(r["mapa"], {a["chave"]: a["terminal"]["tid"] for a in r["abertos"]})
        # ordem das abas desta execução = a de antes
        tids = [a["terminal"]["tid"] for a in r["abertos"]]
        self.assertEqual([t["tid"] for t in self.store._all(
            "SELECT tid FROM terminais_abertos WHERE execucao = ? ORDER BY ordem", (self.app.state.execucao,))], tids)
        # restauradas saem do plano e da oferta antiga; uma terceira partida restaura as de agora
        self.assertEqual(self.cli.get("/api/restauracao").json()["itens"], [])
        self.assertEqual(self.cli.get("/api/terminais/anteriores").json(), [])
        self._reiniciar_app()
        self.assertEqual([i["chave"] for i in self.cli.get("/api/restauracao").json()["itens"]], tids)

    def test_erro_numa_aba_nao_impede_as_outras(self):
        boa = self._abrir(modo="shell")
        avulso = self._abrir(modo="novo", cli="meu", comando="ferramenta-x")  # comando avulso: não dá para relançar
        outra = self._abrir(modo="shell")
        self._reiniciar_app()
        r = self._restaurar_tudo(n=RESTAURACAO_LOTE_MAX)[0]
        self.assertEqual([a["chave"] for a in r["abertos"]], [boa["tid"], outra["tid"]])
        self.assertEqual([a["chave"] for a in r["avisos"]], [avulso["tid"]])
        self.assertIn("o agente não existe mais", r["avisos"][0]["motivo"])
        self._reiniciar_app()
        self.assertEqual(len(self.cli.get("/api/restauracao").json()["itens"]), 2, "a que falhou não insiste")

    def test_pasta_que_sumiu_vira_aviso(self):
        self._abrir(modo="shell")
        self._reiniciar_app()
        pasta = self.store.hub(self.hid)["pasta"]
        self.store.conn.execute("UPDATE hubs SET pasta = ? WHERE id = ?", (pasta + "-sumiu", self.hid))
        self.store.conn.commit()
        item = self.cli.get("/api/restauracao").json()["itens"][0]
        self.assertEqual(item["disponivel"], False)
        r = self._restaurar_tudo()[0]
        self.assertEqual(r["abertos"], [])
        self.assertTrue(r["avisos"][0]["motivo"].startswith("Pasta do Projeto não existe mais"))
        self.assertEqual(r["restam"], 0, "a adiada não volta nas levas desta execução")
        self.assertEqual(self.cli.get("/api/restauracao").json()["itens"], [])

    def test_pasta_ausente_na_partida_volta_na_seguinte(self):
        velho = self._abrir(modo="shell")
        self._reiniciar_app()
        pasta = self.store.hub(self.hid)["pasta"]
        self.store.conn.execute("UPDATE hubs SET pasta = ? WHERE id = ?", (pasta + "-ausente", self.hid))
        self.store.conn.commit()
        self._restaurar_tudo()
        self.store.conn.execute("UPDATE hubs SET pasta = ? WHERE id = ?", (pasta, self.hid))
        self.store.conn.commit()
        nova = self._abrir(modo="shell")  # a execução seguiu e abriu outra aba
        self._reiniciar_app()
        chaves = [i["chave"] for i in self.cli.get("/api/restauracao").json()["itens"]]
        self.assertEqual(chaves, [nova["tid"], velho["tid"]], "disco montado depois: a aba adiada volta")

    # ------------------------------------------------------------------ grupos, posições, canal

    def test_grupo_volta_com_nome_layout_posicoes_e_canal(self):
        a1 = self._abrir(modo="novo")
        self._com_conversa(a1, "a")
        a2 = self._abrir(modo="novo")
        self._com_conversa(a2, "b")
        solta = self._abrir(modo="shell")
        g = self.cli.post("/api/grupos-abas", json={
            "nome": "Par", "layout": "2", "membros": [{"tid": a1["tid"], "posicao": 1}, {"tid": a2["tid"], "posicao": 0}],
        }).json()
        canal_antigo = tunel.Tunel(self.store, self.app.state.execucao).canal_do_grupo(g["id"])
        manual = tunel.Tunel(self.store, self.app.state.execucao).criar_manual("Ponte", [a1["tid"], solta["tid"]], "C")

        self._reiniciar_app()
        plano = self.cli.get("/api/restauracao").json()
        self.assertEqual(plano["grupos"], [{"id": g["id"], "nome": "Par", "layout": "2", "ordem": 0, "destacado": False}])
        self.assertEqual(self.cli.get("/api/grupos-abas").json()["grupos"], [], "antes de restaurar, o grupo não é desta execução")
        r = self._restaurar_tudo(n=RESTAURACAO_LOTE_MAX)[0]
        mapa = r["mapa"]
        grupos = self.cli.get("/api/grupos-abas").json()["grupos"]
        self.assertEqual(len(grupos), 1)
        self.assertEqual((grupos[0]["id"], grupos[0]["nome"], grupos[0]["layout"]), (g["id"], "Par", "2"))
        self.assertEqual({m["tid"]: m["posicao"] for m in grupos[0]["membros"]}, {mapa[a1["tid"]]: 1, mapa[a2["tid"]]: 0})
        self.assertEqual(r["grupos"][0]["id"], g["id"])
        # o canal do grupo é o mesmo e as abas novas estão nele; o manual herdou as abas restauradas
        t = tunel.Tunel(self.store, self.app.state.execucao)
        canal = t.canal_do_grupo(g["id"])
        self.assertEqual(canal["id"], canal_antigo["id"])
        self.assertEqual(set(t.membros(canal)), {mapa[a1["tid"]], mapa[a2["tid"]]})
        self.assertEqual(set(t.membros(t.canal(manual["id"]))), {mapa[a1["tid"]], mapa[solta["tid"]]})
        mortos = self.store._all("SELECT tid FROM tunel_membros WHERE tid IN (?, ?)", (a1["tid"], solta["tid"]))
        self.assertEqual(mortos, [], "o tid antigo sai do canal manual (troca, não cópia)")
        t.enviar(mapa[a1["tid"]], "oi", para=mapa[a2["tid"]])
        self.assertEqual(t.pendentes(mapa[a2["tid"]]), 1, "o túnel liga as abas restauradas")

    def test_grupo_em_duas_levas_nao_duplica(self):
        abas = [self._abrir(modo="shell") for _ in range(4)]
        self.cli.post("/api/grupos-abas", json={"nome": "G", "layout": "2x2",
                                                 "membros": [{"tid": x["tid"], "posicao": i} for i, x in enumerate(abas)]})
        self._reiniciar_app()
        levas = self._restaurar_tudo(n=2)
        self.assertEqual([len(l["abertos"]) for l in levas], [2, 2])
        grupos = self.cli.get("/api/grupos-abas").json()["grupos"]
        self.assertEqual(len(grupos), 1)
        self.assertEqual(sorted(m["posicao"] for m in grupos[0]["membros"]), [0, 1, 2, 3])

    def test_destacado_volta_marcado_e_saida_normal_nao_apaga_a_marca(self):
        a = self._abrir(modo="shell")
        g = self.cli.post("/api/grupos-abas", json={"nome": "Fora", "layout": "1", "membros": [{"tid": a["tid"], "posicao": 0}]}).json()
        jid = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]}).json()["janela"]["id"]
        # saída do app: fechar a principal fecha as destacadas (app.py marca `encerrando` antes)
        self.app.state.encerrando = True
        self.cli.delete(f"/api/janelas/{jid}")
        self.assertTrue(self.store.grupo_aba(g["id"])["destacado"])
        self._reiniciar_app()
        self.assertFalse(self.store.grupo_aba(g["id"])["destacado"], "nenhuma janela existe na partida")
        self.assertEqual(self.cli.get("/api/restauracao").json()["grupos"][0]["destacado"], True)
        # fora da saída, "trazer de volta" desmarca como sempre
        self._restaurar_tudo()
        jid = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]}).json()["janela"]["id"]
        self.cli.delete(f"/api/janelas/{jid}")
        self.assertFalse(self.store.grupo_aba(g["id"])["destacado"])

    # ------------------------------------------------------------------ escalonamento e crash

    def test_levas_pequenas_e_limite(self):
        for _ in range(10):
            self._abrir(modo="shell")
        self._reiniciar_app()
        self.assertEqual(self.cli.get("/api/restauracao").json()["lote"], 3)
        r = self.cli.post("/api/restauracao/proximos", json={}).json()
        self.assertEqual((len(r["abertos"]), r["restam"]), (3, 7), "padrão: 3 por leva")
        r = self.cli.post("/api/restauracao/proximos", json={"n": 999}).json()
        self.assertEqual((len(r["abertos"]), r["restam"]), (RESTAURACAO_LOTE_MAX, 1), "teto por leva")
        self.assertEqual(len(self.cli.post("/api/restauracao/proximos", json={}).json()["abertos"]), 1)
        r = self.cli.post("/api/restauracao/proximos", json={}).json()
        self.assertEqual((r["abertos"], r["restam"]), ([], 0), "repetir (F5) não abre de novo")
        self.assertEqual(len(self.app.state.terminais.lancados), 10)

    def test_crash_no_meio_da_restauracao_nao_perde_o_resto(self):
        abas = [self._abrir(modo="shell") for _ in range(5)]
        self._reiniciar_app(fechar=False)  # crash: nada é salvo ao sair
        r = self.cli.post("/api/restauracao/proximos", json={"n": 2}).json()
        self.assertEqual(r["restam"], 3)
        restauradas = list(r["mapa"].values())
        self._reiniciar_app(fechar=False)  # caiu de novo no meio das levas
        itens = self.cli.get("/api/restauracao").json()["itens"]
        self.assertEqual([i["chave"] for i in itens], restauradas + [x["tid"] for x in abas[2:]])
        self._restaurar_tudo()
        self.assertEqual(json.loads(self.store.preferencia(PREF_RESTAURACAO_PENDENTE))["de"], [])
        self._reiniciar_app()
        self.assertEqual(len(self.cli.get("/api/restauracao").json()["itens"]), 5)

    def test_terminal_antigo_de_duas_execucoes_atras_nao_volta(self):
        velho = self._abrir(modo="shell")
        self._reiniciar_app()
        # a execução seguinte não restaurou (preferência desligada) e abriu outra aba
        self.cli.put("/api/preferencias/retomar", json={"ligada": False})
        nova = self._abrir(modo="shell")
        self._reiniciar_app()
        plano = self.cli.get("/api/restauracao").json()
        self.assertFalse(plano["ligada"])
        self.assertEqual(plano["itens"], [], "desligada na partida: nada a restaurar")
        self.cli.put("/api/preferencias/retomar", json={"ligada": True})
        self._reiniciar_app()
        plano = self.cli.get("/api/restauracao").json()
        self.assertEqual([i["chave"] for i in plano["itens"]], [nova["tid"]])
        self.assertNotIn(velho["tid"], [i["chave"] for i in plano["itens"]])

    def test_f5_depois_de_religar_nao_restaura_no_meio_da_sessao(self):
        self._abrir(modo="shell")
        self._reiniciar_app()
        self.cli.put("/api/preferencias/retomar", json={"ligada": False})
        self._reiniciar_app()  # partida com a preferência desligada
        self.assertEqual(self.cli.get("/api/restauracao").json()["itens"], [])
        self._abrir(modo="shell")
        self.cli.put("/api/preferencias/retomar", json={"ligada": True})
        plano = self.cli.get("/api/restauracao").json()  # F5 na mesma execução
        self.assertEqual((plano["ligada"], plano["itens"]), (True, []))
        r = self.cli.post("/api/restauracao/proximos", json={}).json()
        self.assertEqual((r["abertos"], r["restam"]), ([], 0))

    def test_agora_nao_na_faixa_descarta_terminais_e_agentes(self):
        c = self._abrir(modo="novo")
        self._com_conversa(c, "fica na faixa")
        self._abrir(modo="shell")
        self._abrir(modo="novo", cli="codex")
        self.cli.put("/api/preferencias/retomar", json={"ligada": False})
        self._reiniciar_app()
        self.assertEqual(len(self.cli.get("/api/terminais/anteriores").json()), 1)
        self.cli.post("/api/terminais/anteriores/descartar", json={})  # "Agora não", sem abrir nada
        self.cli.put("/api/preferencias/retomar", json={"ligada": True})
        self._reiniciar_app()
        self.assertEqual(self.cli.get("/api/restauracao").json()["itens"], [],
                         "o que o usuário dispensou não volta duas partidas depois")

    def test_adiada_por_pasta_sobrevive_a_faixa(self):
        c = self._abrir(modo="novo")
        self._com_conversa(c, "na faixa")
        sh = self._abrir(modo="shell")
        self._reiniciar_app()
        pasta = self.store.hub(self.hid)["pasta"]
        self.store.conn.execute("UPDATE hubs SET pasta = ? WHERE id = ?", (pasta + "-ausente", self.hid))
        self.store.conn.commit()
        r = self._restaurar_tudo()[0]
        self.assertEqual(len(r["avisos"]), 2)
        self.cli.post("/api/terminais/anteriores/descartar", json={})  # "Agora não" na faixa que sobrou
        self.store.conn.execute("UPDATE hubs SET pasta = ? WHERE id = ?", (pasta, self.hid))
        self.store.conn.commit()
        self._abrir(modo="shell")
        self._reiniciar_app()
        self.assertIn(sh["tid"], [i["chave"] for i in self.cli.get("/api/restauracao").json()["itens"]],
                      "o Terminal adiado não é descartado pela faixa")

    def test_claude_com_prompt_sem_transcript_tenta_resume(self):
        c = self._abrir(modo="novo")
        self.hook(c["tid"], "SessionStart", c["session_id"], source="startup")
        self.hook(c["tid"], "UserPromptSubmit", c["session_id"], prompt="sem transcript achado")
        self._reiniciar_app()
        r = self._restaurar_tudo()[0]
        self.assertEqual(r["avisos"], [])
        lanc = self.app.state.terminais.lancados
        self.assertEqual([l.modo for l in lanc], ["resume"])
        self.assertIn(f"--resume '{c['session_id']}'", _linha(lanc[0]))

    def test_outro_cais_vivo_na_mesma_pasta_nao_restaura(self):
        import os
        import socket

        from co import config, protocolo

        c = self._abrir(modo="novo")
        self._com_conversa(c, "da outra instância")
        self._abrir(modo="shell")
        servidor = socket.socket()
        servidor.bind(("127.0.0.1", 0))
        servidor.listen(1)
        try:
            protocolo.escrever_instancia(config.data_dir(), servidor.getsockname()[1], "token-da-outra-instancia", pid=os.getpid())
            self._reiniciar_app(fechar=False)  # a "outra" continua de pé
        finally:
            servidor.close()
        plano = self.cli.get("/api/restauracao").json()
        self.assertEqual((plano["itens"], plano["outra_instancia"]), ([], True))
        r = self.cli.post("/api/restauracao/proximos", json={}).json()
        self.assertEqual((r["abertos"], r["restam"]), ([], 0))
        self.assertEqual(self.app.state.terminais.lancados, [])
        self.assertEqual(len(self.cli.get("/api/terminais/anteriores").json()), 1, "fica a faixa de antes")
        # porta morta (crash com o pid reaproveitado): volta a restaurar
        self._reiniciar_app(fechar=False)
        self.assertFalse(self.cli.get("/api/restauracao").json()["outra_instancia"])

    # ------------------------------------------------------------------ preferência e estado da interface

    def test_preferencia_retomar(self):
        self.assertEqual(self.cli.get("/api/preferencias/retomar").json(), {"ligada": True})
        self.assertEqual(self.cli.put("/api/preferencias/retomar", json={"ligada": False}).json(), {"ligada": False})
        self.assertEqual(self.cli.get("/api/preferencias/retomar").json(), {"ligada": False})
        self.assertEqual(self.cli.get("/api/restauracao").json()["ligada"], False)

    def test_estado_ui_mescla_e_sobrevive_a_partida(self):
        r = self.cli.put("/api/preferencias/estado-ui", json={"valores": {"co-hub": "3", "co-bordo": "1", "co-bordo-largura": "380"}})
        self.assertEqual(r.json(), {"co-hub": "3", "co-bordo": "1", "co-bordo-largura": "380"})
        self.cli.put("/api/preferencias/estado-ui", json={"valores": {"co-bordo": "0", "co-bordo-largura": None, "aba": "abc"}})
        self.assertEqual(self.cli.put("/api/preferencias/estado-ui", json={"valores": {"x": "1"}}).status_code, 400)
        self._reiniciar_app()
        self.assertEqual(self.cli.get("/api/preferencias/estado-ui").json(), {"co-hub": "3", "co-bordo": "0", "aba": "abc"})
        self.assertEqual(self.cli.get("/api/restauracao").json()["ui"]["aba"], "abc")
