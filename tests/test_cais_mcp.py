"""MCP do Ferramental (co/cais_mcp.py): descoberta da credencial, ferramentas por nível e ponta a ponta por stdio
contra um servidor de verdade (uvicorn numa porta local, pasta de dados e pasta de agentes temporárias)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock

from tests.base import TesteIsolado
from tests.fakes import TOKEN, GerenciadorFalso

from co import cais_mcp

SCRIPT = Path(__file__).resolve().parents[1] / "co" / "cais_mcp.py"
AID = "agent-1234abcd-0000-0000-0000-000000000001"
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}


def env_limpo(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("CO_", "CAIS_")) and k.upper() != "OPENBOT_AGENTS_DIR"}
    env.update(extra)
    return env


def so_dentro_de(raiz: Path):
    """A descoberta sobe até a raiz do disco, e a pasta temporária fica dentro da pasta da pessoa: sem esta cerca, um teste
    sem credencial leria (e usaria) a de verdade."""
    ler, raiz = cais_mcp._ler_credencial, raiz.resolve()
    return mock.patch.object(cais_mcp, "_ler_credencial", side_effect=lambda arq: ler(arq) if arq.resolve().is_relative_to(raiz) else None)


# o mesmo script, com a mesma cerca, num processo à parte
CERCADO = ("import sys, runpy; from pathlib import Path; raiz, script = sys.argv[1:]; ler = Path.read_text; "
           "Path.read_text = lambda p, *a, **k: ler(p if p.resolve().is_relative_to(raiz) else Path(raiz, 'fora'), *a, **k); "
           "sys.argv = [script]; runpy.run_path(script, run_name='__main__')")


def conversar(mensagens: list[dict], env: dict[str, str], cwd: Path, timeout: float = 40, cerca: Path | None = None) -> list[dict]:
    entrada = "".join(json.dumps(m) + "\n" for m in mensagens).encode("utf-8")
    comando = ["-c", CERCADO, str(cerca.resolve()), str(SCRIPT)] if cerca else [str(SCRIPT)]
    proc = subprocess.run([sys.executable, *comando], input=entrada, capture_output=True, env=env,
                          timeout=timeout, cwd=str(cwd))
    assert proc.returncode == 0, proc.stderr
    return [json.loads(x) for x in proc.stdout.decode("utf-8").splitlines() if x.strip()]


def chamada(i: int, nome: str, **args) -> dict:
    return {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": nome, "arguments": args}}


class DescobertaTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        cerca = so_dentro_de(self.tmp)
        cerca.start()
        self.addCleanup(cerca.stop)

    def cred(self, pasta: Path, token="cais_m_" + "x" * 30, data_dir="D:/dados") -> None:
        (pasta / ".cais").mkdir(parents=True, exist_ok=True)
        (pasta / ".cais" / "membro.json").write_text(json.dumps({"token": token, "data_dir": data_dir, "nome": "N"}),
                                                    encoding="utf-8")

    def test_ordem_env_cwd_agente_e_nada(self):
        base = self.tmp / "Agents"
        ag = base / AID
        sub = ag / "trabalho" / "fundo"
        sub.mkdir(parents=True)
        self.cred(ag, token="cais_m_" + "a" * 30)
        env = {"LOCALAPPDATA": str(self.tmp / "local")}
        c = cais_mcp.descobrir(env, sub)
        self.assertEqual((c["token"], str(c["data_dir"])), ("cais_m_" + "a" * 30, str(Path("D:/dados"))))
        c = cais_mcp.descobrir({**env, "CAIS_MEMBRO_TOKEN": "cais_m_env"}, sub)
        self.assertEqual((c["token"], c["fonte"]), ("cais_m_env", "env"))
        self.assertEqual(c["data_dir"], self.tmp / "local" / "Cais")
        fora = self.tmp / "fora"
        fora.mkdir()
        self.assertIsNone(cais_mcp.descobrir(env, fora))
        c = cais_mcp.descobrir({**env, "CAIS_AGENTE_ID": AID, "OPENBOT_AGENTS_DIR": str(base)}, fora)
        self.assertEqual(c["token"], "cais_m_" + "a" * 30)
        self.assertIsNone(cais_mcp.descobrir({**env, "CAIS_AGENTE_ID": "../" + AID, "OPENBOT_AGENTS_DIR": str(base)}, fora))

    def test_sem_credencial_explica_o_kit(self):
        s = cais_mcp.Servidor(env={"LOCALAPPDATA": str(self.tmp)}, cwd=self.tmp)
        r = s.chamar_ferramenta("estrutura", {})
        self.assertTrue(r["isError"])
        self.assertIn("Dar boas-vindas", r["content"][0]["text"])
        nomes = [f["name"] for f in s.ferramentas()]
        self.assertEqual(nomes, ["estrutura", "torre", "novidades", "aba", "ler", "evidencias", "pendencias", "conflitos", "buscar", "ler_conversa", "tarefas", "bordo",
                                 "aguardar_mudanca"])

    def test_porta_do_cais(self):
        (self.tmp / "instancia.json").write_text(json.dumps({"porta": 51234, "token": "nunca-usado", "pid": 1}), encoding="utf-8")
        self.assertEqual(cais_mcp.porta_do_cais(self.tmp), 51234)
        self.assertIsNone(cais_mcp.porta_do_cais(self.tmp / "nada"))

    def test_ferramentas_por_nivel(self):
        class ApiFalsa:
            def __init__(self, eu):
                self.eu = eu

            def chamar(self, metodo, caminho, corpo=None, query=None):
                return 200, self.eu
        for nivel, chave, esperado in (("leitura", False, 13), ("conversa", False, 20), ("controle", False, 25),
                                       ("controle", True, 26)):
            s = cais_mcp.Servidor(env={}, api=ApiFalsa({"nivel": nivel, "responder_pedidos": chave}))
            self.assertEqual(len(s.ferramentas()), esperado, (nivel, chave))


def porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class PontaAPontaTests(TesteIsolado):
    def setUp(self) -> None:
        super().setUp()
        import uvicorn
        from fastapi.testclient import TestClient

        from co import config
        from co.server import criar_app

        self.porta = porta_livre()
        self.app = criar_app(token=TOKEN, porta=self.porta)
        self.app.state.terminais = GerenciadorFalso()
        self.app.state.tunel_atraso_enter = 0
        self.servidor = uvicorn.Server(uvicorn.Config(self.app, host="127.0.0.1", port=self.porta, log_level="error"))
        self.thread = threading.Thread(target=self.servidor.run, daemon=True)
        self.thread.start()
        limite = time.time() + 10
        while not self.servidor.started and time.time() < limite:
            time.sleep(0.05)
        self.dados = config.data_dir()
        (self.dados / "instancia.json").write_text(json.dumps({"porta": self.porta, "token": TOKEN, "pid": os.getpid()}),
                                                   encoding="utf-8")
        self.cli = TestClient(self.app, base_url=f"http://127.0.0.1:{self.porta}")
        self.cli.headers["X-CO-Token"] = TOKEN
        self.hid = self.cli.post("/api/hubs", json={"nome": "Loja Exemplo", "pasta": str(self.pasta_hub)}).json()["id"]
        t = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": "novo"}).json()
        self.a = t["tid"]
        # um turno concluído (escrever() só vale com sinal do agente neste ciclo)
        from co import hook
        with mock.patch.dict(os.environ, {"CO_TID": self.a, "CO_HUB_ID": str(self.hid)}):
            for tipo, extra in (("SessionStart", {"source": "startup"}), ("UserPromptSubmit", {"prompt": "oi"}), ("Stop", {})):
                hook.processar({"session_id": t["session_id"], "hook_event_name": tipo, "cwd": str(self.pasta_hub), **extra},
                               self.app.state.store)
        self.pasta_ag = Path(os.environ["OPENBOT_AGENTS_DIR"]) / AID
        self.pasta_ag.mkdir(parents=True)
        r = self.cli.post("/api/membros/boas-vindas", json={"agente_id": AID, "nome": "Bot Exemplo", "nivel": "controle",
                                                             "projetos_controle": [self.hid]})
        assert r.status_code == 200, r.text

    def tearDown(self) -> None:
        self.servidor.should_exit = True
        self.thread.join(timeout=10)
        self.app.state.store.close()
        super().tearDown()

    def test_initialize_lista_estrutura_enviar_e_escrever_com_trava(self):
        env = env_limpo(OPENBOT_AGENTS_DIR=str(self.pasta_ag.parent))
        term = self.app.state.terminais.obter(self.a)
        term.ultima_digitacao = 0
        r = conversar([INIT, {"jsonrpc": "2.0", "method": "notifications/initialized"},
                       {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                       chamada(3, "estrutura"),
                       chamada(4, "pares"),
                       chamada(5, "enviar", para=self.a[:6], texto="revise o checkout")], env, cwd=self.pasta_ag)
        self.assertEqual([x.get("id") for x in r], [1, 2, 3, 4, 5])
        self.assertEqual(r[0]["result"]["serverInfo"]["name"], "cais")
        nomes = [f["name"] for f in r[1]["result"]["tools"]]
        self.assertIn("escrever", nomes)
        self.assertNotIn("responder_pedido", nomes, "a chave de pedidos está desligada")
        est = json.loads(r[2]["result"]["content"][0]["text"])
        self.assertEqual([a["tid"] for a in est["abas"]], [self.a])
        self.assertTrue(est["projetos"][0]["controle"])
        self.assertFalse(r[4]["result"]["isError"], r[4])
        lidas = self.cli.post("/api/tunel/eu/ler", headers={"X-CO-Tid": self.a}).json()["mensagens"]
        self.assertEqual(lidas[0]["texto"], "[OpenBot · Bot Exemplo] revise o checkout")
        # escrever: com o diálogo de confiança na tela, recusa e nada chega ao terminal
        term._publicar("Do you trust the files in this folder?\r\n❯ 1. Yes, proceed\r\nEnter to confirm")
        antes = list(term.proc.escrito)
        r = conversar([INIT, chamada(2, "escrever", tid=self.a, texto="1")], env, cwd=self.pasta_ag)
        self.assertTrue(r[1]["result"]["isError"])
        self.assertIn("confiança", r[1]["result"]["content"][0]["text"])
        self.assertEqual(term.proc.escrito, antes)
        # tela limpa: escreve marcado
        term._publicar("\r\n" + "saida comum " * 400)
        r = conversar([INIT, chamada(2, "escrever", tid=self.a, texto="rode os testes")], env, cwd=self.pasta_ag)
        self.assertFalse(r[1]["result"]["isError"], r[1])
        self.assertIn("[OpenBot · Bot Exemplo] rode os testes", term.proc.escrito)

    def test_revogado_perde_o_acesso(self):
        mid = self.cli.get("/api/membros").json()["membros"][0]["id"]
        self.cli.post(f"/api/membros/{mid}/revogar", json={})
        r = conversar([INIT, chamada(2, "estrutura")], env_limpo(), cwd=self.pasta_ag, cerca=self.tmp)
        self.assertTrue(r[1]["result"]["isError"])
        self.assertIn("boas-vindas", r[1]["result"]["content"][0]["text"])
