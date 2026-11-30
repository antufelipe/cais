"""Compositor (co/compositor.py): arquivos para o @arquivo, preferências e rotas."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from co import compositor
from tests.base import TesteIsolado
from tests.fakes import TesteApi


class TestListarArquivos(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        compositor._cache.clear()
        raiz = self.pasta_hub
        (raiz / "src" / "ui").mkdir(parents=True)
        (raiz / "src" / "ui" / "Botao.tsx").write_text("x", encoding="utf-8")
        (raiz / "src" / "servidor.py").write_text("x", encoding="utf-8")
        (raiz / "README.md").write_text("x", encoding="utf-8")
        (raiz / "node_modules" / "lib").mkdir(parents=True)
        (raiz / "node_modules" / "lib" / "botao.js").write_text("x", encoding="utf-8")
        (raiz / ".venv").mkdir()
        (raiz / ".venv" / "botao.py").write_text("x", encoding="utf-8")

    def test_varredura_pula_pastas_pesadas_e_usa_barra(self):
        nomes = compositor.arquivos_da_pasta(str(self.pasta_hub))
        self.assertIn("src/ui/Botao.tsx", nomes)
        self.assertIn("README.md", nomes)
        self.assertFalse(any(n.startswith(("node_modules", ".venv")) for n in nomes), nomes)

    def test_busca_prefere_nome_do_arquivo(self):
        r = compositor.listar_arquivos(str(self.pasta_hub), "botao")
        self.assertEqual(r[0], "src/ui/Botao.tsx")
        self.assertEqual(compositor.listar_arquivos(str(self.pasta_hub), "srvdr"), ["src/servidor.py"])  # subsequência
        self.assertEqual(compositor.listar_arquivos(str(self.pasta_hub), "zzz"), [])

    def test_sem_filtro_limita_e_pasta_inexistente(self):
        self.assertEqual(len(compositor.listar_arquivos(str(self.pasta_hub), "", limite=2)), 2)
        self.assertEqual(compositor.listar_arquivos(str(self.pasta_hub / "nao-existe"), "a"), [])


class TestPrefs(unittest.TestCase):
    def test_normaliza_limites_e_tipos(self):
        d = compositor.normalizar_prefs({
            "visivel": 1, "envio": "outro", "altura": "9999", "fila": 0,
            "snippets": [{"nome": "a", "texto": "x"}, {"nome": "", "texto": "y"}, "lixo", {"nome": "b", "texto": "  "}],
            "historico": ["um", "", 3, "dois"] + [f"h{i}" for i in range(300)],
        })
        self.assertIs(d["visivel"], True)
        self.assertIs(d["fila"], False)
        self.assertEqual(d["envio"], "enter")
        self.assertEqual(d["altura"], 600)
        self.assertEqual(d["snippets"], [{"nome": "a", "texto": "x"}])
        self.assertEqual(len(d["historico"]), compositor.MAX_HISTORICO)
        self.assertEqual(d["historico"][-1], "h299")
        self.assertEqual(compositor.normalizar_prefs(None), compositor.PADRAO)


class TestRotas(TesteApi):
    def test_preferencias_get_put_mescla(self):
        self.assertEqual(self.cli.get("/api/preferencias/compositor").json(), compositor.PADRAO)
        r = self.cli.put("/api/preferencias/compositor", json={"valores": {"visivel": True, "envio": "ctrl_enter"}})
        self.assertEqual(r.status_code, 200)
        r = self.cli.put("/api/preferencias/compositor", json={"valores": {"snippets": [{"nome": "rev", "texto": "revise {{pasta}}"}]}})
        d = r.json()
        self.assertEqual((d["visivel"], d["envio"]), (True, "ctrl_enter"), "PUT mescla com o salvo")
        self.assertEqual(self.cli.get("/api/preferencias/compositor").json()["snippets"][0]["nome"], "rev")
        self.assertEqual(TestClient(self.app).get("/api/preferencias/compositor").status_code, 401)

    def test_arquivos_da_aba(self):
        compositor._cache.clear()
        (self.pasta_hub / "app.py").write_text("x", encoding="utf-8")
        tid = self.abrir(modo="shell")["tid"]
        d = self.cli.get(f"/api/terminais/{tid}/arquivos", params={"q": "app"}).json()
        self.assertIn("app.py", d["arquivos"])
        self.assertEqual(self.cli.get("/api/terminais/nao-existe/arquivos").status_code, 404)


if __name__ == "__main__":
    unittest.main()
