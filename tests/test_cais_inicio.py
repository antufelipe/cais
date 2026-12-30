"""cais.py: abrir pelo código-fonte sem PowerShell no caminho."""

from __future__ import annotations

import contextlib
import io
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import cais
from tests.base import WINDOWS, so_windows
from tests.fakes import TesteIsolado


class InicioTests(TesteIsolado):
    def setUp(self):
        super().setUp()
        self.raiz = self.tmp / "Ilha d'Água & cia"
        venv = self.raiz / ".venv" / "Scripts"
        venv.mkdir(parents=True)
        (venv / "python.exe").write_bytes(b"")
        (self.raiz / "requirements.txt").write_text("x\n", encoding="utf-8")
        self.local = self.tmp / "local"
        self.local.mkdir()
        self.rodados: list[list[str]] = []
        self.abertos: list[tuple[list[str], dict]] = []
        for nome, valor in {"RAIZ": self.raiz, "VENV": self.raiz / ".venv", "PY": venv / "python.exe", "PYW": venv / "pythonw.exe",
                            "REQUISITOS": self.raiz / "requirements.txt", "MARCA": self.raiz / ".venv" / ".requirements.sha256"}.items():
            self._p(mock.patch.object(cais, nome, valor))
        self._p(mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.local)}))
        os.environ.pop("CO_DATA_DIR", None)
        self.codigo = 0
        self._p(mock.patch.object(cais.subprocess, "run", side_effect=self._run))
        self._p(mock.patch.object(cais.subprocess, "Popen", side_effect=lambda a, **k: self.abertos.append((a, k))))

    def _p(self, p):
        p.start()
        self.addCleanup(p.stop)

    def _run(self, a, **k):
        self.rodados.append(a)
        return subprocess.CompletedProcess(a, self.codigo)

    def main(self, *argv):
        self.saida = io.StringIO()
        with contextlib.redirect_stdout(self.saida):
            return cais.main(list(argv))

    def test_instala_uma_vez_e_de_novo_quando_requirements_muda(self):
        # no macOS o pip roda duas vezes (os dois locks) e a primeira refaz o ambiente
        venv, pip = ["-m", "venv", "--clear"], ["-m", "pip", "install"]
        for mac, primeira, de_novo in ((False, [pip], [pip]), (True, [venv, pip, pip], [pip, pip])):
            with self.subTest(mac=mac), mock.patch.object(cais, "MAC", mac):
                cais.MARCA.unlink(missing_ok=True)
                self.rodados.clear()
                self.assertEqual(self.main(), 0)
                self.assertEqual([a[1:4] for a in self.rodados], primeira)
                self.assertEqual(self.abertos[-1][0], [str(cais.PYW if WINDOWS else cais.PY), str(self.raiz / ("cais.py" if WINDOWS else "app.py"))])
                self.rodados.clear()
                self.main()
                self.assertEqual(self.rodados, [], "a lista não mudou: nada a instalar")
                cais.REQUISITOS.write_text(f"y{mac}\n", encoding="utf-8")
                self.main()
                self.assertEqual([a[1:4] for a in self.rodados], de_novo)

    def test_falha_do_pip_nao_marca_como_pronto(self):
        self.codigo = 1
        with self.assertRaises(cais.Falha):
            self.main()
        self.assertFalse(cais.ambiente_pronto())
        self.assertEqual(self.abertos, [])

    @so_windows("console separado; no macOS a preparação aparece no Terminal")
    def test_pelo_atalho_sem_ambiente_abre_um_console_visivel(self):
        with mock.patch.object(cais.sys, "stdout", None):
            self.assertEqual(cais.main([]), 0)
        self.assertEqual(self.rodados, [])
        a, k = self.abertos[0]
        self.assertEqual((a, k["creationflags"]), ([str(cais.PY), str(self.raiz / "cais.py")], subprocess.CREATE_NEW_CONSOLE))

    def test_dados_ignora_a_pasta_da_versao_antiga_e_copia_o_banco(self):
        antigo = self.local / "CentroOperacoes"
        antigo.mkdir()
        with contextlib.closing(sqlite3.connect(antigo / "centro.db")) as b, b:
            b.execute("create table t(x)")
            b.execute("insert into t values (7)")
        antes = (antigo / "centro.db").read_bytes()
        os.environ["CO_DATA_DIR"] = str(antigo)
        self.main()
        self.assertEqual(os.environ["CO_DATA_DIR"], str(self.local / "Cais"))
        with contextlib.closing(sqlite3.connect(self.local / "Cais" / "centro.db")) as b:
            self.assertEqual(b.execute("select x from t").fetchall(), [(7,)])
        self.assertEqual((antigo / "centro.db").read_bytes(), antes)
        self.assertEqual([p.name for p in (self.local / "Cais").iterdir()], ["centro.db"])

    def test_banco_antigo_estragado_nao_deixa_lixo(self):
        (self.local / "CentroOperacoes").mkdir()
        (self.local / "CentroOperacoes" / "centro.db").write_bytes(b"lixo" * 500)
        self.assertEqual(self.main(), 0)
        self.assertEqual(list((self.local / "Cais").iterdir()), [])
        self.assertIn("AVISO", self.saida.getvalue())

    def test_formas_antigas_do_ps1(self):
        op = cais.argumentos(["-Atalho", "-Console", "-Navegador"])
        self.assertTrue(op.atalho and op.console and op.navegador)
        self.assertTrue(cais.argumentos(["-RemoverProtocolo"]).remover_protocolo)

    @so_windows("atalho .lnk; no macOS é o Cais.app, em test_mac")
    def test_atalho_aponta_direto_para_o_pythonw(self):
        from co import icone, protocolo
        feitos = []
        with mock.patch.object(icone, "pasta_da_area_de_trabalho", return_value=self.tmp), \
                mock.patch.object(icone, "criar_atalho", side_effect=lambda *a: feitos.append(a) or True), \
                mock.patch.object(protocolo, "registrar_protocolo", side_effect=lambda *a: feitos.append(a) or (True, "ok")):
            self.assertEqual(self.main("--atalho"), 0)
        self.assertEqual(feitos[0][:4], (self.tmp / "Cais.lnk", cais.PYW, f'"{self.raiz / "cais.py"}"', self.raiz))
        self.assertEqual(feitos[1], (cais.PYW, os.path.abspath(self.local / "Cais")))


@unittest.skipUnless(sys.platform == "win32", "só no Windows")
class CmdTests(unittest.TestCase):
    def test_o_cmd_chega_no_cais_py(self):
        raiz = Path(cais.__file__).resolve().parent
        r = subprocess.run(["cmd.exe", "/d", "/c", str(raiz / "Iniciar-Cais.cmd"), "--help"], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        self.assertIn(b"--remover-protocolo", r.stdout)
        self.assertEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
