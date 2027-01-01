"""Distribuir tarefas (co/distribuir.py): cada linha da lista vai uma única vez, para a conversa escolhida."""

from __future__ import annotations

import time
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from tests.fakes import TesteApi

from co import chaves, clis
from co import fila as fila_mod


class BaseDistribuir(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        p = mock.patch.object(fila_mod, "ESTAVEL_S", 0.0)
        p.start()
        self.addCleanup(p.stop)
        self.app.state.tunel_atraso_enter = 0
        self.a, self.b = self.nova(), self.nova()
        self.n = 0

    def nova(self) -> str:
        tid = self.abrir()["tid"]
        self.hook(tid, "SessionStart", self.sid(tid), source="startup")
        return tid

    def term(self, tid):
        return self.app.state.terminais.obter(tid)

    def sid(self, tid):
        return self.term(tid).lancamento.session_id

    def linha(self, tid, texto, **extra):
        self.n += 1
        return {"chave": f"chave-{self.n:04d}", "tid": tid, "session_id": self.sid(tid), "texto": texto, **extra}

    def mandar(self, *linhas, hub=None):
        r = self.cli.post("/api/distribuir", json={"hub_id": hub or self.hid, "linhas": list(linhas)})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["linhas"]

    def situacao(self, *linhas):
        r = self.cli.post("/api/distribuir/situacao", json={"chaves": [x["chave"] for x in linhas]})
        return [(x["situacao"], x["motivo"]) for x in r.json()["linhas"]]

    def colados(self, tid):
        return [x for x in self.term(tid).proc.escrito if x.startswith("\x1b[200~")]

    def prompt(self, tid, texto="x"):
        self.hook(tid, "UserPromptSubmit", self.sid(tid), prompt=texto)

    def passo(self):
        self.app.state.fila.passo()


class EntregaTests(BaseDistribuir):
    def test_cada_aba_recebe_so_a_sua_parte(self):
        a, b = self.linha(self.a, "Parte A\n\nnão publicar nada"), self.linha(self.b, "Parte B\n\nnão publicar nada")
        self.assertEqual([x["situacao"] for x in self.mandar(a, b)], ["fila", "fila"])
        self.passo()
        self.passo()
        self.assertEqual(self.colados(self.a), ["\x1b[200~Parte A\r\rnão publicar nada\x1b[201~"])
        self.assertEqual(self.colados(self.b), ["\x1b[200~Parte B\r\rnão publicar nada\x1b[201~"])
        self.assertEqual(self.situacao(a, b), [("enviando", None)] * 2)
        self.prompt(self.a)
        self.passo()
        self.assertEqual(self.situacao(a, b), [("entregue", None), ("enviando", None)])

    def test_repetir_manda_so_a_que_falhou_uma_unica_vez(self):
        a, b = self.linha(self.a, "Parte A"), self.linha(self.b, "Parte B")
        with mock.patch.object(fila_mod, "MAX_POR_ABA", 1):
            self.app.state.fila.por(self.b, "já esperava")
            r = self.mandar(a, b)
        self.assertEqual([(x["situacao"], x["motivo"]) for x in r], [("fila", None), ("falhou", "cheia")])
        self.cli.delete(f"/api/terminais/{self.b}/fila/{self.app.state.fila.da_aba(self.b)[0]['id']}")
        for _ in range(3):  # repetir várias vezes, e por engano também a que já foi
            self.mandar(b)
            self.mandar(a, b)
            self.passo()
        for t in (self.a, self.b):
            self.prompt(t)
        self.passo()
        self.mandar(a, b)
        self.passo()
        self.assertEqual((len(self.colados(self.a)), len(self.colados(self.b))), (1, 1))
        self.assertEqual(self.situacao(a, b), [("entregue", None)] * 2)

    def test_ocupada_espera_na_fila_com_o_motivo(self):
        self.prompt(self.a, "trabalhando")
        a = self.linha(self.a, "depois")
        self.assertEqual([(x["situacao"], x["motivo"]) for x in self.mandar(a)], [("fila", "ocupada")])
        self.passo()
        self.assertEqual(self.colados(self.a), [])

    def test_sem_confirmacao_pede_para_conferir_e_nao_repete(self):
        a = self.linha(self.a, "incerta")
        self.mandar(a)
        self.passo()
        mid = self.app.state.fila.da_aba(self.a)[0]["id"]
        self.app.state.fila.envios[mid].update(em=time.time() - fila_mod.CONFIRMAR_S - 1, reenter=True)
        self.term(self.a).otimista = None
        self.passo()
        self.assertEqual(self.situacao(a), [("conferir", "sem_confirmacao")])
        self.mandar(a)
        outra = self.linha(self.b, "incerta", anterior=a["chave"])
        r = self.mandar(outra)[0]  # trocar o destino de uma incerta também não entrega
        self.assertEqual((r["situacao"], r["vale"]), ("conferir", a["chave"]))
        self.passo()
        self.assertEqual((len(self.colados(self.a)), self.colados(self.b)), (1, []))

    def test_aba_fechada_no_meio_do_envio_e_incerta(self):
        a = self.linha(self.a, "x")
        self.mandar(a)
        self.passo()
        self.cli.delete(f"/api/terminais/{self.a}")
        self.assertEqual(self.situacao(a), [("conferir", "sem_confirmacao")])

    def test_cancelar_so_o_que_ainda_espera(self):
        self.prompt(self.a, "trabalhando")
        a, b = self.linha(self.a, "x"), self.linha(self.b, "y")
        self.mandar(a, b)
        self.passo()
        r = [self.cli.delete(f"/api/distribuir/{x['chave']}").json() for x in (a, b)]
        self.assertEqual([(x["situacao"], x["motivo"]) for x in r], [("sem_destino", "removida"), ("enviando", None)])
        self.assertEqual(self.app.state.fila.da_aba(self.a), [])


class DestinoTests(BaseDistribuir):
    def test_aba_fechada_ou_de_outro_projeto(self):
        a, b = self.linha(self.a, "x"), self.linha(self.b, "y")
        self.cli.delete(f"/api/terminais/{self.a}")
        outra = self.tmp / "outro"
        outra.mkdir()
        hub = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(outra)}).json()["id"]
        self.assertEqual([(x["situacao"], x["motivo"]) for x in self.mandar(a)], [("sem_destino", "fechada")])
        self.assertEqual([(x["situacao"], x["motivo"]) for x in self.mandar(b, hub=hub)], [("sem_destino", "outro_projeto")])
        self.passo()
        self.assertEqual(self.colados(self.b), [])

    def test_outra_conversa_na_hora_do_envio(self):
        a = self.linha(self.a, "x")
        self.hook(self.a, "SessionStart", "conversa-nova", source="clear")
        self.assertEqual([(x["situacao"], x["motivo"]) for x in self.mandar(a)], [("sem_destino", "outra_conversa")])
        self.assertEqual(self.app.state.fila.da_aba(self.a), [])

    def test_outra_conversa_entre_a_conferencia_e_a_gravacao(self):
        a, fila = self.linha(self.a, "x"), self.app.state.fila
        conferida, por = a["session_id"], fila.por

        def troca_antes(*args, **kw):
            self.hook(self.a, "SessionStart", "conversa-nova", source="clear")
            fila.bloqueio(self.term(self.a))  # a janela lê o estado das abas o tempo todo: é aí que a aba assume a conversa nova
            self.assertEqual(self.sid(self.a), "conversa-nova")
            return por(*args, **kw)

        with mock.patch.object(fila, "por", troca_antes):
            self.mandar(a)
        self.assertEqual(self.sid(self.a), "conversa-nova")
        linha = self.app.state.store._one("SELECT session_id, presa FROM fila_mensagens WHERE chave = ?", (a["chave"],))
        self.assertEqual((linha["session_id"], linha["presa"]), (conferida, 1))
        self.passo()
        self.passo()
        self.assertEqual(self.situacao(a), [("sem_destino", "outra_conversa")])
        self.assertEqual(self.colados(self.a), [])

    def test_outra_conversa_enquanto_espera_na_fila(self):
        self.prompt(self.a, "trabalhando")
        a = self.linha(self.a, "x")
        self.mandar(a)
        self.hook(self.a, "SessionStart", "conversa-nova", source="clear")
        self.passo()
        self.assertEqual(self.situacao(a), [("sem_destino", "outra_conversa")])
        self.assertEqual(self.colados(self.a), [])
        mid = self.app.state.fila.da_aba(self.a)[0]["id"]
        self.assertEqual(self.cli.post(f"/api/terminais/{self.a}/fila/{mid}/agora").status_code, 409)
        nova = self.linha(self.b, "x", anterior=a["chave"])  # a pessoa escolheu outra aba: a antiga sai da fila
        self.assertEqual(self.mandar(nova)[0]["situacao"], "fila")
        self.assertEqual(self.app.state.fila.da_aba(self.a), [])
        self.passo()
        self.assertEqual((self.colados(self.a), len(self.colados(self.b))), ([], 1))

    def test_soltar_na_aba_vale_para_a_conversa_de_agora(self):
        self.prompt(self.a, "trabalhando")
        a = self.linha(self.a, "x")
        self.mandar(a)
        self.hook(self.a, "SessionStart", "conversa-nova", source="clear")
        self.passo()
        self.cli.post(f"/api/terminais/{self.a}/fila/soltar")
        self.passo()
        self.assertEqual(len(self.colados(self.a)), 1)

    def test_titulo_nao_decide_o_destino(self):
        for t in (self.a, self.b):
            self.term(t).titulo = "mesmo nome"
        self.mandar(self.linha(self.b, "só na B"))
        self.passo()
        self.assertEqual((self.colados(self.a), len(self.colados(self.b))), ([], 1))

    def test_linha_nunca_vira_comando(self):
        for texto in ("/clear", "!dir", "#nota", "  /compact"):
            self.assertEqual([(x["situacao"], x["motivo"]) for x in self.mandar(self.linha(self.a, texto))], [("falhou", "comando")], texto)
        self.assertEqual([x["motivo"] for x in self.mandar(self.linha(self.a, " \n "))], ["vazia"])
        self.assertEqual(self.app.state.fila.da_aba(self.a), [])

    def test_agente_que_nao_confirma_ou_ja_saiu(self):
        codex = self.term(self.a)
        self.app.state.perfis[self.a] = clis.obter("codex", self.store)
        codex.lancamento.cli = "codex"
        self.assertEqual([x["motivo"] for x in self.mandar(self.linha(self.a, "x"))], ["agente"])
        self.hook(self.b, "SessionEnd", self.sid(self.b), reason="exit")
        with mock.patch.object(type(self.term(self.b)), "estado_claude", return_value={"ativo": False, "saida": None}):
            self.assertEqual([x["motivo"] for x in self.mandar(self.linha(self.b, "x"))], ["parada"])

    def test_desconhecida_e_limite_de_linhas(self):
        self.assertEqual(self.situacao({"chave": "nunca-vista"}), [("desconhecida", None)])
        muitas = [self.linha(self.a, "x") for _ in range(51)]
        self.assertEqual(self.cli.post("/api/distribuir", json={"hub_id": self.hid, "linhas": muitas}).status_code, 422)

    def test_so_a_janela_do_cais(self):
        """A chave que vai no ambiente de uma aba não distribui nada: um agente não manda tarefa para outra aba por aqui."""
        corpo = {"hub_id": self.hid, "linhas": [self.linha(self.b, "x")]}
        fora = TestClient(self.app)
        da_aba = chaves.da_aba(self.app.state.token, self.a)
        for cab in ({}, {"X-CO-Token": da_aba}, {"X-Cais-Membro": "qualquer"}):
            for metodo, rota, c in (("POST", "/api/distribuir", corpo), ("POST", "/api/distribuir/situacao", {"chaves": []}),
                                    ("POST", "/api/distribuir/inserir", {"hub_id": self.hid, "tid": self.b, "texto": "x"}),
                                    ("DELETE", "/api/distribuir/chave-0001", None)):
                self.assertEqual(fora.request(metodo, rota, json=c, headers=cab).status_code, 401, (rota, cab.keys()))
        self.assertEqual(self.app.state.fila.da_aba(self.b), [])


class ChaveDaFilaTests(BaseDistribuir):
    def test_mesma_chave_na_fila_nao_duplica(self):
        """O envio para várias abas (static/compositor.js) repete com a mesma chave quando não soube da resposta."""
        corpo = {"texto": "oi", "chave": "envio-0001"}
        r = [self.cli.post(f"/api/terminais/{self.a}/fila", json=corpo).json() for _ in range(2)]
        self.assertEqual(r[0]["id"], r[1]["id"])
        self.passo()
        self.prompt(self.a, "oi")
        self.passo()
        self.assertTrue(self.cli.post(f"/api/terminais/{self.a}/fila", json=corpo).json()["repetida"])
        self.assertEqual(self.app.state.fila.da_aba(self.a), [])
        self.assertEqual(self.cli.post(f"/api/terminais/{self.a}/fila", json={"texto": "oi", "chave": "a b"}).status_code, 422)


class InserirTests(BaseDistribuir):
    """Agente sem confirmação de entrega: texto na caixa, nunca o Enter."""

    def setUp(self) -> None:
        super().setUp()
        caps = clis.Capacidades(hooks=clis.HOOKS_TURNO, colar_sem_enviar=True)
        self.app.state.perfis[self.a] = mock.Mock(caps=caps, id="codex", nome="Codex CLI")
        self.app.state.perfis[self.a].caps = caps
        self.term(self.a).cauda_buffer = lambda n=400: self.tela
        self.tela = "\x1b[?2004h› Escreva aqui"

    def inserir(self, texto="uma\nduas", tid=None, hub=None):
        return self.cli.post("/api/distribuir/inserir", json={"hub_id": hub or self.hid, "tid": tid or self.a, "texto": texto}).json()

    def test_cola_sem_enter_e_marca_rascunho(self):
        self.assertEqual(self.inserir(), {"ok": True, "motivo": None})
        self.assertEqual(self.term(self.a).proc.escrito, ["\x1b[200~uma\rduas\x1b[201~"])
        self.assertEqual(self.inserir()["motivo"], "rascunho", "não escreve por cima do que já está lá")

    def test_recusas(self):
        self.assertEqual(self.inserir(tid=self.b)["motivo"], "agente")
        self.assertEqual(self.inserir(hub=999)["motivo"], "outro_projeto")
        self.assertEqual(self.inserir(tid="nada")["motivo"], "fechada")
        self.assertEqual(self.inserir(texto=" ")["motivo"], "vazia")
        self.tela = "Update available › 1. Update now 2. Skip enter continue · esc skip"
        self.assertEqual(self.inserir()["motivo"], "menu")
        self.store.conn.execute("DELETE FROM eventos WHERE tid = ?", (self.a,))
        self.store.conn.commit()
        self.tela = "abrindo"
        self.assertEqual(self.inserir()["motivo"], "abrindo")
        self.tela = "\x1b[?2004h› Escreva aqui"
        self.term(self.a).ultima_digitacao = time.time()
        self.assertEqual(self.inserir()["motivo"], "digitando")
        self.assertEqual(self.term(self.a).proc.escrito, [])

    def test_so_onde_foi_comprovado(self):
        com = {p.id for p in clis.perfis() if p.caps.colar_sem_enviar}
        self.assertLessEqual(com, {"codex"})


if __name__ == "__main__":
    unittest.main()
