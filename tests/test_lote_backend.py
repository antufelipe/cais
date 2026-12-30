"""Lote backend das pendências de estado: visto/dispensado no servidor, push SSE, rede de segurança do SUBAG,
Esc no meio do turno, DTO de subagente, json MCP órfão, 422 traduzido e prompt inicial na abertura da aba."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import threading
import time
from pathlib import Path
from unittest import mock

from co import estado, launcher, push, sessions
from co.server import TOKEN_HEADER, criar_app
from tests.base import TesteIsolado
from tests.fakes import TOKEN, TesteApi, a, escrever_jsonl, u

T0 = 1_800_000_000.0  # epoch fixo para os testes puros


def ev(tipo, ts, **payload):
    return {"tipo": tipo, "ts": estado.iso(ts), "payload": payload}


def bg_sub(i="a1"):
    return {"id": i, "type": "subagent", "status": "running", "description": "d"}


def bg_shell(i="b1"):
    return {"id": i, "type": "shell", "status": "running", "command": "npm run dev"}


def interrupcao(texto="[Request interrupted by user]", lista=False):
    conteudo = [{"type": "text", "text": texto}] if lista else texto
    return {"type": "user", "message": {"role": "user", "content": conteudo}}


# ---- 3. rede de segurança do SUBAG (puro) ---------------------------------------------------------


class SubagTetoTests(TesteIsolado):
    def calc(self, eventos, agora, sub_mtime=None, mtime=None):
        return estado.calcular(eventos, vivo=True, criado_em=T0 - 600, mtime_transcript=mtime, agora=agora,
                               subagentes_mtime=(lambda: sub_mtime))

    def test_sem_atividade_alem_do_teto_vira_concluido(self):
        evs = [ev("Stop", T0, background_tasks=[bg_sub()]), ev("UserPromptSubmit", T0 - 30, prompt="x")]
        r = self.calc(evs, T0 + estado.SUBAG_TETO_S + 1)
        self.assertEqual(r["estado"], "concluido")
        self.assertEqual((r["detalhe"], r["detalhe_codigo"]), ("subagentes_sem_atividade", "subagentes_sem_atividade"))
        self.assertEqual(r["estado_desde"], estado.iso(T0 + estado.SUBAG_TETO_S))
        self.assertIsNone(r["segundo_plano"])
        self.assertFalse(r["precisa_de_voce"])

    def test_estado_desde_estavel_entre_consultas(self):
        evs = [ev("Stop", T0, background_tasks=[bg_sub()])]
        r1 = self.calc(evs, T0 + estado.SUBAG_TETO_S + 5)
        r2 = self.calc(evs, T0 + estado.SUBAG_TETO_S + 500)
        self.assertEqual(r1["estado_desde"], r2["estado_desde"], "estado_desde não pode andar com o relógio")

    def test_antes_do_teto_continua_aguardando(self):
        r = self.calc([ev("Stop", T0, background_tasks=[bg_sub()])], T0 + estado.SUBAG_TETO_S - 60)
        self.assertEqual(r["estado"], "aguardando_subagentes")
        self.assertIsNone(r["detalhe_codigo"])

    def test_transcript_de_subagente_recente_segura(self):
        agora = T0 + estado.SUBAG_TETO_S + 60
        r = self.calc([ev("Stop", T0, background_tasks=[bg_sub()])], agora, sub_mtime=agora - 30)
        self.assertEqual(r["estado"], "aguardando_subagentes")

    def test_evento_posterior_conta_como_atividade(self):
        """Um evento mais novo que não muda o estado (Notification idle_prompt) também é sinal de vida."""
        agora = T0 + estado.SUBAG_TETO_S + 60
        evs = [ev("Notification", agora - 10, notification_type="idle_prompt"), ev("Stop", T0, background_tasks=[bg_sub()])]
        self.assertEqual(self.calc(evs, agora)["estado"], "aguardando_subagentes")

    def test_mantem_os_shells_e_tira_os_subagentes(self):
        evs = [ev("Stop", T0, background_tasks=[bg_sub(), bg_shell()])]
        r = self.calc(evs, T0 + estado.SUBAG_TETO_S + 1)
        self.assertEqual(r["estado"], "concluido")
        self.assertEqual((r["segundo_plano"]["subagentes"], r["segundo_plano"]["shells"]), (0, 1))
        self.assertEqual([x["type"] for x in r["segundo_plano"]["itens"]], ["shell"])

    def test_confirmado_por_hook_estende_o_teto(self):
        vistos = []

        def conf(ids):
            vistos.append(ids)
            return True

        evs = [ev("Stop", T0, background_tasks=[bg_sub("ag1"), bg_shell()])]
        r = estado.calcular(evs, vivo=True, criado_em=T0 - 600, agora=T0 + estado.SUBAG_TETO_S + 600,
                            subagentes_confirmados=conf)
        self.assertEqual(r["estado"], "aguardando_subagentes")
        self.assertEqual(vistos, [["ag1"]], "só os ids de subagente do último Stop")
        r = estado.calcular(evs, vivo=True, criado_em=T0 - 600, agora=T0 + estado.SUBAG_TETO_CONFIRMADO_S + 1,
                            subagentes_confirmados=conf)
        self.assertEqual((r["estado"], r["detalhe_codigo"]), ("concluido", "subagentes_sem_atividade"))
        self.assertEqual(r["estado_desde"], estado.iso(T0 + estado.SUBAG_TETO_CONFIRMADO_S))

    def test_nao_confirmado_mantem_o_teto_curto(self):
        evs = [ev("Stop", T0, background_tasks=[bg_sub()])]
        r = estado.calcular(evs, vivo=True, criado_em=T0 - 600, agora=T0 + estado.SUBAG_TETO_S + 1,
                            subagentes_confirmados=lambda ids: False)
        self.assertEqual(r["detalhe_codigo"], "subagentes_sem_atividade")

    def test_stop_sem_id_de_subagente_nao_consulta_a_confirmacao(self):
        """Sem id no Stop, "qualquer linha aberta" contaria uma antiga (SubagentStop perdido) e o teto
        encolheria quando a rede a fechasse: o estado_desde do concluído mudaria."""
        chamado = []
        r = estado.calcular([ev("Stop", T0, background_tasks=[bg_sub(None)])], vivo=True, criado_em=T0 - 600,
                            agora=T0 + estado.SUBAG_TETO_S + 1,
                            subagentes_confirmados=lambda ids: chamado.append(ids) or True)
        self.assertEqual(chamado, [])
        self.assertEqual(r["estado_desde"], estado.iso(T0 + estado.SUBAG_TETO_S))

    def test_confirmacao_so_e_consultada_alem_do_teto_curto(self):
        chamado = []
        estado.calcular([ev("Stop", T0, background_tasks=[bg_sub()])], vivo=True, criado_em=T0,
                        agora=T0 + 60, subagentes_confirmados=lambda ids: chamado.append(ids) or True)
        self.assertEqual(chamado, [])

    def test_nao_le_arquivo_fora_do_subag(self):
        chamado = []
        estado.calcular([ev("Stop", T0)], vivo=True, criado_em=T0, agora=T0 + 99999,
                        subagentes_mtime=lambda: chamado.append(1))
        self.assertEqual(chamado, [])


# ---- 4. Esc no meio do turno (puro + cauda) -------------------------------------------------------


class EscTests(TesteIsolado):
    def calc(self, eventos, agora, mtime, interrompido=True, otimista=None):
        return estado.calcular(eventos, vivo=True, criado_em=T0 - 600, mtime_transcript=mtime, agora=agora,
                               otimista_desde=otimista, interrompido=lambda: interrompido)

    def test_parado_com_cauda_interrompida_vira_concluido(self):
        r = self.calc([ev("UserPromptSubmit", T0, prompt="faça")], T0 + 40, T0 + 5)
        self.assertEqual(r["estado"], "concluido")
        self.assertEqual(r["detalhe_codigo"], "interrompido")
        self.assertEqual(r["estado_desde"], estado.iso(T0 + 5))

    def test_ainda_dentro_dos_20_s(self):
        r = self.calc([ev("UserPromptSubmit", T0, prompt="faça")], T0 + 20, T0 + 5)
        self.assertEqual(r["estado"], "trabalhando")

    def test_cauda_sem_interrupcao(self):
        r = self.calc([ev("UserPromptSubmit", T0, prompt="faça")], T0 + 400, T0 + 5, interrompido=False)
        self.assertEqual(r["estado"], "trabalhando")

    def test_otimista_nao_e_rebaixado(self):
        r = self.calc([ev("Stop", T0 - 100)], T0 + 400, T0 - 100, otimista=T0)
        self.assertEqual((r["estado"], r["evento"]), ("trabalhando", "otimista"))

    def test_interrupcao_antiga_antes_do_prompt_nao_conta(self):
        """Prompt novo e o transcript ainda com o Esc do turno anterior (mtime antes do prompt)."""
        r = self.calc([ev("UserPromptSubmit", T0, prompt="faça")], T0 + 400, T0 - 60)
        self.assertEqual(r["estado"], "trabalhando")

    # V1 com o túnel: o Stop que o túnel continua marca um otimista de 10 min (OTIMISTA_TUNEL_S) e o turno
    # segue SEM UserPromptSubmit; Esc nessa continuação não gera Stop. Validado com claude real (haiku).
    def test_esc_na_continuacao_do_tunel_vence_o_otimista(self):
        r = self.calc([ev("Stop", T0)], T0 + 40, T0 + 8, interrompido=T0 + 7, otimista=T0)
        self.assertEqual((r["estado"], r["detalhe_codigo"]), ("concluido", "interrompido"))
        self.assertEqual(r["estado_desde"], estado.iso(T0 + 7))

    def test_continuacao_do_tunel_ainda_escrevendo(self):
        r = self.calc([ev("Stop", T0)], T0 + 20, T0 + 8, interrompido=T0 + 7, otimista=T0)
        self.assertEqual((r["estado"], r["evento"]), ("trabalhando", "otimista"))

    def test_esc_depois_do_stop_estavel_quando_o_otimista_expira(self):
        """O mesmo estado_desde com e sem o otimista: o "visto" não se perde quando o teto de 10 min passa."""
        com = self.calc([ev("Stop", T0)], T0 + 40, T0 + 8, interrompido=T0 + 7, otimista=T0)
        sem = self.calc([ev("Stop", T0)], T0 + 900, T0 + 8, interrompido=T0 + 7)
        self.assertEqual((sem["estado"], sem["detalhe_codigo"], sem["estado_desde"]),
                         ("concluido", "interrompido", com["estado_desde"]))

    def test_marca_antiga_nao_derruba_otimista_novo(self):
        """Esc antigo (depois de um Stop) e um prompt novo agora: o otimista do front vale até o hook."""
        r = self.calc([ev("Stop", T0 - 100)], T0 + 5, T0 - 40, interrompido=T0 - 50, otimista=T0)
        self.assertEqual((r["estado"], r["evento"]), ("trabalhando", "otimista"))

    def test_stop_normal_com_gravacao_tardia(self):
        r = self.calc([ev("Stop", T0, last_assistant_message="ok")], T0 + 400, T0 + 30, interrompido=False)
        self.assertEqual((r["estado"], r["evento"], r["detalhe"]), ("concluido", "Stop", "ok"))

    def test_cauda_so_lida_quando_trabalhando(self):
        chamado = []
        estado.calcular([ev("Stop", T0)], vivo=True, criado_em=T0, mtime_transcript=T0, agora=T0 + 999,
                        interrompido=lambda: chamado.append(1) or True)
        self.assertEqual(chamado, [])


class CaudaTests(TesteIsolado):
    def arq(self, linhas, nome="t.jsonl"):
        p = self.tmp / nome
        escrever_jsonl(p, linhas)
        return p

    def test_texto_simples(self):
        self.assertTrue(estado.cauda_interrompida(self.arq([u("faça"), a("ok"), interrupcao()])))

    def test_bloco_de_texto_para_ferramenta(self):
        p = self.arq([u("faça"), interrupcao("[Request interrupted by user for tool use]", lista=True)])
        self.assertTrue(estado.cauda_interrompida(p))

    def test_pula_linhas_que_nao_sao_mensagem(self):
        p = self.arq([u("faça"), interrupcao(), {"type": "attachment"}, {"type": "last-prompt", "x": 1},
                      {"type": "api-request"}])
        self.assertTrue(estado.cauda_interrompida(p))

    def test_ultima_mensagem_do_assistente(self):
        self.assertFalse(estado.cauda_interrompida(self.arq([interrupcao(), u("de novo"), a("feito")])))

    def test_marca_citada_no_meio_do_texto_nao_conta(self):
        self.assertFalse(estado.cauda_interrompida(self.arq([u("o log dizia [Request interrupted by user] ali")])))

    def test_arquivo_grande_le_so_a_cauda(self):
        grandes = [u("x" * 5000) for _ in range(10)]
        p = self.arq(grandes + [interrupcao()])
        self.assertGreater(p.stat().st_size, estado.CAUDA_BYTES * 4)
        self.assertTrue(estado.cauda_interrompida(p))

    def test_primeira_linha_cortada_e_descartada(self):
        """A 1ª linha do bloco de 8 KB vem cortada: não pode virar a "última mensagem" por engano."""
        p = self.arq([interrupcao("[Request interrupted by user]" + "y" * 9000)])
        self.assertFalse(estado.cauda_interrompida(p))

    def test_arquivo_ausente(self):
        self.assertFalse(estado.cauda_interrompida(self.tmp / "nao-existe.jsonl"))
        self.assertFalse(estado.cauda_interrompida(None))


class MtimeSubagentesTests(TesteIsolado):
    def test_maior_mtime_da_pasta_da_sessao(self):
        transcript = self.tmp / "proj" / "s1.jsonl"
        self.assertIsNone(estado.mtime_subagentes(transcript, "s1"))
        pasta = self.tmp / "proj" / "s1" / "subagents"
        pasta.mkdir(parents=True)
        (pasta / "agent-a.jsonl").write_text("{}\n")
        (pasta / "agent-b.jsonl").write_text("{}\n")
        (pasta / "outra.txt").write_text("x")
        os.utime(pasta / "agent-a.jsonl", (T0, T0))
        os.utime(pasta / "agent-b.jsonl", (T0 + 50, T0 + 50))
        os.utime(pasta / "outra.txt", (T0 + 999, T0 + 999))
        self.assertEqual(estado.mtime_subagentes(transcript, "s1"), T0 + 50)


class PermissaoRespondidaPuroTests(TesteIsolado):
    """Diálogo de permissão já respondido (tecla "1"): o estado que volta no lugar do AGUARDA."""

    def calc(self, eventos, respondida, mtime=None, agora=None, interrompido=None, otimista=None):
        return estado.calcular(eventos, vivo=True, criado_em=T0 - 600, mtime_transcript=mtime,
                               agora=agora if agora is not None else T0 + 60, otimista_desde=otimista,
                               permissao_respondida=estado.iso(respondida),
                               interrompido=(lambda: interrompido) if interrompido is not None else None)

    def pedido(self, ts, msg="Bash: ping"):
        return ev("Notification", ts, notification_type="permission_prompt", message=msg)

    def test_continuacao_do_tunel_volta_a_trabalhando_nao_a_pronto(self):
        """O túnel continuou o turno depois do Stop (sem UserPromptSubmit): a Notification prova que ele segue."""
        evs = [self.pedido(T0 + 10), ev("Stop", T0, last_assistant_message="ok"), ev("UserPromptSubmit", T0 - 30)]
        r = self.calc(evs, T0 + 10, mtime=T0 + 15)
        self.assertEqual((r["estado"], r["estado_desde"]), ("trabalhando", estado.iso(T0 + 10)))
        self.assertFalse(r["precisa_de_voce"])

    def test_esc_depois_de_aprovar_na_continuacao(self):
        evs = [self.pedido(T0 + 10), ev("Stop", T0), ev("UserPromptSubmit", T0 - 30)]
        r = self.calc(evs, T0 + 10, mtime=T0 + 14, agora=T0 + 60, interrompido=T0 + 13)
        self.assertEqual((r["estado"], r["detalhe_codigo"]), ("concluido", "interrompido"))
        self.assertEqual(r["estado_desde"], estado.iso(T0 + 13))

    def test_segundo_pedido_de_subagente_de_fundo_aprovado_volta_a_subag(self):
        evs = [self.pedido(T0 + 40, "Write: b"), self.pedido(T0 + 10), ev("Stop", T0, background_tasks=[bg_sub()])]
        r = self.calc(evs, T0 + 40, mtime=T0)
        self.assertEqual((r["estado"], r["estado_desde"]), ("aguardando_subagentes", estado.iso(T0)))
        self.assertFalse(r["precisa_de_voce"])

    def test_segundo_pedido_no_turno_principal(self):
        evs = [self.pedido(T0 + 40, "Write: b"), self.pedido(T0 + 10), ev("UserPromptSubmit", T0, prompt="x")]
        r = self.calc(evs, T0 + 40, mtime=T0 + 5)
        self.assertEqual((r["estado"], r["estado_desde"]), ("trabalhando", estado.iso(T0)))


# ---- 5. detalhe de task-notification ----------------------------------------------------------------


class DetalheCodigoTests(TesteIsolado):
    def test_task_notification_sem_summary_vira_codigo(self):
        r = estado.calcular([ev("UserPromptSubmit", T0, origem="task_notification", resumo="")], vivo=True,
                            criado_em=T0)
        self.assertEqual((r["estado"], r["detalhe"], r["detalhe_codigo"]), ("trabalhando", "task_notification", "task_notification"))

    def test_com_summary_e_texto(self):
        r = estado.calcular([ev("UserPromptSubmit", T0, origem="task_notification", resumo="Agente terminou")],
                            vivo=True, criado_em=T0)
        self.assertEqual((r["detalhe"], r["detalhe_codigo"]), ("Agente terminou", None))

    def test_prompt_comum_sem_codigo(self):
        r = estado.calcular([ev("UserPromptSubmit", T0, prompt="faça X")], vivo=True, criado_em=T0)
        self.assertIsNone(r["detalhe_codigo"])


# ---- API: visto, dispensado, Esc, SUBAG, DTO, prompt, 422 -----------------------------------------


class ApiBase(TesteApi):
    def resumo(self, tid):
        return self.terminais()[tid]

    def recuar_eventos(self, tid, segundos):
        """Os eventos da aba ficam `segundos` no passado (o ts do banco é o relógio de agora)."""
        for row in self.store.conn.execute("SELECT id, ts FROM eventos WHERE tid = ?", (tid,)).fetchall():
            novo = estado.iso(estado._ts(row[1]) - segundos)
            self.store.conn.execute("UPDATE eventos SET ts = ? WHERE id = ?", (novo, row[0]))
        self.store.conn.commit()
        self.app.state.terminais.obter(tid).eventos_memo = None  # só o teste reescreve a história; o app relê quando chega evento novo


class VistoTests(ApiBase):
    def test_visto_vale_para_o_estado_desde_marcado(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "UserPromptSubmit", sid, prompt="x")
        self.hook(tid, "Stop", sid)
        r = self.resumo(tid)
        self.assertEqual(r["estado"], "concluido")
        self.assertFalse(r["visto"])
        self.assertIsNone(r["visto_em"])
        # o front viu um estado anterior: o atual continua não visto
        r = self.cli.post(f"/api/terminais/{tid}/visto", json={"estado_desde": "2000-01-01T00:00:00+00:00"}).json()
        self.assertFalse(r["visto"])
        self.assertEqual(r["visto_estado_desde"], "2000-01-01T00:00:00+00:00")
        # sem corpo: o estado atual
        r = self.cli.post(f"/api/terminais/{tid}/visto").json()
        self.assertTrue(r["visto"])
        self.assertEqual(r["visto_estado_desde"], r["estado_desde"])
        self.assertTrue(r["visto_em"])
        # vale para qualquer janela: está no GET /api/terminais
        self.assertTrue(self.resumo(tid)["visto"])
        # estado novo (outro estado_desde): volta a não visto
        self.recuar_eventos(tid, 120)
        self.assertFalse(self.resumo(tid)["visto"])

    def test_dispensado_so_conta_no_erro_do_mesmo_estado(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "StopFailure", sid, error="rate_limit")
        r = self.resumo(tid)
        self.assertEqual(r["estado"], "erro")
        self.assertFalse(r["erro_dispensado"])
        r = self.cli.post(f"/api/terminais/{tid}/dispensado", json={"estado_desde": r["estado_desde"]}).json()
        self.assertTrue(r["erro_dispensado"])
        self.assertTrue(r["dispensado"])
        self.assertEqual(r["dispensado_estado_desde"], r["estado_desde"])
        self.recuar_eventos(tid, 120)
        self.hook(tid, "UserPromptSubmit", sid, prompt="de novo")
        r = self.resumo(tid)
        self.assertEqual(r["estado"], "trabalhando")
        self.assertFalse(r["erro_dispensado"])

    def test_marcar_todas_e_aba_desconhecida(self):
        t1, t2 = self.abrir(), self.abrir()
        r = self.cli.post("/api/terminais/vistos", json={}).json()
        self.assertEqual(set(r["marcadas"]), {t1["tid"], t2["tid"]})
        self.assertTrue(all(x["visto"] for x in self.terminais().values()))
        r = self.cli.post("/api/terminais/vistos", json={"tids": [t1["tid"], "naoexiste"]}).json()
        self.assertEqual(r["marcadas"], [t1["tid"]])
        self.assertEqual(self.cli.post("/api/terminais/naoexiste/visto").status_code, 404)
        self.assertEqual(self.cli.post("/api/terminais/naoexiste/dispensado").status_code, 404)

    def test_fechar_esquece_as_marcas_e_shell_tem_os_campos(self):
        t = self.abrir()
        self.cli.post(f"/api/terminais/{t['tid']}/visto")
        self.cli.delete(f"/api/terminais/{t['tid']}")
        self.assertNotIn(t["tid"], self.app.state.marcas)
        sh = self.abrir(modo="shell")
        for campo in ("visto", "visto_em", "visto_estado_desde", "erro_dispensado", "dispensado_em", "detalhe_codigo"):
            self.assertIn(campo, sh)


class RedesApiTests(ApiBase):
    def transcript(self, sid, linhas, idade_s):
        p = sessions.transcript_esperado(str(self.pasta_hub), sid)
        escrever_jsonl(p, linhas)
        ts = time.time() - idade_s
        os.utime(p, (ts, ts))
        return p

    def test_esc_no_meio_do_turno(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "UserPromptSubmit", sid, prompt="faça algo longo")
        self.recuar_eventos(tid, 60)
        self.transcript(sid, [u("faça algo longo"), a("vou começar"), interrupcao()], idade_s=40)
        r = self.resumo(tid)
        self.assertEqual((r["estado"], r["detalhe_codigo"]), ("concluido", "interrompido"))
        self.assertFalse(r["precisa_de_voce"])
        self.assertEqual(self.resumo(tid)["estado_desde"], r["estado_desde"], "estável entre consultas (cache)")

    def test_trabalhando_de_verdade_nao_e_rebaixado(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "UserPromptSubmit", sid, prompt="faça algo longo")
        self.recuar_eventos(tid, 60)
        self.transcript(sid, [u("faça algo longo"), a("rodando a ferramenta")], idade_s=40)
        self.assertEqual(self.resumo(tid)["estado"], "trabalhando")

    def test_subag_preso_vira_concluido_e_fecha_os_chips(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "UserPromptSubmit", sid, prompt="lance em segundo plano")
        self.hook(tid, "PreToolUse", sid, tool_name="Agent", tool_use_id="tu1",
                  tool_input={"subagent_type": "general-purpose", "description": "pesquisa", "run_in_background": True})
        self.hook(tid, "PostToolUse", sid, tool_name="Agent", tool_use_id="tu1",
                  tool_input={"subagent_type": "general-purpose"},
                  tool_response={"status": "async_launched", "isAsync": True, "agentId": "ag1"})
        self.hook(tid, "Stop", sid, background_tasks=[{**bg_sub("ag1")}])
        r = self.resumo(tid)
        self.assertEqual(r["estado"], "aguardando_subagentes")
        # 5. DTO do subagente com agent_id e background
        self.assertEqual([(x["agent_id"], x["background"]) for x in r["subagentes_ativos"]], [("ag1", True)])
        # transcript do subagente mexido há pouco: segura
        self.recuar_eventos(tid, estado.SUBAG_TETO_S + 120)
        p = self.transcript(sid, [u("lance em segundo plano")], idade_s=estado.SUBAG_TETO_S + 120)
        sub = p.parent / sid / "subagents" / "agent-ag1.jsonl"
        escrever_jsonl(sub, [a("trabalhando")])
        self.assertEqual(self.resumo(tid)["estado"], "aguardando_subagentes")
        # calado além do teto curto, mas aberto por hook (agentId, sem SubagentStop): vivo, segura
        velho = time.time() - estado.SUBAG_TETO_S - 60
        os.utime(sub, (velho, velho))
        r = self.resumo(tid)
        self.assertEqual(r["estado"], "aguardando_subagentes", "subagente legítimo calado não vira concluído falso")
        self.assertEqual(len(r["subagentes_ativos"]), 1)
        # além do teto longo: morreu sem SubagentStop (app fechado no meio, por exemplo)
        extra = estado.SUBAG_TETO_CONFIRMADO_S - estado.SUBAG_TETO_S
        self.recuar_eventos(tid, extra)
        velho = time.time() - estado.SUBAG_TETO_CONFIRMADO_S - 180
        os.utime(sub, (velho, velho))
        os.utime(p, (velho, velho))
        r = self.resumo(tid)
        self.assertEqual((r["estado"], r["detalhe_codigo"]), ("concluido", "subagentes_sem_atividade"))
        self.assertEqual(r["subagentes_ativos"], [])
        fim = self.store.subagentes_do_terminal(tid)[0]
        self.assertEqual(fim["motivo_fim"], "sem_atividade")
        r2 = self.resumo(tid)
        self.assertEqual(r2["estado"], "concluido", "fechar os chips não reacende o SUBAG")
        self.assertEqual(r2["estado_desde"], r["estado_desde"], "fechar os chips não encolhe o teto (visto estável)")

    def test_subag_sem_confirmacao_por_hook_usa_o_teto_curto(self):
        """Stop com subagente running, mas nenhum SubagentStart/PostToolUse (modo exec, CLI antigo): teto curto."""
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "UserPromptSubmit", sid, prompt="x")
        self.hook(tid, "Stop", sid, background_tasks=[bg_sub("ag9")])
        self.recuar_eventos(tid, estado.SUBAG_TETO_S + 120)
        self.transcript(sid, [u("x")], idade_s=estado.SUBAG_TETO_S + 120)
        self.assertEqual(self.resumo(tid)["detalhe_codigo"], "subagentes_sem_atividade")

    def test_subagentstop_tira_a_confirmacao(self):
        t = self.abrir()
        tid, sid = t["tid"], t["session_id"]
        self.hook(tid, "SubagentStart", sid, agent_id="ag2", agent_type="general-purpose")
        self.assertEqual(self.store.subagentes_confirmados(tid, ["ag2"]), 1)
        self.assertEqual(self.store.subagentes_confirmados(tid, ["outro"]), 0)
        self.assertEqual(self.store.subagentes_confirmados(tid), 1)
        self.hook(tid, "SubagentStop", sid, agent_id="ag2", agent_type="general-purpose")
        self.assertEqual(self.store.subagentes_confirmados(tid, ["ag2"]), 0)
        self.assertEqual(self.store.subagentes_confirmados(tid), 0)


class PromptInicialTests(ApiBase):
    def test_prompt_vai_na_linha_do_cli(self):
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "prompt": "use o subagente ws:Revisor"})
        self.assertEqual(r.status_code, 200, r.text)
        linha = self.app.state.terminais.lancados[-1].linha
        self.assertIn("use o subagente ws:Revisor", linha)

    def test_prompt_vazio_e_ignorado_e_fora_do_novo_recusa(self):
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "prompt": "   "})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "shell", "prompt": "oi"})
        self.assertEqual(r.status_code, 400, r.text)


class ValidacaoTests(ApiBase):
    def test_422_traduzido(self):
        t = self.abrir()
        r = self.cli.post(f"/api/terminais/{t['tid']}/estado", json={})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json()["detail"], "Requisição inválida: estado.")
        self.assertEqual(r.json()["campos"], ["estado"])
        r = self.cli.post(f"/api/terminais/{t['tid']}/estado", json={}, headers={"X-CO-Lang": "en"})
        self.assertEqual(r.json()["detail"], "Invalid request: estado.")
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"cols": "muitas"})
        self.assertEqual((r.status_code, r.json()["campos"]), (422, ["cols"]))

    def test_422_json_malformado_e_preferencia_salva(self):
        t = self.abrir()
        url = f"/api/terminais/{t['tid']}/estado"
        r = self.cli.post(url, content=b"{nao json", headers={"content-type": "application/json"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(r.json(), {"detail": "Requisição inválida: o corpo não é um JSON válido.", "campos": ["body"]})
        # sem X-CO-Lang: vale o idioma salvo do app
        self.assertEqual(self.cli.put("/api/preferencias/idioma", json={"idioma": "en"}).status_code, 200)
        r = self.cli.post(url, json={})
        self.assertEqual(r.json()["detail"], "Invalid request: estado.")
        r = self.cli.post(url, content=b"[", headers={"content-type": "application/json"})
        self.assertEqual(r.json()["detail"], "Invalid request: the body isn't valid JSON.")


# ---- 6. json MCP de túnel órfão ---------------------------------------------------------------------


class OrfaosTests(TesteIsolado):
    def gravar(self, tid, porta=None):
        pasta = launcher.pasta_tunel()
        pasta.mkdir(parents=True, exist_ok=True)
        env = {"CO_TID": tid, **({"CO_HOOK_PORTA": str(porta)} if porta else {})}
        p = pasta / f"mcp-{tid}.json"
        p.write_text(json.dumps({"mcpServers": {"cais": {"type": "stdio", "env": env}}}), encoding="utf-8")
        return p

    def test_apaga_os_de_abas_mortas(self):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        viva_porta = srv.getsockname()[1]
        try:
            velho = self.gravar("velho")
            propria = self.gravar("propria", porta=viva_porta)  # porta deste app: é dele, de um crash
            aberta = self.gravar("aberta")
            (launcher.pasta_tunel() / "mcp-quebrado.json").write_text("{nao é json", encoding="utf-8")
            apagados = launcher.limpar_configs_tunel_orfas({"aberta"}, porta_propria=viva_porta)
            self.assertEqual(set(apagados), {"velho", "propria", "quebrado"})
            self.assertTrue(aberta.exists())
            self.assertFalse(velho.exists() or propria.exists())
            # porta de OUTRO app vivo na mesma pasta de dados: fica
            viva = self.gravar("de-outro-app", porta=viva_porta)
            self.assertEqual(launcher.limpar_configs_tunel_orfas({"aberta"}, porta_propria=None), [])
            self.assertTrue(viva.exists())
        finally:
            srv.close()
        # a porta do outro app parou de responder (e não é a deste): o arquivo é órfão
        self.assertEqual(launcher.limpar_configs_tunel_orfas({"aberta"}, porta_propria=None), ["de-outro-app"])
        self.assertFalse(viva.exists())

    def test_criar_app_limpa_na_subida(self):
        p = self.gravar("crash")
        app = criar_app(token=TOKEN)
        try:
            self.assertFalse(p.exists())
        finally:
            app.state.store.close()

    def test_json_real_de_aba_com_token_some_apos_crash(self):
        """O arquivo como o launcher grava (token do app + porta de um app que morreu): a próxima partida apaga."""
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        porta_morta = srv.getsockname()[1]
        srv.close()  # o app do crash não ouve mais nessa porta
        ctx = launcher.contexto_tunel("abacrash", porta_morta, "token-da-execucao-morta")
        caminho = Path(ctx["mcp_config"])
        self.assertIn("token-da-execucao-morta", caminho.read_text(encoding="utf-8"))
        app = criar_app(token=TOKEN)
        try:
            self.assertFalse(caminho.exists())
        finally:
            app.state.store.close()


# ---- 2. push SSE -----------------------------------------------------------------------------------


class BarramentoTests(TesteIsolado):
    def test_publica_de_outra_thread_e_cancela(self):
        async def cenario():
            b = push.Barramento()
            sub = b.assinar()
            self.assertEqual(b.assinantes, 1)
            threading.Thread(target=lambda: b.publicar("visto", "t1", nada=None)).start()
            item = await sub.proximo(2.0)
            self.assertEqual(item, {"tipo": "visto", "tid": "t1"})
            self.assertIsNone(await sub.proximo(0.01))
            b.cancelar(sub)
            self.assertEqual(b.assinantes, 0)
            self.assertEqual(b.publicar("visto", "t1"), 0)

        asyncio.run(cenario())

    def test_fila_cheia_vira_ressincronizar(self):
        async def cenario():
            b = push.Barramento()
            sub = b.assinar(maximo=2)
            for i in range(5):
                b.publicar("evento", f"t{i}")
            await asyncio.sleep(0)  # call_soon_threadsafe roda no próximo giro do loop
            itens = [await sub.proximo(0.1) for _ in range(3)]
            self.assertEqual([x["tid"] for x in itens[:2]], ["t0", "t1"])
            self.assertEqual(itens[2], {"tipo": push.RESSINCRONIZAR})

        asyncio.run(cenario())

    def test_loop_fechado_nao_derruba_quem_publica(self):
        b = push.Barramento()

        async def assinar():
            return b.assinar()

        loop = asyncio.new_event_loop()
        loop.run_until_complete(assinar())
        loop.close()
        self.assertEqual(b.publicar("x"), 0)
        self.assertEqual(b.assinantes, 0)

    def test_formatar(self):
        self.assertEqual(push.formatar({"tipo": "ping"}), 'data: {"tipo":"ping"}\n\n')


class StreamTests(ApiBase):
    def setUp(self) -> None:
        super().setUp()
        self.app.state.sse_tick_s = 0.02
        self.app.state.sse_prazo_s = 10.0  # rede contra pendurar a suíte

    def ler_stream(self, limite, acao=None):
        """Abre o stream (bloqueia até `limite` mensagens); `acao` roda numa thread quando o stream já sabe de onde partir.

        Só a assinatura não basta: o stream assina e depois lê o último evento gravado; um evento entre as duas coisas conta
        como antigo (no app não se perde, o "ola" manda ressincronizar) e, com a máquina carregada, o teste falhava."""
        self.app.state.sse_limite = limite
        erro = []
        store, partiu = self.app.state.store, threading.Event()
        ultimo = store.ultimo_evento_global

        def ultimo_e_avisa():
            try:
                return ultimo()
            finally:
                partiu.set()

        def rodar():
            partiu.wait(5)
            try:
                acao()
            except Exception as exc:  # noqa: BLE001
                erro.append(exc)

        th = threading.Thread(target=rodar) if acao else None
        if th:
            th.start()
        with mock.patch.object(store, "ultimo_evento_global", ultimo_e_avisa):
            r = self.cli.get("/api/eventos/stream")
        if th:
            th.join(5)
        self.assertEqual(erro, [])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(self.app.state.push.assinantes, 0, "assinatura removida ao fechar o stream")
        msgs = [json.loads(l[len("data: "):]) for l in r.text.splitlines() if l.startswith("data: ")]
        return r.text, msgs

    def test_sem_token_401(self):
        r = self.cli.get("/api/eventos/stream", headers={TOKEN_HEADER: "errado"})
        self.assertEqual(r.status_code, 401)

    def test_ola_e_token_na_query(self):
        self.app.state.sse_limite = 1
        r = self.cli.get(f"/api/eventos/stream?token={TOKEN}", headers={TOKEN_HEADER: ""})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.text.startswith("retry: 3000\n"))
        self.assertIn('data: {"tipo":"ola"}', r.text)

    def test_heartbeat(self):
        self.app.state.sse_heartbeat_s = 0.05
        _, msgs = self.ler_stream(2)
        self.assertEqual([m["tipo"] for m in msgs], ["ola", "ping"])

    def test_evento_gravado_pelo_hook_exec(self):
        t = self.abrir()
        _, msgs = self.ler_stream(2, lambda: self.store.registrar_evento(
            t["session_id"], "Notification", {"notification_type": "permission_prompt"}, tid=t["tid"]))
        self.assertEqual(msgs[1], {"tipo": "evento", "tid": t["tid"], "evento": "Notification"})

    def test_evento_do_hook_http(self):
        t = self.abrir()
        cabecalhos = {"X-CO-Tid": t["tid"], "X-CO-Cli": "claude", "X-CO-Hub": str(self.hid)}
        corpo = {"session_id": t["session_id"], "hook_event_name": "UserPromptSubmit", "prompt": "oi",
                 "cwd": str(self.pasta_hub)}
        _, msgs = self.ler_stream(2, lambda: self.cli.post("/api/hook", json=corpo, headers=cabecalhos))
        self.assertEqual(msgs[1], {"tipo": "evento", "tid": t["tid"], "evento": "UserPromptSubmit"})

    def test_visto_aba_aberta_e_fechada(self):
        t = self.abrir()
        novas = []

        def acao():
            self.cli.post(f"/api/terminais/{t['tid']}/visto")
            novas.append(self.abrir()["tid"])
            self.cli.delete(f"/api/terminais/{t['tid']}")

        _, msgs = self.ler_stream(4, acao)
        self.assertEqual(msgs[1:], [{"tipo": "visto", "tid": t["tid"]}, {"tipo": "aba_aberta", "tid": novas[0]},
                                    {"tipo": "aba_fechada", "tid": t["tid"]}])

    def test_mensagem_do_tunel(self):
        a1, b1 = self.abrir()["tid"], self.abrir()["tid"]
        self.cli.post("/api/grupos-abas", json={"membros": [{"tid": a1, "posicao": 0}, {"tid": b1, "posicao": 1}]})
        _, msgs = self.ler_stream(3, lambda: self.cli.post(
            "/api/tunel/mensagens", json={"texto": "oi", "para": b1}, headers={"X-CO-Tid": a1}))
        self.assertEqual({(m["tipo"], m["tid"]) for m in msgs[1:]}, {("tunel", b1), ("tunel", a1)})
