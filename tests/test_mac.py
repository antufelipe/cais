"""As peças do macOS (co/mac.py e companhia) com o AppKit e o osascript trocados por objetos falsos. Roda em qualquer sistema.

Prova que o Cais chama o que a documentação manda, com os dados certos. Não prova que o macOS responde como esperado."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import unicodedata
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests import AbriuDeVerdade
from tests.base import WINDOWS, TesteIsolado
from tests.fakes import TesteApi, escrever_jsonl, u
from tests.test_bordo import resultado, uso_ferramenta

from co import sessions, anexos, area_transferencia, avisos, bordo, caminhos, git_leitura, icone, mac, membros, repo, shell_posix
from co import __version__

RAIZ = Path(__file__).resolve().parents[1]


def _carregar(arq: Path):
    spec = importlib.util.spec_from_file_location(arq.stem, arq)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class Kit:
    """O pedaço do AppKit que o Cais usa."""

    NSPasteboardTypeString, NSPasteboardTypePNG, NSPasteboardTypeTIFF = "texto", "png", "tiff"
    NSPasteboardURLReadingFileURLsOnlyKey, NSBitmapImageFileTypePNG, NSURL = "so-arquivos", 4, "NSURL"
    NSApplicationWillTerminateNotification = "vai-encerrar"

    def __init__(self, area=None, arquivos=(), ativo=False):
        self.area, self.arquivos, self.ativo = area or {}, arquivos, ativo
        self.selos: list = []
        self.pulos: list = []
        self.observadores: dict = {}
        kit = self
        app = SimpleNamespace(
            isActive=lambda: kit.ativo, dockTile=lambda: SimpleNamespace(setBadgeLabel_=kit.selos.append),
            requestUserAttention_=lambda t: kit.pulos.append(("pula", t)) or 7, cancelUserAttentionRequest_=lambda i: kit.pulos.append(("para", i)))
        self.NSApplication = SimpleNamespace(sharedApplication=lambda: app)
        self.NSPasteboard = SimpleNamespace(generalPasteboard=lambda: kit)
        self.NSBitmapImageRep = SimpleNamespace(imageRepWithData_=lambda d: SimpleNamespace(
            representationUsingType_properties_=lambda tipo, _p: b"PNG de " + d if tipo == 4 else None))
        self.NSNotificationCenter = SimpleNamespace(defaultCenter=lambda: SimpleNamespace(
            addObserverForName_object_queue_usingBlock_=lambda nome, o, q, fn: kit.observadores.__setitem__(nome, fn)))

    def stringForType_(self, tipo):
        return self.area.get(tipo)

    dataForType_ = stringForType_

    def availableTypeFromArray_(self, tipos):
        return next((t for t in tipos if t in self.area), None)

    def readObjectsForClasses_options_(self, classes, opcoes):
        assert classes == ["NSURL"] and opcoes == {"so-arquivos": True}
        return [SimpleNamespace(path=lambda a=a: a) for a in self.arquivos]


@contextlib.contextmanager
def no_mac(kit: Kit | None = None):
    kit = kit or Kit()
    with mock.patch.object(sys, "platform", "darwin"), mock.patch.dict(sys.modules, {
            "AppKit": kit, "PyObjCTools": SimpleNamespace(AppHelper=SimpleNamespace(callAfter=lambda fn, *a: fn(*a)))}):
        yield kit


class AreaDeTransferenciaTests(TesteIsolado):
    def test_texto_imagem_e_arquivos(self):
        with no_mac(Kit({"texto": "olá"})):
            self.assertEqual(area_transferencia.ler(), {"texto": "olá", "tem_imagem": False, "tem_arquivos": False})
            self.assertIsNone(area_transferencia.ler_arquivos())
        with no_mac(Kit({"tiff": b"T"}, ["/Users/x/a b.txt"])):
            self.assertEqual(area_transferencia.ler(), {"texto": None, "tem_imagem": True, "tem_arquivos": True})
            self.assertEqual(area_transferencia.ler_arquivos(), ["/Users/x/a b.txt"])

    def test_imagem_vira_png(self):
        for area, esperado in (({"png": b"P"}, b"P"), ({"tiff": b"T"}, b"PNG de T"), ({"texto": "x"}, None)):
            destino = self.tmp / "saida.png"
            destino.unlink(missing_ok=True)
            with no_mac(Kit(area)):
                self.assertEqual(area_transferencia.salvar_imagem_png(str(destino)), esperado is not None)
            self.assertEqual(destino.read_bytes() if destino.exists() else None, esperado)

    def test_sem_appkit_nao_quebra(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.dict(sys.modules, {"AppKit": None}):
            self.assertEqual(area_transferencia.ler()["erro"], "indisponivel")
            self.assertIsNone(area_transferencia.ler_arquivos())
            self.assertFalse(area_transferencia.salvar_imagem_png(str(self.tmp / "x.png")))


class AvisosTests(unittest.TestCase):
    def test_foco_e_dock(self):
        kit = Kit()
        with no_mac(kit):
            a = mac.novos_avisos()
            self.assertIsInstance(a, mac.AvisosMac)
            self.assertFalse(a.foco_no_app())
            kit.ativo = True
            self.assertTrue(a.foco_no_app())
            self.assertTrue(a.piscar(11))
            a._parar_piscar(11)
        self.assertEqual(kit.pulos, [("pula", 0), ("para", 7)])

    def test_selo_soma_as_janelas(self):
        kit = Kit()
        with no_mac(kit):
            selo = mac.SeloDock()
            self.assertEqual([selo.aplicar(1, 2), selo.aplicar(1, 2), selo.aplicar(2, 3), selo.aplicar(None, 9)], ["ok", "repetido", "ok", ""])
            selo.esquecer(1)
            selo.aplicar(2, 0)
        self.assertEqual(kit.selos, ["2", "5", "3", None])

    def test_texto_do_agente_nunca_entra_no_script_nem_nos_argumentos(self):
        ruim = '"); $.system("touch /tmp/x"); ("'
        with no_mac(), mock.patch.object(mac.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
            self.assertTrue(mac.AvisosMac()._mostrar_toast(ruim, "corpo", "tag", "aabbccddeeff"))
        args, kw = run.call_args
        self.assertEqual(args[0][:4], ["/usr/bin/osascript", "-l", "JavaScript", "-e"])
        self.assertNotIn("touch", " ".join(args[0]))
        self.assertEqual((kw["env"]["CAIS_AVISO_TITULO"], kw["env"]["CAIS_AVISO_CORPO"]), (ruim, "corpo"))
        self.assertFalse(kw.get("shell"))

    def test_fora_do_mac_segue_igual(self):
        with mock.patch.object(sys, "platform", "win32"):
            self.assertIs(type(mac.novos_avisos()), avisos.Avisos)

    def test_janela_vira_um_numero(self):
        with mock.patch.object(sys, "platform", "darwin"):
            w = object()
            self.assertEqual(icone._hwnd_da_janela(w), icone._hwnd_da_janela(w))
            self.assertIsNone(icone._hwnd_da_janela(None))

    def test_encerrar_pelo_sistema_roda_a_limpeza(self):
        feito = []
        with no_mac() as kit:
            mac.ao_encerrar(lambda: feito.append(1))
            kit.observadores["vai-encerrar"](None)
        self.assertEqual(feito, [1])


class AbrirTests(TesteIsolado):
    def abrir(self, tipo, alvo, codigo=0):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(repo, "MAC", True), \
                mock.patch.object(repo.subprocess, "run", return_value=SimpleNamespace(returncode=codigo, stderr=b"nao deu")) as run:
            repo.abrir(tipo, alvo)
        return run.call_args.args[0]

    def test_open(self):
        programa = self.tmp / "Falso.app"
        programa.mkdir()
        pasta = str(self.pasta_hub.parent / "comum")
        os.mkdir(pasta)
        self.assertEqual(self.abrir("pasta", pasta), ["/usr/bin/open", pasta])
        self.assertEqual(self.abrir("arquivo", "/x/a.pdf"), ["/usr/bin/open", "/x/a.pdf"])
        self.assertEqual(self.abrir("pasta_do_arquivo", "/x/a.pdf"), ["/usr/bin/open", "-R", "/x/a.pdf"])
        self.assertEqual(self.abrir("pasta", str(programa)), ["/usr/bin/open", "-R", str(programa)], "não executa um programa")
        with self.assertRaises(OSError):
            self.abrir("arquivo", "/x/a.pdf", 1)

    def test_vscode_instalado_sem_o_code_no_path(self):
        code = self.tmp / "code"
        code.write_text("")
        for which, instalado, esperado in ((None, code, str(code)), ("/usr/local/bin/code", code, "/usr/local/bin/code"), (None, self.tmp / "nada", None)):
            with mock.patch.object(repo, "MAC", True), mock.patch.object(repo, "CODE_NO_MAC", str(instalado)), \
                    mock.patch.object(repo.shutil, "which", return_value=which), mock.patch.object(repo.subprocess, "Popen") as popen:
                if esperado:
                    repo.abrir("vscode_arquivo", "/x/a.py")
                    self.assertEqual(popen.call_args.args[0], [esperado, "-g", "/x/a.py"])
                else:
                    self.assertRaises(FileNotFoundError, repo.abrir, "vscode_arquivo", "/x/a.py")
                    popen.assert_not_called()

    def test_a_suite_nao_abre_programa_de_verdade(self):
        for args in (["/usr/bin/open", "/x"], [r"C:\VS Code\bin\code.cmd", "x"], ["osascript", "-e", "1"], 'explorer.exe /select,"C:\\x"'):
            if WINDOWS or isinstance(args, list):
                with self.assertRaises(AbriuDeVerdade):
                    subprocess.Popen(args)
        with self.assertRaises(AbriuDeVerdade):
            sys.audit("webbrowser.open", "https://exemplo.test")

    def test_o_que_o_mac_executa_e_recusado(self):
        script = self.tmp / "instalar"
        script.write_bytes(b"#!/bin/sh\n")
        script.chmod(0o755)
        with mock.patch.object(anexos, "_WINDOWS", False):
            for nome in ("a.command", "a.pkg", "A.DMG", "x.app", "x.terminal", "x.webloc", "x.mobileconfig", "x.sh"):
                self.assertEqual(anexos.nivel_abrir(str(self.tmp / nome)), "recusar", nome)
            with mock.patch.object(anexos.os, "access", return_value=True):
                self.assertEqual(anexos.nivel_abrir(str(script)), "recusar")
                self.assertEqual(anexos.nivel_abrir(str(self.tmp / "foto.png")), "direto")
            with mock.patch.object(anexos.os, "access", return_value=False):
                self.assertEqual(anexos.nivel_abrir(str(self.tmp / "a.zip")), "confirmar")

    def test_anexos_ficam_na_pasta_de_dados(self):
        os.environ.pop(anexos.ENV_PASTA, None)
        with mock.patch.object(anexos, "_WINDOWS", False):
            self.assertEqual(anexos.pasta_base(), Path(os.environ["CO_DATA_DIR"]) / "anexos")
            self.assertFalse(anexos.fechar_existente())


class SistemaTests(TesteIsolado):
    def test_caminhos(self):
        self.assertEqual(caminhos.chave("/Users/X/Ação", "darwin"), caminhos.chave("/users/x/Ac\u0327a\u0303o", "darwin"))
        if not WINDOWS:
            self.assertNotEqual(caminhos.chave("/A", "linux"), caminhos.chave("/a", "linux"))

    def test_bordo_num_disco_que_ignora_maiusculas(self):
        """O agente pode escrever o caminho com outra caixa ou outra forma do acento: é o mesmo arquivo, dentro do Projeto."""
        base = self.tmp / "Meu Hub.Ação"
        t = self.tmp / "t.jsonl"
        outro = str(base / "Src" / "a.py").replace("Meu Hub.Ação", unicodedata.normalize("NFD", "meu hub.ação"))
        linhas = []
        for i, arq in enumerate((str(base / "Src" / "a.py"), outro)):
            linhas += [uso_ferramenta(f"e{i}", "Edit", file_path=arq, old_string="x\n", new_string="y\nz\n"), resultado(f"e{i}")]
        escrever_jsonl(t, [u("um"), *linhas])
        with mock.patch.object(sys, "platform", "darwin"):
            bordo.esquecer_memoria()
            acc = bordo.ler(t)
            (item,) = sessions.formatar_arquivos(acc["arquivos"].values(), str(base))
            (torto,) = sessions.formatar_arquivos([{**item, "caminho": outro}], str(base))
        self.assertEqual((item["relativo"], item["dentro_do_projeto"], item["edicoes"], item["adicionadas"]), ("Src/a.py", True, 2, 4))
        self.assertEqual((torto["relativo"], torto["dentro_do_projeto"]), ("Src/a.py", True))

    def test_git_da_apple_sem_as_ferramentas_nao_abre_dialogo(self):
        for codigo, esperado in ((2, False), (0, True)):
            with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(mac, "_git_ok", False), \
                    mock.patch.object(mac.os.path, "realpath", side_effect=lambda p: p), \
                    mock.patch.object(mac.subprocess, "run", return_value=SimpleNamespace(returncode=codigo)):
                self.assertEqual(mac.git_de_verdade("/usr/bin/git"), esperado)
                self.assertTrue(mac.git_de_verdade("/opt/homebrew/bin/git"))
        with mock.patch.object(mac, "git_de_verdade", return_value=False), mock.patch.object(git_leitura.shutil, "which", return_value="/usr/bin/git"):
            with self.assertRaises(git_leitura.ErroGit) as cm:
                git_leitura._executavel()
        self.assertEqual(cm.exception.motivo, "sem_git")

    def test_path_do_finder(self):
        self.assertEqual(shell_posix.ler_path("oi\n__cais_path__/a:/b__cais_path__\x1b[0m"), "/a:/b")
        self.assertIsNone(shell_posix.ler_path("nada"))
        a, b = self.tmp / "a", self.tmp / "b"
        a.mkdir()
        env = {"PATH": str(b)}
        with mock.patch.object(shell_posix, "path_do_login", return_value=os.pathsep.join([str(a), "relativa", str(self.tmp / "nao-existe")])), \
                mock.patch.object(shell_posix, "PASTAS_COMUNS", ()):
            shell_posix.completar_path(env)
        self.assertEqual(env["PATH"].split(os.pathsep), [str(a), str(b)])
        com_terminal = {"TERM": "xterm", "PATH": "/x"}
        shell_posix.completar_path(com_terminal)
        self.assertEqual(com_terminal["PATH"], "/x")

    def test_kit_do_openbot_fala_sh(self):
        with mock.patch.object(membros, "_WINDOWS", False):
            texto = membros._arquivos(membros.PASTA_SKILL)["SKILL.md"].decode("utf-8")
            atalho = membros.conteudo_atalho()
        for sobra in ("cais.cmd", "powershell", "cmd corta"):
            self.assertNotIn(sobra, texto)
        self.assertIn(".cais/cais enviar para=a1b2c3 texto=-", texto)
        self.assertTrue(atalho.startswith("#!/bin/sh\n"))


class AppTests(TesteIsolado):
    """Cais.app, Iniciar-Cais.command e cais.py no macOS. O .app é montado de verdade; abri-lo só num Mac."""

    def setUp(self):
        super().setUp()
        self.montar = _carregar(RAIZ / "packaging" / "mac" / "montar_app.py")

    def test_app_que_abre_o_codigo(self):
        app = self.tmp / "Cais.app"
        saida = mock.patch("builtins.print")
        saida.start()
        self.addCleanup(saida.stop)
        self.assertEqual(self.montar.main(["--source", "--out", str(self.tmp)]), 0)
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        self.assertEqual((info["CFBundleExecutable"], info["CFBundleShortVersionString"]), ("Cais", __version__))
        self.assertTrue(info["NSMicrophoneUsageDescription"])
        lancador = (app / "Contents" / "MacOS" / "Cais").read_bytes()
        self.assertTrue(lancador.startswith(b"#!/bin/sh\n"))
        self.assertNotIn(b"\r", lancador)
        icone_mac = (app / "Contents" / "Resources" / "Cais.icns").read_bytes()
        self.assertEqual((icone_mac[:4], int.from_bytes(icone_mac[4:8], "big"), icone_mac[8:12]), (b"icns", len(icone_mac), b"ic08"))
        self.assertEqual(self.montar.main(["--source", "--out", str(self.tmp)]), 0, "refaz por cima do próprio")
        self.assertEqual([p.name for p in self.tmp.glob("*Cais.app*")], ["Cais.app"])

    def test_nao_apaga_o_que_nao_e_dele(self):
        alheio = self.tmp / "Cais.app"
        alheio.mkdir()
        (alheio / "nota.txt").write_text("x")
        with self.assertRaises(SystemExit):
            self.montar.montar(alheio)
        self.assertEqual([p.name for p in alheio.iterdir()], ["nota.txt"])

    @unittest.skipIf(WINDOWS, "roda o lançador com o sh do sistema")
    def test_lancador_sem_a_pasta_avisa_em_vez_de_nao_abrir(self):
        lancador, falso = self.tmp / "lancador", self.tmp / "osascript"
        falso.write_text('#!/bin/sh\nprintf "%s|" "$@"\n')
        falso.chmod(0o755)
        texto = self.montar.lancador_da_fonte(self.tmp / "sumiu daqui")
        lancador.write_text(texto.replace("/usr/bin/osascript", shlex.quote(str(falso))), encoding="utf-8")
        r = subprocess.run(["sh", str(lancador)], capture_output=True, cwd=self.tmp)
        saida = r.stdout.decode("utf-8")
        self.assertTrue(saida.startswith('-e|display alert "Cais: folder not found'), r.stderr)
        self.assertEqual(saida.count('"'), 4, "um texto só, sem aspas soltas no AppleScript")
        self.assertIn("sh Iniciar-Cais.command --atalho", saida)

    def test_instalacao_interrompida_recomeca_do_zero(self):
        import cais

        venv = self.tmp / ".venv"
        py = venv / "bin" / "python"
        py.parent.mkdir(parents=True)
        py.write_bytes(b"")  # sobrou de uma instalação que não terminou: há Python, mas não a marca
        rodar = mock.patch.object(cais.subprocess, "run", return_value=SimpleNamespace(returncode=0))
        with mock.patch.multiple(cais, MAC=True, VENV=venv, PY=py, MARCA=venv / ".requirements.sha256"), rodar as run, mock.patch("builtins.print"):
            with mock.patch.object(cais, "instalar_com_hash", return_value=False), self.assertRaisesRegex(cais.Falha, "rode de novo"):
                cais.preparar_ambiente()
            self.assertEqual(run.call_args.args[0][1:], ["-m", "venv", "--clear", str(venv)])
            self.assertFalse(cais.ambiente_pronto())
            with mock.patch.object(cais, "instalar_com_hash", return_value=True):
                cais.preparar_ambiente()
            self.assertEqual(run.call_count, 2)
            self.assertTrue(cais.ambiente_pronto())
            cais.preparar_ambiente()
            self.assertEqual(run.call_count, 2, "pronto: não refaz")

    @unittest.skipUnless(shutil.which("sh"), "precisa de um sh")
    def test_caminho_com_aspas_e_espacos_no_lancador(self):
        raiz = self.tmp / "Ilha d'Água $(touch x)"
        (raiz / ".venv" / "bin").mkdir(parents=True)
        (raiz / "cais.py").write_bytes(b"")
        python = raiz / ".venv" / "bin" / "python"
        python.write_text('#!/bin/sh\nprintf "%s|" "$@"\n', encoding="utf-8", newline="\n")
        python.chmod(0o755)
        lancador = self.tmp / "lancador"
        lancador.write_text(self.montar.lancador_da_fonte(raiz), encoding="utf-8", newline="\n")
        r = subprocess.run(["sh", str(lancador)], capture_output=True, cwd=self.tmp)
        self.assertEqual(r.stdout.decode("utf-8"), f"{raiz}/cais.py|--pelo-app|", r.stderr)
        self.assertFalse((self.tmp / "x").exists())

    def test_pasta_do_claude_com_acento_do_finder(self):
        decomposto = str(self.tmp / unicodedata.normalize("NFD", "Ação"))
        with mock.patch.object(sessions.sys, "platform", "darwin"):
            self.assertTrue(sessions.slug_da_pasta(decomposto).endswith("-A--o"))

    def test_scripts_do_mac_com_fim_de_linha_do_unix(self):
        self.assertNotIn(b"\r", (RAIZ / "Iniciar-Cais.command").read_bytes())
        self.assertIn("*.command text eol=lf", (RAIZ / ".gitattributes").read_text(encoding="utf-8"))

    def test_listas_que_o_webkit_esmagaria(self):
        """Dialog só com max-height e lista com base 0%: no WebKit do macOS 26 a paleta e a busca ficavam com 10 px de lista."""
        css = (RAIZ / "static" / "app.css").read_text(encoding="utf-8")
        for lista in ("paleta-lista", "busca-resultados"):
            regra = re.search(rf"(?m)^\.{lista} {{([^}}]*)}}", css)[1]
            self.assertIn("flex: 1 1 auto;", regra, lista)

    def test_dependencias_do_mac_sao_exatas_e_conferidas(self):
        import cais

        lock = (RAIZ / "packaging" / "requirements-mac.lock").read_text(encoding="utf-8")
        windows = dict(re.findall(r"(?m)^([a-z0-9-]+)==(\S+)", (RAIZ / "packaging" / "requirements.lock").read_text(encoding="utf-8")))
        mac = dict(re.findall(r"(?m)^([a-z0-9-]+)==(\S+) --hash=sha256:[0-9a-f]{64}(?: |$)", lock))
        self.assertEqual(len(mac), len(lock.splitlines()) - 1, "linha sem versão exata ou sem hash")
        self.assertLessEqual({"ptyprocess", "pyobjc-core", "pyobjc-framework-webkit", "pywebview", "fastapi", "uvicorn", "pip"}, set(mac))
        self.assertFalse({"pywinpty", "pythonnet", "clr-loader", "httpx", "cryptography", "segno"} & set(mac))
        self.assertEqual({n: v for n, v in mac.items() if n in windows}, {n: v for n, v in windows.items() if n in mac})
        with mock.patch.object(cais.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run:
            self.assertTrue(cais.instalar_com_hash(Path("py")))
        self.assertEqual(run.call_count, 2)
        for chamada in run.call_args_list:
            self.assertLessEqual({"--require-hashes", "--no-deps", "--only-binary"}, set(chamada.args[0]))
        with mock.patch.object(cais.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
            self.assertFalse(cais.instalar_com_hash(Path("py")))

    def test_python_novo_demais_no_mac_avisa_antes_de_instalar(self):
        import cais

        with mock.patch.object(cais, "MAC", True), mock.patch.object(cais, "PY", self.tmp / "nao-ha"), \
                mock.patch.object(cais.sys, "version_info", (3, 16, 0)), mock.patch.object(cais.subprocess, "run") as run:
            with self.assertRaisesRegex(cais.Falha, "3.14"):
                cais.preparar_ambiente()
        run.assert_not_called()

    def test_cais_py_no_mac(self):
        import cais

        with mock.patch.object(cais, "WINDOWS", False), mock.patch.object(cais, "preparar_ambiente"), \
                mock.patch.object(cais.subprocess, "Popen") as popen, mock.patch.object(cais.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as run, \
                mock.patch.object(cais.os, "execv") as execv, mock.patch.object(cais.os, "chdir"), mock.patch("builtins.print"):
            self.assertEqual(cais.main(["--atalho"]), 0)
            self.assertEqual(run.call_args.args[0][1:], [str(cais.RAIZ / "packaging" / "mac" / "montar_app.py"), "--source"])
            self.assertEqual(popen.call_args.args[0], [str(cais.PY), str(cais.RAIZ / "app.py")])
            self.assertTrue(popen.call_args.kwargs["start_new_session"])
            self.assertEqual(cais.main(["--remover-protocolo"]), 0)
            with mock.patch.object(cais, "ambiente_pronto", return_value=True):
                cais.main(["--pelo-app"])
            execv.assert_called_once_with(cais.PY, [str(cais.PY), str(cais.RAIZ / "app.py")])
            with mock.patch.object(cais, "ambiente_pronto", return_value=False):
                cais.main(["--pelo-app"])
            self.assertEqual(run.call_args.args[0][:3], ["/usr/bin/open", "-a", "Terminal"])


@unittest.skipUnless(shutil.which("node"), "precisa do node (só para testar; o app não usa)")
class FrontTests(unittest.TestCase):
    """static/mac.js e o i18n rodando no node, com o navegador dizendo que é um Mac ou um Windows."""

    def rodar(self, plataforma: str, expressao: str):
        codigo = """
const fs = require('fs'), vm = require('vm');
const window = { navigator: { platform: process.argv[1], clipboard: {}, languages: ['pt-BR'] } };
const nada = () => null, no = { dataset: {}, appendChild: nada };
const document = { addEventListener: nada, querySelectorAll: () => [], querySelector: nada, documentElement: no, head: no, currentScript: null };
Object.assign(window, { window, document, addEventListener: nada, localStorage: { getItem: nada, setItem: nada }, console });
const c = vm.createContext(window);
for (const f of ['mac.js', 'i18n/index.js', 'i18n/pt-BR.js', 'i18n/en.js']) vm.runInContext(fs.readFileSync(process.argv[2] + '/' + f, 'utf8'), c);
console.log(JSON.stringify(vm.runInContext(fs.readFileSync(0, 'utf8'), c)));"""
        r = subprocess.run(["node", "-e", codigo, plataforma, str(RAIZ / "static")], input=expressao, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    TECLAS = "['Ctrl K','Ctrl Shift F','Ctrl Alt 1','Alt 0','Alt Shift ←','Ctrl C','Ctrl Shift Tab','Ctrl','Shift F10'].map(CO_MAC.tecla)"

    def test_teclas(self):
        self.assertEqual(self.rodar("MacIntel", self.TECLAS), ["Cmd K", "Cmd Shift F", "Ctrl Option 1", "Ctrl Option 0", "Option Shift ←", "Ctrl C",
                                                               "Ctrl Shift Tab", "Cmd", "Shift F10"])
        self.assertEqual(self.rodar("Win32", self.TECLAS), ["Ctrl K", "Ctrl Shift F", "Ctrl Alt 1", "Alt 0", "Alt Shift ←", "Ctrl C", "Ctrl Shift Tab", "Ctrl", "Shift F10"])
        ev = "[{metaKey:true},{ctrlKey:true},{metaKey:true,ctrlKey:true}].map((e)=>!!CO_MAC.soComando({metaKey:false,ctrlKey:false,...e}))"
        self.assertEqual(self.rodar("MacIntel", ev), [True, False, False])
        self.assertEqual(self.rodar("Win32", ev), [False, True, False])

    def test_nenhum_texto_do_windows_sobra_no_mac(self):
        for idioma in ("pt-BR", "en"):
            textos = re.findall(r'^  "(\w+)":', (RAIZ / "static" / "i18n" / f"{idioma}.js").read_text(encoding="utf-8"), re.M)
            self.assertGreater(len(textos), 1000)
            pedido = f"CO_I18N.definir({json.dumps(idioma)}), {json.dumps(textos)}.map((k) => [k, CO_MAC.texto(k, CO_I18N.t(k), {json.dumps(idioma)})])"
            achados = {k: v for k, v in self.rodar("MacIntel", pedido)
                       if isinstance(v, str) and re.search(r"Explorer|PowerShell|[A-Z]:\\|Alt\+|Ctrl\+(?!C\b|Tab|Espaço|Space|Option)", v)}
            self.assertEqual(achados, {}, idioma)

    def test_no_windows_nada_muda(self):
        fonte = (RAIZ / "static" / "i18n" / "pt-BR.js").read_text(encoding="utf-8")
        for chave in ("abrirExplorer", "novaConversaCtrlT2", "cProjetosSiteLoja", "inicioAlt0"):
            original = json.loads(re.search(rf'^  "{chave}": (".*"),?$', fonte, re.M).group(1))
            self.assertEqual(self.rodar("Win32", f"CO_I18N.t({json.dumps(chave)})"), original)


if __name__ == "__main__":
    unittest.main()
