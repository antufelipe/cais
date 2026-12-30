"""Fechar a aba: o shell sai sozinho quando o agente já saiu; à força só o que não atender."""

from __future__ import annotations

import time
import unittest
from unittest import mock

from tests.base import so_windows
from co import pty_bridge
from co.launcher import OSC_FIM, Lancamento


class Proc:
    def __init__(self, ao_sair: str = "", atende_exit: bool = True):
        self.escrito, self.vivo, self.forcado = [], True, False
        self.ao_sair, self.atende_exit, self.term = ao_sair, atende_exit, None

    def isalive(self):
        return self.vivo

    def write(self, dado):
        self.escrito.append(dado)
        if self.escrito == ["\x03", "\x03"] and self.ao_sair:
            self.term.buffer.append(self.ao_sair)
            self.term.ver_marcador(self.ao_sair)
        if dado == "exit\r" and self.atende_exit:
            self.vivo = False

    def terminate(self, force=False):
        self.forcado, self.vivo = True, False


class FecharTests(unittest.TestCase):
    def fechar(self, proc: Proc, modo: str = "novo") -> Proc:
        lanc = Lancamento(argv=["x"], cwd=".", env={}, session_id="s", modo=modo, nome=None, linha=None, comando=None)
        proc.term = pty_bridge.Terminal(tid="a", hub_id=1, titulo="t", lancamento=lanc, proc=proc)
        with mock.patch.object(pty_bridge, "ESPERA_SAIDA_CLAUDE", 0.5), mock.patch.object(pty_bridge, "ESPERA_SAIDA_SHELL", 0.2), \
                mock.patch.object(pty_bridge.segundo_plano, "da_sessao", return_value=None):
            proc.term.encerrar()
        return proc

    @so_windows("fora dele quem fecha é o terminate, que leva também o que ficou ao fundo: test_unix.AbaTests")
    def test_agente_saiu_o_shell_sai_por_conta_propria(self):
        p = self.fechar(Proc(f"\x1b]{OSC_FIM}0\x07PS C:\\x> "))
        self.assertEqual(p.escrito[-1], "exit\r")
        self.assertFalse(p.forcado)

    def test_shell_que_nao_atende_e_fechado_a_forca(self):
        inicio = time.monotonic()
        self.assertTrue(self.fechar(Proc(f"\x1b]{OSC_FIM}0\x07", atende_exit=False)).forcado)
        self.assertLess(time.monotonic() - inicio, 3)

    def test_ps_no_texto_do_agente_nao_vira_mensagem_exit(self):
        p = self.fechar(Proc("resposta com PS C:\\> no meio"))
        self.assertNotIn("exit\r", p.escrito)
        self.assertTrue(p.forcado)

    def test_terminal_simples_nao_recebe_nada_digitado(self):
        p = self.fechar(Proc(), modo="shell")
        self.assertEqual((p.escrito, p.forcado), ([], True))


if __name__ == "__main__":
    unittest.main()
