"""Conversa em segundo plano (co/segundo_plano.py): reabrir com `claude attach` e estado sem os hooks dela."""

from __future__ import annotations

import base64
import json
import os
import time
from unittest import mock

from tests.fakes import TesteApi, a, escrever_jsonl, u

from co import estado, pty_bridge, segundo_plano, sessions

SID = "11111111-2222-4333-8444-555555555555"


class SegundoPlanoTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        p = mock.patch.object(segundo_plano.Vigia, "acordar")  # as voltas são dadas à mão
        self.acordar = p.start()
        self.addCleanup(p.stop)
        self.pasta = segundo_plano.pasta_sessoes()
        self.pasta.mkdir(parents=True, exist_ok=True)
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), SID), [u("arruma o cais"), a("feito")])

    def situacao(self, status, desde=None, pid=None, kind="bg", job="11111111", **extra):
        arq = self.pasta / "4242.json"
        arq.write_text(json.dumps({"pid": pid or os.getpid(), "sessionId": SID, "kind": kind, "jobId": job, "status": status,
                                   "statusUpdatedAt": int((desde or time.time()) * 1000), **extra}), encoding="utf-8")

    def linha(self, tid):
        argv = self.app.state.terminais.obter(tid).lancamento.argv
        return base64.b64decode(argv[-1]).decode("utf-16-le")

    def passo(self):
        return self.app.state.segundo_plano.passo()

    def estado(self, tid):
        return self.terminais()[tid]["estado"]

    def test_o_pedido_mostrado_e_o_da_conversa(self):
        """O vigia vê "ocupado" antes de a conversa gravar o pedido novo: a tela não pode ficar com o anterior."""
        self.situacao("idle")
        tid = self.abrir("resume", SID)["tid"]
        self.passo()
        self.situacao("busy")
        self.passo()
        arq = sessions.transcript_esperado(str(self.pasta_hub), SID)
        escrever_jsonl(arq, [{**u("[OpenBot · Hepha] nova rodada"), "timestamp": estado.iso(time.time())}], anexar=True)
        self.assertEqual(self.cli.get("/api/torre").json()["abas"][tid]["ultimo_prompt"], "[OpenBot · Hepha] nova rodada")
        self.assertEqual(self.cli.get(f"/api/terminais/{tid}/bordo").json()["agora"]["ultimo_prompt"], "[OpenBot · Hepha] nova rodada")
        escrever_jsonl(arq, [{**a("Feito. Publico?"), "timestamp": estado.iso(time.time())}], anexar=True)
        self.situacao("idle", desde=time.time() + 1)
        self.passo()
        self.assertEqual(self.cli.get("/api/torre").json()["abas"][tid]["ultima_resposta"], "Feito. Publico?")
        self.assertEqual(self.terminais()[tid]["pergunta"]["texto"], "Feito. Publico?")

    def test_reabre_com_attach_so_se_estiver_rodando_ao_fundo(self):
        self.situacao("idle")
        linha = self.linha(self.abrir("resume", SID)["tid"])
        self.assertIn("attach '11111111'", linha)
        self.assertNotIn("--resume", linha)
        self.acordar.assert_called()
        for caso in ({"kind": "interactive"}, {"pid": 999999}, {"job": "x; calc"}, {"job": None}):
            self.situacao("idle", **caso)
            linha = self.linha(self.abrir("resume", SID)["tid"])
            self.assertIn("--resume", linha, caso)
            self.assertNotIn("attach", linha, caso)
        self.situacao("busy")
        self.assertIn("--fork-session", self.linha(self.abrir("fork", SID)["tid"]))  # bifurcar continua valendo

    def test_estado_acompanha_o_arquivo(self):
        self.situacao("idle", desde=time.time() - 60)
        tid = self.abrir("resume", SID)["tid"]
        self.assertEqual(self.passo(), 1)
        self.assertEqual(self.estado(tid), "ocioso")  # já estava parada: não é um "terminou" novo
        self.situacao("busy")
        self.passo()
        self.assertEqual(self.estado(tid), "trabalhando")
        ev = self.app.state.store.ultimo_evento_do_tipo(tid, "UserPromptSubmit")
        self.assertEqual(ev["payload"]["prompt"], "arruma o cais")
        self.passo()  # nada mudou: nada novo
        self.assertEqual(self.app.state.store.ultimo_evento_id(tid), ev["id"])
        self.situacao("waiting", waitingFor="permission prompt")
        self.passo()
        self.assertEqual(self.estado(tid), "aguardando_permissao")
        self.situacao("idle", desde=time.time() + 1)
        self.passo()
        self.assertEqual(self.estado(tid), "concluido")

    def test_reaberta_no_meio_do_turno_conta_desde_o_comeco(self):
        inicio = time.time() - 720
        self.situacao("busy", desde=inicio)
        tid = self.abrir("resume", SID)["tid"]
        self.passo()
        r = self.terminais()[tid]
        self.assertEqual(r["estado"], "trabalhando")
        self.assertLess(abs(estado._ts(r["estado_desde"]) - inicio), 2)
        aba = self.cli.get("/api/torre").json()["abas"][tid]
        self.assertEqual((aba["pedidos_em"], round(aba["trabalhou_s"] / 60)), ([], 12), "reabrir não é um pedido novo")

    def test_hook_que_chegou_nao_e_contado_de_novo(self):
        self.situacao("idle")
        tid = self.abrir("resume", SID)["tid"]
        self.passo()
        self.hook(tid, "UserPromptSubmit", SID, prompt="oi")
        antes = self.app.state.store.ultimo_evento_id(tid)
        self.situacao("busy")
        self.passo()
        self.assertEqual(self.app.state.store.ultimo_evento_id(tid), antes)

    def test_sessao_que_terminou_ou_arquivo_quebrado_nao_derruba(self):
        self.situacao("busy")
        tid = self.abrir("resume", SID)["tid"]
        (self.pasta / "4242.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.passo(), 1)
        (self.pasta / "4242.json").unlink()
        self.passo()
        self.assertEqual(self.estado(tid), "ocioso")
        self.app.state.terminais.fechar(tid)
        self.assertEqual(self.passo(), 0)


class CortadoTests(TesteApi):
    """A aba reaberta cujo último pedido não terminou diz "Parou no meio" em vez de parecer livre."""

    def setUp(self) -> None:
        super().setUp()
        p = mock.patch.object(pty_bridge, "ESPERA_SAIDA_CLAUDE", 0.0)
        p.start()
        self.addCleanup(p.stop)

    def reabrir(self, linhas, fim=False):
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), SID), linhas)
        velha = self.abrir("resume", SID)["tid"]
        self.hook(velha, "UserPromptSubmit", SID, prompt="migra o banco")
        if fim:
            self.hook(velha, "Stop", SID, last_assistant_message="feito")
        self.app.state.terminais.fechar(velha)
        nova = self.abrir("resume", SID)["tid"]
        self.hook(nova, "SessionStart", SID, source="resume")
        return nova

    def test_fechado_pelo_cais_no_meio_conta_mesmo_com_a_marca_de_interrompido(self):
        """O Ctrl+C do fechamento grava a mesma marca do Esc: a anotação do Cais é que separa."""
        path = sessions.transcript_esperado(str(self.pasta_hub), SID)
        escrever_jsonl(path, [u("oi"), a("oi"), u("migra o banco")])
        velha = self.abrir("resume", SID)["tid"]
        self.hook(velha, "UserPromptSubmit", SID, prompt="migra o banco")
        self.app.state.terminais.fechar(velha, esperar=True)
        escrever_jsonl(path, [u("[Request interrupted by user]")], anexar=True)
        nova = self.abrir("resume", SID)["tid"]
        self.assertEqual(self.terminais()[nova]["cortado"]["prompt"], "migra o banco")
        self.hook(nova, "UserPromptSubmit", SID, prompt="continua")
        self.hook(nova, "Stop", SID)
        self.store.conn.execute("UPDATE eventos SET ts = '2026-10-02T03:04:05+00:00' WHERE tipo = 'Stop'")
        self.store.conn.commit()
        self.app.state.terminais.fechar(nova, esperar=True)  # fechada parada: nada foi cortado
        tid = self.abrir("resume", SID)["tid"]
        ultima = self.terminais()[tid]
        self.assertIsNone(ultima["cortado"])
        self.assertEqual(ultima["parado_desde"], "2026-10-02T03:04:05+00:00", "reabrir o Cais não zera o tempo parado")

    def test_em_segundo_plano_o_fechamento_nao_manda_ctrl_c(self):
        escrever_jsonl(sessions.transcript_esperado(str(self.pasta_hub), SID), [u("oi")])
        fundo = {"job": "11111111", "status": "busy", "desde": 0, "espera": None, "arquivo": None}
        for vivo, esperado in ((None, ["\x03", "\x03"]), (fundo, [])):
            with mock.patch.object(segundo_plano, "da_sessao", return_value=vivo), mock.patch.object(segundo_plano.Vigia, "acordar"):
                tid = self.abrir("resume", SID)["tid"]
                proc = self.app.state.terminais.obter(tid).proc
                self.hook(tid, "UserPromptSubmit", SID, prompt="x")
                self.app.state.terminais.fechar(tid, esperar=True)
                self.assertEqual([x for x in proc.escrito if x == "\x03"], esperado)
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM eventos WHERE tipo = 'TurnoCortado'").fetchone()[0], 1)

    def chamada(self):
        d = a("vou rodar")
        d["message"]["stop_reason"] = "tool_use"
        return d

    def test_cortado_aparece_e_some_no_proximo_pedido(self):
        tid = self.reabrir([u("migra o banco"), self.chamada()])
        r = self.terminais()[tid]
        self.assertEqual((r["estado"], r["detalhe_codigo"], r["cortado"]["prompt"]), ("ocioso", "turno_cortado", "migra o banco"))
        self.hook(tid, "UserPromptSubmit", SID, prompt="continua")
        self.assertIsNone(self.terminais()[tid]["cortado"])

    def test_turno_completo_ou_com_esc_nao_conta(self):
        for linhas, fim in (([u("x"), a("feito")], False),                                # o Stop se perdeu, mas a resposta está inteira
                            ([u("x"), u("[Request interrupted by user]")], False),        # Esc: foi você quem parou
                            ([u("x"), u("<command-name>/model</command-name>")], False),
                            ([u("x"), self.chamada()], True)):                            # terminou
            with self.subTest(linhas=linhas[-1]):
                tid = self.reabrir(linhas, fim)
                self.assertIsNone(self.terminais()[tid]["cortado"])
