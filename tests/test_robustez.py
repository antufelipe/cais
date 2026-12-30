"""Lote Robustez: erros de sessions/repo/anexos com chave M(...) e títulos montados pelo app no idioma de quem lê."""

from __future__ import annotations

import os
from unittest import mock

from co import anexos, i18n, repo, sessions
from co.i18n import M, Mensagem
from tests.base import TesteIsolado
from tests.fakes import TesteApi, escrever_jsonl
from tests.test_onda3 import NOME, conversa_real

EN = {"X-CO-Lang": "en"}


def _mensagem(exc: BaseException) -> Mensagem:
    m = exc.args[0]
    assert isinstance(m, Mensagem), repr(m)
    return m


# ---- 1. erros com chave (sem reconhecer texto) --------------------------------------------------


class ErrosComChaveTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        os.environ[anexos.ENV_PASTA] = str(self.tmp / "anexos")

    def test_repo(self):
        with self.assertRaises(ValueError) as cm:
            repo.abrir("telnet", "x")
        m = _mensagem(cm.exception)
        self.assertEqual((m.chave, str(m), m.em("en")), ("repo.tipo_invalido", "tipo inválido: telnet", "invalid type: telnet"))
        with mock.patch("co.repo.shutil.which", return_value=None), mock.patch.object(repo, "CODE_NO_MAC", str(self.tmp / "sem-code")), \
                self.assertRaises(FileNotFoundError) as cm:
            repo.abrir("vscode", str(self.tmp))
        m = _mensagem(cm.exception)
        self.assertEqual((m.chave, str(m)), ("repo.vscode_ausente", "VS Code (code) não encontrado no PATH."))
        self.assertEqual(i18n.traduzir(i18n.de_excecao(cm.exception), "en"), "VS Code (code) not found on PATH.")

    def test_sessions_turno_inexistente(self):
        origem = self.tmp / "pai.jsonl"
        escrever_jsonl(origem, conversa_real("pai", ["um"], str(self.pasta_hub)))
        with self.assertRaises(ValueError) as cm:
            sessions.bifurcar_no_turno(origem, self.tmp / "novo.jsonl", 5, "novo")
        m = _mensagem(cm.exception)
        self.assertEqual(m.chave, "conversa.turno_inexistente")
        self.assertEqual(str(m), "A conversa tem 1 turno(s); o turno 5 não existe.")
        self.assertEqual(m.em("en"), "The conversation has 1 turn(s); turn 5 doesn't exist.")

    def test_anexos(self):
        with mock.patch.object(anexos, "MAX_BYTES", 4), self.assertRaises(ValueError) as cm:
            anexos.salvar_bytes("grande.bin", b"12345", "Hub")
        m = _mensagem(cm.exception)
        self.assertEqual((m.chave, str(m)), ("anexo.grande_demais_curto", "grande.bin: maior que 0 MB"))

        grande = self.tmp / "grande.txt"
        grande.write_bytes(b"123456")
        with mock.patch.object(anexos, "MAX_BYTES", 4):
            r = anexos.copiar_arquivos([str(self.tmp / "sumiu.txt"), str(grande)], "Hub")
        self.assertEqual([a.chave for a in r["avisos"]], ["anexo.aviso_nao_encontrado", "anexo.aviso_grande_original"])
        self.assertEqual(r["avisos"][0], "sumiu.txt: não encontrado")  # o texto pt-BR de sempre
        self.assertEqual(i18n.traduzir(r["avisos"][0], "en"), "sumiu.txt: not found")

        with mock.patch("co.anexos.area_transferencia.ler_arquivos", return_value=[]), \
                mock.patch("co.anexos.area_transferencia.salvar_imagem_png", return_value=False):
            r = anexos.da_area_de_transferencia("Hub")
        self.assertEqual(r["avisos"][0].chave, "anexo.aviso_vazio")

        pasta = self.tmp / "cheia"
        pasta.mkdir()
        with mock.patch.object(anexos.Path, "exists", return_value=True), self.assertRaises(OSError) as cm:
            anexos.destino_livre(pasta, "a.txt")
        self.assertEqual(_mensagem(cm.exception).chave, "anexo.nomes_demais")


# ---- 3. títulos montados pelo app ----------------------------------------------------------------


class MensagemGuardadaTests(TesteIsolado):
    def test_json_ida_e_volta_com_aninhada(self):
        m = M("fork.titulo_sessao", rotulo=M("fork.rotulo", titulo="Pai", turno=2))
        de_volta = i18n.de_json(i18n.para_json(m))
        self.assertEqual((str(de_volta), de_volta.em("en")), ("↳ Pai (turno 2)", "↳ Pai (turn 2)"))
        self.assertIsNone(i18n.de_json("{quebrado"))
        self.assertIsNone(i18n.de_json(None))

    def test_no_idioma_nao_reconhece_texto_digitado(self):
        # texto do usuário que por acaso bate com um molde pt-BR não é "traduzido"
        self.assertEqual(i18n.no_idioma("Nomes demais iguais na pasta de anexos.", "en"), "Nomes demais iguais na pasta de anexos.")
        self.assertEqual(i18n.no_idioma(M("aba.titulo.resume"), "en"), "Resume")


class TitulosNoIdiomaTests(TesteApi):
    def test_store_titulo_do_app_segue_o_leitor_e_o_do_usuario_fica(self):
        self.store.registrar_sessao("s1", self.hid)
        self.store.atualizar_sessao("s1", titulo=M("aba.continuacao", nome="Migração"))
        self.assertEqual(self.store.sessao("s1")["titulo"], "Continuação: Migração")
        with i18n.como_leitor("en"):
            self.assertEqual(self.store.sessao("s1")["titulo"], "Continued: Migração")
            self.assertEqual(self.store.sessoes_do_hub(self.hid)[0]["titulo"], "Continued: Migração")
        self.assertNotIn("titulo_chave", self.store.sessao("s1"))
        # (pela API, com o X-CO-Lang da requisição: test_duplicar_no_turno_titulos_seguem_o_idioma)
        # renomeado pelo usuário: texto puro, igual em qualquer idioma
        self.assertEqual(self.cli.put("/api/sessoes/s1", json={"hub_id": self.hid, "titulo": "Meu título"}).status_code, 200)
        with i18n.como_leitor("en"):
            self.assertEqual(self.store.sessao("s1")["titulo"], "Meu título")
        # título de outra fonte (hook, co/titulo.py) também apaga a chave
        self.store.atualizar_sessao("s1", titulo=M("aba.continuacao", nome="X"))
        self.store.atualizar_sessao("s1", titulo="pelo assunto", titulo_fonte="ia")
        with i18n.como_leitor("en"):
            self.assertEqual(self.store.sessao("s1")["titulo"], "pelo assunto")

    def test_sem_cabecalho_vale_a_preferencia_salva(self):
        self.store.registrar_sessao("s1", self.hid)
        self.store.atualizar_sessao("s1", titulo=M("aba.continuacao", nome="Y"))
        self.cli.put("/api/preferencias/idioma", json={"idioma": "en"})
        self.assertEqual(self.store.sessao("s1")["titulo"], "Continued: Y")

    def test_aba_retomada_e_terminal_no_idioma_da_requisicao(self):
        self.store.registrar_sessao("velha", self.hid)
        self.store.atualizar_sessao("velha", titulo="Conversa antiga")
        t = self.abrir("resume", "velha")
        self.assertEqual(t["titulo"], "A · Retomar: Conversa antiga")
        self.assertEqual(self.terminais()[t["tid"]]["titulo"], "A · Retomar: Conversa antiga")
        en = {x["tid"]: x for x in self.cli.get("/api/terminais", headers=EN).json()}
        self.assertEqual(en[t["tid"]]["titulo"], "A · Resume: Conversa antiga")
        sh = self.abrir("shell")
        self.assertEqual(sh["titulo"], "A · Terminal")
        # aba nova: o nome do agente (não traduz) com o Projeto
        novo = self.abrir("novo")
        self.assertEqual(en[t["tid"]]["titulo"].split(" · ")[0], "A")
        self.assertTrue(novo["titulo"].startswith("A · "), novo["titulo"])

    def test_duplicar_no_turno_titulos_seguem_o_idioma(self):
        pai = sessions.transcript_esperado(str(self.pasta_hub), "pai")
        escrever_jsonl(pai, conversa_real("pai", ["um", "dois"], str(self.pasta_hub), titulo_ai="Título do pai"))
        self.store.registrar_sessao("pai", self.hid, nome=NOME, transcript_path=str(pai))
        r = self.cli.post("/api/sessoes/pai/bifurcar-em", json={"hub_id": self.hid, "turno": 1})
        self.assertEqual(r.status_code, 200, r.text)
        term = r.json()
        en = {x["tid"]: x for x in self.cli.get("/api/terminais", headers=EN).json()}[term["tid"]]
        self.assertTrue(en["titulo"].startswith("A · Duplicate: Título do pai (turn 1)"), en["titulo"])
        lista = {x["session_id"]: x for x in self.cli.get(f"/api/hubs/{self.hid}/sessoes", headers=EN).json()}
        self.assertEqual(lista[term["session_id"]]["titulo"], "↳ Título do pai (turn 1)")
        lista = {x["session_id"]: x for x in self.cli.get(f"/api/hubs/{self.hid}/sessoes").json()}
        self.assertEqual(lista[term["session_id"]]["titulo"], "↳ Título do pai (turno 1)")
