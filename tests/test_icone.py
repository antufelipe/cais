"""Ícone do app (assets/cais.ico) e aplicação tolerante a falha (co/icone.py)."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from co import icone

RAIZ = Path(__file__).resolve().parent.parent
ESPERADOS = {16, 20, 24, 32, 40, 48, 64, 128, 256}


def _tamanhos_ico(caminho: Path) -> set[int]:
    dados = caminho.read_bytes()
    reservado, tipo, n = struct.unpack_from("<HHH", dados, 0)
    assert reservado == 0 and tipo == 1, "cabeçalho ICO inválido"
    tamanhos = set()
    for i in range(n):
        w, h = struct.unpack_from("<BB", dados, 6 + 16 * i)
        w, h = w or 256, h or 256  # 0 no diretório significa 256
        assert w == h
        tamanhos.add(w)
    return tamanhos


class TestArquivosIcone(unittest.TestCase):
    def test_ico_tem_todos_os_tamanhos(self):
        ico = RAIZ / "assets" / "cais.ico"
        self.assertTrue(ico.is_file())
        self.assertEqual(_tamanhos_ico(ico), ESPERADOS)

    def test_png_e_svg_existem(self):
        png = RAIZ / "assets" / "cais.png"
        self.assertTrue(png.is_file())
        cab = png.read_bytes()[:24]
        self.assertEqual(cab[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", cab[16:24]), (256, 256))
        self.assertIn("<svg", (RAIZ / "assets" / "cais.svg").read_text(encoding="utf-8"))

    def test_caminho_icone_aponta_para_o_ico(self):
        self.assertEqual(Path(icone.caminho_icone()), RAIZ / "assets" / "cais.ico")


class TestAplicarIcone(unittest.TestCase):
    def test_sem_janela_nao_levanta(self):
        self.assertFalse(icone.aplicar_icone(None))
        icone.registrar_icone(None)

    def test_fora_do_windows_nao_levanta(self):
        with mock.patch.object(icone.sys, "platform", "linux"):
            self.assertFalse(icone.aplicar_icone(object()))
            self.assertFalse(icone.definir_app_id())

    def test_janela_sem_handle_nem_titulo_nao_levanta(self):
        class Falsa:
            native = None
            title = None

        self.assertFalse(icone.aplicar_icone(Falsa()))

    def test_janela_com_handle_quebrado_nao_levanta(self):
        class HandleQuebrado:
            def ToInt64(self):
                raise RuntimeError("boom")

            def __int__(self):
                raise RuntimeError("boom")

        class Nativo:
            Handle = HandleQuebrado()

        class Falsa:
            native = Nativo()
            title = "titulo-que-nao-existe-cais-teste"

        self.assertFalse(icone.aplicar_icone(Falsa()))

    def test_registrar_liga_no_evento_shown(self):
        class Evento:
            def __init__(self):
                self.funcs = []

            def __iadd__(self, f):
                self.funcs.append(f)
                return self

        class Eventos:
            shown = Evento()

        class Falsa:
            events = Eventos()
            native = None
            title = None

        j = Falsa()
        icone.registrar_icone(j)
        self.assertEqual(len(j.events.shown.funcs), 1)
        j.events.shown.funcs[0]()  # sem handle: não aplica, não levanta


@unittest.skipUnless(sys.platform == "win32", "AppUserModelID é do Windows")
class TestAppUserModelId(unittest.TestCase):
    """O mesmo ID no processo da janela e no atalho do cais.py --atalho (toast e agrupamento)."""

    def test_processo_recebe_o_id_antes_da_janela(self):
        # num processo à parte: o ID explícito vale para o processo inteiro
        codigo = "from co import icone; print(icone.definir_app_id(), icone.app_id_do_processo())"
        r = subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), f"True {icone.APP_ID}", r.stderr)

    def test_app_py_define_o_id_antes_de_criar_a_janela(self):
        fonte = (RAIZ / "app.py").read_text(encoding="utf-8")
        self.assertLess(fonte.index("icone.definir_app_id()"), fonte.index("janela[\"w\"] = webview.create_window("))

    def test_atalho_ganha_o_mesmo_id(self):
        with tempfile.TemporaryDirectory() as d:
            lnk = Path(d) / "Cais teste.lnk"
            ps = (
                "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK_TESTE); "
                "$s.TargetPath = \"$env:SystemRoot\\System32\\WindowsPowerShell\\v1.0\\powershell.exe\"; $s.Save()"
            )
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
                           env={**os.environ, "LNK_TESTE": str(lnk)}, capture_output=True, timeout=60, check=True)
            self.assertTrue(lnk.is_file())
            self.assertIsNone(icone.ler_aumid_atalho(lnk), "atalho do WScript.Shell nasce sem ID")
            self.assertTrue(icone.gravar_aumid_atalho(lnk))
            self.assertEqual(icone.ler_aumid_atalho(lnk), icone.APP_ID)
            # pelo script
            r = subprocess.run([sys.executable, str(RAIZ / "co" / "icone.py"), "--atalho", str(lnk)], timeout=60)
            self.assertEqual(r.returncode, 0)
        self.assertFalse(icone.gravar_aumid_atalho(Path(d) / "nao-existe.lnk"))

    def test_criar_atalho_completo_e_por_cima_do_antigo(self):
        with tempfile.TemporaryDirectory() as d:
            lnk = Path(d) / "Cais ção.lnk"
            self.assertTrue(icone.criar_atalho(lnk, sys.executable, "velho", d, "velho"))
            self.assertTrue(icone.criar_atalho(lnk, sys.executable, '"C:\\pasta com espaço\\cais.py"', d, "Cais"))
            ps = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; $s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK_TESTE); "
                  "$s.TargetPath; $s.Arguments; $s.WorkingDirectory; $s.IconLocation; $s.Description")
            # o WScript.Shell só lê caminho na página de código do sistema: copia para um nome simples
            simples = Path(d) / "x.lnk"
            simples.write_bytes(lnk.read_bytes())
            r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps], text=True, encoding="utf-8",
                               env={**os.environ, "LNK_TESTE": str(simples)}, capture_output=True, timeout=60, check=True)
            alvo, args, pasta, ico, desc = r.stdout.strip().splitlines()
            self.assertEqual(Path(alvo).resolve(), Path(sys.executable).resolve())
            self.assertEqual((args, Path(pasta).resolve(), desc), ('"C:\\pasta com espaço\\cais.py"', Path(d).resolve(), "Cais"))
            self.assertEqual(ico, f"{icone.caminho_icone()},0")
            self.assertEqual(icone.ler_aumid_atalho(lnk), icone.APP_ID)
            self.assertFalse(icone.criar_atalho(Path(d) / "nao" / "existe.lnk", sys.executable, "", d, ""))


if __name__ == "__main__":
    unittest.main()
