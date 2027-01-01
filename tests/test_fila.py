"""Fila de mensagens no servidor (co/fila.py): os casos em que a fila antiga, no JavaScript, prendia ou perdia a mensagem."""

from __future__ import annotations

import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.fakes import TOKEN, GerenciadorFalso, TesteApi

from co import fila as fila_mod
from co import server
from co.server import criar_app


class BaseFila(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        p = mock.patch.object(fila_mod, "ESTAVEL_S", 0.0)
        p.start()
        self.addCleanup(p.stop)
        self.app.state.tunel_atraso_enter = 0
        self.tid = self.abrir()["tid"]
        self.sid = self.term.lancamento.session_id
        self.hook(self.tid, "SessionStart", self.sid, source="startup")

    @property
    def term(self):
        return self.app.state.terminais.obter(self.tid)

    @property
    def fila(self):
        return self.app.state.fila

    def por(self, texto):
        r = self.cli.post(f"/api/terminais/{self.tid}/fila", json={"texto": texto})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def ver(self):
        return self.cli.get(f"/api/terminais/{self.tid}/fila").json()

    def colados(self):
        return [x for x in self.term.proc.escrito if x.startswith("\x1b[200~")]

    def envelhecer(self, mid, s):
        self.fila.envios[mid]["em"] -= s

    def prompt(self, texto="x", **extra):
        self.hook(self.tid, "UserPromptSubmit", self.sid, prompt=texto, **extra)

    def stop(self, texto="ok"):
        self.hook(self.tid, "Stop", self.sid, last_assistant_message=texto)
        self.term.otimista = None


class EntregaTests(BaseFila):
    def test_espera_o_turno_e_confirma_pelo_hook(self):
        self.prompt("primeiro")
        mid = self.por("segundo")
        self.fila.passo()
        self.assertEqual(self.colados(), [])
        self.assertEqual(self.ver()[0]["motivo"], "ocupada")
        self.stop()
        self.fila.passo()
        self.assertEqual(self.colados(), ["\x1b[200~segundo\x1b[201~"])
        self.assertEqual(self.term.proc.escrito[-1], "\r")
        self.assertEqual(self.ver()[0]["situacao"], "enviando")
        self.prompt("segundo")
        self.fila.passo()
        self.assertEqual(self.ver(), [])
        self.assertNotIn(mid, self.fila.envios)

    def test_turnos_curtos_nao_prendem_a_fila(self):
        """O defeito de verdade: turno que começa e acaba entre duas consultas do front não mudava o estado visto."""
        for n in range(3):
            self.por(f"m{n}")
        for n in range(3):
            self.fila.passo()
            self.assertEqual(len(self.colados()), n + 1)
            self.prompt(f"m{n}")
            self.stop()
            self.fila.passo()  # confirma
        self.assertEqual(self.ver(), [])

    def test_comando_na_frente_nao_prende(self):
        a = self.por("/model opus")
        self.por("depois")
        self.fila.passo()
        self.envelhecer(a, fila_mod.COMANDO_S + 0.1)
        self.fila.passo()
        self.fila.passo()
        self.assertEqual([x for x in self.colados()], ["\x1b[200~/model opus\x1b[201~", "\x1b[200~depois\x1b[201~"])

    def test_limite_segura_a_fila_inteira(self):
        volta = time.strftime("%I:%M%p", time.localtime(time.time() + 3600)).lower()
        self.hook(self.tid, "StopFailure", self.sid, error="rate_limit",
                  last_assistant_message=f"You've hit your session limit · resets {volta} (America/Sao_Paulo)")
        self.por("a")
        self.por("b")
        for _ in range(3):
            self.fila.passo()
        self.assertEqual(self.colados(), [])
        self.assertEqual(self.ver()[0]["motivo"], "limite")
        self.stop()  # o Claude retomou sozinho e terminou
        self.fila.passo()
        self.assertEqual(len(self.colados()), 1)

    def test_erro_de_verdade_segura(self):
        self.hook(self.tid, "StopFailure", self.sid, error="authentication_failed")
        self.por("a")
        self.fila.passo()
        self.assertEqual((self.colados(), self.ver()[0]["motivo"]), ([], "erro"))

    def test_enter_engolido_ganha_um_a_mais_e_depois_fica_retida(self):
        mid = self.por("oi")
        self.fila.passo()
        antes = len(self.term.proc.escrito)
        self.envelhecer(mid, fila_mod.REENTER_S + 0.1)
        self.fila.passo()
        self.fila.passo()
        self.assertEqual(self.term.proc.escrito[antes:], ["\r"], "um Enter só")
        self.term.otimista = None
        self.envelhecer(mid, fila_mod.CONFIRMAR_S)
        self.fila.passo()
        m = self.ver()[0]
        self.assertEqual((m["situacao"], m["motivo"]), ("retida", "sem_confirmacao"))
        self.fila.passo()
        self.assertEqual(len(self.colados()), 1, "retida não é reenviada sozinha")
        self.cli.post(f"/api/terminais/{self.tid}/fila/soltar")
        self.fila.passo()
        self.assertEqual(len(self.colados()), 2)

    def test_prompt_de_tarefa_de_fundo_nao_confirma(self):
        self.por("oi")
        self.fila.passo()
        self.prompt("<task-notification>\n<summary>fim</summary>\n</task-notification>")
        self.fila.passo()
        self.assertEqual(self.ver()[0]["situacao"], "enviando")

    def test_rascunho_digitando_permissao_e_menu(self):
        self.por("oi")
        self.term.rascunho = (3, False)
        self.fila.passo()
        self.assertEqual(self.ver()[0]["motivo"], "rascunho")
        self.term.rascunho = (0, False)
        self.term.ultima_digitacao = time.time()
        self.fila.passo()
        self.assertEqual(self.ver()[0]["motivo"], "digitando")
        self.term.ultima_digitacao = 0
        with mock.patch.object(self.fila, "_dialogo", return_value=True):
            self.fila.passo()
        self.assertEqual(self.ver()[0]["motivo"], "menu")
        self.hook(self.tid, "Notification", self.sid, notification_type="permission_prompt", message="Bash?")
        self.fila.passo()
        self.assertEqual(self.ver()[0]["motivo"], "permissao")
        self.assertEqual(self.colados(), [])


class ConfiancaTests(BaseFila):
    def test_pergunta_de_confianca_aparece_como_menu(self):
        """Antes do primeiro hook o Claude pode estar na pergunta de confiança na pasta: o motivo diz para olhar o terminal."""
        self.app.state.store.conn.execute("DELETE FROM eventos WHERE tid = ?", (self.tid,))
        self.app.state.store.conn.commit()
        self.term.partida_evento_id = 0
        self.por("oi")
        self.fila.passo()
        self.assertEqual(self.ver()[0]["motivo"], "abrindo")
        with mock.patch.object(self.fila, "_dialogo", return_value=True):
            self.fila.passo()
        self.assertEqual(self.ver()[0]["motivo"], "menu")
        self.assertEqual(self.colados(), [])


class ConfiancaTests(BaseFila):
    def test_pergunta_de_confianca_aparece_como_menu(self):
        """Antes do primeiro hook o Claude pode estar na pergunta de confiança na pasta: o motivo manda olhar o terminal."""
        self.store.conn.execute("DELETE FROM eventos WHERE tid = ?", (self.tid,))
        self.store.conn.commit()
        self.por("oi")
        self.fila.passo()
        self.assertEqual(self.ver()[0]["motivo"], "abrindo")
        with mock.patch.object(self.fila, "_dialogo", return_value=True):
            self.fila.passo()
        self.assertEqual(self.ver()[0]["motivo"], "menu")
        self.assertEqual(self.colados(), [])


class ImportarTests(unittest.TestCase):
    def test_cada_modulo_abre_sozinho(self):
        """Quem importa a fila primeiro não pode cair num import circular: o app e os testes importam noutra ordem."""
        ver = "import importlib, sys\nfor m in ('fila', 'torre', 'distribuir', 'ferramental', 'tunel'):\n    [sys.modules.pop(x) for x in list(sys.modules) if x == 'co' or x.startswith('co.')]\n    importlib.import_module('co.' + m)"
        r = subprocess.run([sys.executable, "-c", ver], cwd=Path(__file__).parents[1], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])


class GuardaTests(BaseFila):
    def test_enviar_ja_editar_e_tirar(self):
        self.prompt("trabalhando")
        a, b, c = self.por("a"), self.por("b"), self.por("c")
        self.assertEqual(self.cli.put(f"/api/terminais/{self.tid}/fila/{b}", json={"texto": "b2"}).status_code, 200)
        self.assertEqual(self.cli.delete(f"/api/terminais/{self.tid}/fila/{a}").status_code, 200)
        self.assertEqual(self.cli.post(f"/api/terminais/{self.tid}/fila/{c}/agora").status_code, 200)
        self.assertEqual(self.colados(), ["\x1b[200~c\x1b[201~"])
        self.assertEqual([m["texto"] for m in self.ver()], ["b2", "c"])
        self.assertEqual(self.cli.put(f"/api/terminais/{self.tid}/fila/{c}", json={"texto": "x"}).status_code, 404)
        self.hook(self.tid, "Notification", self.sid, notification_type="permission_prompt", message="Bash?")
        self.term.otimista = None
        r = self.cli.post(f"/api/terminais/{self.tid}/fila/{b}/agora")
        self.assertEqual(r.status_code, 409, "o Enter responderia ao diálogo")

    def test_desfazer_o_tirar_traz_a_mesma_mensagem(self):
        self.prompt("trabalhando")
        url, longo = f"/api/terminais/{self.tid}/fila", "linha\n" * 300 + "fim"
        ids = [self.por("a"), self.por(longo), self.por("c")]
        antes = self.store._all("SELECT * FROM fila_mensagens ORDER BY id")
        voltar = lambda i: self.cli.post(f"{url}/{i}/voltar").status_code  # noqa: E731
        self.assertEqual(voltar(ids[1]), 404, "nada a desfazer")
        self.cli.delete(f"{url}/{ids[1]}")
        self.assertEqual([m["id"] for m in self.ver()], [ids[0], ids[2]])
        self.assertEqual((voltar(ids[1]), voltar(ids[1])), (200, 404), "uma vez só")
        self.assertEqual(self.store._all("SELECT * FROM fila_mensagens ORDER BY id"), antes, "inteira, no mesmo lugar")
        # a retida volta retida; a que já tinha ido para o terminal volta sem confirmação: nenhuma das duas sai sozinha
        for antes_, motivo in (("retida", "reaberta"), ("enviando", None)):
            self.fila._exec("UPDATE fila_mensagens SET situacao = ?, motivo = ? WHERE id = ?", (antes_, motivo, ids[0]))
            self.cli.delete(f"{url}/{ids[0]}")
            self.assertEqual(voltar(ids[0]), 200)
            m = self.ver()[0]
            self.assertEqual((m["id"], m["situacao"], m["motivo"]), (ids[0], "retida", motivo or "sem_confirmacao"))
        # a mensagem com chave volta a valer pela fila, e não pelo fim que teve
        r = self.cli.post(url, json={"texto": "com chave", "chave": "chave-de-teste-1"}).json()["id"]
        self.cli.delete(f"{url}/{r}")
        self.assertEqual(self.fila.por_chave("chave-de-teste-1")["situacao"], "removida")
        self.assertEqual((voltar(r), self.fila.por_chave("chave-de-teste-1")["situacao"]), (200, "espera"))
        for _ in range(fila_mod.MAX_TIRADAS + 5):
            self.cli.delete(f"{url}/{self.por('x')}")
        self.assertEqual(len(self.fila.tiradas), fila_mod.MAX_TIRADAS)
        self.cli.delete(f"{url}/{ids[2]}")
        self.cli.delete(f"/api/terminais/{self.tid}")
        self.assertEqual(voltar(ids[2]), 404, "aba fechada")

    def test_enviar_ja_fora_de_ordem_confirma(self):
        """A mensagem enviada já não é a primeira da aba: ainda assim precisa ser confirmada e sair."""
        self.prompt("trabalhando")
        a, c = self.por("a"), self.por("c")
        self.cli.post(f"/api/terminais/{self.tid}/fila/{c}/agora")
        self.prompt("c")
        self.fila.passo()
        self.assertEqual([m["id"] for m in self.ver()], [a])

    def test_uma_por_vez_mesmo_com_envio_fora_de_ordem(self):
        a, c = self.por("a"), self.por("c")
        self.cli.post(f"/api/terminais/{self.tid}/fila/{c}/agora")
        self.term.otimista = None
        self.fila.passo()
        self.assertEqual(self.colados(), ["\x1b[200~c\x1b[201~"], "a primeira espera a que está indo")

    def test_limpa_controles_e_recusa_vazia(self):
        self.por("a\x1b[201~\rb\x00")
        self.assertNotIn("\x1b", self.ver()[0]["texto"])
        self.assertEqual(self.cli.post(f"/api/terminais/{self.tid}/fila", json={"texto": " \n"}).status_code, 400)
        self.assertEqual(self.cli.post("/api/terminais/nada/fila", json={"texto": "x"}).status_code, 404)

    def test_resumo_da_aba_traz_a_fila_com_previa(self):
        self.prompt()
        self.por("x" * 1000)
        m = self.terminais()[self.tid]["fila"][0]
        self.assertEqual((len(m["texto"]), m["cortada"], m["motivo"]), (fila_mod.PREVIA, True, "ocupada"))

    def test_sobrevive_ao_app_e_volta_retida(self):
        self.prompt()
        self.por("não me perca")
        app = criar_app(token=TOKEN)
        app.state.terminais = GerenciadorFalso()
        n = app.state.fila.adotar("aba-nova", self.sid)
        self.assertEqual(n, 1)
        m = app.state.fila.da_aba("aba-nova")[0]
        self.assertEqual((m["texto"], m["situacao"], m["motivo"]), ("não me perca", "retida", "reaberta"))
        app.state.store.close()

    def test_nao_rouba_a_fila_de_aba_viva(self):
        self.prompt()
        self.por("minha")
        self.assertEqual(self.fila.adotar("outra", self.sid), 0)

    def test_fechar_a_aba_guarda_a_fila_com_a_conversa(self):
        self.prompt()
        self.por("x")
        self.fila.por(self.tid, "de um bot", de="ob:Bot", validade_s=600)
        self.cli.delete(f"/api/terminais/{self.tid}")
        self.assertEqual([(m["texto"], m["situacao"]) for m in self.store._all("SELECT * FROM fila_mensagens")], [("x", "retida")])
        t = self.abrir(modo="resume", session_id=self.sid)
        m = self.terminais()[t["tid"]]["fila"][0]
        self.assertEqual((m["texto"], m["situacao"], m["motivo"]), ("x", "retida", "reaberta"), "volta sem ser enviada sozinha")

    def test_shell_nao_tem_fila(self):
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "shell"})
        self.assertEqual(self.cli.post(f"/api/terminais/{r.json()['tid']}/fila", json={"texto": "x"}).status_code, 400)


class TeclasSemTextoTests(BaseFila):
    def test_navegar_nao_suja_a_caixa(self):
        for seq in ("\x1b[Z", "\x1b[C", "\x1b[D", "\x1b[H", "\x1b[F", "\x1b[5~", "\x1b[6~", "\x1bOH", "\x1b[1;5C"):
            self.assertEqual(server.rascunho_apos((0, False), seq), (0, False), repr(seq))
        self.assertEqual(server.rascunho_apos((4, False), "\x1b[D"), (4, False), "o texto digitado segue contado")

    def test_historico_e_apagar_a_frente_continuam_desconhecidos(self):
        for seq in ("\x1b[A", "\x1b[B", "\x1bOA"):
            self.assertEqual(server.rascunho_apos((0, False), seq)[0], -1, repr(seq))
