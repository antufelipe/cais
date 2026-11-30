"""Um OpenBot falso (API de scripts locais, só stdlib) para os testes e as capturas.

Imita o que o app 0.81.2 faz: 403 com Origin ou Host diferente de 127.0.0.1:<porta> (antes do token), 401 com
token errado, 429 acima do limite por hora, deduplicação por clientMessageId e entregas que avançam a cada GET
(queued → running → completed). Guarda o que recebeu em `recebidos` para o teste conferir.
"""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROTA_AGENTE = re.compile(r"^/v1/agents/([^/]+)/(messages|pending|context/clear|deliveries/([^/]+)|prompts/([^/]+)/answer|approvals/([^/]+)/respond)$")


class OpenBotFalso:
    def __init__(self, token: str = "tok-falso-123", agentes: list[dict[str, Any]] | None = None, limite: int = 30) -> None:
        self.token = token
        self.agentes = agentes if agentes is not None else [
            {"id": "agt-pesquisa", "name": "Pesquisadora", "routines": [{"id": "r1", "name": "Resumo diário", "active": True}]},
            {"id": "agt-revisor", "name": "Revisor", "routines": []},
        ]
        self.limite = limite
        self.envios = 0
        self.mensagens: dict[str, dict[str, Any]] = {}  # clientMessageId → resposta
        self.entregas: dict[str, dict[str, Any]] = {}
        self.pendentes: dict[str, dict[str, list]] = {}
        self.expirados: set[str] = set()
        self.so_dono: set[str] = set()
        self.ocupados: set[str] = set()
        self.recebidos: list[tuple[str, str, dict[str, str], Any]] = []
        self.passos = ["queued", "running", "completed"]
        self.passos_agente: dict[str, list[str]] = {}  # passos próprios de um agente (capturas)
        self.resposta = "Pronto: li os três arquivos e resumi."
        self.respostas: dict[str, str] = {}
        falso = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silêncio
                pass

            def _enviar(self, status: int, corpo: Any) -> None:
                dados = json.dumps(corpo).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("cache-control", "no-store")
                self.send_header("Content-Length", str(len(dados)))
                self.end_headers()
                self.wfile.write(dados)

            def _tratar(self, metodo: str) -> None:
                tamanho = int(self.headers.get("Content-Length") or 0)
                bruto = self.rfile.read(tamanho) if tamanho else b""
                corpo = json.loads(bruto) if bruto else None
                falso.recebidos.append((metodo, self.path, dict(self.headers), corpo))
                if self.headers.get("Origin") is not None or self.headers.get("Host") != f"127.0.0.1:{falso.porta}":
                    return self._enviar(403, {"error": "forbidden"})
                if self.headers.get("Authorization") != f"Bearer {falso.token}":
                    return self._enviar(401, {"error": "unauthorized"})
                status, resp = falso.rota(metodo, self.path, corpo)
                self._enviar(status, resp)

            def do_GET(self):
                self._tratar("GET")

            def do_POST(self):
                self._tratar("POST")

        self.servidor = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.porta = self.servidor.server_address[1]
        self._thread = threading.Thread(target=self.servidor.serve_forever, daemon=True)

    # ---- ciclo de vida ----
    def __enter__(self) -> "OpenBotFalso":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.fechar()

    def iniciar(self) -> "OpenBotFalso":
        self._thread.start()
        return self

    def fechar(self) -> None:
        self.servidor.shutdown()
        self.servidor.server_close()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.porta}"

    def escrever_automation(self, pasta: Path) -> None:
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "url").write_text(self.url, encoding="utf-8")
        (pasta / "token").write_text(self.token, encoding="utf-8")

    # ---- rotas ----
    def rota(self, metodo: str, caminho: str, corpo: Any) -> tuple[int, Any]:
        if caminho == "/v1/agents":
            return (200, self.agentes) if metodo == "GET" else (405, {"error": "method not allowed"})
        m = ROTA_AGENTE.match(caminho)
        if not m:
            return 404, {"error": "not found"}
        aid, rota = m.group(1), m.group(2)
        if not any(a["id"] == aid for a in self.agentes):
            return 404, {"error": "not found"}
        if rota == "messages":
            cmid = (corpo or {}).get("clientMessageId")
            if cmid in self.mensagens:
                return 202, self.mensagens[cmid]
            if self.envios >= self.limite:
                return 429, {"error": f"Local scripts can send {self.limite} messages per hour to this agent."}
            self.envios += 1
            did = f"dlv-{len(self.entregas) + 1}"
            self.entregas[did] = {"agente": aid, "passo": 0, "texto": corpo.get("text"), "passos": self.passos_agente.get(aid, self.passos)}
            resp = {"messageId": f"msg-{did}", "deliveries": [{"id": did, "recipientAgentId": aid, "status": "queued", "position": 1}]}
            self.mensagens[cmid] = resp
            return 202, resp
        if rota.startswith("deliveries/"):
            e = self.entregas.get(m.group(3))
            if not e or e["agente"] != aid:
                return 404, {"error": "not found"}
            passos = e.get("passos") or self.passos
            e["passo"] = min(e["passo"] + 1, len(passos) - 1)
            status = passos[e["passo"]]
            fim = status in ("completed", "failed", "interrupted", "cancelled")
            return 200, {"id": m.group(3), "status": status, "turnId": "t1",
                         "error": "o modelo caiu" if status == "failed" else None,
                         "answer": self.respostas.get(e["agente"], self.resposta) if status == "completed" else None}
        if rota == "pending":
            p = self.pendentes.get(aid, {})
            return 200, {"prompts": p.get("prompts", []), "approvals": p.get("approvals", []), "browserTakeovers": p.get("browserTakeovers", [])}
        if rota.startswith("prompts/") or rota.startswith("approvals/"):
            rid = m.group(4) or m.group(5)
            if rid in self.expirados:
                return 409, {"error": "This request is no longer active."}
            if rid in self.so_dono:
                return 403, {"error": "Only the owner can answer this."}
            p = self.pendentes.get(aid, {})
            for k in ("prompts", "approvals"):
                p[k] = [x for x in p.get(k, []) if x.get("requestId") != rid]
            return 200, {"ok": True}
        if rota == "context/clear":
            if aid in self.ocupados:  # texto como o app traduzido mandaria: o Cais decide pela rota
                return 409, {"error": "Agora não dá para limpar."}
            return 200, {"ok": True}
        return 404, {"error": "not found"}

    def corpos(self, trecho: str) -> list[Any]:
        return [c for (_, caminho, _, c) in self.recebidos if trecho in caminho]
