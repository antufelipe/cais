"""Protocolo cais:// (co/protocolo.py): URL, arquivo da instância, handler, registro (winreg falso), rota de foco
e o launch do toast. Nada aqui escreve no registro real nem abre processo."""

from __future__ import annotations

import http.server
import json
import threading
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from co import avisos, protocolo
from tests.base import TesteIsolado
from tests.fakes import TOKEN, TesteApi
from tests.test_avisos import novo, toasts
from tests.test_janelas import JanelaFalsa

TID = "0123456789ab"


class UrlTests(unittest.TestCase):
    def test_aceita_so_cais_aba_tid(self):
        self.assertEqual(protocolo.tid_da_url(f"cais://aba/{TID}"), TID)
        self.assertEqual(protocolo.tid_da_url(f"cais://aba/{TID}/"), TID)  # barra que o shell às vezes acrescenta
        self.assertEqual(protocolo.tid_da_url(f"CAIS://Aba/{TID}"), TID)
        for ruim in (
            f"cais://aba/{TID}x", f"cais://aba/{TID[:-1]}", f"cais://aba/{TID.upper()}", f"cais://aba/{TID}?a=1",
            f"cais://aba/{TID}#x", f"cais://aba/{TID}/x", f"cais://outra/{TID}", f"http://aba/{TID}",
            f"cais:aba/{TID}", f' cais://aba/{TID}', f'cais://aba/{TID}" --remover', f"cais://aba/../{TID}",
            f"cais://aba/{TID}\n", "cais://aba/" + "a" * 200, "", None, 123, ["cais://aba/" + TID],
        ):
            self.assertIsNone(protocolo.tid_da_url(ruim), repr(ruim))

    def test_url_da_aba(self):
        self.assertEqual(protocolo.url_da_aba(TID), f"cais://aba/{TID}")
        for ruim in (None, "", "t1", TID + "0", 'a"b', "../x"):
            self.assertIsNone(protocolo.url_da_aba(ruim))


class InstanciaTests(TesteIsolado):
    def test_escreve_le_e_remove_so_a_propria(self):
        d = self.tmp / "dados"
        protocolo.escrever_instancia(d, 51234, "t" * 32, pid=777)
        self.assertEqual(protocolo.ler_instancia(d), {"porta": 51234, "token": "t" * 32, "pid": 777})
        self.assertEqual([p.name for p in d.iterdir()], ["instancia.json"])  # sem .tmp sobrando
        self.assertFalse(protocolo.remover_instancia(d, pid=778), "outra instância: não apaga")
        self.assertTrue(protocolo.remover_instancia(d, pid=777))
        self.assertIsNone(protocolo.ler_instancia(d))

    def test_conteudo_fora_do_formato_e_ignorado(self):
        d = self.tmp / "dados"
        d.mkdir()
        arq = d / "instancia.json"
        for conteudo in ("nao json", "[]", json.dumps({"porta": "1", "token": "t" * 32, "pid": 1}),
                         json.dumps({"porta": 70000, "token": "t" * 32, "pid": 1}),
                         json.dumps({"porta": 1, "token": "curto", "pid": 1}),
                         json.dumps({"porta": 1, "token": "t" * 31 + '"', "pid": 1}),
                         json.dumps({"porta": True, "token": "t" * 32, "pid": 1}),
                         json.dumps({"porta": 1, "token": "t" * 32, "pid": 0})):
            arq.write_text(conteudo, encoding="utf-8")
            self.assertIsNone(protocolo.ler_instancia(d), conteudo)


class HandlerTests(TesteIsolado):
    def _tratar(self, url, vivo=True, resposta=protocolo.AUSENTE):
        log = []
        r = protocolo.tratar(
            url, self.tmp / "dados",
            vivo=lambda pid: log.append(("vivo", pid)) or vivo,
            permitir=lambda pid: log.append(("permitir", pid)) or True,
            focar=lambda porta, token, tid: log.append(("focar", porta, token, tid)) or resposta,
            abrir=lambda d: log.append(("abrir", str(d))) or True,
        )
        return r, log

    def test_url_invalida_nao_faz_nada(self):
        protocolo.escrever_instancia(self.tmp / "dados", 5000, "t" * 32, pid=9)
        r, log = self._tratar("cais://aba/../../x")
        self.assertEqual((r, log), ("invalida", []))

    def test_instancia_viva_recebe_o_foco(self):
        protocolo.escrever_instancia(self.tmp / "dados", 5000, "t" * 32, pid=9)
        r, log = self._tratar(f"cais://aba/{TID}", resposta=protocolo.FOCADA)
        self.assertEqual(r, "focada")
        self.assertEqual(log, [("vivo", 9), ("permitir", 9), ("focar", 5000, "t" * 32, TID)])

    def test_sem_instancia_abre_o_cais(self):
        r, log = self._tratar(f"cais://aba/{TID}")
        self.assertEqual((r, log), ("aberta", [("abrir", str(self.tmp / "dados"))]))

    def test_pid_morto_ou_porta_recusada_abre_o_cais(self):
        protocolo.escrever_instancia(self.tmp / "dados", 5000, "t" * 32, pid=9)
        r, log = self._tratar(f"cais://aba/{TID}", vivo=False)
        self.assertEqual((r, [x[0] for x in log]), ("aberta", ["vivo", "abrir"]))
        r, log = self._tratar(f"cais://aba/{TID}", resposta=protocolo.AUSENTE)
        self.assertEqual((r, [x[0] for x in log]), ("aberta", ["vivo", "permitir", "focar", "abrir"]))

    def test_instancia_que_nao_responde_nao_ganha_um_segundo_cais(self):
        protocolo.escrever_instancia(self.tmp / "dados", 5000, "t" * 32, pid=9)
        r, log = self._tratar(f"cais://aba/{TID}", resposta=protocolo.FALHOU)
        self.assertEqual((r, [x[0] for x in log]), ("falhou", ["vivo", "permitir", "focar"]))

    def test_main_so_aceita_as_formas_exatas(self):
        with mock.patch.object(protocolo, "tratar", return_value="focada") as tr, \
                mock.patch.object(protocolo, "registrar_protocolo") as reg, \
                mock.patch.object(protocolo, "remover_protocolo") as rem:
            self.assertEqual(protocolo.main(["--data-dir", "C:\\d", f"cais://aba/{TID}"]), 0)
            tr.assert_called_once_with(f"cais://aba/{TID}", "C:\\d")
            for argv in (
                [], [f"cais://aba/{TID}"], ["--data-dir", "C:\\d", f"cais://aba/{TID}", "--remover"],
                ["--data-dir", "C:\\d", "cais://aba/x", "--registrar"], ["--data-dir", "", f"cais://aba/{TID}"],
                ["--remover", "--data-dir", "C:\\d"], ["--registrar", "--data-dir", "C:\\d", "x"],
                ["--outro", "C:\\d", f"cais://aba/{TID}"],
            ):
                self.assertEqual(protocolo.main(argv), 2, argv)
            self.assertEqual(tr.call_count, 1)
            reg.assert_not_called()
            rem.assert_not_called()
            tr.return_value = "invalida"
            self.assertEqual(protocolo.main(["--data-dir", "C:\\d", "cais://x"]), 2)

    def test_pedir_foco_fala_so_com_localhost_com_o_token(self):
        recebidos = []
        solta = threading.Event()

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                token = self.headers.get("X-CO-Token")
                recebidos.append((self.path, token, json.loads(self.rfile.read(n))))
                if token == "lento" + "x" * 27:
                    solta.wait(5)  # aceitou a conexão e não responde a tempo
                    return
                status = {"t" * 32: 200, "e" * 32: 500, "n" * 32: 404}.get(token, 401)
                self.send_response(status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            porta = srv.server_address[1]
            self.assertEqual(protocolo.pedir_foco(porta, "t" * 32, TID), protocolo.FOCADA)
            self.assertEqual(protocolo.pedir_foco(porta, "x" * 32, TID), protocolo.AUSENTE, "401 = outra partida")
            self.assertEqual(protocolo.pedir_foco(porta, "e" * 32, TID), protocolo.FALHOU, "500")
            self.assertEqual(protocolo.pedir_foco(porta, "n" * 32, TID), protocolo.AUSENTE, "404 = outro servidor")
            self.assertEqual(protocolo.pedir_foco(porta, "lento" + "x" * 27, TID, prazo=0.3), protocolo.FALHOU,
                             "prazo estourado")
        finally:
            solta.set()
            srv.shutdown()
            srv.server_close()
        self.assertEqual(recebidos[0], ("/api/protocolo/focar", "t" * 32, {"tid": TID}))
        self.assertEqual(protocolo.pedir_foco(porta, "t" * 32, TID, prazo=0.5), protocolo.AUSENTE, "porta fechada")


class RegFalso:
    """winreg em memória: {caminho: {nome: valor}}."""

    HKEY_CURRENT_USER = "HKCU"
    KEY_WRITE = 1
    REG_SZ = 1

    def __init__(self) -> None:
        self.chaves: dict[str, dict[str, str]] = {}

    class _K:
        def __init__(self, caminho):
            self.caminho = caminho

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def CreateKeyEx(self, raiz, caminho, reservado=0, acesso=0):  # noqa: N802
        assert raiz == "HKCU"
        partes = caminho.split("\\")
        for i in range(1, len(partes) + 1):
            self.chaves.setdefault("\\".join(partes[:i]), {})
        return self._K(caminho)

    def OpenKey(self, raiz, caminho, reservado=0, acesso=0):  # noqa: N802
        if caminho not in self.chaves:
            raise OSError(2, "não existe")
        return self._K(caminho)

    def SetValueEx(self, k, nome, reservado, tipo, valor):  # noqa: N802
        self.chaves[k.caminho][nome] = valor

    def QueryValueEx(self, k, nome):  # noqa: N802
        try:
            return self.chaves[k.caminho][nome], 1
        except KeyError:
            raise OSError(2, "sem valor") from None

    def EnumKey(self, k, i):  # noqa: N802
        filhas = sorted({c[len(k.caminho) + 1:].split("\\")[0] for c in self.chaves
                         if c.startswith(k.caminho + "\\")})
        if i >= len(filhas):
            raise OSError(259, "sem mais itens")
        return filhas[i]

    def DeleteKey(self, raiz, caminho):  # noqa: N802
        if any(c.startswith(caminho + "\\") for c in self.chaves):
            raise OSError(5, "tem subchaves")
        if caminho not in self.chaves:
            raise OSError(2, "não existe")
        del self.chaves[caminho]


class RegistroTests(unittest.TestCase):
    PYW = r"C:\Program Files\Cais\.venv\Scripts\pythonw.exe"
    SCRIPT = r"C:\Program Files\Cais\co\protocolo.py"
    DADOS = r"C:\Users\Fulano de Tal\AppData\Local\Cais"

    def test_comando_com_aspas_e_url_por_ultimo(self):
        cmd = protocolo.comando_registro(self.PYW, self.DADOS, self.SCRIPT)
        self.assertEqual(cmd, f'"{self.PYW}" "{self.SCRIPT}" --data-dir "{self.DADOS}" "%1"')
        with self.assertRaises(ValueError):
            protocolo.comando_registro('C:\\a"b\\pythonw.exe', self.DADOS, self.SCRIPT)
        with self.assertRaises(ValueError):
            protocolo.comando_registro(self.PYW, "", self.SCRIPT)

    def test_registra_e_remove_no_hkcu(self):
        reg = RegFalso()
        ok, cmd = protocolo.registrar_protocolo(self.PYW, self.DADOS, icone=r"C:\x\cais.ico", script=self.SCRIPT, reg=reg)
        self.assertTrue(ok)
        base = r"Software\Classes\cais"
        self.assertEqual(reg.chaves[base], {"": "URL:Cais", "URL Protocol": ""})
        self.assertEqual(reg.chaves[base + r"\DefaultIcon"], {"": '"C:\\x\\cais.ico",0'})
        self.assertEqual(reg.chaves[base + r"\shell\open\command"], {"": cmd})
        self.assertTrue(cmd.endswith(' "%1"'))
        self.assertTrue(all(c.startswith("Software") for c in reg.chaves))
        ok, _ = protocolo.registrar_protocolo(self.PYW, self.DADOS, script=self.SCRIPT, reg=reg)
        self.assertTrue(ok, "reinstalar por cima do próprio registro")
        ok, _ = protocolo.remover_protocolo(reg=reg)
        self.assertTrue(ok)
        self.assertEqual([c for c in reg.chaves if c.startswith(base)], [])
        self.assertEqual(protocolo.remover_protocolo(reg=reg)[0], True, "sem registro: nada a fazer")

    def test_nao_mexe_em_cais_de_outro_programa(self):
        reg = RegFalso()
        k = reg.CreateKeyEx("HKCU", r"Software\Classes\cais\shell\open\command")
        reg.SetValueEx(k, "", 0, 1, r'"C:\outro\app.exe" "%1"')
        antes = json.dumps(reg.chaves, sort_keys=True)
        self.assertFalse(protocolo.registrar_protocolo(self.PYW, self.DADOS, script=self.SCRIPT, reg=reg)[0])
        self.assertFalse(protocolo.remover_protocolo(reg=reg)[0])
        self.assertEqual(json.dumps(reg.chaves, sort_keys=True), antes)
        self.assertFalse(protocolo.registrado_para(self.DADOS, reg=reg))

    def test_remove_a_arvore_inteira_mesmo_com_subchave_extra(self):
        reg = RegFalso()
        protocolo.registrar_protocolo(self.PYW, self.DADOS, script=self.SCRIPT, reg=reg)
        base = r"Software\Classes\cais"
        for extra in (r"\shell\open\ddeexec\topic", r"\shell\edit\command", r"\Outra"):
            reg.CreateKeyEx("HKCU", base + extra)
        reg.CreateKeyEx("HKCU", r"Software\Classes\caisx")  # vizinha com prefixo parecido: não é filha
        ok, msg = protocolo.remover_protocolo(reg=reg)
        self.assertTrue(ok, msg)
        self.assertEqual([c for c in reg.chaves if c == base or c.startswith(base + "\\")], [])
        self.assertIn(r"Software\Classes\caisx", reg.chaves)
        self.assertTrue(protocolo.registrar_protocolo(self.PYW, self.DADOS, script=self.SCRIPT, reg=reg)[0])

    def test_desinstalar_nao_remove_registro_de_outra_copia(self):
        reg = RegFalso()
        protocolo.registrar_protocolo(self.PYW, self.DADOS, script=self.SCRIPT, reg=reg)
        antes = json.dumps(reg.chaves, sort_keys=True)
        outro = r"C:\Users\Fulano de Tal\AppData\Local\Programs\Cais\app\co\protocolo.py"
        ok, msg = protocolo.remover_protocolo(reg=reg, script=outro)
        self.assertTrue(ok, msg)
        self.assertEqual(json.dumps(reg.chaves, sort_keys=True), antes)
        ok, _ = protocolo.remover_protocolo(reg=reg, script=str(self.SCRIPT).upper())
        self.assertTrue(ok)
        self.assertEqual([c for c in reg.chaves if c.startswith(r"Software\Classes\cais")], [])

    def test_e_do_cais_so_com_a_forma_exata_do_comando(self):
        nosso = protocolo.comando_registro(self.PYW, self.DADOS, self.SCRIPT)
        self.assertTrue(protocolo._eh_nosso(nosso))
        self.assertTrue(protocolo._eh_nosso(nosso.replace("pythonw.exe", "python.exe")))
        for alheio in (
            r'"C:\outro\app.exe" "C:\x\protocolo.py" "%1"',
            r'"C:\outro\app.exe" --protocolo.py "%1"',
            nosso + " --mais",
            nosso.replace(r"\co\protocolo.py", r"\outro\protocolo.py"),
            nosso.replace('"%1"', "%1"),
            "x" + nosso,
            None,
        ):
            self.assertFalse(protocolo._eh_nosso(alheio), alheio)
        reg = RegFalso()
        k = reg.CreateKeyEx("HKCU", r"Software\Classes\cais\shell\open\command")
        reg.SetValueEx(k, "", 0, 1, r'"C:\outro\app.exe" "C:\outro\protocolo.py" "%1"')
        antes = json.dumps(reg.chaves, sort_keys=True)
        self.assertFalse(protocolo.registrar_protocolo(self.PYW, self.DADOS, script=self.SCRIPT, reg=reg)[0])
        self.assertFalse(protocolo.remover_protocolo(reg=reg)[0])
        self.assertEqual(json.dumps(reg.chaves, sort_keys=True), antes)

    def test_fallback_do_powershell_usa_a_mesma_forma(self):
        ps1 = (protocolo.RAIZ / "Iniciar-Cais.ps1").read_text(encoding="utf-8")
        self.assertIn(f"$formaCais = '^{protocolo._COMANDO_RE.pattern}$'", ps1)
        self.assertNotIn("-notmatch 'protocolo", ps1)

    def test_pasta_na_raiz_do_drive_dobra_a_barra_antes_da_aspa(self):
        cmd = protocolo.comando_registro(self.PYW, "D:\\", self.SCRIPT)
        self.assertTrue(cmd.endswith(' --data-dir "D:\\\\" "%1"'), cmd)
        argv = _argv_windows(cmd)
        self.assertEqual(argv[1:], [self.SCRIPT, "--data-dir", "D:\\", "%1"])
        reg = RegFalso()
        protocolo.registrar_protocolo(self.PYW, "D:\\", script=self.SCRIPT, reg=reg)
        self.assertTrue(protocolo.registrado_para("D:\\", reg=reg))
        self.assertFalse(protocolo.registrado_para("D:\\x", reg=reg))
        # comando velho com a barra solta antes da aspa: o handler não recebe a pasta, então sem launch
        k = reg.CreateKeyEx("HKCU", r"Software\Classes\cais\shell\open\command")
        reg.SetValueEx(k, "", 0, 1, f'"{self.PYW}" "{self.SCRIPT}" --data-dir "D:\\" "%1"')
        self.assertFalse(protocolo.registrado_para("D:\\", reg=reg))
        with self.assertRaises(ValueError):
            protocolo.comando_registro(self.PYW, self.DADOS, "C:\\co\\")

    def test_registrado_para_confere_handler_e_pasta(self):
        reg = RegFalso()
        self.assertFalse(protocolo.registrado_para(self.DADOS, reg=reg), "sem registro")
        protocolo.registrar_protocolo(self.PYW, self.DADOS, script=self.SCRIPT, reg=reg)
        self.assertTrue(protocolo.registrado_para(self.DADOS, reg=reg))
        self.assertTrue(protocolo.registrado_para(self.DADOS.lower() + "\\", reg=reg), "caixa e barra final")
        self.assertFalse(protocolo.registrado_para(self.DADOS + "2", reg=reg), "outra pasta de dados")
        self.assertFalse(protocolo.registrado_para(r"C:\Users\Fulano de Tal\AppData\Local", reg=reg), "pasta-mãe")


def _argv_windows(linha: str) -> list[str]:
    """Como o Windows (CommandLineToArgvW) parte a linha do shell\\open\\command; fora dele, as regras à mão."""
    import sys
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        f = ctypes.windll.shell32.CommandLineToArgvW
        f.restype = ctypes.POINTER(wintypes.LPWSTR)
        f.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
        n = ctypes.c_int()
        p = f(linha, ctypes.byref(n))
        try:
            return [p[i] for i in range(n.value)]
        finally:
            ctypes.windll.kernel32.LocalFree(ctypes.cast(p, ctypes.c_void_p))
    args, cur, dentro, barras, tem = [], "", False, 0, False
    for ch in linha:
        if ch == "\\":
            barras += 1
            continue
        if ch == '"':
            cur += "\\" * (barras // 2)
            if barras % 2:
                cur += '"'
            else:
                dentro, tem = not dentro, True
            barras = 0
            continue
        cur += "\\" * barras
        barras = 0
        if ch == " " and not dentro:
            if cur or tem:
                args.append(cur)
            cur, tem = "", False
        else:
            cur += ch
    cur += "\\" * barras
    if cur or tem:
        args.append(cur)
    return args


class RotaFocarTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.focos_principal = 0
        self.app.state.focar_principal = self._focar_principal
        self.publicados = []
        original = self.app.state.push.publicar
        self.app.state.push.publicar = lambda tipo, tid=None, **kw: (self.publicados.append((tipo, tid, kw)),
                                                                      original(tipo, tid, **kw))[1]

    def _focar_principal(self):
        self.focos_principal += 1

    def _ativacoes(self):
        return [(tid, kw.get("janela")) for tipo, tid, kw in self.publicados if tipo == "ativar_aba"]

    def test_exige_token_e_tid_no_formato(self):
        self.cli.headers.pop("X-CO-Token")
        self.assertEqual(self.cli.post("/api/protocolo/focar", json={"tid": TID}).status_code, 401)
        self.cli.headers["X-CO-Token"] = "errado"
        self.assertEqual(self.cli.post("/api/protocolo/focar", json={"tid": TID}).status_code, 401)
        self.cli.headers["X-CO-Token"] = TOKEN
        for ruim in ("x", "../" + TID, TID.upper()):
            self.assertEqual(self.cli.post("/api/protocolo/focar", json={"tid": ruim}).status_code, 400, ruim)
        self.assertEqual(self.cli.post("/api/protocolo/focar", json={}).status_code, 422)  # corpo sem tid (pydantic)
        self.assertEqual((self.focos_principal, self._ativacoes()), (0, []))

    def test_aba_na_principal_foca_e_ativa(self):
        t = self.abrir()
        r = self.cli.post("/api/protocolo/focar", json={"tid": t["tid"]}).json()
        self.assertEqual(r, {"ok": True, "janela": None, "focou": True})
        self.assertEqual(self.focos_principal, 1)
        self.assertEqual(self._ativacoes(), [(t["tid"], None)])

    def test_aba_que_nao_existe_so_traz_a_principal(self):
        r = self.cli.post("/api/protocolo/focar", json={"tid": TID}).json()
        self.assertEqual((r["ok"], r["motivo"], self.focos_principal), (False, "aba_nao_encontrada", 1))
        self.assertEqual(self._ativacoes(), [])

    def test_aba_em_janela_destacada_foca_aquela_janela(self):
        criadas = []
        self.app.state.abrir_janela = lambda titulo, url, ao_fechar: criadas.append(JanelaFalsa(titulo, url, ao_fechar)) or criadas[-1]
        solta = self.abrir()
        j1 = self.cli.post("/api/janelas", json={"tid": solta["tid"]}).json()["janela"]["id"]
        do_grupo = self.abrir()
        g = self.cli.post("/api/grupos-abas", json={"nome": "G", "membros": [{"tid": do_grupo["tid"], "posicao": 0}]}).json()
        j2 = self.cli.post("/api/janelas", json={"grupo_aba_id": g["id"]}).json()["janela"]["id"]

        self.assertTrue(self.cli.post("/api/protocolo/focar", json={"tid": solta["tid"]}).json()["ok"])
        self.assertTrue(self.cli.post("/api/protocolo/focar", json={"tid": do_grupo["tid"]}).json()["ok"])
        self.assertEqual([c.focos for c in criadas], [1, 1])
        self.assertEqual(self.focos_principal, 0)
        self.assertEqual(self._ativacoes(), [(solta["tid"], j1), (do_grupo["tid"], j2)])

    def test_sem_callback_da_principal_so_o_push(self):
        self.app.state.focar_principal = None
        t = self.abrir()
        r = self.cli.post("/api/protocolo/focar", json={"tid": t["tid"]}).json()
        self.assertEqual((r["ok"], r["focou"]), (True, False))
        self.assertEqual(self._ativacoes(), [(t["tid"], None)])


class ToastLaunchTests(unittest.TestCase):
    def _launch(self, env):
        raiz = ET.fromstring(env["CAIS_TOAST_XML"])
        return raiz.get("launch"), raiz.get("activationType")

    def test_xml_com_e_sem_launch(self):
        raiz = ET.fromstring(avisos.xml_toast("t", "c", TID))
        self.assertEqual((raiz.get("launch"), raiz.get("activationType")), (f"cais://aba/{TID}", "protocol"))
        for ruim in (None, "t1", '"><x/>', "../x"):
            raiz = ET.fromstring(avisos.xml_toast("t", "c", ruim))
            self.assertEqual(raiz.attrib, {}, ruim)

    @staticmethod
    def _novo(registrado=True):
        a, u, chamadas, timers, relogio, registros = novo()
        a._protocolo_registrado = lambda: registrado
        return a, u, chamadas, timers, relogio, registros

    def test_sem_o_protocolo_desta_instancia_o_toast_sai_sem_launch(self):
        a, _, chamadas, timers, _, _ = self._novo(registrado=False)
        a.avisar({"tipo": "n1", "tid": TID, "chave": "c", "titulo": "x"}, hwnd=1)
        timers.disparar()
        self.assertEqual(self._launch(toasts(chamadas)[-1]), (None, None))
        a, _, chamadas, timers, _, _ = self._novo(registrado=True)
        a._protocolo_registrado = lambda: 1 / 0  # falha ao ler o registro = sem launch, toast sai igual
        a.avisar({"tipo": "n1", "tid": TID, "chave": "c", "titulo": "x"}, hwnd=1)
        timers.disparar()
        self.assertEqual(self._launch(toasts(chamadas)[-1]), (None, None))

    def test_n1_agrupado_aponta_para_a_primeira_aba(self):
        a, _, chamadas, timers, _, _ = self._novo()
        tids = ["aaaaaaaaaaa1", "bbbbbbbbbbb2", "ccccccccccc3"]
        for t in tids:
            a.avisar({"tipo": "n1", "tid": t, "chave": "c", "titulo": t, "varios": "{n} conversas"}, hwnd=1)
        timers.disparar()
        envs = toasts(chamadas)
        self.assertEqual(len(envs), 1)
        self.assertEqual(self._launch(envs[0]), (f"cais://aba/{tids[0]}", "protocol"))

    def test_pronto_e_lembrete_tambem_levam_a_aba(self):
        a, _, chamadas, timers, _, _ = self._novo()
        a.avisar({"tipo": "pronto", "tid": TID, "chave": "p", "titulo": "terminou"}, hwnd=1)
        timers.disparar()
        self.assertEqual(self._launch(toasts(chamadas)[-1])[0], f"cais://aba/{TID}")
        a.avisar({"tipo": "n1", "tid": "dddddddddddd", "chave": "n", "titulo": "pede", "lembrete": "ainda"}, hwnd=1)
        timers.disparar()
        for s, fn in list(timers.fila):  # o timer de 5 min do lembrete
            if s == avisos.LEMBRETE_N1_S:
                fn()
        timers.disparar()
        ultimo = toasts(chamadas)[-1]
        self.assertIn("ainda", ultimo["CAIS_TOAST_XML"])
        self.assertEqual(self._launch(ultimo)[0], "cais://aba/dddddddddddd")
        self.assertEqual(a.enviados[-1]["tid"], "dddddddddddd")


if __name__ == "__main__":
    unittest.main()
