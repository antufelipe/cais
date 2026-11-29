"""Estado de turno do Codex lido do PTY (co/sinais_pty.py): título OSC 0 + notificação OSC 9.

As sequências são sintéticas, na ordem observada no codex-cli 0.162 numa ConPTY (lote Codex):
- fim com texto: OSC 9 "ok" com o título ainda girando, título parado 0,6 s depois;
- fim sem texto: título parado e, no mesmo instante, OSC 9 "Agent turn complete";
- aprovação: OSC 9 "Approval requested: …" e o título "[ ! ] Action Required | …" (pisca);
- Esc: título parado, sem OSC 9.
"""

from __future__ import annotations

import threading
import time
import unittest
from unittest import mock

from tests.base import TesteIsolado
from tests.fakes import TesteApi

from co import estado, sinais_pty
from co.launcher import Lancamento
from co.pty_bridge import GerenciadorTerminais, Terminal
from co.sinais_pty import DetectorCodex, Extrator, Vigia

BEL = "\x07"


def titulo(t: str) -> str:
    return f"\x1b]0;{t}{BEL}"


def osc9(t: str) -> str:
    return f"\x1b]9;{t}{BEL}"


GIRA = "\u2834 pasta"
GIRA2 = "\u2826 Criar arquivo | pasta"
PARADO = "pasta"
PEDE = "[ ! ] Action Required | Criar arquivo | pasta"
PEDE2 = "[ . ] Action Required | Criar arquivo | pasta"


class Roteiro:
    """Detector com relógio manual: `t(x)` avança e devolve os tipos emitidos (com tick)."""

    def __init__(self) -> None:
        self.agora = 1000.0
        self.det = DetectorCodex(self.agora)
        self.eventos: list[tuple[str, dict]] = []

    def em(self, dt: float, tipo: str | None = None, valor: str = "") -> list[str]:
        self.agora += dt
        saida = self.det.tick(self.agora) if tipo is None else self.det.sinal(tipo, valor, self.agora)
        self.eventos += saida
        return [t for t, _ in saida]

    def subir(self) -> None:
        """Subida padrão: título simples, spinner da carga (MCP) e parado = pronto."""
        assert self.em(0.1, "titulo", PARADO) == []
        assert self.em(0.5, "titulo", GIRA) == [], "carga da subida não é turno"
        assert self.em(7.0, "titulo", PARADO) == []
        assert self.det.pronto


class ExtratorTests(unittest.TestCase):
    def test_caminho_rapido_e_sequencias(self):
        x = Extrator()
        self.assertEqual(x.alimentar("texto comum \x1b[31mvermelho\x1b[0m"), [])
        self.assertEqual(x.alimentar(titulo(GIRA) + "abc" + osc9("ok")), [("titulo", GIRA), ("osc9", "ok")])
        self.assertEqual(x.alimentar("\x1b]2;outro\x1b\\"), [("titulo", "outro")], "OSC 2 e terminador ST")

    def test_sequencia_partida_entre_leituras(self):
        x = Extrator()
        seq = osc9("Approval requested: echo")
        self.assertEqual(x.alimentar("antes " + seq[:7]), [])
        self.assertEqual(x.alimentar(seq[7:] + " depois"), [("osc9", "Approval requested: echo")])
        self.assertEqual(x.alimentar("fim\x1b"), [])
        self.assertEqual(x.alimentar("]0;t" + BEL), [("titulo", "t")], "ESC sozinho no fim da leitura")

    def test_ignora_osc9_do_conemu_e_outros_osc(self):
        x = Extrator()
        self.assertEqual(x.alimentar("\x1b]9;4;1;50" + BEL + "\x1b]9;9;C:\\pasta" + BEL), [])
        self.assertEqual(x.alimentar("\x1b]633;co-claude-fim;0" + BEL + "\x1b]8;;http://x" + BEL), [])

    def test_cauda_limitada(self):
        x = Extrator()
        x.alimentar("\x1b]0;" + "a" * 20000)
        self.assertLessEqual(len(x._cauda), sinais_pty.CAUDA_MAX, "sequência aberta enorme: só o começo fica")
        self.assertEqual(x.alimentar("b" * 50000), [], "o resto é pulado sem crescer a cauda")
        self.assertLessEqual(len(x._cauda), sinais_pty.CAUDA_MAX)

    def test_osc9_longo_partido_entre_leituras(self):
        resposta = "Resumo: " + "palavra " * 400  # ~3 KB: a última resposta do Codex no fim do turno
        seq = osc9(resposta)
        meio = len(seq) // 2
        x = Extrator()
        self.assertEqual(x.alimentar("saida " + seq[:meio]), [])
        achados = x.alimentar(seq[meio:] + titulo(PARADO))
        self.assertEqual([t for t, _ in achados], ["osc9", "titulo"])
        self.assertTrue(resposta.startswith(achados[0][1]) and len(achados[0][1]) > sinais_pty.MAX_TEXTO)
        # partido em três, terminador ST partido no ESC
        x = Extrator()
        seq = "\x1b]9;" + resposta + "\x1b\\"
        self.assertEqual(x.alimentar(seq[:100]), [])
        self.assertEqual(x.alimentar(seq[100:-1]), [])
        self.assertEqual([t for t, _ in x.alimentar(seq[-1:] + "depois")], ["osc9"])
        # com o detector: fim com a resposta, não "interrompido"
        r = Roteiro()
        r.subir()
        r.em(2.0, "titulo", GIRA)
        r.em(5.0, "osc9", achados[0][1])
        self.assertEqual(r.em(0.6, "titulo", PARADO), ["Stop"])
        self.assertEqual(r.eventos[-1][1]["last_assistant_message"], resposta[:sinais_pty.MAX_TEXTO].strip())

    def test_osc9_que_comeca_com_numero_e_notificacao(self):
        x = Extrator()
        self.assertEqual(x.alimentar(osc9("3; é o total") + osc9("200;ok") + osc9("4;2;30")),
                         [("osc9", "3; é o total"), ("osc9", "200;ok")], "só 9;4 (progresso) e 9;9 do ConEmu caem")


class DetectorTests(unittest.TestCase):
    def test_subida_nao_vira_trabalho_nem_pronto(self):
        r = Roteiro()
        r.subir()
        self.assertEqual(r.eventos, [])
        self.assertEqual(r.em(5.0), [])

    def test_fim_com_texto_osc9_antes_do_titulo_parado(self):
        r = Roteiro()
        r.subir()
        self.assertEqual(r.em(2.0, "titulo", GIRA), ["UserPromptSubmit"])
        self.assertEqual(r.em(1.5, "osc9", "ok"), [], "título ainda girando: espera ele dizer o que é")
        for _ in range(5):
            self.assertEqual(r.em(0.1, "titulo", "\u2826 | pasta"), [], "spinner que sobra não reabre o turno")
        self.assertEqual(r.em(0.1, "titulo", PARADO), ["Stop"])
        self.assertEqual(r.eventos[-1][1]["last_assistant_message"], "ok")
        self.assertEqual(r.em(0.02, "titulo", "Responder ok | pasta"), [])
        self.assertEqual(r.em(5.0), [], "nada de interrompido depois")

    def test_fim_sem_texto_titulo_parado_antes_do_osc9(self):
        r = Roteiro()
        r.subir()
        r.em(2.0, "titulo", GIRA2)
        self.assertEqual(r.em(3.0, "titulo", "Criar arquivo | pasta"), [], "espera o OSC 9 do fim")
        self.assertEqual(r.em(0.01, "osc9", sinais_pty.FIM_SEM_TEXTO), ["Stop"])
        self.assertIsNone(r.eventos[-1][1]["last_assistant_message"])
        self.assertNotIn("interrompido", r.eventos[-1][1])
        self.assertEqual(r.em(3.0), [])

    def test_aprovacao_pisca_e_continua(self):
        r = Roteiro()
        r.subir()
        r.em(2.0, "titulo", GIRA2)
        self.assertEqual(r.em(4.0, "osc9", 'Approval requested: "C:\\WINDOWS\\Sys...'), [])
        self.assertEqual(r.em(0.01, "titulo", PEDE), ["Notification"])
        ev = r.eventos[-1][1]
        self.assertEqual((ev["notification_type"], ev["message"]), ("permission_prompt", 'Approval requested: "C:\\WINDOWS\\Sys...'))
        for i in range(6):
            self.assertEqual(r.em(1.0, "titulo", PEDE2 if i % 2 == 0 else PEDE), [], "o pisca não repete o pedido")
        self.assertEqual(r.em(10.0, "titulo", GIRA2), ["UserPromptSubmit"])
        self.assertTrue(r.eventos[-1][1]["continuacao"])
        r.em(1.5, "titulo", "Criar arquivo | pasta")
        self.assertEqual(r.em(0.0, "osc9", sinais_pty.FIM_SEM_TEXTO), ["Stop"])

    def test_aprovacao_titulo_antes_do_osc9(self):
        r = Roteiro()
        r.subir()
        r.em(2.0, "titulo", GIRA2)
        self.assertEqual(r.em(1.0, "titulo", PEDE), [], "espera o texto do pedido")
        self.assertEqual(r.em(0.3, "osc9", "Approval requested: rm x"), ["Notification"])
        self.assertEqual(r.eventos[-1][1]["message"], "Approval requested: rm x")

    def test_aprovacao_sem_osc9_e_pergunta(self):
        r = Roteiro()
        r.subir()
        r.em(2.0, "titulo", GIRA2)
        r.em(1.0, "titulo", PEDE)
        self.assertEqual(r.em(sinais_pty.JANELA_AGUARDA_S + 0.01), ["Notification"], "sem OSC 9 (codex à mão): só o título")
        self.assertIsNone(r.eventos[-1][1]["message"])

    def test_esc_e_pedido_recusado_viram_interrompido(self):
        r = Roteiro()
        r.subir()
        r.em(2.0, "titulo", GIRA2)
        self.assertEqual(r.em(3.0, "titulo", "Criar arquivo | pasta"), [])
        self.assertEqual(r.em(sinais_pty.JANELA_FIM_S + 0.01), ["Stop"])
        self.assertTrue(r.eventos[-1][1]["interrompido"])
        # pedido recusado (Esc no diálogo): o título volta a parado sem fim de turno
        r.em(2.0, "titulo", GIRA2)
        r.em(1.0, "osc9", "Approval requested: x")
        r.em(0.0, "titulo", PEDE)
        r.em(3.0, "titulo", "Criar arquivo | pasta")
        self.assertEqual(r.em(sinais_pty.JANELA_FIM_S + 0.01), ["Stop"])
        self.assertTrue(r.eventos[-1][1]["interrompido"])

    def test_titulo_personalizado_osc9_decide_pelo_prefixo(self):
        r = Roteiro()
        r.em(0.1, "titulo", "meu titulo fixo")
        self.assertEqual(r.em(30.0, "osc9", "Approval requested: x"), [])
        self.assertEqual(r.em(sinais_pty.JANELA_OSC_S), ["Notification"])
        self.assertEqual(r.em(30.0, "osc9", "pronto, criei o arquivo"), [])
        self.assertEqual(r.em(sinais_pty.JANELA_OSC_S), ["Stop"])
        self.assertEqual(r.eventos[-1][1]["last_assistant_message"], "pronto, criei o arquivo")

    def test_sem_spinner_de_carga_conta_pronto_depois_do_prazo(self):
        r = Roteiro()
        r.em(0.1, "titulo", PARADO)
        self.assertEqual(r.em(sinais_pty.PRONTO_SEM_SPINNER_S + 1, "titulo", GIRA), ["UserPromptSubmit"])

    def test_aba_com_prompt_spinner_continuo_subida_e_turno(self):
        # captura 0.162 com prompt posicional e um servidor MCP lento: spinner 1,4 s → OSC 9 "ok" 3,8 s → parado 6,2 s
        r = Roteiro()
        r.det.reiniciar(r.agora, turno_inicial=True)
        r.em(1.0, "titulo", PARADO)
        self.assertEqual(r.em(0.5, "titulo", GIRA), ["UserPromptSubmit"], "com prompt, o primeiro spinner é o turno")
        self.assertEqual(r.em(2.4, "osc9", "ok"), [])
        self.assertEqual(r.em(sinais_pty.JANELA_OSC_S), ["Stop"])
        self.assertEqual(r.eventos[-1][1]["last_assistant_message"], "ok")
        self.assertEqual(r.em(0.5, "titulo", PARADO), [])
        self.assertEqual(r.em(5.0), [])

    def test_spinner_engolido_como_carga_osc9_depois_do_parado(self):
        # sem a marca de prompt (ou digitou durante a carga): o spinner contínuo foi tomado por carga
        r = Roteiro()
        r.em(1.0, "titulo", PARADO)
        self.assertEqual(r.em(0.4, "titulo", GIRA), [])
        self.assertEqual(r.em(5.0, "titulo", PARADO), [])
        self.assertEqual(r.em(0.01, "osc9", sinais_pty.FIM_SEM_TEXTO), ["UserPromptSubmit", "Stop"],
                         "o OSC 9 do fim prova que era turno")
        self.assertNotIn("interrompido", r.eventos[-1][1])

    def test_spinner_engolido_como_carga_osc9_antes_do_parado(self):
        r = Roteiro()
        r.em(1.0, "titulo", PARADO)
        r.em(0.4, "titulo", GIRA)
        self.assertEqual(r.em(2.0, "osc9", "ok"), [])
        self.assertEqual(r.em(0.6, "titulo", PARADO), ["UserPromptSubmit", "Stop"])
        self.assertEqual(r.eventos[-1][1]["last_assistant_message"], "ok")
        self.assertEqual(r.em(5.0), [])

    def test_carga_de_verdade_nao_vira_turno_mas_o_seguinte_sim(self):
        r = Roteiro()
        r.subir()
        self.assertEqual(r.em(5.0), [])
        self.assertEqual(r.em(1.0, "titulo", GIRA), ["UserPromptSubmit"])
        r.em(1.0, "titulo", PARADO)
        self.assertEqual(r.em(0.01, "osc9", "feito"), ["Stop"])

    def test_digitou_aos_3s_sem_spinner_de_carga(self):
        r = Roteiro()
        r.em(1.2, "titulo", PARADO)
        self.assertEqual(r.em(2.3, "titulo", GIRA), ["UserPromptSubmit"], "spinner tarde demais para ser a carga")
        r.em(2.0, "titulo", PARADO)
        self.assertEqual(r.em(0.01, "osc9", "ok"), ["Stop"])
        self.assertEqual(r.eventos[-1][1]["last_assistant_message"], "ok")

    def test_spinner_tardio_que_para_sem_fim_era_carga_volta_a_ocioso(self):
        # máquina lenta: a carga começa mais de JANELA_CARGA_S depois do título; sem OSC 9 não era turno
        r = Roteiro()
        r.em(1.0, "titulo", PARADO)
        self.assertEqual(r.em(3.0, "titulo", GIRA), ["UserPromptSubmit"])
        r.em(6.0, "titulo", PARADO)
        self.assertEqual(r.em(sinais_pty.JANELA_FIM_S + 0.01), ["SessionStart"])
        # o próximo turno de verdade segue o fluxo normal (Esc = interrompido)
        r.em(5.0, "titulo", GIRA)
        r.em(2.0, "titulo", PARADO)
        self.assertEqual(r.em(sinais_pty.JANELA_FIM_S + 0.01), ["Stop"])
        self.assertTrue(r.eventos[-1][1]["interrompido"])

    def test_ciclo_grava_inicio_so_sem_evento_do_novo(self):
        r = Roteiro()
        r.subir()
        r.em(2.0, "titulo", GIRA)
        r.em(1.0, "titulo", PARADO)
        r.em(0.01, "osc9", "ok")
        r.det.reiniciar(r.agora)  # /quit: o marcador de fim
        r.agora += 30.0
        self.assertEqual([t for t, _ in r.det.ciclo(r.agora)], ["SessionStart"], "codex à mão 30 s depois")
        self.assertEqual(r.em(0.5, "titulo", PARADO), [])
        self.assertEqual(r.em(0.5, "titulo", GIRA), [], "a carga do novo não é turno")
        self.assertEqual(r.em(6.0, "titulo", PARADO), [])
        self.assertEqual(r.em(5.0), [])
        # o novo já emitiu antes de o vigia notar o processo: o ciclo não passa por cima
        r.det.reiniciar(r.agora, turno_inicial=True)
        r.em(0.5, "titulo", GIRA)
        self.assertEqual(r.det.ciclo(r.agora + 2.0), [])

    def test_reiniciar_esquece_o_turno(self):
        r = Roteiro()
        r.subir()
        r.em(2.0, "titulo", GIRA)
        r.det.reiniciar(r.agora)
        self.assertEqual(r.em(0.1, "titulo", "Windows PowerShell"), [])
        self.assertEqual(r.em(0.5, "titulo", GIRA), [], "carga do codex novo")
        self.assertEqual(r.em(sinais_pty.JANELA_FIM_S * 3), [])
        self.assertIsNone(r.det.prazo())


class VigiaTests(unittest.TestCase):
    def test_thread_emite_e_resolve_prazos(self):
        recebidos: list[tuple[str, str, dict]] = []
        pronto = threading.Event()

        def emitir(tid, tipo, payload):
            recebidos.append((tid, tipo, payload))
            if tipo == "Stop":
                pronto.set()

        v = Vigia(emitir)
        t0 = time.time() - 100
        v.enviar("a1", "reiniciar", t0)
        v.enviar("a1", [("titulo", PARADO)], t0 + 0.1)
        v.enviar("a1", [("titulo", GIRA)], t0 + 0.5)
        v.enviar("a1", [("titulo", PARADO)], t0 + 7)
        v.enviar("a1", [("titulo", GIRA)], t0 + 9)
        v.enviar("a1", [("titulo", PARADO)], time.time())  # Esc: o prazo vence na thread, sem sinal novo
        self.assertTrue(pronto.wait(5), recebidos)
        self.assertEqual([x[1] for x in recebidos], ["UserPromptSubmit", "Stop"])
        self.assertTrue(recebidos[-1][2]["interrompido"])
        v.enviar("a1", "fechar")
        time.sleep(0.1)
        self.assertNotIn("a1", v.detectores)

    def test_erro_de_quem_grava_nao_mata_a_thread(self):
        chamadas = []

        def emitir(tid, tipo, payload):
            chamadas.append(tipo)
            raise RuntimeError("banco ocupado")

        v = Vigia(emitir)
        v.processar("x", "reiniciar", 0.0)
        v.processar("x", [("titulo", "algo")], 0.0)
        v.processar("x", [("titulo", GIRA)], 20.0)
        self.assertEqual(chamadas, ["UserPromptSubmit"])

    def test_aba_fechada_nao_recria_detector(self):
        v = Vigia(lambda *a: None)
        v.processar("f", "reiniciar", 0.0)
        v.processar("f", "fechar", 1.0)
        v.processar("f", [("titulo", GIRA)], 1.1)  # sobra lida depois do fechar
        v.processar("f", "reiniciar", 1.2)  # o marcador de fim do codex que o fechar encerrou
        v.processar("f", "ciclo", 1.3)
        self.assertEqual(v.detectores, {})
        v.processar("sem-abrir", [("titulo", GIRA)], 0.0)
        self.assertNotIn("sem-abrir", v.detectores, "só o reiniciar da abertura cria")

    def test_reiniciar_prompt_e_ciclo(self):
        recebidos = []
        v = Vigia(lambda tid, tipo, p: recebidos.append(tipo))
        v.processar("p", "reiniciar_prompt", 0.0)
        v.processar("p", [("titulo", PARADO), ("titulo", GIRA)], 1.0)
        self.assertEqual(recebidos, ["UserPromptSubmit"])
        v.processar("p", "reiniciar", 10.0)
        v.processar("p", "ciclo", 40.0)
        self.assertEqual(recebidos, ["UserPromptSubmit", "SessionStart"])


class EstadoTurnoTests(unittest.TestCase):
    def ev(self, tipo, n, **p):
        return {"id": n, "tipo": tipo, "ts": f"2026-11-29T10:00:{n:02d}+00:00", "payload": {"origem": "pty", **p}}

    def calc(self, *eventos, hooks="turno", **kw):
        return estado.calcular(list(reversed(eventos)), vivo=True, criado_em=time.time() - 60, hooks=hooks, **kw)

    def test_turno_usa_eventos_do_pty(self):
        self.assertEqual(self.calc(self.ev("UserPromptSubmit", 1))["estado"], "trabalhando")
        r = self.calc(self.ev("UserPromptSubmit", 1), self.ev("Notification", 2, notification_type="permission_prompt", message="Approval requested: x"))
        self.assertEqual((r["estado"], r["precisa_de_voce"], r["detalhe"]), ("aguardando_permissao", True, "Approval requested: x"))
        r = self.calc(self.ev("UserPromptSubmit", 1), self.ev("Stop", 3, last_assistant_message="ok"))
        self.assertEqual((r["estado"], r["detalhe"], r["detalhe_codigo"]), ("concluido", "ok", None))
        r = self.calc(self.ev("UserPromptSubmit", 1), self.ev("Stop", 3, interrompido=True))
        self.assertEqual((r["estado"], r["detalhe_codigo"]), ("concluido", estado.DET_INTERROMPIDO))

    def test_turno_sem_otimista_e_basico_continua_ignorando(self):
        r = self.calc(self.ev("Stop", 3), otimista_desde=time.time())
        self.assertEqual(r["estado"], "concluido", "sem hooks para confirmar, o otimista não vale")
        self.assertEqual(self.calc(self.ev("UserPromptSubmit", 1), hooks="basico")["estado"], "ocioso")


class TerminalSinaisTests(TesteIsolado):
    def lanc(self, sinais="codex", modo="novo"):
        return Lancamento(argv=["x"], cwd=str(self.pasta_hub), env={}, session_id=None, modo=modo, cli="codex",
                          extra={"sinais": sinais} if sinais else {})

    def test_leitora_so_enfileira_e_marcador_reinicia(self):
        enviados = []

        class VigiaFalso:
            def enviar(self, tid, sinais, agora=None):
                enviados.append(sinais)

        term = Terminal(tid="t1", hub_id=1, titulo="x", lancamento=self.lanc(), proc=None)
        term.sinais, term.vigia_sinais = Extrator(), VigiaFalso()
        term.ver_sinais("saida comum sem osc")
        self.assertEqual(enviados, [])
        term.ver_sinais(titulo(GIRA))
        self.assertEqual(enviados, [[("titulo", GIRA)]])
        term.ver_marcador("\x1b]633;co-claude-fim;0" + BEL)
        self.assertEqual(enviados[-1], "reiniciar", "o codex saiu: o próximo começa do zero")

    def test_codex_aberto_de_novo_manda_ciclo(self):
        enviados = []

        class VigiaFalso:
            def enviar(self, tid, sinais, agora=None):
                enviados.append(sinais)

        term = Terminal(tid="t2", hub_id=1, titulo="x", lancamento=self.lanc(), proc=None)
        term.sinais, term.vigia_sinais = Extrator(), VigiaFalso()
        term.observar_claude({10}, 100.0)
        self.assertEqual(enviados, [], "primeiro codex da aba: sem ciclo (o detector já começou na abertura)")
        term.observar_claude({10, 11}, 103.0)
        self.assertEqual(enviados, [], "processo filho com o antigo vivo não é reabertura")
        term.ver_marcador("\x1b]633;co-claude-fim;0" + BEL, agora=110.0)  # /quit
        term.observar_claude(set(), 112.0)
        term.observar_claude({20}, 140.0)  # `codex` à mão 30 s depois
        self.assertEqual(enviados, ["reiniciar", "ciclo"])
        # kill e reabertura entre duas passadas (saída não vista): reinicia antes do ciclo
        term.observar_claude({30}, 143.0)
        self.assertEqual(enviados[-2:], ["reiniciar", "ciclo"])
        self.assertEqual(len(enviados), 4)

    def test_fechar_desliga_os_sinais_da_aba(self):
        g = GerenciadorTerminais()
        enviados = []

        class VigiaFalso:
            def enviar(self, tid, sinais, agora=None):
                enviados.append(sinais)

        class ProcFalso:
            pid = None

        term = Terminal(tid="t3", hub_id=1, titulo="x", lancamento=self.lanc(), proc=ProcFalso())
        term.sinais, term.vigia_sinais = Extrator(), VigiaFalso()
        term.encerrar = lambda *a, **k: None
        g.terminais["t3"] = term
        g.fechar("t3", esperar=True)
        self.assertEqual(enviados, ["fechar"])
        term.ver_sinais(titulo(GIRA))
        term.reiniciar_sinais(1.0)
        self.assertEqual(enviados, ["fechar"], "sobras da leitora depois do fechar não chegam ao vigia")
        g._parar.set()

    def test_abrir_liga_o_extrator_so_na_aba_com_sinais(self):
        class ProcMudo:
            pid = None

            def read(self, n):
                raise EOFError

            def isalive(self):
                return False

        g = GerenciadorTerminais()
        with mock.patch("co.pty_bridge.PtyProcess.spawn", return_value=ProcMudo()):
            codex = g.abrir(1, "c", self.lanc())
            outro = g.abrir(1, "g", self.lanc(sinais=None))
            shell = g.abrir(1, "s", self.lanc(modo="shell"))
        self.assertIsInstance(codex.sinais, Extrator)
        self.assertIs(codex.vigia_sinais, g._vigia_sinais())
        self.assertIsNone(outro.sinais)
        self.assertIsNone(shell.sinais)
        g._parar.set()

    def test_gerenciador_liga_so_para_aba_com_sinais(self):
        g = GerenciadorTerminais()
        self.assertIsNotNone(g._vigia_sinais())
        self.assertIs(g._vigia_sinais(), g._vigia_sinais())
        recebidos = []
        g.ao_sinal = lambda *a: recebidos.append(a)
        g._emitir_sinal("ausente", "Stop", {})
        self.assertEqual(recebidos, [], "aba fechada não grava")


class ServidorSinaisTests(TesteApi):
    def test_eventos_do_pty_mudam_o_estado_da_aba_codex(self):
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "cli": "codex"})
        self.assertEqual(r.status_code, 200, r.text)
        tid = r.json()["tid"]
        self.assertEqual(self.app.state.terminais.lancados[-1].extra.get("sinais"), "codex")
        gravar = self.app.state.gravar_sinal

        def em_thread(tipo, payload):  # como o vigia: outra thread, conexão própria fechada no fim
            th = threading.Thread(target=gravar, args=(tid, tipo, payload))
            th.start()
            th.join(5)

        estado_de = lambda: self.terminais()[tid]  # noqa: E731
        self.assertEqual(estado_de()["estado"], "ocioso")
        em_thread("UserPromptSubmit", {"origem": "pty"})
        self.assertEqual(estado_de()["estado"], "trabalhando")
        em_thread("Notification", {"origem": "pty", "notification_type": "permission_prompt", "message": "Approval requested: x"})
        e = estado_de()
        self.assertEqual((e["estado"], e["precisa_de_voce"]), ("aguardando_permissao", True))
        em_thread("Stop", {"origem": "pty", "last_assistant_message": "feito"})
        e = estado_de()
        self.assertEqual((e["estado"], e["detalhe"]), ("concluido", "feito"))
        em_thread("Stop", {"origem": "pty"})
        gravar("nao-existe", "Stop", {})  # aba desconhecida: ignora
        self.assertEqual(self.store.ultimo_evento_id("nao-existe"), 0)


if __name__ == "__main__":
    unittest.main()
