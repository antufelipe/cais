"""V2 do store (contrato C4): coluna cli, cli_padrao do Projeto, preferências, CLIs
personalizados, abas de CLIs genéricos fora da oferta de reabrir e migração de um
centro.db criado pelo schema anterior à V2."""

from __future__ import annotations

import os
import sqlite3
from unittest import mock

from tests.base import TesteIsolado

from co import config, titulo
from co.store import CliInvalido, GrupoInvalido, HubInvalido, NaoEncontrado, Store

# Schema congelado da v1 (antes da V2), com as colunas que a v1 já tinha migrado.
SCHEMA_PRE_V2 = """
CREATE TABLE hubs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    nome          TEXT NOT NULL UNIQUE,
    pasta         TEXT NOT NULL,
    criado_em     TEXT NOT NULL,
    ultimo_acesso TEXT,
    repo_github   TEXT,
    pasta_base    TEXT
);
CREATE TABLE sessoes (
    session_id       TEXT PRIMARY KEY,
    hub_id           INTEGER REFERENCES hubs(id) ON DELETE SET NULL,
    nome             TEXT,
    titulo           TEXT,
    origem           TEXT NOT NULL DEFAULT 'novo',
    pai_session_id   TEXT,
    transcript_path  TEXT,
    espelho_path     TEXT,
    iniciada_em      TEXT NOT NULL,
    encerrada_em     TEXT,
    motivo_fim       TEXT,
    ultimo_evento_em TEXT,
    grupo_id         INTEGER REFERENCES grupos(id) ON DELETE SET NULL,
    arquivada        INTEGER NOT NULL DEFAULT 0,
    ordem_grupo      INTEGER NOT NULL DEFAULT 0,
    titulo_manual    INTEGER NOT NULL DEFAULT 0,
    titulo_fonte       TEXT,
    titulo_avaliado_em TEXT,
    titulo_enviado     TEXT
);
CREATE TABLE grupos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    hub_id    INTEGER REFERENCES hubs(id) ON DELETE CASCADE,
    nome      TEXT NOT NULL,
    cor       TEXT,
    ordem     INTEGER NOT NULL DEFAULT 0,
    recolhido INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL,
    UNIQUE (hub_id, nome)
);
CREATE TABLE eventos (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT NOT NULL,
    tipo         TEXT NOT NULL,
    ts           TEXT NOT NULL,
    payload_json TEXT,
    tid          TEXT
);
CREATE TABLE checkpoints (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    TEXT NOT NULL,
    turno         INTEGER NOT NULL,
    ts            TEXT NOT NULL,
    linhas        INTEGER NOT NULL,
    bytes         INTEGER NOT NULL,
    sha256        TEXT NOT NULL,
    prompt_resumo TEXT
);
CREATE TABLE terminais_abertos (
    tid         TEXT PRIMARY KEY,
    execucao    TEXT NOT NULL,
    hub_id      INTEGER,
    modo        TEXT NOT NULL,
    session_id  TEXT,
    alvo        TEXT,
    ordem       INTEGER NOT NULL DEFAULT 0,
    aberto_em   TEXT NOT NULL,
    fechado_em  TEXT,
    fechado_por TEXT
);
CREATE TABLE esteira_repos (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    repo      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    nome      TEXT,
    oculto    INTEGER NOT NULL DEFAULT 0,
    ordem     INTEGER,
    manual    INTEGER NOT NULL DEFAULT 0,
    criado_em TEXT NOT NULL
);
CREATE TABLE titulo_pedidos (
    session_id TEXT PRIMARY KEY,
    pedido_em  TEXT NOT NULL
);
"""

AGORA = "2026-11-01T10:00:00+00:00"


class MigracaoPreV2Tests(TesteIsolado):
    def _banco_pre_v2(self) -> None:
        conn = sqlite3.connect(config.db_path())
        conn.executescript(SCHEMA_PRE_V2)
        conn.execute(
            "INSERT INTO hubs (id, nome, pasta, criado_em, repo_github) VALUES (1, 'Antigo', ?, ?, 'org/repo')",
            (str(self.pasta_hub), AGORA),
        )
        conn.execute(
            "INSERT INTO sessoes (session_id, hub_id, titulo, iniciada_em, titulo_fonte) "
            "VALUES ('s1', 1, 'Velha', ?, 'ia')",
            (AGORA,),
        )
        conn.execute(
            "INSERT INTO terminais_abertos (tid, execucao, hub_id, modo, session_id, aberto_em) "
            "VALUES ('t1', 'exec-velha', 1, 'retomar', 's1', ?)",
            (AGORA,),
        )
        conn.execute("INSERT INTO esteira_repos (repo, criado_em) VALUES ('org/repo', ?)", (AGORA,))
        conn.commit()
        conn.close()

    def test_migracao_idempotente_preserva_dados(self):
        self._banco_pre_v2()
        for _ in range(3):
            store = Store()
            try:
                cols = lambda t: {r["name"] for r in store.conn.execute(f"PRAGMA table_info({t})")}  # noqa: E731
                self.assertIn("cli", cols("sessoes"))
                self.assertIn("cli", cols("terminais_abertos"))
                self.assertIn("cli_padrao", cols("hubs"))
                tabelas = {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertTrue({"clis_personalizados", "preferencias", "esteira_repos"} <= tabelas)

                s = store.sessao("s1")
                self.assertEqual((s["titulo"], s["titulo_fonte"], s["hub_id"], s["cli"]), ("Velha", "ia", 1, "claude"))
                h = store.hub(1)
                self.assertEqual((h["nome"], h["repo_github"], h["cli_padrao"]), ("Antigo", "org/repo", None))
                t = store.conn.execute("SELECT cli, modo FROM terminais_abertos WHERE tid = 't1'").fetchone()
                self.assertEqual(tuple(t), ("claude", "retomar"))
                # a aba antiga continua na oferta de reabrir
                self.assertEqual([x["session_id"] for x in store.terminais_para_reabrir("exec-nova")], ["s1"])
                self.assertEqual(store.conn.execute("SELECT COUNT(*) FROM esteira_repos").fetchone()[0], 1)
            finally:
                store.close()


class StoreV2Tests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()
        self.hub = self.store.adicionar_hub("A", str(self.pasta_hub))

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    # ---- cli em sessões, abas e Projeto ------------------------------------

    def test_sessao_cli_padrao_e_explicito(self):
        self.assertEqual(self.store.registrar_sessao("s1", self.hub["id"])["cli"], "claude")
        self.assertEqual(self.store.registrar_sessao("s2", self.hub["id"], cli="codex")["cli"], "codex")
        # upsert sem cli não sobrescreve o que já existe
        self.assertEqual(self.store.registrar_sessao("s2", self.hub["id"])["cli"], "codex")
        self.store.atualizar_sessao("s1", cli="gemini")
        self.assertEqual(self.store.sessao("s1")["cli"], "gemini")

    def test_cli_padrao_do_projeto(self):
        self.assertIsNone(self.hub["cli_padrao"])
        h = self.store.editar_hub(self.hub["id"], "A", str(self.pasta_hub), cli_padrao="codex")
        self.assertEqual(h["cli_padrao"], "codex")
        h = self.store.editar_hub(self.hub["id"], "A", str(self.pasta_hub))  # sem a chave: mantém
        self.assertEqual(h["cli_padrao"], "codex")
        h = self.store.editar_hub(self.hub["id"], "A", str(self.pasta_hub), cli_padrao="")
        self.assertIsNone(h["cli_padrao"])
        outra = self.tmp / "outra"
        outra.mkdir()
        self.assertEqual(self.store.adicionar_hub("B", str(outra), cli_padrao="gemini")["cli_padrao"], "gemini")

    def test_registrar_terminal_cli_e_reabrir_so_claude(self):
        hid = self.hub["id"]
        self.store.registrar_terminal("t1", "exec1", hid, "retomar", "s-claude", "s-claude")
        self.store.registrar_terminal("t2", "exec1", hid, "novo", "s-codex", None, cli="codex")
        self.store.registrar_terminal("t3", "exec1", hid, "shell", None, None)
        clis = dict(self.store.conn.execute("SELECT tid, cli FROM terminais_abertos").fetchall())
        self.assertEqual(clis, {"t1": "claude", "t2": "codex", "t3": "claude"})
        ids = [t["session_id"] for t in self.store.terminais_para_reabrir("exec2")]
        self.assertEqual(ids, ["s-claude"])
        self.assertEqual(ids, [t["session_id"] for t in self.store.terminais_anteriores("exec2")])

    # ---- preferências --------------------------------------------------------

    def test_preferencias_ciclo(self):
        self.assertIsNone(self.store.preferencia("x"))
        self.assertEqual(self.store.preferencia("x", "padrao"), "padrao")
        self.store.definir_preferencia("x", "1")
        self.assertEqual(self.store.preferencia("x"), "1")
        self.store.definir_preferencia("x", False)
        self.assertEqual(self.store.preferencia("x"), "0")
        self.store.definir_preferencia("y", 5)
        self.assertEqual(self.store.preferencias(), {"x": "0", "y": "5"})
        self.store.definir_preferencia("x", None)
        self.assertEqual(self.store.preferencia("x", "volta"), "volta")
        # persiste entre conexões
        self.store.close()
        self.store = Store()
        self.assertEqual(self.store.preferencia("y"), "5")

    # ---- CLIs personalizados ---------------------------------------------------

    def test_clis_personalizados_ciclo(self):
        self.assertEqual(self.store.clis_personalizados(), [])
        c = self.store.salvar_cli_personalizado("  Meu   Agente ", " aider --model x ", "aider.exe; python.exe")
        self.assertEqual((c["nome"], c["comando"], c["processos"]), ("Meu Agente", "aider --model x", "aider.exe,python.exe"))
        self.assertTrue(c["criado_em"])
        e = self.store.salvar_cli_personalizado("Outro", "outro", id=c["id"])
        self.assertEqual((e["id"], e["nome"], e["processos"]), (c["id"], "Outro", ""))
        self.store.salvar_cli_personalizado("Alfa", "alfa")
        self.assertEqual([x["nome"] for x in self.store.clis_personalizados()], ["Alfa", "Outro"])
        self.assertTrue(self.store.remover_cli_personalizado(c["id"]))
        self.assertFalse(self.store.remover_cli_personalizado(c["id"]))
        self.assertEqual([x["nome"] for x in self.store.clis_personalizados()], ["Alfa"])

    def test_clis_personalizados_validacao(self):
        with self.assertRaises(CliInvalido):
            self.store.salvar_cli_personalizado("  ", "x")
        with self.assertRaises(CliInvalido):
            self.store.salvar_cli_personalizado("X", "  ")
        with self.assertRaises(NaoEncontrado):
            self.store.salvar_cli_personalizado("X", "x", id=999)

    # ---- copy pelo glossário ---------------------------------------------------

    def test_mensagens_usam_projeto_e_topico(self):
        with self.assertRaisesRegex(HubInvalido, "Projeto"):
            self.store.adicionar_hub("", str(self.pasta_hub))
        with self.assertRaisesRegex(HubInvalido, "já é o Projeto 'A'"):
            self.store.adicionar_hub("B", str(self.pasta_hub))
        with self.assertRaisesRegex(GrupoInvalido, "Tópico"):
            self.store.criar_grupo(self.hub["id"], " ")
        self.store.criar_grupo(self.hub["id"], "Vigência")
        with self.assertRaisesRegex(GrupoInvalido, "Já existe um Tópico chamado 'Vigência' neste Projeto"):
            self.store.criar_grupo(self.hub["id"], "vigencia")
        with self.assertRaisesRegex(NaoEncontrado, "Conversa não encontrada"):
            self.store.editar_sessao("nada", self.hub["id"], titulo="x")

    def test_nome_produto(self):
        self.assertEqual(config.NOME_PRODUTO, "Cais")
        self.assertEqual(config.TAGLINE, "Onde seus agentes de IA atracam.")


class TituloPreferenciaTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        self.store = Store()

    def tearDown(self) -> None:
        self.store.close()
        super().tearDown()

    def test_preferencia_vence_env(self):
        with mock.patch.dict(os.environ, {titulo.ENV_AUTO: "0"}):
            self.assertFalse(titulo.automatico(self.store))
            self.store.definir_preferencia(titulo.PREF_AUTO, True)
            self.assertTrue(titulo.automatico(self.store))
        with mock.patch.dict(os.environ, {titulo.ENV_AUTO: "1"}):
            for valor in ("0", "false", "off", "não"):
                self.store.definir_preferencia(titulo.PREF_AUTO, valor)
                self.assertFalse(titulo.automatico(self.store), valor)
            self.store.definir_preferencia(titulo.PREF_AUTO, None)
            self.assertTrue(titulo.automatico(self.store))
            self.assertTrue(titulo.automatico())

    def test_precisa_avaliar_respeita_preferencia(self):
        sessao = {"session_id": "s1", "titulo_manual": False, "titulo_fonte": None}
        prompt = "corrige o cálculo de vigência do contrato"
        self.assertTrue(titulo.precisa_avaliar(sessao, prompt, store=self.store))
        self.store.definir_preferencia(titulo.PREF_AUTO, "0")
        self.assertFalse(titulo.precisa_avaliar(sessao, prompt, store=self.store))

    def test_gerador_descarta_pedido_com_modulo_desligado(self):
        hub = self.store.adicionar_hub("A", str(self.pasta_hub))
        self.store.registrar_sessao("s1", hub["id"])
        self.store.registrar_evento("s1", "UserPromptSubmit", {"prompt": "corrige o cálculo de vigência"})
        self.store.pedir_titulo("s1")
        chamadas = []
        gerador = titulo.GeradorTitulos(self.store, executar=lambda p: chamadas.append(p) or "Título")
        self.store.definir_preferencia(titulo.PREF_AUTO, "0")
        self.assertTrue(gerador.atender_um())
        self.assertEqual(chamadas, [])
        self.assertIsNone(self.store.proximo_pedido_titulo())
