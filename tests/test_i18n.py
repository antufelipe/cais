"""Idiomas (co/i18n.py): normalização, fallback, rotas de preferência e erros traduzidos pelo header."""

from __future__ import annotations

import os
import re
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from tests.base import TesteIsolado
from tests.fakes import TesteApi

from co import contexto, i18n, launcher, titulo
from co.server import TOKEN_HEADER, criar_app
from co.store import GrupoInvalido, HubInvalido

TOKEN = "segredo"
RE_VAR = re.compile(r"\{(\w+)\}")


class FuncoesTests(unittest.TestCase):
    def test_normalizar(self):
        casos = {
            "pt-BR": "pt-BR", "pt_BR": "pt-BR", "pt-br": "pt-BR", "pt": "pt-BR", "PT-PT": "pt-BR",
            "en": "en", "en-US": "en", "EN_gb": "en", " en ": "en",
        }
        for valor, esperado in casos.items():
            with self.subTest(valor):
                self.assertEqual(i18n.normalizar(valor), esperado)
        self.assertEqual(i18n.normalizar("fr"), i18n.PADRAO)
        self.assertEqual(i18n.normalizar(""), i18n.PADRAO)
        self.assertEqual(i18n.normalizar(None), i18n.PADRAO)
        self.assertIsNone(i18n.normalizar("fr", None))
        self.assertIsNone(i18n.normalizar("", None))

    def test_idiomas_e_disponiveis(self):
        self.assertEqual(i18n.IDIOMAS[:2], ("pt-BR", "en"))
        self.assertEqual(i18n.PADRAO, "pt-BR")
        self.assertIn({"codigo": "pt-BR", "nome": "Português (Brasil)"}, i18n.disponiveis())
        self.assertIn({"codigo": "en", "nome": "English"}, i18n.disponiveis())

    def test_t_com_vars(self):
        self.assertEqual(i18n.t("conversa.nao_encontrada", "pt-BR", session_id="abc"), "Conversa não encontrada: abc")
        self.assertEqual(i18n.t("conversa.nao_encontrada", "en", session_id="abc"), "Conversation not found: abc")
        self.assertEqual(i18n.t("fork.rotulo", "en-US", titulo="X", turno=2), "X (turn 2)")
        self.assertEqual(i18n.t("projeto.nao_encontrado", idioma="en"), "Project not found.", "idioma por nome")
        self.assertEqual(i18n.t("conversa.nao_encontrada", "en"), "Conversation not found: {session_id}", "sem var: molde")

    def test_fallback(self):
        i18n.TEXTOS["en"].pop("teste.so_pt", None)
        i18n.PT_BR["teste.so_pt"] = "Só em português: {x}"
        try:
            self.assertEqual(i18n.t("teste.so_pt", "en", x=1), "Só em português: 1", "sem tradução: pt-BR")
            self.assertEqual(i18n.t("teste.so_pt", "fr", x=1), "Só em português: 1", "idioma desconhecido: pt-BR")
        finally:
            del i18n.PT_BR["teste.so_pt"]
        self.assertEqual(i18n.t("chave.que.nao.existe", "en"), "chave.que.nao.existe")

    def test_toda_chave_pt_existe_em_en_com_as_mesmas_vars(self):
        faltando = sorted(set(i18n.PT_BR) - set(i18n.EN))
        self.assertEqual(faltando, [])
        self.assertEqual(sorted(set(i18n.EN) - set(i18n.PT_BR)), [], "chave só em en")
        for chave, pt in i18n.PT_BR.items():
            with self.subTest(chave):
                self.assertEqual(set(RE_VAR.findall(pt)), set(RE_VAR.findall(i18n.EN[chave])))

    def test_sem_nome_de_cliente(self):
        # Nomes proibidos vêm de fora do repositório: CO_TERMOS_PROIBIDOS="nome1,nome2"
        termos = [t.strip() for t in os.environ.get("CO_TERMOS_PROIBIDOS", "").split(",") if t.strip()]
        if not termos:
            self.skipTest("CO_TERMOS_PROIBIDOS não definido")
        padrao = r"(?i)\b(" + "|".join(map(re.escape, termos)) + r")\b"
        for codigo, textos in i18n.TEXTOS.items():
            for chave, texto in textos.items():
                self.assertNotRegex(texto, padrao, f"{codigo}:{chave}")

    def test_mensagem_mantem_o_texto_pt_br(self):
        exc = HubInvalido(i18n.M("hub.nome_duplicado", nome="A"))
        self.assertEqual(str(exc), "Já existe um Projeto chamado 'A'.")
        self.assertEqual(i18n.traduzir(i18n.de_excecao(exc), "en"), "A Project named 'A' already exists.")
        self.assertEqual(i18n.traduzir(i18n.de_excecao(exc), "pt-BR"), "Já existe um Projeto chamado 'A'.")
        self.assertEqual(str(GrupoInvalido(i18n.M("campo.nao_nulo", campo="ordem"))), "'ordem' não pode ser nulo.")

    def test_reconhece_texto_pt_br_de_outros_modulos(self):
        texto = "A conversa tem 3 turno(s); o turno 9 não existe."  # co/sessions.py
        self.assertEqual(i18n.traduzir(texto, "en"), "The conversation has 3 turn(s); turn 9 doesn't exist.")
        self.assertEqual(i18n.traduzir("VS Code (code) não encontrado no PATH.", "en"), "VS Code (code) not found on PATH.")
        self.assertEqual(i18n.traduzir("qualquer outra coisa", "en"), "qualquer outra coisa")

    def test_launcher_e_clis_traduzem(self):
        with self.assertRaises(ValueError) as cm:
            launcher.montar({"id": 1, "pasta": "C:\\x", "nome": "A"}, "fork", None, cli="codex")
        self.assertEqual(str(cm.exception), "Codex CLI não permite duplicar conversa")
        self.assertEqual(i18n.traduzir(i18n.de_excecao(cm.exception), "en"), "Codex CLI can't duplicate conversations")

    def test_idioma_da_requisicao(self):
        class Req:
            def __init__(self, headers):
                self.headers = headers

        class Store:
            def __init__(self, valor):
                self.valor = valor

            def preferencia(self, chave, padrao=None):
                return self.valor if chave == "idioma" else padrao

        self.assertEqual(i18n.idioma_da_requisicao(Req({"X-CO-Lang": "en-US"}), Store("pt-BR")), "en")
        self.assertEqual(i18n.idioma_da_requisicao(Req({}), Store("en")), "en")
        self.assertEqual(i18n.idioma_da_requisicao(Req({"accept-language": "fr;q=1, en;q=0.8"}), Store(None)), "en")
        self.assertEqual(i18n.idioma_da_requisicao(Req({"accept-language": "fr"}), None), "pt-BR")
        self.assertEqual(i18n.idioma_da_requisicao(Req({"X-CO-Lang": "xx"}), None), "pt-BR")

    def test_contexto_segue_o_idioma(self):
        grupo = {"id": 1, "nome": "Relatórios"}
        pt = contexto.prompt_inicial(Path("C:/x.md"), grupo)
        self.assertTrue(pt.startswith("Leia o arquivo"))
        en = contexto.prompt_inicial(Path("C:/x.md"), grupo, "en")
        self.assertTrue(en.startswith("Read the file"), en)
        self.assertIn("'Relatórios'", en)
        texto, _ = contexto.gerar(grupo, {"nome": "A"}, [], "faça x", idioma="en")
        self.assertTrue(texto.startswith("# Topic context: Relatórios"))
        self.assertIn("## Instructions for this conversation", texto)

    def test_pedido_de_titulo(self):
        self.assertNotIn("English", titulo.montar_pedido(None, ["corrigir o relatório"]))
        self.assertIn("English", titulo.montar_pedido(None, ["fix the report"], "en"))


class RotasTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.app = criar_app(token=TOKEN)
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = TOKEN

    def tearDown(self) -> None:
        self.app.state.store.close()
        super().tearDown()

    def test_preferencia_get_put_400(self):
        r = self.cli.get("/api/preferencias/idioma")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["idioma"], "pt-BR")
        self.assertIs(r.json()["salvo"], False)
        self.assertEqual(r.json()["disponiveis"][:2], [
            {"codigo": "pt-BR", "nome": "Português (Brasil)"}, {"codigo": "en", "nome": "English"},
        ])
        r = self.cli.put("/api/preferencias/idioma", json={"idioma": "en-US"})
        self.assertEqual((r.status_code, r.json()["idioma"]), (200, "en"))
        self.assertEqual(self.app.state.store.preferencia("idioma"), "en")
        self.assertEqual(self.cli.get("/api/preferencias/idioma").json()["idioma"], "en")
        self.assertIs(self.cli.get("/api/preferencias/idioma").json()["salvo"], True)
        r = self.cli.put("/api/preferencias/idioma", json={"idioma": "klingon"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["detail"], "Unsupported language: klingon.", "erro no idioma salvo")
        r = self.cli.put("/api/preferencias/idioma", json={"idioma": "xx"}, headers={"X-CO-Lang": "pt-BR"})
        self.assertEqual(r.json()["detail"], "Idioma não suportado: xx.")
        self.assertEqual(self.app.state.store.preferencia("idioma"), "en", "400 não muda a preferência")

    def test_saude_tem_idioma_do_app(self):
        """saude e GET preferencias: salvo > Accept-Language > pt-BR; o X-CO-Lang da chamada não conta."""
        self.assertEqual(self.cli.get("/api/saude").json()["idioma"], "pt-BR")
        self.assertEqual(self.cli.get("/api/saude", headers={"X-CO-Lang": "en"}).json()["idioma"], "pt-BR")
        self.assertEqual(self.cli.get("/api/saude", headers={"Accept-Language": "en-US,en;q=0.9"}).json()["idioma"], "en")
        self.cli.put("/api/preferencias/idioma", json={"idioma": "en"})
        self.assertEqual(self.cli.get("/api/saude").json()["idioma"], "en")
        self.assertEqual(self.cli.get("/api/saude", headers={"X-CO-Lang": "pt-BR"}).json()["idioma"], "en")
        self.assertEqual(self.cli.get("/api/preferencias/idioma", headers={"X-CO-Lang": "pt-BR"}).json()["idioma"], "en")

    def test_avisos_de_anexo_traduzidos(self):
        self.assertEqual(i18n.traduzir("A área de transferência não tem arquivos nem imagem.", "en"),
                         "The clipboard has no files or image.")
        self.assertEqual(i18n.traduzir("x.pdf: maior que 50 MB — vai o caminho original", "en"),
                         "x.pdf: larger than 50 MB — using the original path")
        self.assertEqual(i18n.traduzir("x.pdf: não encontrado", "en"), "x.pdf: not found")

    def test_locale_novo_por_arquivo(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            Path(d, "es.json").write_text(json.dumps({"_nome": "Español", "projeto.nao_encontrado": "Proyecto no encontrado."}),
                                          encoding="utf-8")
            try:
                i18n._carregar_locales(Path(d))
                self.assertEqual(i18n.NOMES["es"], "Español")
                self.assertEqual(i18n.t("projeto.nao_encontrado", "es"), "Proyecto no encontrado.")
                self.assertIn({"codigo": "es", "nome": "Español"}, i18n.disponiveis())
                self.assertEqual(i18n.t("topico.nao_encontrado", "es"), "Tópico não encontrado.", "falta: pt-BR")
            finally:
                i18n.TEXTOS.pop("es", None)
                i18n.NOMES.pop("es", None)
                i18n.IDIOMAS = tuple(i18n.TEXTOS)

    def test_erro_da_rota_no_idioma_do_header(self):
        r = self.cli.get("/api/hubs/999/sessoes", headers={"X-CO-Lang": "en"})
        self.assertEqual((r.status_code, r.json()["detail"]), (404, "Project not found."))
        r = self.cli.get("/api/hubs/999/sessoes", headers={"X-CO-Lang": "pt-BR"})
        self.assertEqual((r.status_code, r.json()["detail"]), (404, "Projeto não encontrado."))
        r = self.cli.get("/api/hubs/999/sessoes")
        self.assertEqual(r.json()["detail"], "Projeto não encontrado.", "sem header: pt-BR")

    def test_erro_do_store_e_409_traduzidos(self):
        r = self.cli.post("/api/hubs", json={"nome": "", "pasta": str(self.pasta_hub)}, headers={"X-CO-Lang": "en"})
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "Enter the Project's name."))
        self.assertEqual(self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)}).status_code, 200)
        r = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(self.pasta_hub)}, headers={"X-CO-Lang": "en"})
        self.assertEqual((r.status_code, r.json()["detail"]), (409, "This folder is already the Project 'A'."))
        r = self.cli.post("/api/hubs", json={"nome": "B", "pasta": str(self.pasta_hub)})
        self.assertEqual(r.json()["detail"], "Essa pasta já é o Projeto 'A'.")

    def test_token_invalido_traduzido(self):
        r = TestClient(self.app).get("/api/hubs", headers={"X-CO-Lang": "en"})
        self.assertEqual((r.status_code, r.json()["detail"]), (401, "invalid token"))
        self.assertEqual(TestClient(self.app).get("/api/hubs").json()["detail"], "token inválido")


class AbasTests(TesteApi):
    def test_titulo_da_aba_no_idioma(self):
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "shell"}, headers={"X-CO-Lang": "en"})
        self.assertEqual(r.json()["titulo"], "A · Terminal")
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "resume", "session_id": "abc"},
                          headers={"X-CO-Lang": "en"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["titulo"].startswith("A · Resume: "), r.json()["titulo"])
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "resume", "session_id": "abc"})
        self.assertTrue(r.json()["titulo"].startswith("A · Retomar: "), r.json()["titulo"])

    def test_erro_do_launcher_no_idioma(self):
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "fork", "cli": "codex", "session_id": "x"},
                          headers={"X-CO-Lang": "en"})
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "Codex CLI can't duplicate conversations"))
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "cli": "nao-existe"},
                          headers={"X-CO-Lang": "en"})
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "Unknown agent: nao-existe"))


if __name__ == "__main__":
    unittest.main()
