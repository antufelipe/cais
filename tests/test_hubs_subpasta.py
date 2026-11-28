from __future__ import annotations

import os
from pathlib import Path

from tests.base import TesteIsolado
from tests.fakes import TesteApi

from co import sessions
from co.store import HubDuplicado, Store, nome_de_pasta


class NomeDePastaTests(TesteIsolado):
    def test_nome_de_pasta(self):
        self.assertEqual(nome_de_pasta("Operação"), "Operacao")
        self.assertEqual(nome_de_pasta("Vendas Online"), "Vendas-Online")
        self.assertEqual(nome_de_pasta('a/b:c*?"<>|'), "abc")
        self.assertEqual(nome_de_pasta("  ...  "), "projeto")


class StoreSubpastaTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()
        self.base = self.tmp / "Hubs"
        self.base.mkdir()

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def test_varios_hubs_na_mesma_pasta(self):
        a = self.store.adicionar_hub("Operação", str(self.base), subpasta=True)
        b = self.store.adicionar_hub("Vendas", str(self.base), subpasta=True)
        self.assertEqual(Path(a["pasta"]), self.base / "Operacao")
        self.assertEqual(Path(b["pasta"]), self.base / "Vendas")
        self.assertTrue((self.base / "Operacao").is_dir() and (self.base / "Vendas").is_dir())
        self.assertEqual(Path(a["pasta_base"]), self.base)
        # cada hub tem a própria pasta de sessões do Claude
        self.assertNotEqual(sessions.slug_da_pasta(a["pasta"]), sessions.slug_da_pasta(b["pasta"]))
        # o cwd do Claude de cada um cai no hub certo
        self.assertEqual(self.store.hub_por_pasta(a["pasta"])["id"], a["id"])
        self.assertEqual(self.store.hub_por_pasta(str(self.base / "Vendas" / "src"))["id"], b["id"])

    def test_duplicado_sugere_subpasta(self):
        self.store.adicionar_hub("Raiz", str(self.base))
        with self.assertRaises(HubDuplicado) as ctx:
            self.store.adicionar_hub("Vendas", str(self.base))
        self.assertEqual(Path(ctx.exception.sugestao_subpasta), self.base / "Vendas")
        self.assertFalse((self.base / "Vendas").exists(), "não cria nada quando recusa")

    def test_mesmo_nome_na_mesma_base_recusa(self):
        self.store.adicionar_hub("Vendas", str(self.base), subpasta=True)
        with self.assertRaises(Exception):
            self.store.adicionar_hub("Vendas", str(self.base), subpasta=True)

    def test_renomear_nao_move_a_pasta(self):
        a = self.store.adicionar_hub("Operação", str(self.base), subpasta=True)
        e = self.store.editar_hub(a["id"], "Operação 2", a["pasta"])
        self.assertEqual(e["pasta"], a["pasta"], "as sessões já gravadas continuam na mesma pasta")

    def test_subpasta_existente_e_reaproveitada(self):
        (self.base / "Vendas").mkdir()
        (self.base / "Vendas" / "README.md").write_text("x")
        h = self.store.adicionar_hub("Vendas", str(self.base), subpasta=True)
        self.assertTrue((Path(h["pasta"]) / "README.md").exists())


class RotaSubpastaTests(TesteApi):
    def test_409_traz_sugestao_e_subpasta_resolve(self):
        base = self.tmp / "Base"
        base.mkdir()
        self.assertEqual(self.cli.post("/api/hubs", json={"nome": "Um", "pasta": str(base)}).status_code, 200)
        r = self.cli.post("/api/hubs", json={"nome": "Dois", "pasta": str(base)})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(Path(r.json()["sugestao_subpasta"]), base / "Dois")
        r = self.cli.post("/api/hubs", json={"nome": "Dois", "pasta": str(base), "subpasta": True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(Path(r.json()["pasta"]), base / "Dois")
        self.assertTrue(os.path.isdir(base / "Dois"))
