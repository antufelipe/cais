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
        """Roda os pendentes, menos o lembrete de 5 min (LembreteTests cuida dele)."""
        fila = [(s, fn) for s, fn in self.fila if s != avisos.LEMBRETE_N1_S]
        self.fila = [(s, fn) for s, fn in self.fila if s == avisos.LEMBRETE_N1_S]
        for _, fn in fila:
            fn()

    def sem_lembrete(self):
        return [(s, fn) for s, fn in self.fila if s != avisos.LEMBRETE_N1_S]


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
        relogio=relogio, timer=timers, em_fundo=lambda f: f(), windows=True, protocolo_registrado=lambda: False,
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
        self.assertEqual(timers.sem_lembrete(), [])

    def test_n1_sem_foco_pisca_e_notifica(self):
        a, u, chamadas, timers, _, registros = novo()
        r = a.avisar({"tipo": "n1", "tid": "t1", "chave": "aguarda|1", "titulo": "“A” pede sua permissão", "corpo": "Demo · Bash"}, hwnd=7)
        self.assertTrue(r["piscou"])
        self.assertEqual(u.piscadas, [(7, avisos.FLASHW_TRAY | avisos.FLASHW_TIMERNOFG)])
        self.assertEqual(timers.sem_lembrete()[0][0], avisos.JUNTAR_N1_S)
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
        self.assertEqual(len(timers.sem_lembrete()), 1)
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
        a = avisos.Avisos(windows=False, rodar_ps=lambda *x: (_ for _ in ()).throw(AssertionError("ps")),
                          protocolo_registrado=lambda: False)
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
        self.assertEqual(publicos, ["avisar", "esquecer", "foco", "focou", "selo", "titulo", "visto"])

    def test_janela_ausente_nao_quebra(self):
        a, *_ = novo()
        api = avisos.ApiJanela(a, lambda: None)
        self.assertFalse(api.titulo("x"))
        self.assertTrue(api.avisar({"tipo": "n1", "tid": "t", "chave": "c", "titulo": "x"})["ok"])


def n1(tid="t1", chave="aguarda|1", **extra):
    return {"tipo": "n1", "tid": tid, "chave": chave, "titulo": f"“{tid}” pede sua permissão",
            "lembrete": f"Ainda aguarda você: “{tid}”", "varios": "{n} conversas aguardam você",
            "varios_lembrete": "{n} conversas ainda aguardam você", **extra}


def timers_de(timers, segundos):
    return [fn for s, fn in timers.fila if s == segundos]


def lembretes_de(chamadas):
    return [e for e in toasts(chamadas) if e["CAIS_TOAST_TAG"] == "lembrete"]


class LembreteTests(unittest.TestCase):
    """Lembrete único de N1 aos 5 min (fable-estados §4.6)."""

    def disparar(self, timers, segundos):
        fns = timers_de(timers, segundos)
        timers.fila = [(s, fn) for s, fn in timers.fila if s != segundos]
        for fn in fns:
            fn()

    def test_sem_visita_e_sem_foco_lembra_uma_vez(self):
        a, u, chamadas, timers, _, _ = novo()
        sons = []
        a.avisar(n1(), hwnd=7, ao_lembrar=sons.append)
        self.disparar(timers, avisos.JUNTAR_N1_S)  # o aviso imediato
        self.assertEqual(len(toasts(chamadas)), 1)
        self.assertEqual(len(timers_de(timers, avisos.LEMBRETE_N1_S)), 1)
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)  # o lembrete junta em rajada como o N1
        envs = toasts(chamadas)
        self.assertEqual(len(envs), 2)
        self.assertIn("Ainda aguarda você", envs[1]["CAIS_TOAST_XML"])
        self.assertEqual(envs[1]["CAIS_TOAST_TAG"], "lembrete")
        self.assertEqual(len(u.piscadas), 2, "pisca de novo")
        self.assertEqual(sons, ["t1"], "a janela toca o som (pela preferência do front)")
        # o mesmo episódio relatado de novo não arma outro lembrete
        a.avisar(n1(), hwnd=7, ao_lembrar=sons.append)
        self.assertEqual(timers_de(timers, avisos.LEMBRETE_N1_S), [])

    def test_episodio_novo_lembra_de_novo(self):
        a, _, chamadas, timers, _, _ = novo()
        a.avisar(n1(), hwnd=1)
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        a.esquecer("t1")  # saiu de N1 (aprovou)
        a.avisar(n1(chave="aguarda|2"), hwnd=1)
        self.assertEqual(len(timers_de(timers, avisos.LEMBRETE_N1_S)), 1)
        # outro pedido sem sair de N1 (estado_desde novo) também é episódio novo
        a.avisar(n1(chave="aguarda|3"), hwnd=1)
        self.assertEqual(len(timers_de(timers, avisos.LEMBRETE_N1_S)), 2)
        self.disparar(timers, avisos.LEMBRETE_N1_S)  # o timer do episódio 2 não faz nada
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(len(lembretes_de(chamadas)), 2, "um no episódio 1 e um no 3")

    def test_visto_cancela(self):
        a, _, chamadas, timers, _, _ = novo()
        a.avisar(n1(), hwnd=1)
        a.visto("t1", "aguarda|1")
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(lembretes_de(chamadas), [])
        a.avisar(n1(), hwnd=1)  # relato repetido do mesmo episódio não rearma
        self.assertEqual(timers_de(timers, avisos.LEMBRETE_N1_S), [])

    def test_visto_de_episodio_antigo_nao_cancela(self):
        a, _, _, _, _, _ = novo()
        a.avisar(n1(chave="aguarda|2"), hwnd=1)
        a.visto("t1", "aguarda|1")
        self.assertIn("t1", a._lembretes)

    def test_saiu_de_n1_cancela(self):
        a, _, chamadas, timers, _, _ = novo()
        a.avisar(n1(), hwnd=1)
        a.esquecer("t1")
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(lembretes_de(chamadas), [])

    def test_armado_com_o_app_em_foco_lembra_se_sair(self):
        """Entrou em N1 com o usuário no Cais, noutra aba (toast fixo dentro do app): saiu e esqueceu."""
        a, u, chamadas, timers, _, _ = novo(pid_frente=42)
        self.assertTrue(a.avisar(n1(), hwnd=3)["foco"])
        u.pid_frente = 999  # foi para o editor
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual([e["CAIS_TOAST_TAG"] for e in toasts(chamadas)], ["lembrete"])

    def test_app_em_foco_na_hora_nao_lembra_nem_depois(self):
        a, u, chamadas, timers, _, _ = novo()
        sons = []
        a.avisar(n1(), hwnd=1, ao_lembrar=sons.append)
        u.pid_frente = 42
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        u.pid_frente = 999
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(lembretes_de(chamadas), [])
        self.assertEqual(sons, [])
        a.avisar(n1(), hwnd=1)
        self.assertEqual(timers_de(timers, avisos.LEMBRETE_N1_S), [], "uma vez por episódio")

    def test_varios_viram_um_lembrete(self):
        a, _, chamadas, timers, _, _ = novo()
        sons = []
        for i in range(3):
            a.avisar(n1(tid=f"t{i}"), hwnd=1, ao_lembrar=sons.append)
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        lembretes = lembretes_de(chamadas)
        self.assertEqual(len(lembretes), 1)
        self.assertIn("3 conversas ainda aguardam você", lembretes[0]["CAIS_TOAST_XML"])
        self.assertEqual(sons, ["t0"], "um som só")

    def test_pronto_da_mesma_aba_desarma(self):
        """AGUARDA → concluído direto (aprovou e o turno acabou antes da sincronização): sem lembrete falso."""
        a, _, chamadas, timers, _, _ = novo()
        a.avisar(n1(), hwnd=1)
        a.avisar({"tipo": "pronto", "tid": "t1", "chave": "pronto|2", "titulo": "x"})
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(lembretes_de(chamadas), [])

    def test_pronto_nao_lembra(self):
        a, _, _, timers, _, _ = novo()
        a.avisar({"tipo": "pronto", "tid": "t1", "chave": "p", "titulo": "x"})
        self.assertEqual(timers_de(timers, avisos.LEMBRETE_N1_S), [])

    def test_notificacoes_desligadas_ainda_pisca_e_toca(self):
        a, u, chamadas, timers, _, _ = novo(setting="DisabledForUser")
        sons = []
        a.avisar(n1(), hwnd=5, ao_lembrar=sons.append)
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(toasts(chamadas), [])
        self.assertEqual(len(u.piscadas), 2)
        self.assertEqual(sons, ["t1"])

    def test_ponte_toca_o_som_na_janela(self):
        class W:
            def __init__(self):
                self.js = []

            def evaluate_js(self, codigo):
                self.js.append(codigo)

        w = W()
        a, _, _, timers, _, _ = novo()
        api = avisos.ApiJanela(a, lambda: w)
        api.avisar(n1(tid='t"1'))
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(w.js[-1], 'window.caisLembrete && window.caisLembrete("t\\"1")')
        self.assertIn("caisN1Pendente", w.js[0], "confere o episódio antes de soltar")
        self.assertTrue(api.visto("x"))

    def test_janela_diz_que_nao_esta_mais_em_n1_cancela(self):
        """Cancelamento perdido (esquecer antes de um avisar atrasado): a janela que relatou desmente."""
        a, u, chamadas, timers, _, _ = novo()
        sons, perguntas = [], []
        a.avisar(n1(), hwnd=7, ao_lembrar=sons.append,
                 conferir=lambda tid, chave: perguntas.append((tid, chave)) or False)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(perguntas, [("t1", "aguarda|1")])
        self.assertEqual(lembretes_de(chamadas), [])
        self.assertEqual(len(u.piscadas), 1, "só o flash do aviso imediato")
        self.assertEqual(sons, [])

    def test_ponte_janela_responde_false_cancela(self):
        """O caminho real: evaluate_js devolve o bool do JS (pywebview faz o JSON.parse)."""
        class W:
            def __init__(self):
                self.js = []

            def evaluate_js(self, codigo):
                self.js.append(codigo)
                return False if "caisN1Pendente" in codigo else None

        w = W()
        a, u, chamadas, timers, _, _ = novo()
        api = avisos.ApiJanela(a, lambda: w)
        api.avisar(n1())
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(lembretes_de(chamadas), [])
        self.assertEqual(len(w.js), 1, "sem som: só a pergunta")

    def test_janela_que_relatou_fechou_outra_confere(self):
        class W:
            def __init__(self, resposta):
                self.resposta, self.js = resposta, []

            def evaluate_js(self, codigo):
                self.js.append(codigo)
                return self.resposta if "caisN1Pendente" in codigo else None

        destacada, principal = W(True), W(False)
        a, _, chamadas, timers, _, _ = novo()
        api_p = avisos.ApiJanela(a, lambda: principal)
        api_d = avisos.ApiJanela(a, lambda: destacada)
        api_d.avisar(n1())
        api_d._janela_fechou()
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(destacada.js, [])
        self.assertEqual(len(principal.js), 1)
        self.assertEqual(lembretes_de(chamadas), [], "a principal desmentiu")
        self.assertNotIn(api_d, a.pontes)
        self.assertIn(api_p, a.pontes)

    def test_janela_que_nao_responde_nao_prende_o_lembrete(self):
        import threading as _th

        trava = _th.Event()

        class W:
            def evaluate_js(self, codigo):
                if "caisN1Pendente" in codigo:
                    trava.wait(5)
                return None

        a, _, chamadas, timers, _, _ = novo()
        api = avisos.ApiJanela(a, lambda: W())
        antes = avisos.CONFERIR_S
        avisos.CONFERIR_S = 0.05
        try:
            api.avisar(n1())
            self.disparar(timers, avisos.LEMBRETE_N1_S)
            self.disparar(timers, avisos.JUNTAR_N1_S)
        finally:
            avisos.CONFERIR_S = antes
            trava.set()
        self.assertEqual(len(lembretes_de(chamadas)), 1, "sem resposta: segue como antes")

    def test_selo_depois_de_fechar_nao_volta_ao_dedup(self):
        a = avisos.Avisos(windows=True, user32=User32Falso(1), selo=SeloFalso(), protocolo_registrado=lambda: False)
        api = avisos.ApiJanela(a, lambda: None)
        api._hwnd = 77
        api._janela_fechou()
        api.selo(2, "x")
        self.assertEqual(a.selo.pedidos, [("esquecer", 77), (None, 2, "x")])

    def test_conferir_sem_resposta_segue(self):
        a, _, chamadas, timers, _, _ = novo()
        a.avisar(n1(), hwnd=7, conferir=lambda tid, chave: None)
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(len(lembretes_de(chamadas)), 1)

    def test_esquecer_na_juncao_cancela(self):
        a, _, chamadas, timers, _, _ = novo()
        a.avisar(n1(), hwnd=7)
        self.disparar(timers, avisos.LEMBRETE_N1_S)
        a.esquecer("t1")  # saiu de N1 dentro da junção de 1,5 s
        self.disparar(timers, avisos.JUNTAR_N1_S)
        self.assertEqual(lembretes_de(chamadas), [])


class SeloFalso:
    def __init__(self):
        self.pedidos = []

    def aplicar(self, hwnd, n, descricao="", forcar=False):
        self.pedidos.append((hwnd, n, descricao))
        return "ok"

    def esquecer(self, hwnd):
        self.pedidos.append(("esquecer", hwnd))


class SeloPonteTests(unittest.TestCase):
    def test_ponte_repassa_hwnd_e_numero(self):
        a = avisos.Avisos(windows=True, user32=User32Falso(1), selo=SeloFalso(), protocolo_registrado=lambda: False)
        api = avisos.ApiJanela(a, lambda: None)
        api._hwnd = 77
        self.assertEqual(api.selo(3, "3 aguardam você"), "ok")
        self.assertEqual(api.selo("x"), "")  # inválido: não quebra a ponte
        self.assertEqual(a.selo.pedidos, [(77, 3, "3 aguardam você")])

    def test_janela_fechada_esquece_o_hwnd_e_nao_avalia_js(self):
        class W:
            def __init__(self):
                self.js = []

            def evaluate_js(self, codigo):
                self.js.append(codigo)

        w = W()
        a = avisos.Avisos(windows=True, user32=User32Falso(1), selo=SeloFalso(), protocolo_registrado=lambda: False)
        api = avisos.ApiJanela(a, lambda: w)
        api._hwnd = 77
        api._janela_fechou()
        self.assertEqual(a.selo.pedidos, [("esquecer", 77)])
        api._lembrar_js("t1")
        self.assertIsNone(api._conferir_js("t1", "c"))
        self.assertEqual(w.js, [], "nada de evaluate_js num form destruído")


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
