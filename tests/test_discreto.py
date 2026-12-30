"""O Cais precisa parecer o que é: nada de comando codificado, política de execução pulada ou janela escondida à toa.

Antivírus corporativos (EDR) julgam o comportamento. Estes testes seguram o que já foi limpo; ver docs/security-software.md."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import time
import unittest
from unittest import mock

from co import config, diario, processos, toast, versao_windows
from tests.fakes import TesteIsolado

# o PowerShell aceita qualquer começo do nome do parâmetro: -e, -ec, -enc, -encodedc, -ep, -exec, -win...
_CODIFICADO = "|".join("encodedcommand"[:n] for n in range(14, 1, -1))
PROIBIDOS = {
    "comando codificado": rf"(?<![\w-])-(?:(?:{_CODIFICADO}|ec)\b|e\s+[a-z0-9+/]{{16,}})",
    "política de execução pulada": r"(?<![\w-])-(?:ep|ex[a-z]*)['\",:\s]+(?:bypass|unrestricted)",
    "PowerShell escondido": r"(?<![\w-])-w[a-z]*['\",:\s]+hidden",
    "taskkill": r"\btaskkill\b",
    "consulta WMI": r"\b(?:get-ciminstance|get-wmiobject|gwmi|wmic|winmgmts|_wmi\.exec_query)\b",
    "baixar e executar": r"\b(?:iex|invoke-expression|downloadstring|mshta|certutil|bitsadmin)\b",
}


def codigo(texto: str, python: bool) -> str:
    """Sem comentários: explicar por que algo saiu é permitido. Em Python saem também as docstrings, e só elas."""
    if python:
        arvore = ast.parse(texto)
        for no in ast.walk(arvore):
            if isinstance(no, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(no, clean=False) is not None:
                no.body[0] = ast.Pass()
        return ast.unparse(arvore).lower()
    return "\n".join(x for x in texto.splitlines() if not re.match(r"\s*(#|rem\b|::)", x, re.I)).lower()


class SemPadraoSuspeitoTests(unittest.TestCase):
    def test_nada_do_que_o_app_roda(self):
        arquivos = [*config.PACOTE.rglob("*.py"), *config.RAIZ.glob("*.py"), *config.RAIZ.glob("*.cmd"), *config.RAIZ.glob("*.ps1"),
                    *(p for p in (config.RAIZ / "packaging").iterdir() if p.is_file()), *(p for p in (config.RAIZ / "toolkit").rglob("*") if p.is_file()),
                    *(config.RAIZ / ".github").rglob("*.yml")]
        self.assertGreater(len(arquivos), 30)
        for arq in arquivos:
            limpo = codigo(arq.read_text(encoding="utf-8-sig", errors="replace"), arq.suffix == ".py")
            for nome, padrao in PROIBIDOS.items():
                self.assertIsNone(re.search(padrao, limpo), f"{arq.relative_to(config.RAIZ)}: {nome}")


    def test_o_que_conta_como_codigo(self):
        achou = lambda t, py=True: [n for n, p in PROIBIDOS.items() if re.search(p, codigo(t, py))]  # noqa: E731
        self.assertEqual(achou('r"""doc -EncodedCommand"""\nx = 1  # -EncodedCommand\n'), [])
        self.assertEqual(achou('r"""doc"""\ny = "-EncodedCommand"\nclass F:\n    """fim"""\n'), ["comando codificado"])
        self.assertEqual(achou('x = """\npowershell -EncodedCommand a\n"""\n'), ["comando codificado"])
        self.assertEqual(achou('x = ["-ExecutionPolicy", "Bypass"]\n'), ["política de execução pulada"])
        for jeito in ("-e JABhAD0AMQA7ACQA", "-ec x", "-EncodedC x"):
            self.assertEqual(achou(f"powershell {jeito}", False), ["comando codificado"], jeito)
        for jeito in ("-ep bypass", "-Exec Bypass", "-ExecutionPolicy:Bypass", "-ex unrestricted"):
            self.assertEqual(achou(f"powershell {jeito}", False), ["política de execução pulada"], jeito)
        self.assertEqual(achou("powershell -win hidden", False), ["PowerShell escondido"])
        self.assertEqual(achou("Flags: runhidden\nx --end-of-options -end", False), [])
        self.assertEqual(achou("rem -EncodedCommand\npowershell -w hidden\n", False), ["PowerShell escondido"])


# num processo limpo, como na partida: importa o app e a janela e pergunta tudo o que o `platform` sabe
_PARTIDA = """
import json, sys
vistos = []
sys.addaudithook(lambda nome, args: vistos.append([nome, str(args)[:200]]) if nome in
    ("_wmi.exec_query", "_winapi.CreateProcess", "subprocess.Popen", "os.system", "os.startfile") else None)
sys.path.insert(0, sys.argv[1])
import app
import webview.platforms.winforms
import platform
from starlette.applications import Starlette
app.subir_servidor(Starlette(), app.porta_livre()).should_exit = True
u = platform.uname()
print(json.dumps({"vistos": vistos + [], "uname": [u.system, u.release, u.version, u.machine], "win32": platform.win32_ver()[:2],
                  "processador": platform.processor(), "texto": platform.platform(), "depois": vistos,
                  "nativas": [n for n in ("httptools", "yaml") if n in sys.modules], "h11": "h11" in sys.modules}))
"""


@unittest.skipUnless(sys.platform == "win32", "só no Windows")
class PartidaTests(TesteIsolado):
    def test_nenhuma_consulta_wmi_e_nenhum_processo_para_saber_a_versao(self):
        r = subprocess.run([sys.executable, "-c", _PARTIDA, str(config.RAIZ)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        d = json.loads(r.stdout.splitlines()[-1])
        self.assertEqual(d["depois"], [], "o app consultou o WMI ou abriu um processo (cmd /c ver) na partida")
        v = "{}.{}.{}".format(*sys.getwindowsversion()[:3])
        self.assertEqual((d["uname"][0], d["uname"][2], d["win32"][1]), ("Windows", v, v))
        self.assertTrue(d["uname"][1] and d["uname"][3] and d["processador"], "versão, máquina e processador continuam preenchidos")
        self.assertEqual((d["nativas"], d["h11"]), ([], True), "o servidor local usa h11 mesmo com o httptools instalado")

    def test_a_troca_vem_antes_da_janela(self):
        fonte = ast.unparse(ast.parse((config.RAIZ / "app.py").read_text(encoding="utf-8")))
        self.assertLess(fonte.index("versao_windows.sem_wmi()"), fonte.index("def adiantar_janela"))

    def test_python_diferente_nao_quebra_nem_abre_cmd(self):
        import platform

        antes = platform._wmi, platform._syscmd_ver
        try:
            with mock.patch.object(platform, "_syscmd_ver", None):  # nome que mudou: o WMI fica ligado, senão o platform abriria um cmd
                self.assertFalse(versao_windows.sem_wmi())
                self.assertIs(platform._wmi, antes[0])
            with mock.patch.object(versao_windows.sys, "getwindowsversion", side_effect=OSError):
                self.assertFalse(versao_windows.sem_wmi())
            with mock.patch.object(versao_windows.sys, "platform", "linux"):
                self.assertFalse(versao_windows.sem_wmi())
            self.assertEqual((platform._wmi, platform._syscmd_ver), antes)
        finally:
            platform._wmi, platform._syscmd_ver = antes


class BibliotecasTests(unittest.TestCase):
    """Binários sem assinatura que o Cais não usa: cada um a mais é um arquivo desconhecido para o antivírus avaliar."""

    def test_fora_dos_requisitos_e_do_instalador(self):
        requisitos = (config.RAIZ / "requirements.txt").read_text(encoding="utf-8")
        self.assertNotRegex(requisitos, r"(?m)^uvicorn\[")
        self.assertRegex(requisitos, r"(?m)^websockets\b")
        trava = (config.RAIZ / "packaging" / "requirements.lock").read_text(encoding="utf-8")
        self.assertNotRegex(trava, r"(?m)^(?:httptools|watchfiles|pyyaml)==")
        ws = re.search(r"(?m)^websockets==.*$", trava)[0]
        self.assertEqual(ws.count("--hash="), 1, "só o pacote em Python puro: com o hash do compilado, o pip escolheria o compilado")


@unittest.skipUnless(sys.platform == "win32", "só no Windows")
class GrupoTests(unittest.TestCase):
    def test_encerra_o_neto_e_so_o_grupo(self):
        dorme = "import time; time.sleep(60)"
        fora = subprocess.Popen([sys.executable, "-c", dorme])
        pai = subprocess.Popen([sys.executable, "-c", f"import subprocess, sys; input(); p = subprocess.Popen([sys.executable, '-c', {dorme!r}]); print(p.pid, flush=True); p.wait()"],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            grupo = processos.Grupo(pai)
            pai.stdin.write("\n")
            pai.stdin.flush()
            neto = int(pai.stdout.readline())
            self.assertTrue(grupo.encerrar())
            pai.wait(timeout=10)
            fim = time.time() + 5
            while time.time() < fim and any(p[0] == neto for p in processos.snapshot() or []):
                time.sleep(0.05)
            self.assertNotIn(neto, [p[0] for p in processos.snapshot() or []])
            self.assertIsNone(fora.poll(), "quem não é do grupo continua")
            grupo.soltar()
        finally:
            for p in (fora, pai):
                p.kill()
                p.wait()
            pai.stdin.close()
            pai.stdout.close()

    def test_soltar_nao_encerra_e_processo_estranho_nao_quebra(self):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            g = processos.Grupo(p)
            g.soltar()
            self.assertFalse(g.encerrar())
            self.assertIsNone(p.poll())
        finally:
            p.kill()
            p.wait()
        self.assertFalse(processos.Grupo(object()).encerrar())


class DiarioTests(TesteIsolado):
    def test_linha_sem_conteudo_e_arquivo_que_nao_cresce_sem_fim(self):
        arq = config.data_dir() / diario.ARQUIVO
        diario.anotar("open", "abc", 42, kind="claude")
        self.assertRegex(arq.read_text(encoding="utf-8"), r"^\d{4}-\d\d-\d\dT\S+ open tab=abc pid=42 cais=\d+ kind=claude\n$")
        with mock.patch.object(diario, "MAX_BYTES", 10):
            diario.anotar("close", "abc", 42, seconds=3)
        self.assertEqual(len(arq.read_text(encoding="utf-8").splitlines()), 1)
        self.assertTrue(arq.with_suffix(".log.1").is_file())

    def test_pasta_ruim_nao_derruba(self):
        with mock.patch.object(diario.config, "data_dir", side_effect=OSError):
            diario.anotar("open", "abc", None)


class ToastNativoTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "só no Windows")
    def test_pergunta_ao_windows_sem_abrir_processo(self):
        with mock.patch("subprocess.Popen") as popen:
            self.assertIn(toast.situacao("Cais.App"), (*toast.SITUACOES, toast.INDISPONIVEL))
            self.assertFalse(toast.mostrar("Cais.App", "<toast", "x"), "XML inválido não derruba o app")
        popen.assert_not_called()  # toast engole qualquer erro: conferir a chamada, não esperar a exceção

    def test_fora_do_windows(self):
        with mock.patch.object(toast.sys, "platform", "linux"):
            self.assertEqual((toast.situacao("x"), toast.mostrar("x", "<toast/>", "t")), (toast.INDISPONIVEL, False))


if __name__ == "__main__":
    unittest.main()
