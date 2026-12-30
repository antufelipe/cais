from __future__ import annotations

from tests.base import DISCO_IGNORA_CAIXA, TesteIsolado

from co.store import HubInvalido, Store


class StoreTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def test_adicionar_e_listar_hub(self):
        hub = self.store.adicionar_hub("  Hub A ", str(self.pasta_hub))
        self.assertEqual(hub["nome"], "Hub A")
        self.assertEqual([h["nome"] for h in self.store.listar_hubs()], ["Hub A"])

    def test_pasta_inexistente_recusa(self):
        with self.assertRaises(HubInvalido):
            self.store.adicionar_hub("X", str(self.tmp / "nao-existe"))

    def test_nome_duplicado_recusa(self):
        self.store.adicionar_hub("X", str(self.pasta_hub))
        with self.assertRaises(HubInvalido):
            self.store.adicionar_hub("X", str(self.pasta_hub))

    def test_hub_por_pasta_pega_o_mais_especifico(self):
        filho = self.pasta_hub / "sub"
        filho.mkdir()
        pai = self.store.adicionar_hub("pai", str(self.pasta_hub))
        sub = self.store.adicionar_hub("sub", str(filho))
        self.assertEqual(self.store.hub_por_pasta(str(filho / "x"))["id"], sub["id"])
        if DISCO_IGNORA_CAIXA:
            self.assertEqual(self.store.hub_por_pasta(str(self.pasta_hub).upper())["id"], pai["id"])
        self.assertIsNone(self.store.hub_por_pasta(str(self.tmp)))

    def test_remover_hub_mantem_sessoes(self):
        hub = self.store.adicionar_hub("X", str(self.pasta_hub))
        self.store.registrar_sessao("s1", hub["id"])
        self.store.remover_hub(hub["id"])
        self.assertIsNone(self.store.sessao("s1")["hub_id"])

    def test_registrar_sessao_upsert_nao_sobrescreve_origem(self):
        hub = self.store.adicionar_hub("X", str(self.pasta_hub))
        self.store.registrar_sessao("s1", hub["id"], origem="novo", nome="n1")
        self.store.atualizar_sessao("s1", encerrada_em="2026-01-01", motivo_fim="exit")
        s = self.store.registrar_sessao("s1", hub["id"], origem="resume", nome="outro")
        self.assertEqual(s["origem"], "novo")
        self.assertEqual(s["nome"], "n1")
        self.assertIsNone(s["encerrada_em"])

    def test_checkpoints_numerados(self):
        self.store.registrar_checkpoint("s1", 10, 100, "a", "p1")
        c = self.store.registrar_checkpoint("s1", 20, 200, "b", "p2")
        self.assertEqual(c["turno"], 2)
        self.assertEqual([x["sha256"] for x in self.store.checkpoints("s1")], ["a", "b"])
