"""Limite de uso como estado próprio, linha do tempo e assuntos do Modo Torre (co/limite.py, co/torre.py)."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from unittest import mock

from tests.base import TesteIsolado
from tests.fakes import TesteApi, a, escrever_jsonl, u

from co import estado, hook, limite, sessions, torre


def em(ano, mes, dia, h, m=0) -> float:
    return datetime(ano, mes, dia, h, m).timestamp()


class LimiteTests(TesteIsolado):
    def test_le_a_hora_da_volta(self):
        q = em(2026, 10, 5, 14, 0)
        casos = {
            "You've hit your session limit · resets 6:10pm (America/Sao_Paulo)": em(2026, 10, 5, 18, 10),
            "resets 1am": em(2026, 10, 6, 1),
            "resets 12am": em(2026, 10, 6, 0),
            "resets 12:30pm": em(2026, 10, 6, 12, 30),
            "weekly limit · resets Oct 11, 10pm (X)": em(2026, 10, 11, 22),
            "resets 18:10": em(2026, 10, 5, 18, 10),
            "resets 1:58pm": em(2026, 10, 5, 13, 58),  # acabou de passar: não é amanhã
        }
        for frase, esperado in casos.items():
            self.assertEqual(limite.volta_em(frase, q), esperado, frase)
        self.assertEqual(limite.volta_em("resets Jan 2, 9am", em(2026, 12, 30, 9)), em(2027, 1, 2, 9))

    def test_sem_hora_legivel(self):
        for frase in (None, "", "limit reached", "resets soon", "resets 5", "resets 13pm", "resets Feb 31, 9am"):
            self.assertIsNone(limite.volta_em(frase, em(2026, 10, 5, 14)), frase)


def evs(*itens):
    """[(tipo, ts, payload)] do mais velho ao mais novo → lista decrescente, como o store devolve."""
    return [{"id": i, "tipo": t, "ts": estado.iso(ts), "payload": p} for i, (t, ts, p) in enumerate(itens, 1)][::-1]


class EstadoLimiteTests(TesteIsolado):
    Q = em(2026, 10, 5, 14, 0)
    FALHA = {"error": "rate_limit", "last_assistant_message": "You've hit your session limit · resets 3pm"}

    def est(self, eventos, agora):
        return estado.calcular(eventos, vivo=True, criado_em=0.0, agora=agora)

    def test_limite_nao_e_erro_nem_pede_voce(self):
        r = self.est(evs(("UserPromptSubmit", self.Q - 60, {"prompt": "x"}), ("StopFailure", self.Q, self.FALHA)), self.Q + 5)
        self.assertEqual((r["estado"], r["limite_volta_em"]), ("limite", estado.iso(em(2026, 10, 5, 15))))
        self.assertNotIn("limite", estado.PRECISA_DE_VOCE)

    def test_insistir_nao_recomeca(self):
        r = self.est(evs(("StopFailure", self.Q, self.FALHA), ("UserPromptSubmit", self.Q + 60, {"prompt": "y"}),
                         ("StopFailure", self.Q + 61, self.FALHA)), self.Q + 70)
        self.assertEqual(r["estado_desde"], estado.iso(self.Q))

    def test_voltou_e_nao_retomou_vira_erro_estavel(self):
        e = evs(("StopFailure", self.Q, self.FALHA))
        volta = em(2026, 10, 5, 15)
        self.assertEqual(self.est(e, volta + 60)["estado"], "limite", "o Claude retoma sozinho em 1 a 2 min")
        r1, r2 = self.est(e, volta + 400), self.est(e, volta + 9000)
        self.assertEqual((r1["estado"], r1["detalhe_codigo"]), ("erro", "limite_voltou"))
        self.assertEqual(r1["estado_desde"], r2["estado_desde"])

    def test_retomou(self):
        r = self.est(evs(("StopFailure", self.Q, self.FALHA), ("Stop", self.Q + 4000, {"last_assistant_message": "fim"})), self.Q + 5000)
        self.assertEqual((r["estado"], r["limite_volta_em"]), ("concluido", None))


class SegmentosTests(TesteIsolado):
    def seg(self, itens, inicio, agora, **k):
        return [(s["k"], s["de"], s["ate"]) for s in torre.segmentos(
            [{"id": i, "ts": ts, "k": kk, "tipo": "x"} for i, (ts, kk) in enumerate(itens)], inicio, agora, **k)]

    def test_turnos_viram_trechos_e_a_janela_corta(self):
        self.assertEqual(self.seg([(0, "ativo"), (50, "livre"), (80, "ativo"), (90, "ativo")], 20, 100),
                         [("ativo", 20, 50), ("livre", 50, 80), ("ativo", 80, 100)])

    def test_resposta_a_permissao_fecha_a_espera(self):
        self.assertEqual(self.seg([(0, "ativo"), (10, "aguarda"), (100, "livre")], 0, 120, respostas=[30]),
                         [("ativo", 0, 10), ("aguarda", 10, 30), ("ativo", 30, 100), ("livre", 100, 120)])
        s = torre.segmentos([{"ts": 10, "k": "aguarda"}, {"ts": 100, "k": "livre"}], 0, 120)
        self.assertTrue(s[0]["incerto"], "sem saber quando respondeu, a tela não pode afirmar")

    def test_estado_atual_vence(self):
        self.assertEqual(self.seg([(0, "ativo")], 0, 100, atual=("livre", 40)), [("ativo", 0, 40), ("livre", 40, 100)])
        self.assertEqual(self.seg([], 0, 100, atual=("livre", 90)), [("livre", 90, 100)])


class BaseTorre(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.tid = self.abrir()["tid"]
        self.sid = self.app.state.terminais.obter(self.tid).lancamento.session_id
        self.hook(self.tid, "SessionStart", self.sid, source="startup")

    def eu(self, metodo, rota, tid=None, **k):
        return self.cli.request(metodo, f"/api/torre/eu/{rota}", headers={"X-CO-Tid": tid or self.tid}, **k)

    def chegou(self, mid):
        """A mensagem da fila vai para o terminal e o agente a recebe."""
        fila, term = self.app.state.fila, self.app.state.terminais.obter(self.tid)
        fila._escrever(term, fila._linha(mid))
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
        fila.passo()
        self.assertIsNone(fila._linha(mid))

    def assunto(self, tid=None, **campos):
        r = self.eu("POST", "assunto", tid, json=campos)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def outro_projeto(self):
        pasta = self.tmp / "outro"
        pasta.mkdir()
        hid = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(pasta)}).json()["id"]
        r = self.cli.post(f"/api/hubs/{hid}/terminais", json={"modo": "novo"}).json()
        return hid, pasta, r["tid"]


class TorreApiTests(BaseTorre):
    def test_visao_geral(self):
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="arruma o login")
        self.hook(self.tid, "Stop", self.sid, last_assistant_message="login arrumado")
        r = self.cli.get("/api/torre").json()
        aba = r["abas"][self.tid]
        self.assertEqual((aba["ultimo_prompt"], aba["ultima_resposta"]), ("arruma o login", "login arrumado"))
        self.assertEqual(r["feed"][0]["k"], "pronto")
        self.assertTrue(aba["segmentos"])

    def test_feed_conta_o_limite_uma_vez(self):
        volta = time.strftime("%I:%M%p", time.localtime(time.time() + 3600)).lower()
        for _ in range(4):
            self.hook(self.tid, "StopFailure", self.sid, error="rate_limit", last_assistant_message=f"limit · resets {volta}")
        r = self.cli.get("/api/torre").json()
        self.assertEqual([x["k"] for x in r["feed"]], ["limite"])
        t = self.terminais()[self.tid]
        self.assertEqual(t["estado"], "limite")
        self.assertTrue(t["limite_volta_em"])

    def test_vista_segura_a_permissao_e_fechar_solta(self):
        self.assertLessEqual(self.app.state.torre_vista_ate, time.monotonic())
        self.cli.get("/api/torre?vista=1")
        self.assertGreater(self.app.state.torre_vista_ate, time.monotonic())
        self.cli.delete("/api/torre/vista")
        self.assertEqual(self.app.state.torre_vista_ate, 0.0)

    def test_so_uma_aba_para_o_painel(self):
        """A Torre do painel direito: só o que é da aba, sem segurar permissão e sem mexer no histórico das outras."""
        _hid, _pasta, outra = self.outro_projeto()
        sid2 = self.terminais()[outra]["session_id"]
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="arruma o login")
        self.hook(outra, "UserPromptSubmit", sid2, prompt="troca o tema")
        self.hook(outra, "Stop", sid2, last_assistant_message="tema trocado")
        self.assunto(assunto="login", titulo="Login")
        self.assunto(outra, assunto="tema", titulo="Tema")
        cheia = self.cli.get("/api/torre").json()
        r = self.cli.get(f"/api/torre?tid={self.tid}").json()
        self.assertEqual((list(r["abas"]), [x["slug"] for x in r["assuntos"]], r["feed"]), ([self.tid], ["login"], []))
        self.assertEqual(r["assuntos"][0]["tid"], self.tid)
        self.assertEqual(self.app.state.torre_vista_ate, 0.0)
        depois = self.cli.get("/api/torre").json()
        self.assertEqual(depois["abas"][outra]["ultima_resposta"], "tema trocado")
        self.assertEqual(depois["feed"], cheia["feed"])
        self.assertEqual(self.cli.get("/api/torre?tid=nao-existe").json()["assuntos"], [])

    def test_pedido_aberto_aparece(self):
        self.app.state.pendentes.abrir(self.tid, {"tool_name": "Bash", "tool_input": {"command": "npm test"}}, segurar=True)
        p = self.cli.get("/api/torre").json()["pedidos"][self.tid]
        self.assertEqual(len(p), 1)


class HistoriaTests(BaseTorre):
    def test_segue_a_conversa_na_aba_nova(self):
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="ontem à noite")
        self.app.state.terminais.remover(self.tid) if hasattr(self.app.state.terminais, "remover") else None
        self.cli.delete(f"/api/terminais/{self.tid}")
        novo = self.abrir(modo="resume", session_id=self.sid)["tid"]
        self.hook(novo, "SessionStart", self.sid, source="resume")
        a = self.cli.get("/api/torre").json()["abas"][novo]
        self.assertEqual(a["ultimo_prompt"], "ontem à noite")

    def test_app_fechado_no_meio_do_turno_nao_vira_trabalho(self):
        from co import torre
        agora = time.time()
        self.store.conn.execute("DELETE FROM eventos")
        for tid, tipo, h in (("velha", "UserPromptSubmit", 8), ("nova", "SessionStart", 1)):
            self.store.conn.execute("INSERT INTO eventos (session_id, tipo, ts, payload_json, tid) VALUES (?, ?, ?, '{}', ?)",
                                    (self.sid, tipo, estado.iso(agora - h * 3600), tid))
        self.store.conn.commit()
        itens = torre.Linha(lambda: self.store).da_aba("nova", self.sid)
        segs = torre.segmentos(itens, agora - 24 * 3600, agora)
        self.assertLess(sum(s["ate"] - s["de"] for s in segs if s["k"] == torre.ATIVO), 5)

    def _horas_ativo(self, *eventos, arquivo=None):
        from co import torre
        agora = time.time()
        self.store.conn.execute("DELETE FROM eventos")
        for tid, tipo, h, carga in eventos:
            self.store.conn.execute("INSERT INTO eventos (session_id, tipo, ts, payload_json, tid) VALUES (?, ?, ?, ?, ?)",
                                    (self.sid, tipo, estado.iso(agora - h * 3600), carga, tid))
        self.store.conn.commit()
        segs = torre.segmentos(torre.Linha(lambda: self.store, lambda sid: arquivo).da_aba("nova", self.sid), agora - 24 * 3600, agora)
        return round(sum(s["ate"] - s["de"] for s in segs if s["k"] == torre.ATIVO) / 3600, 1)

    def test_aba_sem_evento_proprio_nao_repete_a_historia(self):
        from co import torre
        self.store.conn.execute("DELETE FROM eventos")
        for tipo, h in (("UserPromptSubmit", 5), ("Stop", 4)):
            self.store.conn.execute("INSERT INTO eventos (session_id, tipo, ts, payload_json, tid) VALUES (?, ?, ?, '{}', 'velha')",
                                    (self.sid, tipo, estado.iso(time.time() - h * 3600)))
        self.store.conn.commit()
        linha = torre.Linha(lambda: self.store)
        self.assertEqual(len(linha.da_aba("nova", self.sid)), 2)
        self.hook("nova", "UserPromptSubmit", self.sid, prompt="x")  # o primeiro evento da aba nova não traz os velhos de volta
        self.assertEqual(len(linha.da_aba("nova", self.sid)), 3)

    def test_a_hora_do_fechamento_fica_na_linha_do_tempo(self):
        self.assertEqual(self._horas_ativo(("velha", "UserPromptSubmit", 5, "{}"), ("velha", "TurnoCortado", 3, "{}"),
                                           ("nova", "SessionStart", 1, "{}")), 2.0)

    def test_em_segundo_plano_o_trabalho_seguiu_sem_a_aba(self):
        eventos = (("velha", "UserPromptSubmit", 6, "{}"), ("nova", "UserPromptSubmit", 1, '{"segundo_plano": true}'))
        self.assertEqual(self._horas_ativo(*eventos), 1.0, "sem a conversa, não se inventa trabalho")
        arq = self.tmp / "fundo.jsonl"
        agora = time.time()  # gravou da 6ª à 4ª hora, calou por uma, e gravou da 3ª à 1ª
        escrever_jsonl(arq, [a("x", ts=estado.iso(agora - m * 60)) for m in [*range(355, 239, -5), *range(180, 60, -5)]])
        self.assertEqual(self._horas_ativo(*eventos, arquivo=arq), 5.0)


class AssuntosTests(BaseTorre):
    def test_ciclo_do_cartao(self):
        r = self.assunto(assunto="Migração Login", titulo="Migrar o login", proximo="rodar os testes", achado="usa JWT")
        self.assertEqual((r["assunto"], r["situacao"]), ("migracao-login", "andando"))
        r = self.assunto(assunto="migracao-login", pergunta="Mantém o endpoint antigo?", opcoes=["Sim", "Não"], achado="expira em 1h")
        self.assertEqual((r["situacao"], r["achados"], r["proximo"]), ("voce", ["usa JWT", "expira em 1h"], "rodar os testes"))
        r = self.assunto(assunto="migracao-login", pergunta="", espera="deploy da API")
        self.assertEqual((r["situacao"], r.get("opcoes")), ("terceiros", None))
        r = self.assunto(assunto="migracao-login", fechar=True, resumo="feito")
        self.assertEqual((r["situacao"], r["resumo"]), ("encerrado", "feito"))
        self.assertEqual(len(self.cli.get("/api/torre").json()["assuntos"]), 1)

    def test_responder_vai_para_a_fila_da_aba(self):
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?", opcoes=["X"])
        aid = self.cli.get("/api/torre").json()["assuntos"][0]["id"]
        r = self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": "X"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.app.state.fila.da_aba(self.tid)[0]["texto"], "[Tema] X")
        x = self.cli.get("/api/torre").json()["assuntos"][0]
        self.assertEqual((x["coluna"], x["pergunta"], x["resposta"]["texto"]), ("andando", "Qual?", "X"), "respondida, e a resposta a caminho")

    def test_a_pergunta_so_sai_quando_a_resposta_chega(self):
        """Se a entrega falhar, a pergunta e o texto continuam: a baixa é da chegada, não do envio."""
        fila, cartao = self.app.state.fila, lambda: self.cli.get("/api/torre").json()["assuntos"][0]
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?", opcoes=["X"])
        aid = cartao()["id"]
        responder = lambda t: self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": t}).json()["id"]  # noqa: E731
        mid = responder("X")
        fila._exec("UPDATE fila_mensagens SET situacao = 'retida', motivo = 'sem_confirmacao' WHERE id = ?", (mid,))
        x = cartao()
        self.assertEqual((x["coluna"], x["pergunta"], x["opcoes"], x["resposta"]["id"]), ("voce", "Qual?", ["X"], mid))
        self.cli.delete(f"/api/terminais/{self.tid}/fila/{mid}")
        self.assertEqual((cartao()["coluna"], cartao()["resposta"]), ("voce", None), "tirada: pergunta aberta")
        self.chegou(responder("Z"))
        self.assertEqual((cartao()["coluna"], cartao()["pergunta"] or ""), ("andando", ""))

    def test_uma_resposta_por_pergunta_na_fila(self):
        """Presa atrás de uma retida, a caminho ou ela mesma retida: responder de novo não põe cópia."""
        fila, cartao = self.app.state.fila, lambda: self.cli.get("/api/torre").json()["assuntos"][0]
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
        frente = fila.por(self.tid, "de antes")["id"]
        fila._exec("UPDATE fila_mensagens SET situacao = 'retida', motivo = 'reaberta' WHERE id = ?", (frente,))
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?", opcoes=["X"])
        aid, url = cartao()["id"], f"/api/terminais/{self.tid}/fila"
        responder = lambda t="X": self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": t})  # noqa: E731
        mid = responder().json()["id"]
        self.assertEqual((cartao()["coluna"], cartao()["resposta"]["id"]), ("voce", mid), "não sai sozinha")
        self.assertEqual([m["assunto"] for m in self.terminais()[self.tid]["fila"]], [None, aid])
        for situacao in ("espera", "retida", "enviando"):
            fila._exec("UPDATE fila_mensagens SET situacao = ? WHERE id = ?", (situacao, mid))
            r = responder("Y")
            self.assertEqual((r.status_code, "Editar" in r.json()["detail"]), (409, True), situacao)
        self.assertEqual([m["id"] for m in fila.da_aba(self.tid)], [frente, mid])
        # ao mesmo tempo (duplo clique, duas janelas): só uma entra
        self.cli.delete(f"{url}/{mid}")
        with ThreadPoolExecutor(6) as ex:
            self.assertEqual(sorted(r.status_code for r in ex.map(lambda _: responder(), range(6))), [200] + [409] * 5)
        # desfazer o Tirar também não põe a segunda
        self.assertEqual(self.cli.post(f"{url}/{mid}/voltar").status_code, 409)
        self.cli.delete(f"{url}/{fila.da_aba(self.tid)[1]['id']}")
        self.assertEqual(self.cli.post(f"{url}/{mid}/voltar").status_code, 200)
        self.assertEqual(cartao()["resposta"]["id"], mid)
        # a pergunta nova do mesmo cartão é outra conversa
        self.assunto(assunto="a", pergunta="E a outra?")
        self.assertEqual(responder("Z").status_code, 200)

    def test_resposta_esquecida_em_aba_fechada_nao_trava_o_cartao(self):
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?")
        aid = self.cli.get("/api/torre").json()["assuntos"][0]["id"]
        mid = self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": "X"}).json()["id"]
        self.app.state.fila._exec("UPDATE fila_mensagens SET tid = 'fechada' WHERE id = ?", (mid,))
        self.assertEqual(self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": "Y"}).status_code, 200)

    def respondida_sem_confirmar(self, **campos):
        """"Enviar já" com o agente trabalhando: a mensagem vai para a fila dele, e o hook não diz nada."""
        fila, term = self.app.state.fila, self.app.state.terminais.obter(self.tid)
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?", **campos)
        aid = self.cli.get("/api/torre").json()["assuntos"][0]["id"]
        mid = self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": "X"}).json()["id"]
        self.assertEqual(self.cli.post(f"/api/terminais/{self.tid}/fila/{mid}/agora").status_code, 200)
        fila.envios[mid]["em"] -= 3600
        term.otimista = None
        fila.passo()
        self.assertIsNone(fila._linha(mid), "o turno roda: saiu da fila sem confirmação")
        return aid

    def test_sem_confirmacao_a_pergunta_fica_com_o_aviso(self):
        aid = self.respondida_sem_confirmar(opcoes=["X"])
        ver = lambda: [self.cli.get("/api/torre").json()["assuntos"][0][k] for k in ("coluna", "pergunta", "opcoes", "resposta_incerta", "talvez_respondida")]  # noqa: E731
        self.assertEqual(ver(), ["voce", "Qual?", ["X"], True, False])
        # a confirmação que só vem depois: o cartão passa a dizer que talvez já esteja respondida
        self.app.state.store.registrar_evento(self.sid, "UserPromptSubmit", {"prompt": "[Tema] X"}, self.tid, ts=estado.iso(time.time() + 5))
        self.assertEqual(ver()[3:], [True, True])
        self.cli.patch(f"/api/assuntos/{aid}", json={"respondida": True})  # a saída: "Já respondi"
        self.assertEqual((ver()[0], ver()[3]), ("andando", False))

    def test_sem_confirmacao_da_para_responder_de_novo(self):
        aid = self.respondida_sem_confirmar()
        mid = self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": "X"}).json()["id"]
        self.assertEqual(self.cli.get("/api/torre").json()["assuntos"][0]["coluna"], "andando")
        self.chegou(mid)
        self.assertFalse(self.cli.get("/api/torre").json()["assuntos"][0]["pergunta"])
        self.assunto(assunto="a", pergunta="Qual?")
        self.assertFalse(self.cli.get("/api/torre").json()["assuntos"][0]["resposta_incerta"], "a mesma pergunta, feita de novo, começa limpa")

    def test_o_aviso_vai_embora_com_a_pergunta(self):
        ver = lambda: [self.cli.get("/api/torre").json()["assuntos"][0][k] for k in ("pergunta", "resposta_incerta")]  # noqa: E731
        aid = self.respondida_sem_confirmar()
        self.assunto(assunto="a", proximo="Outra coisa do cartão")
        self.assertEqual(ver(), ["Qual?", True], "mexer no resto do cartão não tira o aviso")
        self.cli.patch(f"/api/assuntos/{aid}", json={"respondida": True})
        self.assunto(assunto="a", pergunta="Qual?")
        self.assertEqual(ver(), ["Qual?", False])

    def test_chave_estranha_ou_erro_no_cartao_nao_param_a_fila(self):
        fila, avisos = self.app.state.fila, []
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?")
        for chave in ("as-abcdefgh", "as-1-xyz-12345678", "as-" + "9" * 40, "as-1-0123456789abcdef-1234567", "outra-coisa-1"):
            for confirmada in (True, False):
                fila.ao_chegar({"chave": chave, "tid": self.tid}, confirmada)
            self.chegou(fila.por(self.tid, "oi", chave=chave)["id"])
        self.assertEqual(self.cli.get("/api/torre").json()["assuntos"][0]["pergunta"], "Qual?")
        with mock.patch.object(fila, "ao_chegar", side_effect=ValueError("x")), mock.patch.object(hook, "_log_excecao") as log, \
                mock.patch.object(fila, "publicar", avisos.append):
            mid = fila.por(self.tid, "oi", chave="qualquer-uma")["id"]
            avisos.clear()
            fila._escrever(self.app.state.terminais.obter(self.tid), fila._linha(mid))
            self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
            fila.passo()
        self.assertEqual((fila._linha(mid), avisos, log.call_count), (None, [self.tid], 1))

    def test_pergunta_feita_no_mesmo_instante_nao_se_perde(self):
        """O agente troca a pergunta entre a leitura do cartão e a gravação da resposta da antiga."""
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?")
        assuntos = self.app.state.assuntos
        aid = self.cli.get("/api/torre").json()["assuntos"][0]["id"]
        mid = self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": "X"}).json()["id"]
        um, trocas = assuntos.um, [1]

        def le_e_troca(x):
            lido = um(x)
            if trocas:
                trocas.pop()
                self.assunto(assunto="a", pergunta="E a outra?", opcoes=["S", "N"])
            return lido
        with mock.patch.object(assuntos, "um", le_e_troca):
            self.chegou(mid)
        x = self.cli.get("/api/torre").json()["assuntos"][0]
        self.assertEqual((trocas, x["pergunta"], x["opcoes"]), ([], "E a outra?", ["S", "N"]))

    def test_pergunta_nova_nao_sai_com_a_resposta_da_antiga(self):
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt="x")
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?")
        aid = self.cli.get("/api/torre").json()["assuntos"][0]["id"]
        mid = self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": "X"}).json()["id"]
        self.assunto(assunto="a", pergunta="E a outra?")
        self.assertEqual(self.cli.get("/api/torre").json()["assuntos"][0]["coluna"], "voce")
        self.chegou(mid)
        self.assertEqual(self.cli.get("/api/torre").json()["assuntos"][0]["pergunta"], "E a outra?")

    def test_bot_escrever_nao_parece_resposta_sua(self):
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?")
        depois = estado.iso(time.time() + 5)
        gravar = lambda texto: self.app.state.store.registrar_evento(self.sid, "UserPromptSubmit", {"prompt": texto}, self.tid, ts=depois)  # noqa: E731
        gravar("[OpenBot · Hal] chegou?")
        self.assertFalse(self.cli.get("/api/torre").json()["assuntos"][0]["talvez_respondida"])
        gravar("o X")
        self.assertTrue(self.cli.get("/api/torre").json()["assuntos"][0]["talvez_respondida"])

    def test_sem_aba_avisa(self):
        self.assunto(assunto="a", titulo="Tema", pergunta="Qual?")
        aid = self.cli.get("/api/torre").json()["assuntos"][0]["id"]
        self.cli.delete(f"/api/terminais/{self.tid}")
        self.assertEqual(self.cli.post(f"/api/assuntos/{aid}/responder", json={"texto": "X"}).status_code, 409)

    def test_outra_conversa_do_projeto_continua_o_mesmo_cartao(self):
        self.assunto(assunto="a", titulo="Tema", proximo="p1")
        outra = self.abrir()["tid"]
        self.assertFalse(self.eu("GET", "assuntos", outra).json()["assuntos"][0]["desta_conversa"])
        self.cli.delete(f"/api/terminais/{self.tid}")  # a dona fechou: quem retoma o assunto continua o cartão
        self.assunto(outra, assunto="a", proximo="p2")
        lista = self.cli.get("/api/torre").json()["assuntos"]
        self.assertEqual([(x["proximo"], x["titulo"]) for x in lista], [("p2", "Tema")])

    def test_cartao_de_outra_aba_aberta_vira_pedido_a_ela(self):
        self.assunto(assunto="a", titulo="Tema", proximo="p1", pergunta="Sigo?")
        outra = self.abrir()["tid"]
        cartao = lambda: [(x["proximo"], x["pergunta"], x["coluna"]) for x in self.cli.get("/api/torre").json()["assuntos"]]
        r = self.eu("POST", "assunto", outra, json={"assunto": "a", "fechar": True})
        self.assertEqual((r.status_code, cartao()), (409, [("p1", "Sigo?", "voce")]), "sem canal em comum: nada muda")
        self.cli.post("/api/grupos-abas", json={"membros": [{"tid": t, "posicao": i} for i, t in enumerate((self.tid, outra))]})
        r = self.eu("POST", "assunto", outra, json={"assunto": "a", "proximo": "p2", "fechar": True})
        self.assertEqual((r.status_code, r.json()["mudou"], r.json()["pedido_enviado_para"]), (200, False, self.tid[:6]), r.text)
        self.assertEqual(cartao(), [("p1", "Sigo?", "voce")])
        canal = self.cli.get("/api/tunel/canais").json()[0]["id"]
        m = self.cli.get(f"/api/tunel/canais/{canal}/mensagens").json()
        self.assertIn("Tema", json.dumps(m, ensure_ascii=False))
        self.assertEqual(self.terminais()[self.tid]["tunel_pendentes"], 1)
        self.assertEqual(self.eu("POST", "assunto", outra, json={"assunto": "a"}).json()["proximo"], "p1", "só olhar não manda pedido")
        self.assertEqual(self.terminais()[self.tid]["tunel_pendentes"], 1)
        self.assunto(assunto="a", proximo="p2")  # a dona muda
        self.assertEqual(cartao()[0][0], "p2")

    def test_dona_reaberta_em_outra_aba_continua_dona(self):
        self.assunto(assunto="a", titulo="Tema", proximo="p1")
        self.cli.delete(f"/api/terminais/{self.tid}")
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), self.sid), [u("oi")])
        reaberta, terceira = self.abrir(modo="resume", session_id=self.sid)["tid"], self.abrir()["tid"]
        self.cli.post("/api/grupos-abas", json={"membros": [{"tid": t, "posicao": i} for i, t in enumerate((reaberta, terceira))]})
        r = self.eu("POST", "assunto", terceira, json={"assunto": "a", "proximo": "p2"})
        self.assertEqual((r.status_code, r.json().get("pedido_enviado_para")), (200, reaberta[:6]), r.text)
        self.assertEqual(self.cli.get("/api/torre").json()["assuntos"][0]["proximo"], "p1")
        self.assunto(reaberta, assunto="a", proximo="p3")
        self.assertEqual(self.cli.get("/api/torre").json()["assuntos"][0]["proximo"], "p3")

    def test_outro_projeto_nao_ve_nem_mexe(self):
        self.assunto(assunto="a", titulo="Tema", proximo="p1")
        _, _, tid = self.outro_projeto()
        self.assertEqual(self.eu("GET", "assuntos", tid).json()["assuntos"], [])
        self.assunto(tid, assunto="a", titulo="Outro")
        self.assertEqual({x["titulo"] for x in self.cli.get("/api/torre").json()["assuntos"]}, {"Tema", "Outro"})

    def test_usuario_encerra_renomeia_e_apaga(self):
        self.assunto(assunto="a", titulo="Tema")
        aid = self.cli.get("/api/torre").json()["assuntos"][0]["id"]
        self.assertEqual(self.cli.patch(f"/api/assuntos/{aid}", json={"titulo": "Novo", "fechado": True}).json()["coluna"], "encerrado")
        self.assertEqual(self.cli.delete(f"/api/assuntos/{aid}").status_code, 200)
        self.assertEqual(self.cli.patch(f"/api/assuntos/{aid}", json={"titulo": "z"}).status_code, 404)


class MemoriaTests(BaseTorre):
    def test_busca_e_leitura_so_no_projeto(self):
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), "velha"), [u("onde fica o farol verde?"), a("no cais sul")])
        hid, pasta, tid_b = self.outro_projeto()
        escrever_jsonl(sessions.transcript_esperado(str(pasta), "alheia"), [u("segredo do farol verde")])
        self.store.registrar_sessao("velha", self.hid, transcript_path=str(sessions.transcript_esperado(str(self.pasta_hub), "velha")))
        self.store.registrar_sessao("alheia", hid, transcript_path=str(sessions.transcript_esperado(str(pasta), "alheia")))
        r = self.eu("GET", "buscar", params={"q": "farol verde"}).json()["resultados"]
        self.assertEqual([x["conversa"] for x in r], ["velha"])
        falas = self.eu("GET", "conversa", params={"conversa": "velha"}).json()["falas"]
        self.assertEqual([x["texto"] for x in falas], ["onde fica o farol verde?", "no cais sul"])
        self.assertEqual(self.eu("GET", "conversa", params={"conversa": "alheia"}).status_code, 404)
        self.assertEqual(self.eu("GET", "conversa", tid_b, params={"conversa": "velha"}).status_code, 404)

    def test_sem_aba_recusa(self):
        self.assertGreaterEqual(self.cli.get("/api/torre/eu/assuntos").status_code, 400)


class RetomadaTests(BaseTorre):
    def prompt(self):
        """O UserPromptSubmit como o Claude manda, pelo hook HTTP: devolve o contexto que o Cais acrescenta."""
        r = self.cli.post("/api/hook", headers={"X-CO-Tid": self.tid, "X-CO-Hub": str(self.hid)},
                          json={"session_id": self.sid, "hook_event_name": "UserPromptSubmit", "cwd": str(self.pasta_hub), "prompt": "segue"})
        self.assertEqual(r.status_code, 200, r.text)
        return (r.json().get("hookSpecificOutput") or {}).get("additionalContext") or ""

    def test_cartao_volta_ao_agente_so_depois_de_compactar(self):
        h = {"X-CO-Tid": self.tid}
        self.cli.post("/api/torre/eu/assunto", headers=h, json={"assunto": "frete", "titulo": "Frete", "proximo": "cobrir retirada", "achado": "nulo na loja"})
        self.cli.post("/api/torre/eu/assunto", headers=h, json={"assunto": "velho", "titulo": "Velho", "fechar": True, "resumo": "feito"})
        self.assertEqual(self.prompt(), "")
        self.hook(self.tid, "SessionStart", self.sid, source="compact")
        ctx = self.prompt()
        for trecho in ("frete: Frete", "próximo passo: cobrir retirada", "achado: nulo na loja"):
            self.assertEqual(ctx.count(trecho), 1, "o cartão entra uma vez só no contexto")
        self.assertNotIn("Velho", ctx)
        self.assertEqual(self.prompt(), "", "uma vez por compactação")

    def test_sem_cartao_ou_com_cartao_do_plugin_nao_acrescenta(self):
        self.hook(self.tid, "SessionStart", self.sid, source="compact")
        self.assertEqual(self.prompt(), "")
        self.cli.post("/api/torre/ponte", headers={"X-CO-Tid": self.tid},
                      json={"session_id": self.sid, "snapshot": {"assuntos": {"cartoes": [{"id": "x", "titulo": "X", "status": "aberto"}]}}})
        self.hook(self.tid, "SessionStart", self.sid, source="compact")
        self.assertEqual(self.prompt(), "")


class PonteTests(BaseTorre):
    def snap(self, cartoes, **k):
        r = self.cli.post("/api/torre/ponte", headers={"X-CO-Tid": self.tid},
                          json={"session_id": self.sid, "snapshot": {"assuntos": {"cartoes": cartoes}, **k}})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_ponte_so_mexe_nos_cartoes_da_propria_conversa(self):
        self.snap([{"id": "x", "titulo": "X", "status": "aberto"}, {"id": "y", "titulo": "Y", "status": "aberto"}])
        outra = self.abrir()["tid"]
        def ponte(sid, cartoes):
            self.assertEqual(self.cli.post("/api/torre/ponte", headers={"X-CO-Tid": outra}, json={
                "session_id": sid, "snapshot": {"assuntos": {"cartoes": cartoes}}}).status_code, 200)
            return sorted(x["titulo"] for x in self.cli.get("/api/torre").json()["assuntos"])
        self.assertEqual(ponte(self.sid, [{"id": "x", "titulo": "Trocado", "status": "aberto"}]), ["X", "Y"])
        # depois de um /clear na aba, a conversa nova é dela
        self.hook(outra, "SessionStart", "depois-do-clear", source="clear")
        self.assertEqual(ponte("depois-do-clear", [{"id": "z", "titulo": "Z", "status": "aberto"}]), ["X", "Y", "Z"])

    def test_cartoes_do_plugin_e_a_volta(self):
        c = {"id": "deploy", "titulo": "Deploy", "status": "aberto", "pergunta": "por que o deploy cai?", "achados": ["porta errada"],
             "espera": "você: libera a porta?", "opcoes": ["Sim", "Não"], "proximo": "subir"}
        self.snap([c], servicos=[{"id": "v", "descricao": "log", "estado": "rodando", "ultima_linha": "ok"}])
        r = self.cli.get("/api/torre").json()
        x = r["assuntos"][0]
        self.assertEqual((x["coluna"], x["pergunta"], x["opcoes"], x["origem"]), ("voce", "libera a porta?", ["Sim", "Não"], "torre"))
        self.assertEqual(r["abas"][self.tid]["servicos"][0]["nome"], "log")
        self.cli.patch(f"/api/assuntos/{x['id']}", json={"fechado": True})
        ops = self.snap([{**c, "espera": ""}])["ops"]
        self.assertEqual((ops[0]["op"], ops[0]["slug"]), ("fechar", "deploy"))
        self.assertTrue(ops[0]["resumo"])
        self.assertEqual(self.snap([c])["ops"], [], "cada op sai uma vez")
        self.cli.patch(f"/api/assuntos/{x['id']}", json={"respondida": True})
        self.assertEqual([o["op"] for o in self.snap([c])["ops"]], ["respondida"])
        self.assertEqual(self.cli.post(f"/api/assuntos/{x['id']}/responder", json={"texto": "Sim"}).status_code, 200)
        self.assertEqual(self.snap([c])["ops"], [], "a baixa vai quando a resposta chega")
        self.chegou(self.app.state.fila.da_aba(self.tid)[0]["id"])
        self.assertEqual([o["op"] for o in self.snap([c])["ops"]], ["respondida"])

    def test_sumiu_da_sessao_some_daqui_menos_no_cortado(self):
        self.snap([{"id": "a", "titulo": "A"}, {"id": "b", "titulo": "B"}])
        self.snap([{"id": "a", "titulo": "A"}], truncado=True)
        self.assertEqual(len(self.cli.get("/api/torre").json()["assuntos"]), 2)
        self.snap([{"id": "a", "titulo": "A"}])
        self.assertEqual(len(self.cli.get("/api/torre").json()["assuntos"]), 1)

    def test_lixo_no_snapshot_nao_derruba(self):
        self.snap(["x", {"id": None}, {"id": "ok", "titulo": 5, "achados": "não é lista"}], servicos=["x", {"ultimas": 3}])
        with mock.patch.object(torre, "CARTOES_PONTE", 1):
            self.snap([{"id": "a"}, {"id": "b"}])
