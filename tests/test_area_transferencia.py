from __future__ import annotations

import sys
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from tests.base import TesteIsolado

from co import area_transferencia
from co.server import TOKEN_HEADER, criar_app


class AreaTransferenciaTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.app = criar_app(token="t")
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = "t"

    def tearDown(self) -> None:
        self.app.state.store.close()
        super().tearDown()

    def test_rota_exige_token(self):
        self.assertEqual(TestClient(self.app).get("/api/area-de-transferencia").status_code, 401)

    def test_rota_devolve_o_que_o_modulo_le(self):
        lido = {"texto": "linha um\r\nlinha dois", "tem_imagem": False, "tem_arquivos": False}
        with mock.patch.object(area_transferencia, "ler", return_value=lido):
            self.assertEqual(self.cli.get("/api/area-de-transferencia").json(), lido)

    def test_fora_do_windows_indisponivel(self):
        # o Mac tem leitura própria (tests/test_mac.py): sem fingir outro sistema, este teste leria a área de transferência da pessoa
        with mock.patch.object(area_transferencia.sys, "platform", "linux"), mock.patch.object(area_transferencia, "_api", return_value=None):
            self.assertEqual(area_transferencia.ler()["erro"], "indisponivel")

    @unittest.skipUnless(sys.platform == "win32", "só no Windows")
    def test_leitura_real_nao_quebra(self):
        """Só lê (nunca escreve): o formato da resposta vale com qualquer conteúdo."""
        r = area_transferencia.ler()
        self.assertIn("tem_imagem", r)
        self.assertTrue(r["texto"] is None or isinstance(r["texto"], str))
