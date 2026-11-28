from __future__ import annotations

import os
import time
import unittest

from tests.fakes import TesteApi, escrever_jsonl, u

from co import estado, sessions


def ev(tipo, **payload):
    return {"tipo": tipo, "ts": "2026-09-29T10:00:00+00:00", "payload": payload}


class MapeamentoTests(unittest.TestCase):
    """Evento → estado, sem servidor (lista em ordem decrescente, como vem do banco)."""

    def est(self, *eventos, **kw):
        return estado.calcular(list(eventos), vivo=kw.pop("vivo", True), criado_em=0.0, **kw)

    def test_mapeamento(self):
        casos = [
            (ev("UserPromptSubmit", prompt="faz x"), "trabalhando", "faz x"),
            (ev("Stop", last_assistant_message="pronto"), "concluido", "pronto"),
            (ev("Notification", notification_type="permission_prompt", message="Bash?"), "aguardando_permissao", "Bash?"),
            (ev("Notification", notification_type="elicitation_dialog", message="MCP"), "aguardando_permissao", "MCP"),
            (ev("StopFailure", error="rate_limit", error_details="429"), "erro", "rate_limit — 429"),
            (ev("SessionStart", source="startup"), "ocioso", None),
            (ev("SessionEnd", reason="prompt_input_exit"), "claude_saiu", "prompt_input_exit"),
        ]
        for e, esperado, detalhe in casos:
            with self.subTest(e["tipo"], esperado=esperado):
                r = self.est(e)
                self.assertIn(r["estado"], estado.ESTADOS)
                self.assertEqual((r["estado"], r["detalhe"]), (esperado, detalhe))
                self.assertEqual(r["estado_desde"], e["ts"])
                self.assertEqual(r["evento"], e["tipo"])

    def test_hooks_basico_so_ciclo_de_vida(self):
        """CLI sem hooks de turno (V2): turno e otimista não contam; o ciclo de vida sim."""
        turno = (ev("Notification", notification_type="permission_prompt"), ev("UserPromptSubmit", prompt="x"))
        self.assertEqual(self.est(*turno)["estado"], "aguardando_permissao")
        r = self.est(*turno, hooks="basico", otimista_desde=time.time())
        self.assertEqual((r["estado"], r["precisa_de_voce"], r["claude_ativo"]), ("ocioso", False, True))
        self.assertEqual(self.est(ev("SessionEnd", reason="other"), hooks="basico")["estado"], "claude_saiu")
        r = self.est(hooks="basico", claude={"sumiu_em": 100.0, "codigo": 1})
        self.assertEqual((r["estado"], r["saida"]["motivo"], r["saida"]["codigo"]),
                         ("claude_saiu", estado.MOTIVO_PROCESSO, 1))
        self.assertEqual(self.est(hooks="basico", vivo=False)["estado"], "encerrado")

    def test_precisa_de_voce(self):
        self.assertTrue(self.est(ev("Notification", notification_type="permission_prompt"))["precisa_de_voce"])
        self.assertTrue(self.est(ev("StopFailure", error="overloaded"))["precisa_de_voce"], "erro pede ação")
        self.assertFalse(self.est(ev("Notification", notification_type="idle_prompt"))["precisa_de_voce"])
        self.assertFalse(self.est(ev("SessionStart", source="startup"))["precisa_de_voce"], "aba recém-aberta")
        self.assertFalse(self.est()["precisa_de_voce"])
        self.assertFalse(self.est(ev("Stop"))["precisa_de_voce"])

    def test_ignorados_no_meio_do_turno(self):
        # compact no meio do turno e Notification irrelevante não tiram de "trabalhando"
        r = self.est(ev("SessionStart", source="compact"), ev("Notification", notification_type="auth_success"),
                     ev("UserPromptSubmit", prompt="p"))
        self.assertEqual(r["estado"], "trabalhando")
        # /clear: SessionEnd(clear) é pulado
        self.assertEqual(self.est(ev("SessionEnd", reason="clear"), ev("Stop"))["estado"], "concluido")

    def test_sem_eventos_e_processo_morto(self):
        r = self.est()
        self.assertEqual((r["estado"], r["evento"]), ("ocioso", None))
        self.assertEqual(r["estado_desde"], "1970-01-01T00:00:00+00:00")
        r = self.est(ev("UserPromptSubmit"), vivo=False, encerrado_em=60.0)
        self.assertEqual((r["estado"], r["evento"], r["estado_desde"]), ("encerrado", "processo", "1970-01-01T00:01:00+00:00"))

    def test_permissao_aprovada_volta_a_trabalhando_pelo_transcript(self):
        pedido = ev("Notification", notification_type="permission_prompt")
        desde = estado._ts(pedido["ts"])
        self.assertEqual(self.est(pedido, mtime_transcript=desde + 1)["estado"], "aguardando_permissao")
        r = self.est(pedido, mtime_transcript=desde + 10)
        self.assertEqual((r["estado"], r["evento"], r["precisa_de_voce"]), ("trabalhando", "transcript", False))


class EstadoApiTests(TesteApi):
    def test_aba_segue_os_hooks(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.assertEqual((t["estado"], t["precisa_de_voce"], t["hub_nome"]), ("ocioso", False, "A"))
        self.assertIsNotNone(t["estado_desde"])
        outra = self.abrir()

        self.hook(tid, "SessionStart", sid, source="startup")
        self.hook(tid, "UserPromptSubmit", sid, prompt="Rodar os testes")
        self.assertEqual(self.terminais()[tid]["estado"], "trabalhando")
        self.hook(tid, "Notification", sid, notification_type="permission_prompt", message="Permitir Bash?")
        abas = self.terminais()
        self.assertEqual((abas[tid]["estado"], abas[tid]["detalhe"]), ("aguardando_permissao", "Permitir Bash?"))
        self.assertTrue(abas[tid]["precisa_de_voce"])
        self.assertEqual(abas[outra["tid"]]["estado"], "ocioso", "evento de uma aba não vaza para a outra")

        self.hook(tid, "Stop", sid, last_assistant_message="Tudo verde. " + "x" * 400)
        a = self.terminais()[tid]
        self.assertEqual(a["estado"], "concluido")
        self.assertTrue(a["detalhe"].startswith("Tudo verde.") and len(a["detalhe"]) <= 300)
        self.hook(tid, "Notification", sid, notification_type="idle_prompt", message="Claude está esperando")
        a = self.terminais()[tid]
        self.assertEqual((a["estado"], a["precisa_de_voce"]), ("concluido", False), "idle_prompt não acende")
        self.hook(tid, "UserPromptSubmit", sid, prompt="de novo")
        self.hook(tid, "StopFailure", sid, error="overloaded", error_details="529")
        a = self.terminais()[tid]
        self.assertEqual((a["estado"], a["detalhe"]), ("erro", "overloaded — 529"))

        term = self.app.state.terminais.obter(tid)
        term.encerrado, term.encerrado_em = True, time.time()
        self.assertEqual(self.terminais()[tid]["estado"], "encerrado")

    def test_notification_nao_reordena_sessoes(self):
        t = self.abrir()
        self.hook(t["tid"], "SessionStart", t["session_id"], source="startup")
        self.store.atualizar_sessao(t["session_id"], ultimo_evento_em="2000-01-01T00:00:00+00:00")
        self.hook(t["tid"], "Notification", t["session_id"], notification_type="idle_prompt", message="m")
        self.assertEqual(self.store.sessao(t["session_id"])["ultimo_evento_em"], "2000-01-01T00:00:00+00:00")

    def test_fork_e_clear_trocam_a_sessao_da_aba(self):
        pai = sessions.transcript_esperado(str(self.pasta_hub), "pai")
        escrever_jsonl(pai, [u("assunto do pai")])
        self.store.registrar_sessao("pai", self.hid, transcript_path=str(pai))
        f = self.abrir("fork", "pai")
        self.assertIsNone(f["session_id"])
        self.hook(f["tid"], "SessionStart", "filha", source="fork")
        a = self.terminais()[f["tid"]]
        self.assertEqual((a["session_id"], a["estado"]), ("filha", "ocioso"))
        linha = self.store._one("SELECT session_id FROM terminais_abertos WHERE tid = ?", (f["tid"],))
        self.assertEqual(linha["session_id"], "filha")

        t = self.abrir()
        self.hook(t["tid"], "UserPromptSubmit", t["session_id"], prompt="p")
        self.hook(t["tid"], "SessionEnd", t["session_id"], reason="clear")
        self.hook(t["tid"], "SessionStart", "depois-do-clear", source="clear")
        a = self.terminais()[t["tid"]]
        self.assertEqual((a["session_id"], a["estado"]), ("depois-do-clear", "ocioso"))
        self.hook(t["tid"], "UserPromptSubmit", "depois-do-clear", prompt="novo assunto")
        self.assertEqual(self.terminais()[t["tid"]]["estado"], "trabalhando")

    def test_titulo_sessao_na_aba(self):
        t = self.abrir()
        a = self.terminais()[t["tid"]]
        self.assertTrue(a["titulo_sessao"].startswith("A 20"), "sem prompt: nome gerado (-n)")
        self.assertEqual(a["titulo"], "A · Claude Code")
        transcript = sessions.transcript_esperado(str(self.pasta_hub), t["session_id"])
        escrever_jsonl(transcript, [u("Investigar o bug do relatório")])
        self.hook(t["tid"], "UserPromptSubmit", t["session_id"], prompt="Investigar o bug do relatório",
                  transcript_path=str(transcript))
        self.assertEqual(self.terminais()[t["tid"]]["titulo_sessao"], "Investigar o bug do relatório")
        escrever_jsonl(transcript, [{"type": "ai-title", "aiTitle": "Bug do relatório"}], anexar=True)
        self.assertEqual(self.terminais()[t["tid"]]["titulo_sessao"], "Bug do relatório")

        shell = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "shell"}).json()
        self.assertEqual((shell["estado"], shell["titulo_sessao"], shell["titulo"]), (None, None, "A · Terminal"))

    def test_permissao_aprovada_pela_api(self):
        t = self.abrir()
        transcript = sessions.transcript_esperado(str(self.pasta_hub), t["session_id"])
        escrever_jsonl(transcript, [u("p")])
        self.hook(t["tid"], "Notification", t["session_id"], notification_type="permission_prompt", message="m")
        self.assertEqual(self.terminais()[t["tid"]]["estado"], "aguardando_permissao")
        futuro = time.time() + 30  # o transcript andou depois do pedido: aprovado
        os.utime(transcript, (futuro, futuro))
        self.assertEqual(self.terminais()[t["tid"]]["estado"], "trabalhando")
