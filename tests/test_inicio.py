"""Conversas recentes de todos os Projetos (GET /api/recentes), a lista do Início."""

from __future__ import annotations

import os
import time
from unittest import mock

from tests.fakes import TesteApi, a, escrever_jsonl, u

from co import estado, sessions


class RecentesTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.outra = self.pasta_hub.parent / "outro-projeto"
        self.outra.mkdir()
        self.hub2 = self.cli.post("/api/hubs", json={"nome": "Outro", "pasta": str(self.outra)}).json()["id"]

    def conversa(self, pasta, sid, horas, pedido="arruma a fila"):
        """Conversa cuja última linha foi há `horas`; o arquivo é regravado agora (como num backup)."""
        linhas = [{**x, "timestamp": estado.iso(time.time() - horas * 3600)} for x in (u(pedido), a("feito"))]
        escrever_jsonl(sessions.transcript_esperado(str(pasta), sid), linhas)

    def recentes(self, **q):
        r = self.cli.get("/api/recentes", params=q)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_junta_os_projetos_pela_hora_da_ultima_linha(self):
        s1, s2, s3 = ("%08d-0000-4000-8000-000000000000" % n for n in (1, 2, 3))
        self.conversa(self.pasta_hub, s1, 50)
        self.conversa(self.outra, s2, 2, "publica o site")
        self.conversa(self.pasta_hub, s3, 9)
        self.abrir("resume", s1)  # reabrir hoje não faz dela a mais recente
        r = self.recentes()
        self.assertEqual([(x["session_id"], x["hub_nome"]) for x in r], [(s2, "Outro"), (s3, r[1]["hub_nome"]), (s1, r[1]["hub_nome"])])
        self.assertEqual(r[0]["ultimo_prompt"], "publica o site")
        self.assertEqual([x["session_id"] for x in self.recentes(limite=1)], [s2])

    def test_linha_interna_nao_e_atividade(self):
        """Ao reabrir, o Claude grava linhas internas com a hora de agora: a conversa continua parada há dias."""
        s1 = "00000001-0000-4000-8000-000000000000"
        self.conversa(self.pasta_hub, s1, 50)
        alvo = sessions.transcript_esperado(str(self.pasta_hub), s1)
        fala = self.recentes()[0]["quando"]
        escrever_jsonl(alvo, [{"type": "frame-link", "timestamp": estado.iso(time.time())},
                              {**u("Continue from where you left off."), "isMeta": True, "timestamp": estado.iso(time.time())}], anexar=True)
        self.assertEqual(self.recentes()[0]["quando"], fala)
        tid = self.abrir("resume", s1)["tid"]
        aba = self.terminais()[tid]
        self.assertEqual((aba["estado"], aba["parado_desde"]), ("ocioso", fala))
        self.assertEqual(self.cli.get(f"/api/hubs/{self.hid}/sessoes").json()[0]["ultimo_evento_em"], fala)

    def test_diz_como_a_conversa_terminou(self):
        s1, s2 = ("%08d-0000-4000-8000-000000000000" % n for n in (1, 2))
        self.conversa(self.pasta_hub, s1, 1)
        linhas = [{**x, "timestamp": estado.iso(time.time() - 7200)} for x in (u("publica"), a("feito"), u("agora traduz"))]
        escrever_jsonl(sessions.transcript_esperado(str(self.outra), s2), linhas)  # parou no pedido: não há desfecho
        self.assertEqual([(x["session_id"], x["resposta"], x["parou"]) for x in self.recentes()], [(s1, "feito", False), (s2, None, True)])

    def test_pergunta_no_fim_da_resposta_espera_voce(self):
        s1, s2 = ("%08d-0000-4000-8000-000000000000" % n for n in (1, 2))
        for sid, horas in ((s1, 1), (s2, 30)):
            linhas = [{**x, "timestamp": estado.iso(time.time() - horas * 3600)} for x in (u("limpa os testes"), a("Achei seis.\n\nMando para a Lixeira?"))]
            escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), sid), linhas)
        t1, t2 = self.abrir("resume", s1)["tid"], self.abrir("resume", s2)["tid"]
        abas = self.terminais()
        self.assertEqual(abas[t1]["pergunta"]["texto"], "Mando para a Lixeira?")
        self.assertIsNone(abas[t2]["pergunta"], "de ontem para trás já não pede ninguém")
        self.hook(t1, "UserPromptSubmit", s1, prompt="pode")
        self.assertIsNone(self.terminais()[t1]["pergunta"])

    def test_sem_pedido_arquivada_ou_pasta_que_sumiu(self):
        s1, s2 = ("%08d-0000-4000-8000-000000000000" % n for n in (1, 2))
        self.conversa(self.pasta_hub, s1, 1)
        escrever_jsonl(sessions.transcript_esperado(str(self.outra), s2), [{"type": "system", "timestamp": estado.iso(time.time())}])
        self.assertEqual([x["session_id"] for x in self.recentes()], [s1])
        self.cli.put(f"/api/sessoes/{s1}", json={"hub_id": self.hid, "arquivada": True})
        os.rmdir(self.outra)
        self.assertEqual(self.recentes(), [])

    def test_nao_le_todas_as_conversas(self):
        for n in range(30):
            sid = "%08d-0000-4000-8000-000000000000" % n
            self.conversa(self.outra, sid, n + 1)
            alvo = sessions.transcript_esperado(str(self.outra), sid)
            os.utime(alvo, (time.time() - (n + 1) * 3600,) * 2)
        with mock.patch.object(sessions, "sessao_externa", wraps=sessions.sessao_externa) as ler:
            self.assertEqual(len(self.recentes(limite=5)), 5)
        self.assertLessEqual(ler.call_count, 7)
