"""Dublês para testar a API sem abrir PTY nem claude de verdade."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from tests.base import TesteIsolado, parar_temporizadores

from co import hook
from co.pty_bridge import GerenciadorTerminais, Terminal
from co.server import TOKEN_HEADER, criar_app

TOKEN = "segredo"


class ProcFalso:
    def __init__(self) -> None:
        self.vivo = True
        self.pid = None  # sem pid: o vigia de processos ignora (os testes põem um quando querem)
        self.escrito: list[str] = []

    def isalive(self) -> bool:
        return self.vivo

    def write(self, dado: str) -> None:
        self.escrito.append(dado)
        if dado == "\x03":
            self.vivo = False  # o claude "sai" no Ctrl+C: encerrar() não espera 4 s

    def terminate(self, force: bool = False) -> None:
        self.vivo = False

    def setwinsize(self, rows: int, cols: int) -> None:
        pass


class GerenciadorFalso(GerenciadorTerminais):
    """Igual ao real, mas `abrir` não faz spawn: guarda o Lancamento para o teste olhar."""

    def __init__(self) -> None:
        super().__init__()
        self.lancados = []

    def abrir(self, hub_id, titulo, lanc, cols=120, rows=30):
        term = Terminal(tid=lanc.tid, hub_id=hub_id, titulo=titulo, lancamento=lanc, proc=ProcFalso())
        with self.lock:
            self.terminais[term.tid] = term
        self.lancados.append(lanc)
        return term


def u(texto, ts="2026-09-29T10:00:00Z", **extra) -> dict:
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": texto}, **extra}


def a(texto, ts="2026-09-29T10:00:30Z", modelo="claude-opus-5-5", **extra) -> dict:
    return {
        "type": "assistant",
        "timestamp": ts,
        "message": {"model": modelo, "content": [{"type": "text", "text": texto}]},
        **extra,
    }


def tool_result(texto, ts="2026-09-29T10:00:40Z") -> dict:
    return {"type": "user", "timestamp": ts, "message": {"content": [{"type": "tool_result", "content": texto}]}}


def escrever_jsonl(path: Path, linhas: list[dict], anexar: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a" if anexar else "w", encoding="utf-8", newline="\n") as fh:
        for x in linhas:
            fh.write(json.dumps(x, ensure_ascii=False) + "\n")


class TesteApi(TesteIsolado):
    """App com gerenciador falso, um hub e helpers para simular o hook de uma aba."""

    def setUp(self) -> None:
        super().setUp()
        self.app = criar_app(token=TOKEN)
        self.app.state.terminais = GerenciadorFalso()
        self.app.state.terminais.ao_fechar = self.app.state.ao_fechar_aba
        self.abertos_fora: list[tuple[str, str]] = []
        self.app.state.abridor = lambda tipo, alvo: self.abertos_fora.append((tipo, alvo))
        self.cli = TestClient(self.app)
        self.cli.headers[TOKEN_HEADER] = TOKEN
        self.store = self.app.state.store
        self.hid = self.cli.post("/api/hubs", json={"nome": "A", "pasta": str(self.pasta_hub)}).json()["id"]

    def tearDown(self) -> None:
        parar_temporizadores(self.app)  # entrega automática do túnel: nenhum Timer depois do teste
        if getattr(self.app.state, "openbot", None):  # OpenBot: nenhuma thread de polling depois do teste
            self.app.state.openbot.parar()
        self.store.close()
        super().tearDown()

    def hook(self, tid: str | None, tipo: str, sid: str, **extra) -> None:
        """Roda o hook como o claude daquela aba rodaria (CO_TID no ambiente)."""
        evento = {"session_id": sid, "hook_event_name": tipo, "cwd": str(self.pasta_hub), **extra}
        env = {"CO_HUB_ID": str(self.hid)}
        if tid:
            env["CO_TID"] = tid
        with mock.patch.dict(os.environ, env):
            if not tid:
                os.environ.pop("CO_TID", None)
            hook.processar(evento, self.store)

    def abrir(self, modo="novo", session_id=None) -> dict:
        r = self.cli.post(f"/api/hubs/{self.hid}/terminais", json={"modo": modo, "session_id": session_id})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def terminais(self) -> dict[str, dict]:
        return {t["tid"]: t for t in self.cli.get("/api/terminais").json()}
