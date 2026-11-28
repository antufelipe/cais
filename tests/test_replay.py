"""Replay da reconexão sem consultas ao terminal: o xterm não pode responder de novo (e "digitar" no prompt)."""

from __future__ import annotations

import unittest

from tests.fakes import TOKEN, TesteApi

from co.pty_bridge import sem_consultas


class SemConsultasTests(unittest.TestCase):
    def test_remove_da_e_dsr_e_mantem_o_resto(self):
        bruto = "PS C:\\>\x1b[c ok \x1b[0c\x1b[>c\x1b[=c\x1b[6n\x1b[5n fim"
        self.assertEqual(sem_consultas(bruto), "PS C:\\> ok  fim")

    def test_nao_toca_em_cores_cursor_nem_em_respostas_gravadas(self):
        for texto in ("\x1b[31mvermelho\x1b[0m", "\x1b[2J\x1b[H", "\x1b[?1;2c", "\x1b[12;40R", "\x1b[10C", "sem escape"):
            self.assertEqual(sem_consultas(texto), texto, repr(texto))


class ReplayNoWebsocketTests(TesteApi):
    def test_historico_chega_sem_consultas(self):
        tid = self.abrir(modo="shell")["tid"]
        term = self.app.state.terminais.obter(tid)
        term._publicar("PS C:\\>\x1b[c\x1b[6n pronto")
        with self.cli.websocket_connect(f"/ws/terminais/{tid}?token={TOKEN}") as ws:
            self.assertEqual(ws.receive_text(), "PS C:\\> pronto")


if __name__ == "__main__":
    unittest.main()
