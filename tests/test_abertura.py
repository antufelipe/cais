"""Pergunta que o agente faz ao abrir (confiança na pasta, menu), antes do primeiro hook: a aba espera a pessoa."""

from __future__ import annotations

from tests.fakes import TesteApi

from co import ferramental, server
from co.bots import evento_da_mudanca

CONFIANCA = "Quick safety check\r\n❯ 1. Yes, I\x1b[1Ctrust\x1b[1Cthis\x1b[1Cfolder\r\n  2. No, exit\r\nEnter to confirm · Esc to cancel"
MENU = "New MCP server found\r\n❯ 1. Use this server\r\n  2. Continue without\r\nEnter to confirm · Esc to cancel"
CODEX = "Update available · 0.1 → 0.2\r\n› 1. Update now (runs `npm install`)\r\n  2. Skip\r\n  3. Skip until next version\r\n\r\n  enter continue · esc skip"
CODEX_CONFIANCA = "Do you trust the contents of this directory?\r\n› 1. Yes, continue\r\n  2. No, quit\r\n\r\n  Press enter to continue"
TELA_PRONTA = "\x1b[2J" + "Claude Code pronto. " * 12 + "\r\n> "


class AberturaTests(TesteApi):
    def setUp(self) -> None:
        super().setUp()
        self.tid = self.abrir()["tid"]

    @property
    def term(self):
        return self.app.state.terminais.obter(self.tid)

    def ver(self) -> dict:
        return next(t for t in self.cli.get("/api/terminais").json() if t["tid"] == self.tid)

    def test_confianca_na_tela_espera_voce(self):
        self.assertEqual((self.ver()["estado"], self.ver()["abrindo"]), ("ocioso", True))
        self.term._publicar(CONFIANCA)
        r = self.ver()
        self.assertEqual((r["estado"], r["precisa_de_voce"], r["detalhe_codigo"]), ("aguardando_permissao", True, "confianca_pasta"))
        self.assertTrue(r["estado_desde"])
        self.assertEqual(self.ver()["estado_desde"], r["estado_desde"], "o começo da espera não anda a cada leitura")
        self.assertEqual(evento_da_mudanca("ocioso", r["estado"]), "precisa_de_voce")

    def test_menu_de_abertura_espera_voce(self):
        self.term._publicar(MENU)
        r = self.ver()
        self.assertEqual((r["estado"], r["precisa_de_voce"], r["detalhe_codigo"]), ("aguardando_permissao", True, "menu_abertura"))

    def test_prosa_sobre_confianca_nao_e_pergunta(self):
        self.term._publicar("Expliquei como o Claude pergunta: do you trust this folder?\r\n> ")
        self.assertEqual(self.ver()["estado"], "ocioso")

    def test_respondida_volta_ao_normal_mesmo_com_o_texto_na_cauda(self):
        self.term._publicar(CONFIANCA)
        self.ver()
        server.rascunho_da_tecla(self.term, "\x1b[B")
        self.assertEqual(self.ver()["estado"], "aguardando_permissao", "a seta só navega")
        self.assertEqual(server.rascunho_da_tecla(self.term, "\r"), (0, False))
        self.assertEqual(self.ver()["estado"], "ocioso")

    def test_o_primeiro_hook_encerra_a_espera(self):
        self.term._publicar(CONFIANCA)
        self.ver()
        self.hook(self.tid, "SessionStart", self.term.lancamento.session_id, source="startup")
        r = self.ver()
        self.assertEqual((r["estado"], r["precisa_de_voce"], r["abrindo"]), ("ocioso", False, False))

    def test_depois_do_primeiro_hook_o_texto_na_tela_nao_muda_o_estado(self):
        self.hook(self.tid, "SessionStart", self.term.lancamento.session_id, source="startup")
        self.term._publicar(CONFIANCA)
        self.assertEqual(self.ver()["estado"], "ocioso")

    def test_fila_segura_e_diz_para_olhar_o_terminal(self):
        self.term._publicar(CONFIANCA)
        self.cli.post(f"/api/terminais/{self.tid}/fila", json={"texto": "oi"})
        self.app.state.fila.passo()
        self.assertEqual(self.cli.get(f"/api/terminais/{self.tid}/fila").json()[0]["motivo"], "menu")
        self.assertEqual(self.term.proc.escrito, [])

    def test_voz_nao_responde_a_confianca(self):
        self.term._publicar(CONFIANCA)
        r = self.cli.post("/api/voz/enviar", json={"tid": self.tid, "texto": "sim", "enter": True})
        self.assertEqual((r.status_code, r.json()["enter"], r.json()["motivo"]), (200, False, "permissao"))
        self.assertEqual(self.term.proc.escrito, [])

    def test_segunda_pergunta_tambem_espera_voce(self):
        self.term._publicar(CONFIANCA)
        self.ver()
        for esperado in ("menu_abertura", "menu_abertura"):  # confiança → menu → outro menu
            server.rascunho_da_tecla(self.term, "\r")
            self.assertEqual(self.ver()["estado"], "ocioso")
            self.term._publicar(MENU)
            self.assertEqual((self.ver()["estado"], self.ver()["detalhe_codigo"]), ("aguardando_permissao", esperado))

    def test_respondida_antes_da_primeira_leitura(self):
        self.term._publicar(CONFIANCA)
        server.rascunho_da_tecla(self.term, "\r")
        self.term._publicar(TELA_PRONTA)
        self.term.ultima_tecla_fecha -= 60
        self.assertEqual(self.ver()["estado"], "ocioso")

    def test_tecla_que_nao_responde_mantem_a_espera(self):
        self.term._publicar(CONFIANCA)
        server.rascunho_da_tecla(self.term, "9")
        self.term.ultima_tecla_fecha -= 60  # e nada mudou na tela
        self.assertEqual(self.ver()["estado"], "aguardando_permissao")

    def test_conversa_que_cita_a_pergunta_nao_espera(self):
        for texto in ("❯ 1. corrigir a tela\r\nO Claude mostra: do you trust this folder? Enter to confirm · Esc to cancel\r\n" + "e segue a conversa. " * 12,
                      "› 1. corrigir a tela\r\n" + "do you trust this folder? é o texto que aparece. " * 3,
                      CONFIANCA + TELA_PRONTA):
            self.term._publicar(texto)
            self.assertEqual(self.ver()["estado"], "ocioso", texto[:40])

    def test_menu_no_formato_do_codex(self):
        self.term._publicar(CODEX)
        self.assertEqual(self.ver()["detalhe_codigo"], "menu_abertura")
        self.assertEqual(ferramental.dialogo_na_tela(self.term), "menu", "os bots também não digitam nele")
        self.assertTrue(self.app.state.fila._dialogo(self.term))

    def voz(self, texto="1 coisa", enter=True):
        r = self.cli.post("/api/voz/enviar", json={"tid": self.tid, "texto": texto, "enter": enter})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_voz_nao_digita_na_segunda_pergunta_nem_sem_enter(self):
        self.term._publicar(CONFIANCA)
        self.ver()
        server.rascunho_da_tecla(self.term, "\r")
        self.term._publicar(MENU)
        for enter in (True, False):
            self.assertEqual(self.voz(enter=enter), {"ok": False, "enter": False, "motivo": "permissao"})
        self.assertEqual(self.term.proc.escrito, [])

    def test_voz_espera_a_aba_abrir(self):
        self.assertEqual(self.voz()["motivo"], "abrindo")
        self.assertEqual(self.term.proc.escrito, [])
        self.hook(self.tid, "SessionStart", self.term.lancamento.session_id, source="startup")
        self.assertTrue(self.voz()["ok"])

    def test_voz_sem_hook_de_abertura_aceita_o_primeiro_pedido(self):
        tid = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "cli": "codex"}).json()["tid"]
        term = self.app.state.terminais.obter(tid)
        corpo = {"tid": tid, "texto": "oi", "enter": True}
        self.assertEqual(self.cli.post("/api/voz/enviar", json=corpo).json()["motivo"], "abrindo")
        term.partida_em -= 30
        self.assertTrue(self.cli.post("/api/voz/enviar", json=corpo).json()["ok"], "o sinal do Codex só vem depois do primeiro pedido")

    def test_setas_nao_soltam_a_espera_nem_a_trava(self):
        """Medido no Claude e no Codex reais: cada seta repinta só as opções, sem o rodapé."""
        for pergunta, repinta, trava in ((CONFIANCA, " No, exit\r\n❯ Yes, I trust this folder\r\n", "confianca"),
                                         (CODEX, "  1. Update now (runs `npm install -g`)\r\n› 2. Skip\r\n  3. Skip until next version", "menu")):
            server.rascunho_da_tecla(self.term, "\r")
            self.term._publicar(pergunta)
            for _ in range(10):
                server.rascunho_da_tecla(self.term, "\x1b[B")
                self.term._publicar(repinta)
            self.assertEqual((self.ver()["estado"], ferramental.dialogo_na_tela(self.term)), ("aguardando_permissao", trava))
            server.rascunho_da_tecla(self.term, "9")  # não é opção: repinta e fica
            self.term._publicar("\x1b[?25l" + repinta + "\x1b[?25h")
            self.term.ultima_tecla_fecha -= 60
            self.assertEqual((self.ver()["estado"], ferramental.dialogo_na_tela(self.term)), ("aguardando_permissao", trava))
            for _ in range(5):  # e a seta depois da tecla inválida
                server.rascunho_da_tecla(self.term, "\x1b[A")
                self.term._publicar(repinta)
            self.assertEqual((self.ver()["estado"], ferramental.dialogo_na_tela(self.term)), ("aguardando_permissao", trava))
            server.rascunho_da_tecla(self.term, "\r")
            self.term._publicar(TELA_PRONTA * 2)
            self.term.ultima_tecla_fecha -= 60
            self.assertEqual(self.ver()["estado"], "ocioso")

    def test_tecla_invalida_seguida_so_de_controle_mantem_a_espera(self):
        self.term._publicar(CONFIANCA)
        for _ in range(3):
            server.rascunho_da_tecla(self.term, "9")
            self.term._publicar("\x1b[?25l\x1b[?25h")
        self.term.ultima_tecla_fecha -= 60
        self.assertEqual(self.ver()["estado"], "aguardando_permissao")

    def test_codex_com_a_confianca_respondida_aceita_a_voz(self):
        self.app.state.tunel_atraso_enter = 0
        tid = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "cli": "codex"}).json()["tid"]
        term = self.app.state.terminais.obter(tid)
        term.partida_em -= 30
        corpo = {"tid": tid, "texto": "oi", "enter": True}
        term._publicar(CODEX_CONFIANCA)
        self.assertEqual(self.cli.post("/api/voz/enviar", json=corpo).json()["motivo"], "permissao")
        server.rascunho_da_tecla(term, "\r")
        term._publicar("carregando")
        self.assertEqual(ferramental.dialogo_na_tela(term), "confianca", "a tela seguinte ainda não apareceu")
        term._publicar(TELA_PRONTA * 2)
        self.assertIsNone(ferramental.dialogo_na_tela(term))
        server.rascunho_da_tecla(term, "\r")  # outra tecla não traz a frase antiga de volta
        self.assertIsNone(ferramental.dialogo_na_tela(term), "o Enter atrasado usa a mesma trava")
        self.assertTrue(self.cli.post("/api/voz/enviar", json=corpo).json()["ok"])
        self.assertEqual(term.proc.escrito, ["oi", "\r"])
