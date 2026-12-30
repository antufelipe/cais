"""Projetos do tipo workspace (co/workspaces.py): alias, import de .code-workspace, plugin sintético,
.mcp.json, linha de lançamento, subagentes vistos pelo hook e migração de banco antigo."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from tests.base import TesteIsolado, WINDOWS
from tests.fakes import TesteApi

from co import hook, launcher, workspaces
from co.store import Store


def criar_pasta(raiz: Path, nome: str, agentes: dict[str, str] | None = None) -> Path:
    pasta = raiz / nome
    (pasta / ".claude" / "agents").mkdir(parents=True, exist_ok=True)
    for arquivo, texto in (agentes or {}).items():
        (pasta / ".claude" / "agents" / arquivo).write_text(texto, encoding="utf-8")
    return pasta


AGENTE_CARLOS = (
    "---\n"
    "name: Carlos-Agente\n"
    "description: >\n"
    "  Especialista em APIs\n"
    "  do backend.\n"
    "model: sonnet\n"
    "---\n"
    "Você é o Carlos.\n"
)


class AliasTests(TesteIsolado):
    def test_slug(self):
        self.assertEqual(workspaces.slug_alias("Back End (API)"), "back-end-api")
        self.assertEqual(workspaces.slug_alias("Operação_Fiscal"), "operacao-fiscal")
        self.assertEqual(workspaces.slug_alias("  --  "), "pasta")
        self.assertEqual(workspaces.slug_alias("x" * 100), "x" * 64)
        for nome in ("Back End (API)", "Operação", "a.b.c", "123"):
            self.assertTrue(workspaces.alias_valido(workspaces.slug_alias(nome)), nome)
        self.assertFalse(workspaces.alias_valido("Backend"))
        self.assertFalse(workspaces.alias_valido("back_end"))
        self.assertFalse(workspaces.alias_valido("-back"))
        self.assertFalse(workspaces.alias_valido("back-"))

    def test_unico_com_sufixo(self):
        self.assertEqual(workspaces.alias_unico("api", set()), "api")
        self.assertEqual(workspaces.alias_unico("api", {"api"}), "api-2")
        self.assertEqual(workspaces.alias_unico("api", {"api", "api-2"}), "api-3")

    def test_normalizar_pastas(self):
        a = criar_pasta(self.tmp / "um", "api")
        b = criar_pasta(self.tmp / "dois", "api")
        c = criar_pasta(self.tmp, "Front End")
        lista = workspaces.normalizar_pastas([{"pasta": str(a)}, {"pasta": str(b)}, {"pasta": str(c)}], reservado=set())
        self.assertEqual([p["alias"] for p in lista], ["api", "api-2", "front-end"])
        self.assertEqual([p["principal"] for p in lista], [True, False, False], "padrão: a primeira")
        self.assertEqual([p["ordem"] for p in lista], [0, 1, 2])
        # alias explícito não é roubado pelo automático
        lista = workspaces.normalizar_pastas(
            [{"pasta": str(a)}, {"pasta": str(b), "alias": "api", "principal": True}], reservado=set()
        )
        self.assertEqual([p["alias"] for p in lista], ["api-2", "api"])
        self.assertEqual([p["principal"] for p in lista], [False, True])

    def test_erros(self):
        a = criar_pasta(self.tmp, "a")
        b = criar_pasta(self.tmp, "b")
        casos = [
            ([], "ws.sem_pastas"),
            ([{"pasta": str(a), "alias": "x"}, {"pasta": str(b), "alias": "x"}], "ws.alias_duplicado"),
            ([{"pasta": str(a), "alias": "Com Espaco"}], "ws.alias_invalido"),
            ([{"pasta": str(a), "alias": "cais"}], "ws.alias_reservado"),
            ([{"pasta": str(self.tmp / "nao-existe")}], "pasta.nao_encontrada"),
            ([{"pasta": "relativa\\x"}], "ws.pasta_relativa"),
            ([{"pasta": str(a)}, {"pasta": str(a) + os.sep}], "ws.pasta_repetida"),
            ([{"pasta": str(a), "principal": True}, {"pasta": str(b), "principal": True}], "ws.principal_multipla"),
        ]
        for entradas, chave in casos:
            with self.subTest(chave):
                with self.assertRaises(workspaces.WorkspaceInvalido) as cm:
                    workspaces.normalizar_pastas(entradas, reservado={"cais"})
                self.assertEqual(cm.exception.args[0].chave, chave)


class CodeWorkspaceTests(TesteIsolado):
    def test_importa_jsonc_relativo_ao_arquivo(self):
        raiz = self.tmp / "repos"
        criar_pasta(raiz, "backend")
        criar_pasta(raiz, "web-app")
        arq = raiz / "config" / "Meu Produto.code-workspace"
        arq.parent.mkdir(parents=True)
        arq.write_text(
            "// workspace do produto\n"
            "{\n"
            '  "folders": [\n'
            '    { "path": "../backend", "name": "Back End" }, /* nome vira alias */\n'
            '    { "path": "..\\\\web-app" },\n'
            '    { "uri": "vscode-remote://ssh/x" },\n'
            '    { "path": "../sumiu", },\n'
            "  ],\n"
            '  "settings": { "a": "http://nao-e-comentario" },\n'
            "}\n",
            encoding="utf-8",
        )
        prop = workspaces.importar_code_workspace(str(arq))
        self.assertEqual(prop["nome"], "Meu Produto")
        self.assertEqual([p["alias"] for p in prop["pastas"]], ["back-end", "web-app", "sumiu"])
        self.assertEqual(prop["pastas"][0]["pasta"], str(raiz / "backend"))
        self.assertEqual(prop["pastas"][1]["pasta"], str(raiz / "web-app"))
        self.assertEqual([p["existe"] for p in prop["pastas"]], [True, True, False])
        self.assertEqual([p["principal"] for p in prop["pastas"]], [True, False, False])

    def test_erros(self):
        for valor, chave in (("x.code-workspace", "ws.arquivo_invalido"),
                             (str(self.tmp / "a.txt"), "ws.arquivo_invalido"),
                             (str(self.tmp / "nao.code-workspace"), "ws.arquivo_nao_encontrado")):
            with self.subTest(valor), self.assertRaises(workspaces.WorkspaceInvalido) as cm:
                workspaces.importar_code_workspace(valor)
            self.assertEqual(cm.exception.args[0].chave, chave)
        ruim = self.tmp / "ruim.code-workspace"
        ruim.write_text("{ folders: ", encoding="utf-8")
        with self.assertRaises(workspaces.WorkspaceInvalido) as cm:
            workspaces.importar_code_workspace(str(ruim))
        self.assertEqual(cm.exception.args[0].chave, "ws.arquivo_ilegivel")


class FrontmatterTests(TesteIsolado):
    def test_campos(self):
        fm = workspaces.ler_frontmatter("\ufeff" + AGENTE_CARLOS.replace("\n", "\r\n"))
        self.assertEqual(fm["name"], "Carlos-Agente")
        self.assertEqual(fm["description"], "Especialista em APIs do backend.")
        self.assertEqual(workspaces.ler_frontmatter("---\nname: 'O''Neil'\ndescription: \"a: b\"\n---\n"),
                         {"name": "O'Neil", "description": "a: b"})
        self.assertEqual(workspaces.ler_frontmatter("sem frontmatter"), {})


class PluginTests(TesteIsolado):
    def setUp(self):
        super().setUp()
        self.pasta = criar_pasta(self.tmp, "backend", {"carlos-agente.md": AGENTE_CARLOS})
        (self.pasta / ".claude" / "skills" / "deploy").mkdir(parents=True)
        (self.pasta / ".claude" / "skills" / "deploy" / "SKILL.md").write_text(
            "---\nname: deploy\ndescription: Publica\n---\n", encoding="utf-8")
        (self.pasta / ".claude" / "commands").mkdir()
        (self.pasta / ".claude" / "commands" / "testar.md").write_text("---\ndescription: Roda testes\n---\n",
                                                                     encoding="utf-8")
        (self.pasta / "scripts").mkdir()
        (self.pasta / "scripts" / "mcp.py").write_text("print(1)", encoding="utf-8")
        (self.pasta / "server.js").write_text("", encoding="utf-8")
        (self.pasta / "run").mkdir()
        (self.pasta / ".mcp.json").write_text(json.dumps({"mcpServers": {
            "local": {"command": "./bin/server.exe", "args": ["scripts/mcp.py", "--porta", "1"], "cwd": "scripts"},
            "npx": {"command": "npx", "args": ["-y", "@escopo/pacote", "https://x.y/z", "nao/existe.js"]},
            "rel": {"command": "python", "args": ["../outro/run.py", ".\\a.py"]},
            "nus": {"command": "node", "args": ["server.js", "scripts", "--directory", ".", "run"]},
            "web": {"type": "http", "url": "https://mcp.exemplo/x"},
        }}), encoding="utf-8")
        self.destino = self.tmp / "data" / "workspaces" / "9" / "plugins" / "backend"

    def test_gera_e_pula_pelo_hash(self):
        plugin, gerado = workspaces.gerar_plugin(self.destino, "backend", self.pasta, "Produto")
        self.assertTrue(gerado)
        self.assertEqual(plugin, self.destino)
        manifesto = json.loads((plugin / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifesto["name"], "backend")
        self.assertIn("Produto", manifesto["description"])
        self.assertTrue((plugin / "agents" / "carlos-agente.md").is_file())
        self.assertTrue((plugin / "skills" / "deploy" / "SKILL.md").is_file())
        self.assertTrue((plugin / "commands" / "testar.md").is_file())
        self.assertTrue((plugin / ".mcp.json").is_file())
        copia = plugin / "agents" / "carlos-agente.md"
        antes = copia.stat().st_mtime_ns
        os.utime(copia, ns=(antes - 10**9, antes - 10**9))
        marcado = copia.stat().st_mtime_ns

        _, gerado = workspaces.gerar_plugin(self.destino, "backend", self.pasta, "Produto")
        self.assertFalse(gerado, "mesmo conteúdo: não recopia")
        self.assertEqual(copia.stat().st_mtime_ns, marcado)

        (self.pasta / ".claude" / "agents" / "nova.md").write_text("---\nname: Nova\n---\n", encoding="utf-8")
        _, gerado = workspaces.gerar_plugin(self.destino, "backend", self.pasta, "Produto")
        self.assertTrue(gerado, "conteúdo mudou: recopia")
        self.assertTrue((self.destino / "agents" / "nova.md").is_file())
        _, gerado = workspaces.gerar_plugin(self.destino, "backend", self.pasta, "Outro Nome")
        self.assertTrue(gerado, "nome do workspace entra na descrição do plugin")

    def test_pasta_vazia_nao_gera(self):
        vazia = self.tmp / "vazia"
        vazia.mkdir()
        self.assertEqual(workspaces.gerar_plugin(self.tmp / "p" / "vazia", "vazia", vazia, "W"), (None, False))

    def test_mcp_reescreve_caminhos_relativos(self):
        plugin, _ = workspaces.gerar_plugin(self.destino, "backend", self.pasta, "Produto")
        s = json.loads((plugin / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
        base = str(self.pasta)
        self.assertEqual(s["local"]["command"], os.path.join(base, "bin", "server.exe"))
        self.assertEqual(s["local"]["args"], [os.path.join(base, "scripts", "mcp.py"), "--porta", "1"])
        self.assertEqual(s["local"]["cwd"], os.path.join(base, "scripts"))
        self.assertEqual(s["npx"], {"command": "npx", "args": ["-y", "@escopo/pacote", "https://x.y/z", "nao/existe.js"]})
        self.assertEqual(s["rel"]["args"], [os.path.normpath(os.path.join(base, "..", "outro", "run.py")),
                                            os.path.join(base, "a.py")])
        self.assertEqual(s["web"], {"type": "http", "url": "https://mcp.exemplo/x"})
        self.assertEqual(s["nus"]["command"], "node")
        self.assertEqual(s["nus"]["args"], [os.path.join(base, "server.js"), "scripts", "--directory", base, "run"],
                         "arquivo solto vira absoluto; pasta sem separador e subcomando ficam")
        original = json.loads((self.pasta / ".mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(original["mcpServers"]["local"]["command"], "./bin/server.exe", "a origem não muda")

    def test_catalogo(self):
        cat = workspaces.catalogo_pasta(self.pasta)
        self.assertEqual(cat["agentes"][0]["nome"], "Carlos-Agente")
        self.assertEqual(cat["agentes"][0]["descricao"], "Especialista em APIs do backend.")
        self.assertEqual([s["nome"] for s in cat["skills"]], ["deploy"])
        self.assertEqual(cat["comandos"], [{"nome": "testar", "descricao": "Roda testes",
                                            "arquivo": str(self.pasta / ".claude" / "commands" / "testar.md")}])
        self.assertEqual({m["nome"]: m["tipo"] for m in cat["mcp"]},
                         {"local": "stdio", "npx": "stdio", "rel": "stdio", "nus": "stdio", "web": "http"})


class LinhaWorkspaceTests(TesteIsolado):
    def setUp(self):
        super().setUp()
        self.a = criar_pasta(self.tmp, "app")
        self.b = criar_pasta(self.tmp, "backend", {"carlos.md": AGENTE_CARLOS})
        self.c = criar_pasta(self.tmp, "docs")  # sem nada: sem plugin
        self.pastas = workspaces.normalizar_pastas(
            [{"pasta": str(self.a)}, {"pasta": str(self.b)}, {"pasta": str(self.c)}], reservado=set())

    def hub(self, cwd=None):
        return {"id": 5, "nome": "Produto X", "pasta": str(cwd or self.a), "tipo": "workspace", "pastas": self.pastas}

    def test_claude(self):
        s = Path(r"C:\s.json")
        lanc = launcher.montar(self.hub(), "novo", settings=s, agora=datetime(2026, 1, 1), prompt="oi")
        plugin = Path(os.environ["CO_DATA_DIR"]) / "workspaces" / "5" / "plugins" / "backend"
        self.assertEqual(lanc.cwd, str(self.a), "cwd = principal")
        self.assertIn(f"--add-dir '{self.b}'", lanc.linha)
        self.assertIn(f"--add-dir '{self.c}'", lanc.linha)
        self.assertNotIn(f"--add-dir '{self.a}'", lanc.linha, "a principal não vira --add-dir")
        self.assertIn(f"--plugin-dir '{plugin}'", lanc.linha)
        self.assertTrue((plugin / "agents" / "carlos.md").is_file())
        self.assertFalse((plugin.parent / "docs").exists(), "pasta sem agentes/skills/comandos/mcp: sem plugin")
        self.assertFalse((plugin.parent / "app").exists(), "a principal carrega nativo: sem plugin")
        self.assertIn("--append-system-prompt '", lanc.linha)
        mapa = lanc.linha.split("--append-system-prompt ", 1)[1]
        for trecho in ("Produto X", f"backend = {self.b}", "CLAUDE.md", "X:Nome", "atual: app"):
            self.assertIn(trecho, mapa)
        self.assertNotIn("\n", lanc.linha)
        # flags antes do --settings: o --add-dir é variádico e engoliria o prompt do fim
        self.assertLess(lanc.linha.index("--add-dir"), lanc.linha.index("--settings"))
        self.assertLess(lanc.linha.index("--append-system-prompt"), lanc.linha.index("--settings"))
        self.assertTrue(lanc.linha.endswith(r"--settings 'C:\s.json' 'oi'"), lanc.linha)
        self.assertEqual(lanc.extra["workspace"]["alias_cwd"], "app")
        r = launcher.montar(self.hub(), "resume", "abc", settings=s)
        self.assertIn("--resume 'abc'", r.linha)
        self.assertIn(f"--plugin-dir '{plugin}'", r.linha)
        self.assertIn("--plugin-dir", launcher.linha_retomar("abc", s, workspace=r.extra["workspace"]))

    def test_pasta_principal_trocada(self):
        lanc = launcher.montar(self.hub(cwd=self.b), "novo", settings=Path(r"C:\s.json"))
        self.assertEqual(lanc.cwd, str(self.b))
        self.assertIn(f"--add-dir '{self.a}'", lanc.linha)
        self.assertNotIn(f"--add-dir '{self.b}'", lanc.linha)
        self.assertNotIn("plugins\\backend'", lanc.linha, "a pasta do cwd não ganha plugin")
        self.assertIn("atual: backend", lanc.linha)

    def test_codex_e_outros(self):
        cx = launcher.montar(self.hub(), "novo", cli="codex")
        self.assertIn(f"--cd '{self.a}'", cx.linha)
        self.assertIn(f"--add-dir '{self.b}'", cx.linha)
        self.assertNotIn("--plugin-dir", cx.linha)
        self.assertEqual(cx.cwd, str(self.a))
        gm = launcher.montar(self.hub(), "novo", cli="gemini")
        self.assertEqual(gm.linha, "& 'gemini'" if WINDOWS else "'gemini'")
        self.assertEqual(gm.cwd, str(self.a))

    def test_projeto_pasta_continua_igual(self):
        hub = {"id": 7, "nome": "A", "pasta": str(self.a)}
        lanc = launcher.montar(hub, "novo", settings=Path(r"C:\s.json"))
        for flag in ("--add-dir", "--append-system-prompt"):
            self.assertNotIn(flag, lanc.linha)
        self.assertNotIn("workspace", lanc.extra)
        self.assertFalse((Path(os.environ["CO_DATA_DIR"]) / "workspaces").exists())


class HookSettingsTests(TesteIsolado):
    def test_http_assina_subagentes_com_matcher_estrito(self):
        cfg = launcher.hook_settings(porta=8123)
        for ev in ("PreToolUse", "PostToolUse"):
            grupo = cfg["hooks"][ev][0]
            self.assertEqual(grupo["matcher"], "^(Task|Agent)$")
            self.assertEqual(grupo["hooks"][0]["type"], "http")
        self.assertEqual(cfg["hooks"]["SubagentStop"][0]["hooks"][0]["type"], "http")
        self.assertNotIn("matcher", cfg["hooks"]["SubagentStop"][0])
        for modo in ("exec", "powershell"):
            self.assertNotIn("PreToolUse", launcher.hook_settings(porta=8123, modo=modo)["hooks"], modo)


class ApiWorkspaceTests(TesteApi):
    def setUp(self):
        super().setUp()
        self.a = criar_pasta(self.tmp / "ws", "app")
        self.b = criar_pasta(self.tmp / "ws", "backend", {"carlos-agente.md": AGENTE_CARLOS})

    def criar_ws(self, **extra):
        corpo = {"nome": "Produto", "tipo": "workspace",
                 "pastas": [{"pasta": str(self.a)}, {"pasta": str(self.b), "cor": "rosa"}], **extra}
        r = self.cli.post("/api/hubs", json=corpo)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_dto_e_edicao(self):
        h = self.criar_ws()
        self.assertEqual(h["tipo"], "workspace")
        self.assertEqual(h["pasta"], str(self.a), "hubs.pasta = principal")
        self.assertEqual([(p["alias"], p["principal"], p["ordem"]) for p in h["pastas"]],
                         [("app", True, 0), ("backend", False, 1)])
        self.assertEqual(h["pastas"][1]["cor_chave"], "rosa")
        self.assertEqual(h["pastas"][1]["cor"], "#f37ab0")
        self.assertTrue(h["pastas"][0]["cor"].startswith("#"))
        self.assertTrue(all(p["existe"] for p in h["pastas"]))
        # Projeto pasta: igual a antes, com tipo e pastas vazias
        a = next(x for x in self.cli.get("/api/hubs").json() if x["id"] == self.hid)
        self.assertEqual((a["tipo"], a["pastas"]), ("pasta", []))
        # PUT: troca a principal e renomeia o alias
        r = self.cli.put(f"/api/hubs/{h['id']}", json={"nome": "Produto", "pastas": [
            {"pasta": str(self.a), "alias": "web"}, {"pasta": str(self.b), "principal": True}]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["pasta"], str(self.b))
        self.assertEqual([p["alias"] for p in r.json()["pastas"]], ["web", "backend"])
        # PUT sem pastas: mantém
        r = self.cli.put(f"/api/hubs/{h['id']}", json={"nome": "Produto 2"})
        self.assertEqual((r.json()["nome"], len(r.json()["pastas"])), ("Produto 2", 2))
        # pasta de outro Projeto pode entrar num workspace (e vice-versa)
        r = self.cli.post("/api/hubs", json={"nome": "W2", "tipo": "workspace", "pastas": [{"pasta": str(self.pasta_hub)}]})
        self.assertEqual(r.status_code, 200, r.text)
        r = self.cli.post("/api/hubs", json={"nome": "Só app", "pasta": str(self.a)})
        self.assertEqual(r.status_code, 200, r.text)

    def test_erros_400_no_idioma(self):
        casos = [
            ([{"pasta": str(self.tmp / "sumiu")}], "Folder not found"),
            ([{"pasta": str(self.a), "alias": "x"}, {"pasta": str(self.b), "alias": "x"}], "already belongs"),
            ([{"pasta": str(self.a), "alias": "Não Vale"}], "Invalid alias"),
            ([], "at least one folder"),
        ]
        for pastas, trecho in casos:
            with self.subTest(trecho):
                r = self.cli.post("/api/hubs", json={"nome": "W", "tipo": "workspace", "pastas": pastas},
                                  headers={"X-CO-Lang": "en"})
                self.assertEqual(r.status_code, 400, r.text)
                self.assertIn(trecho, r.json()["detail"])
        r = self.cli.post("/api/hubs", json={"nome": "W", "tipo": "xpto", "pasta": str(self.a)})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Tipo de Projeto inválido", r.json()["detail"])

    def test_importar_nao_grava(self):
        arq = self.tmp / "ws" / "p.code-workspace"
        arq.write_text('{"folders": [{"path": "app"}, {"path": "backend", "name": "API"},]}', encoding="utf-8")
        antes = len(self.cli.get("/api/hubs").json())
        r = self.cli.post("/api/workspaces/importar", json={"arquivo": str(arq)})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["nome"], "p")
        self.assertEqual([(p["alias"], p["pasta"]) for p in r.json()["pastas"]],
                         [("app", str(self.a)), ("api", str(self.b))])
        self.assertEqual(len(self.cli.get("/api/hubs").json()), antes)
        r = self.cli.post("/api/workspaces/importar", json={"arquivo": "rel.code-workspace"}, headers={"X-CO-Lang": "en"})
        self.assertEqual(r.status_code, 400)
        self.assertIn(".code-workspace", r.json()["detail"])

    def test_agentes(self):
        h = self.criar_ws()
        r = self.cli.get(f"/api/hubs/{h['id']}/agentes")
        self.assertEqual(r.status_code, 200, r.text)
        por_alias = {p["alias"]: p for p in r.json()}
        self.assertEqual(por_alias["app"]["agentes"], [])
        carlos = por_alias["backend"]["agentes"][0]
        self.assertEqual((carlos["nome"], carlos["invocacao"]), ("Carlos-Agente", "backend:Carlos-Agente"))
        self.assertEqual(carlos["descricao"], "Especialista em APIs do backend.")
        self.assertTrue(carlos["arquivo"].endswith("carlos-agente.md"))
        self.assertEqual(por_alias["backend"]["cor"], "#f37ab0")
        simples = self.cli.get(f"/api/hubs/{self.hid}/agentes").json()
        self.assertEqual(len(simples), 1)
        self.assertIsNone(simples[0]["alias"])

    def test_abrir_na_principal_e_trocada(self):
        h = self.criar_ws()
        r = self.cli.post(f"/api/hubs/{h['id']}/terminais", json={"modo": "novo"})
        self.assertEqual(r.status_code, 200, r.text)
        lanc = self.app.state.terminais.lancados[-1]
        self.assertEqual(lanc.cwd, str(self.a))
        self.assertIn(f"--add-dir '{self.b}'", lanc.linha)
        self.assertIn("--plugin-dir", lanc.linha)
        r = self.cli.post(f"/api/hubs/{h['id']}/terminais", json={"modo": "novo", "pasta_principal": "backend"})
        self.assertEqual(r.status_code, 200, r.text)
        lanc = self.app.state.terminais.lancados[-1]
        self.assertEqual(lanc.cwd, str(self.b))
        self.assertEqual(self.store.sessao(lanc.session_id)["pasta_cwd"], str(self.b))
        self.assertIn("backend", self.store.sessao(lanc.session_id)["transcript_path"])
        # retomar volta na pasta em que a conversa nasceu
        self.cli.post(f"/api/hubs/{h['id']}/terminais", json={"modo": "resume", "session_id": lanc.session_id})
        self.assertEqual(self.app.state.terminais.lancados[-1].cwd, str(self.b))
        for corpo, status in (({"modo": "novo", "pasta_principal": "nada"}, 400),
                              ({"modo": "resume", "session_id": lanc.session_id, "pasta_principal": "app"}, 400)):
            self.assertEqual(self.cli.post(f"/api/hubs/{h['id']}/terminais", json=corpo).status_code, status)
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo", "pasta_principal": "app"})
        self.assertEqual(r.status_code, 400, "Projeto pasta não tem pasta principal")
        # duplicar (--fork-session) também abre na pasta do pai; o SessionStart do filho grava o cwd
        self.cli.post(f"/api/hubs/{h['id']}/terminais", json={"modo": "fork", "session_id": lanc.session_id})
        fork = self.app.state.terminais.lancados[-1]
        self.assertEqual(fork.cwd, str(self.b))
        filho = "ffffffff-0000-0000-0000-000000000000"
        hook.processar({"session_id": filho, "hook_event_name": "SessionStart", "source": "startup",
                        "cwd": str(self.b)}, self.store,
                       hook.Contexto(tid=fork.tid, hub_id=h["id"], origem="fork", alvo=lanc.session_id))
        self.assertEqual(self.store.sessao(filho)["pasta_cwd"], str(self.b))
        self.cli.post(f"/api/hubs/{h['id']}/terminais", json={"modo": "resume", "session_id": filho})
        self.assertEqual(self.app.state.terminais.lancados[-1].cwd, str(self.b))

    def evento(self, tid, sid, tipo, **extra):
        ctx = hook.Contexto(tid=tid, hub_id=None, cli="claude")
        return hook.processar({"session_id": sid, "hook_event_name": tipo, "cwd": str(self.a), **extra}, self.store, ctx)

    def test_subagentes(self):
        h = self.criar_ws()
        t = self.cli.post(f"/api/hubs/{h['id']}/terminais", json={"modo": "novo"}).json()
        tid, sid = t["tid"], t["session_id"]
        self.assertEqual(t["subagentes_ativos"], [])
        eventos_antes = self.store.conn.execute("SELECT COUNT(*) FROM eventos").fetchone()[0]
        saida = self.evento(tid, sid, "PreToolUse", tool_name="Task", tool_use_id="tu1",
                            tool_input={"subagent_type": "backend:Carlos-Agente", "description": "Revisar API",
                                        "prompt": "..."})
        self.assertIsNone(saida, "PreToolUse não devolve nada (não bloqueia o Task)")
        self.evento(tid, sid, "PreToolUse", tool_name="Agent", tool_use_id="tu2",
                    tool_input={"subagent_type": "general-purpose"})
        self.evento(tid, sid, "PreToolUse", tool_name="Bash", tool_use_id="tu3", tool_input={"command": "ls"})
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM eventos").fetchone()[0], eventos_antes,
                         "não entram na tabela de eventos (o estado da aba lê só os últimos 30)")
        ativos = self.terminais()[tid]["subagentes_ativos"]
        self.assertEqual([(x["alias"], x["nome"]) for x in ativos],
                         [("backend", "Carlos-Agente"), (None, "general-purpose")])
        self.assertEqual(ativos[0]["cor"], "#f37ab0")
        self.assertEqual(ativos[0]["pasta"], str(self.b))
        self.assertEqual(ativos[0]["descricao"], "Revisar API")
        self.assertTrue(ativos[0]["desde"])
        self.assertIsNone(ativos[1]["cor"])
        # SubagentStop fecha pelo tipo; PostToolUse pelo tool_use_id
        self.evento(tid, sid, "SubagentStop", agent_type="general-purpose", agent_id="x")
        self.assertEqual([x["nome"] for x in self.terminais()[tid]["subagentes_ativos"]], ["Carlos-Agente"])
        self.evento(tid, sid, "PostToolUse", tool_name="Task", tool_use_id="tu1",
                    tool_input={"subagent_type": "backend:Carlos-Agente"})
        self.assertEqual(self.terminais()[tid]["subagentes_ativos"], [])
        hist = self.cli.get(f"/api/terminais/{tid}/subagentes").json()
        self.assertEqual([(x["alias"], x["nome"], x["ativo"]) for x in hist],
                         [(None, "general-purpose", False), ("backend", "Carlos-Agente", False)])
        self.assertTrue(all(x["fim"] for x in hist))
        self.assertEqual(self.cli.get("/api/terminais/nao-existe/subagentes").status_code, 404)
        # prefixo que não é pasta do workspace (outro plugin): alias = prefixo, sem cor
        self.evento(tid, sid, "PreToolUse", tool_name="Task", tool_use_id="tu4",
                    tool_input={"subagent_type": "superpowers:code-reviewer"})
        x = self.terminais()[tid]["subagentes_ativos"][0]
        self.assertEqual((x["alias"], x["nome"], x["cor"]), ("superpowers", "code-reviewer", None))
        # sessão nova na aba: nada fica aceso
        self.evento(tid, sid, "SessionEnd", reason="other")
        self.assertEqual(self.store.subagentes_do_terminal(tid, ativos=True), [])

    def test_extrair_subagente(self):
        self.assertIsNone(hook.extrair_subagente({"tool_name": "Bash", "tool_input": {}}))
        self.assertEqual(
            hook.extrair_subagente({"tool_name": "Task", "tool_use_id": "t", "tool_input": {"subagent_type": "a:B"}}),
            {"subagent_type": "a:B", "tool_use_id": "t", "descricao": None})
        self.assertEqual(hook.extrair_subagente({"tool_name": "Agent", "tool_input": None})["subagent_type"],
                         "general-purpose")
        self.assertEqual(workspaces.separar_subagente("backend:Carlos:X"), ("backend", "Carlos:X"))
        self.assertEqual(workspaces.separar_subagente("Explore"), (None, "Explore"))

    def test_hook_http_subagente(self):
        h = self.criar_ws()
        t = self.cli.post(f"/api/hubs/{h['id']}/terminais", json={"modo": "novo"}).json()
        r = self.cli.post("/api/hook", headers={"X-CO-Tid": t["tid"], "X-CO-Cli": "claude"}, json={
            "session_id": t["session_id"], "hook_event_name": "PreToolUse", "tool_name": "Task",
            "tool_use_id": "z", "tool_input": {"subagent_type": "backend:Carlos-Agente"}})
        self.assertEqual((r.status_code, r.json()), (200, {}))
        self.assertEqual(self.terminais()[t["tid"]]["subagentes_ativos"][0]["alias"], "backend")

    def test_remover_apaga_plugins(self):
        h = self.criar_ws()
        self.cli.post(f"/api/hubs/{h['id']}/terminais", json={"modo": "novo"})
        dados = Path(os.environ["CO_DATA_DIR"]) / "workspaces" / str(h["id"])
        self.assertTrue(dados.is_dir())
        for t in self.app.state.terminais.listar():
            t.proc.vivo = False
        self.cli.delete(f"/api/hubs/{h['id']}")
        self.assertFalse(dados.exists())


class MigracaoTests(TesteIsolado):
    def test_banco_antigo(self):
        db = self.tmp / "antigo.db"
        conn = sqlite3.connect(db)
        conn.executescript(
            "CREATE TABLE hubs (id INTEGER PRIMARY KEY AUTOINCREMENT, nome TEXT NOT NULL UNIQUE, pasta TEXT NOT NULL,"
            " criado_em TEXT NOT NULL, ultimo_acesso TEXT);"
            "CREATE TABLE sessoes (session_id TEXT PRIMARY KEY, hub_id INTEGER, nome TEXT, titulo TEXT,"
            " origem TEXT NOT NULL DEFAULT 'novo', pai_session_id TEXT, transcript_path TEXT, espelho_path TEXT,"
            " iniciada_em TEXT NOT NULL, encerrada_em TEXT, motivo_fim TEXT, ultimo_evento_em TEXT);"
            f"INSERT INTO hubs (nome, pasta, criado_em) VALUES ('Velho', '{self.pasta_hub}', '2026-01-01');"
            "INSERT INTO sessoes (session_id, hub_id, iniciada_em) VALUES ('s1', 1, '2026-01-01');"
        )
        conn.commit()
        conn.close()
        for _ in range(2):  # idempotente
            store = Store(db)
            try:
                self.assertEqual(store.hub(1)["tipo"], "pasta")
                self.assertEqual(store.pastas_workspace(1), [])
                self.assertIn("pasta_cwd", store.sessao("s1"))
                tabelas = {r[0] for r in store.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                self.assertTrue({"workspace_pastas", "subagentes"} <= tabelas)
                h = store.editar_hub(1, "Velho", "", tipo="workspace", pastas=[{"pasta": str(self.pasta_hub)}])
                self.assertEqual(h["tipo"], "workspace")
                store.editar_hub(1, "Velho", str(self.pasta_hub), tipo="pasta")
                self.assertEqual(store.pastas_workspace(1), [], "voltar a pasta apaga as pastas do workspace")
            finally:
                store.close()
