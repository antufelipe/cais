"""co/avisos.py: política dos avisos nativos (foco, flash, toast agrupado) com Win32 e PowerShell falsos."""

from __future__ import annotations

import unittest
import xml.etree.ElementTree as ET

from co import avisos
from tests.base import TesteIsolado


class User32Falso:
    def __init__(self, pid_frente: int | None) -> None:
        self.pid_frente = pid_frente
        self.piscadas: list[tuple[int, int]] = []

    def pid_em_primeiro_plano(self):
        return self.pid_frente

    def piscar(self, hwnd, flags):
        self.piscadas.append((hwnd, flags))
        return True


class Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class Timers:
    """Timer manual: guarda (segundos, fn); `disparar()` roda os pendentes."""

    def __init__(self) -> None:
        self.fila: list[tuple[float, object]] = []

    def __call__(self, s, fn):
        self.fila.append((s, fn))
        return object()

    def disparar(self):
        fila, self.fila = self.fila, []
        for _, fn in fila:
            fn()


def novo(pid_frente=999, setting="Enabled"):
    chamadas: list[tuple[str, dict]] = []

    def ps(script, env):
        chamadas.append((script, env))
        if "Setting" in script:
            return 0, setting
        return 0, "ok"

    registros: list[bool] = []
    timers = Timers()
    relogio = Relogio()
    u = User32Falso(pid_frente)
    a = avisos.Avisos(
        pid=42, user32=u, rodar_ps=ps, registrar=lambda: registros.append(True) or True,
        relogio=relogio, timer=timers, em_fundo=lambda f: f(), windows=True,
    )
    return a, u, chamadas, timers, relogio, registros


def toasts(chamadas):
    return [env for script, env in chamadas if "CAIS_TOAST_XML" in env]


class TextoTests(unittest.TestCase):
    def test_xml_escapa_e_corta(self):
        x = avisos.xml_toast('<b>"Título" & cia</b>\x07', "corpo " * 100)
        raiz = ET.fromstring(x)  # XML válido mesmo com <, &, aspas e caractere de controle
        textos = [n.text for n in raiz.iter("text")]
        self.assertEqual(textos[0], '<b>"Título" & cia</b>')
        self.assertLessEqual(len(textos[1]), avisos.MAX_CORPO)
        self.assertTrue(textos[1].endswith("…"))
        self.assertEqual(raiz.find("audio").get("silent"), "true")

    def test_sem_corpo_uma_linha(self):
        raiz = ET.fromstring(avisos.xml_toast("só título"))
        self.assertEqual(len(list(raiz.iter("text"))), 1)


class PoliticaTests(unittest.TestCase):
    def test_app_em_foco_nao_avisa(self):
        a, u, chamadas, timers, _, _ = novo(pid_frente=42)
        r = a.avisar({"tipo": "n1", "tid": "t1", "chave": "aguarda|1", "titulo": "x"}, hwnd=7)
        self.assertTrue(r["foco"])
        self.assertEqual(u.piscadas, [])
        self.assertEqual(timers.fila, [])

    def test_n1_sem_foco_pisca_e_notifica(self):
        a, u, chamadas, timers, _, registros = novo()
        r = a.avisar({"tipo": "n1", "tid": "t1", "chave": "aguarda|1", "titulo": "“A” pede sua permissão", "corpo": "Demo · Bash"}, hwnd=7)
        self.assertTrue(r["piscou"])
        self.assertEqual(u.piscadas, [(7, avisos.FLASHW_TRAY | avisos.FLASHW_TIMERNOFG)])
        self.assertEqual(timers.fila[0][0], avisos.JUNTAR_N1_S)
        timers.disparar()
        envs = toasts(chamadas)
        self.assertEqual(len(envs), 1)
        self.assertIn("pede sua permissão", envs[0]["CAIS_TOAST_XML"])
        self.assertEqual(envs[0]["CAIS_TOAST_APP"], a.app_id)
        self.assertEqual(registros, [True])  # AUMID registrado só na hora do primeiro toast

    def test_texto_do_agente_nao_vai_no_script(self):
        a, _, chamadas, timers, _, _ = novo()
        a.avisar({"tipo": "n1", "tid": "t1", "chave": "c", "titulo": "'; Remove-Item x; '"}, hwnd=1)
        timers.disparar()
        for script, env in chamadas:
            self.assertNotIn("Remove-Item", script)
        self.assertIn("Remove-Item", toasts(chamadas)[0]["CAIS_TOAST_XML"])

    def test_n1_em_rajada_vira_um(self):
        a, _, chamadas, timers, _, _ = novo()
        for i in range(3):
            a.avisar({"tipo": "n1", "tid": f"t{i}", "chave": "c", "titulo": f"T{i}", "varios": "{n} conversas aguardam você"}, hwnd=1)
        self.assertEqual(len(timers.fila), 1)
        timers.disparar()
        envs = toasts(chamadas)
        self.assertEqual(len(envs), 1)
        self.assertIn("3 conversas aguardam você", envs[0]["CAIS_TOAST_XML"])

    def test_mesma_entrada_nao_repete(self):
        a, u, _, _, _, _ = novo()
        d = {"tipo": "n1", "tid": "t1", "chave": "aguarda|1", "titulo": "x"}
        a.avisar(d, hwnd=1)
        self.assertTrue(a.avisar(d, hwnd=1)["repetido"])
        self.assertEqual(len(u.piscadas), 1)
        a.avisar({**d, "chave": "aguarda|2"}, hwnd=1)  # entrada nova (outro estado_desde) avisa
        self.assertEqual(len(u.piscadas), 2)

    def test_pronto_agrupa_sem_flash_e_respeita_teto(self):
        a, u, chamadas, timers, relogio, _ = novo()
        a.avisar({"tipo": "pronto", "tid": "t1", "chave": "p1", "titulo": "“A” terminou", "varios": "{n} conversas terminaram"})
        a.avisar({"tipo": "pronto", "tid": "t2", "chave": "p1", "titulo": "“B” terminou", "varios": "{n} conversas terminaram"})
        self.assertEqual(u.piscadas, [])
        self.assertEqual([s for s, _ in timers.fila], [avisos.AGRUPAR_PRONTO_S])
        relogio.t += 10
        timers.disparar()
        self.assertIn("2 conversas terminaram", toasts(chamadas)[-1]["CAIS_TOAST_XML"])
        # 5 s depois chega outro: espera completar 30 s desde o último
        relogio.t += 5
        a.avisar({"tipo": "pronto", "tid": "t3", "chave": "p1", "titulo": "“C” terminou"})
        self.assertAlmostEqual(timers.fila[0][0], avisos.TETO_PRONTO_S - 5)

    def test_foco_volta_antes_de_soltar(self):
        a, u, chamadas, timers, _, _ = novo()
        a.avisar({"tipo": "pronto", "tid": "t1", "chave": "p", "titulo": "x"})
        u.pid_frente = 42  # o usuário voltou ao Cais durante a espera
        timers.disparar()
        self.assertEqual(toasts(chamadas), [])

    def test_notificacoes_desligadas_so_flash(self):
        a, u, chamadas, timers, _, registros = novo(setting="DisabledForUser")
        a.avisar({"tipo": "n1", "tid": "t1", "chave": "c", "titulo": "x"}, hwnd=9)
        timers.disparar()
        self.assertEqual(len(u.piscadas), 1)
        self.assertEqual(toasts(chamadas), [])
        self.assertEqual(registros, [])  # sem toast possível, nada é gravado no registro

    def test_esquecer_tira_da_fila(self):
        a, _, chamadas, timers, _, _ = novo()
        a.avisar({"tipo": "pronto", "tid": "t1", "chave": "p", "titulo": "x"})
        a.esquecer("t1")
        timers.disparar()
        self.assertEqual(toasts(chamadas), [])

    def test_relato_invalido(self):
        a, *_ = novo()
        self.assertFalse(a.avisar("x")["ok"])
        self.assertFalse(a.avisar({"tipo": "outro", "tid": "t"})["ok"])
        self.assertFalse(a.avisar({"tipo": "n1"})["ok"])

    def test_fora_do_windows_nao_faz_nada(self):
        a = avisos.Avisos(windows=False, rodar_ps=lambda *x: (_ for _ in ()).throw(AssertionError("ps")))
        self.assertTrue(a.foco_no_app())
        self.assertTrue(a.avisar({"tipo": "n1", "tid": "t", "chave": "c"})["foco"])
        self.assertEqual(a.estado_toast(), "Unsupported")


class ApiJanelaTests(unittest.TestCase):
    def test_titulo_espelha_uma_vez(self):
        class W:
            def __init__(self):
                self.titulos = []

            def set_title(self, t):
                self.titulos.append(t)

        w = W()
        a, *_ = novo()
        api = avisos.ApiJanela(a, lambda: w)
        self.assertTrue(api.titulo("(2) Cais"))
        self.assertFalse(api.titulo("(2) Cais"))
        self.assertEqual(w.titulos, ["(2) Cais"])

    def test_metodos_publicos_da_ponte(self):
        # o pywebview expõe todo atributo público: só os métodos da ponte, nada da janela
        publicos = sorted(n for n in dir(avisos.ApiJanela) if not n.startswith("_"))
        self.assertEqual(publicos, ["avisar", "esquecer", "foco", "focou", "titulo"])

    def test_janela_ausente_nao_quebra(self):
        a, *_ = novo()
        api = avisos.ApiJanela(a, lambda: None)
        self.assertFalse(api.titulo("x"))
        self.assertTrue(api.avisar({"tipo": "n1", "tid": "t", "chave": "c", "titulo": "x"})["ok"])


class PreferenciaSomTests(TesteIsolado):
    """GET/PUT /api/preferencias/som: persistida no banco (a janela nativa não guarda localStorage)."""

    def setUp(self) -> None:
        super().setUp()
        from fastapi.testclient import TestClient

        from co.server import TOKEN_HEADER, criar_app

        self.app = criar_app(token="t")
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = "t"

    def tearDown(self) -> None:
        self.app.state.store.close()
        super().tearDown()

    def test_padrao(self):
        self.assertEqual(self.cli.get("/api/preferencias/som").json(), {"precisa": "semFoco", "terminou": "desligado", "volume": "medio"})

    def test_grava_parcial_e_relê(self):
        r = self.cli.put("/api/preferencias/som", json={"terminou": "sempre"})
        self.assertEqual(r.status_code, 200, r.text)
        self.cli.put("/api/preferencias/som", json={"volume": "alto"})
        self.assertEqual(self.cli.get("/api/preferencias/som").json(), {"precisa": "semFoco", "terminou": "sempre", "volume": "alto"})

    def test_valor_invalido_400(self):
        self.assertEqual(self.cli.put("/api/preferencias/som", json={"volume": "trovão"}).status_code, 400)
        self.assertEqual(self.cli.get("/api/preferencias/som").json()["volume"], "medio")

    def test_salvo_corrompido_volta_ao_padrao(self):
        self.app.state.store.definir_preferencia("som_avisos", "{nao json")
        self.assertEqual(self.cli.get("/api/preferencias/som").json()["precisa"], "semFoco")


if __name__ == "__main__":
    unittest.main()
