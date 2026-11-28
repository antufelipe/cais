"""Servidor MCP (stdio) do túnel do Cais: liga a aba do agente às outras abas do mesmo canal.

Só biblioteca padrão e nenhum import do pacote `co`: o CLI (claude, codex, cursor-agent,
gemini) lança este arquivo direto com o Python do app. JSON-RPC 2.0, uma mensagem por linha
(stdin/stdout em UTF-8, "\\n" puro).

Lê do ambiente da aba (co/launcher.py): CO_TID (a aba), CO_HOOK_TOKEN (token da API local),
CO_HOOK_PORTA (porta da API) e CO_IDIOMA (pt-BR | en). Sem eles — o CLI rodando fora do
Cais — toda ferramenta responde "não está dentro do Cais" e nada acontece.

As regras (canal, pausa, limites, saltos, tamanho) ficam no servidor (co/tunel.py); aqui só
há o protocolo e a tradução das chamadas para a API.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any

VERSAO = "1.0.0"
PROTOCOLOS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
AGUARDAR_MAX_S = 120
AGUARDAR_PADRAO_S = 60
INTERVALO_S = 1.0
PRAZO_HTTP_S = 10.0

TEXTOS: dict[str, dict[str, str]] = {
    "pt-BR": {
        "instrucoes": (
            "Túnel do Cais: esta aba conversa com outras abas de agentes (Claude, Codex, Cursor, Gemini) "
            "do mesmo grupo de abas ou de um canal criado pelo usuário.\n"
            "- pares(): quem está nos seus canais (id curto, título, agente, projeto, estado).\n"
            "- enviar(para, texto, canal?): para = id curto de um par ou \"todos\".\n"
            "- mensagens(): lê o que chegou (e marca como lido).\n"
            "- aguardar(timeout_s): espera chegar algo (até 120 s).\n"
            "Regras: quando a mensagem veio pelo túnel, responda pelo túnel (enviar), não para o usuário. "
            "Seja conciso: uma mensagem curta com o essencial. Não mande confirmação de recebimento nem "
            "agradecimento, e não fique em loop de respostas: se não houver nada novo a dizer, não responda. "
            "Se o túnel recusar (limite, pausa), pare e siga com o usuário."
        ),
        "fora": "Não está dentro do Cais: o túnel só funciona numa aba aberta pelo Cais.",
        "d_pares": "Lista os seus canais do túnel e os pares de cada um (id curto, título, agente, projeto, estado).",
        "d_enviar": (
            "Manda uma mensagem curta pelo túnel. para = id curto de um par (veja pares()) ou \"todos\". "
            "canal só é preciso quando a aba está em mais de um canal. Responda pelo túnel o que veio pelo "
            "túnel; nada de confirmação de recebimento."
        ),
        "d_mensagens": "Lê as mensagens não lidas do túnel desta aba e as marca como lidas.",
        "d_aguardar": (
            "Espera chegar mensagem no túnel (até timeout_s, máximo 120) e devolve as que chegarem, já "
            "marcadas como lidas. Use só quando esperar uma resposta de fato."
        ),
        "p_para": "Id curto do par ou \"todos\".",
        "p_texto": "O texto (curto; máximo 8 KB).",
        "p_canal": "Id do canal (opcional).",
        "p_timeout": "Segundos de espera (1 a 120; padrão 60).",
        "nada": "Nenhuma mensagem nova.",
        "expirou": "Nada chegou em {s} s.",
        "ferramenta_desconhecida": "Ferramenta desconhecida: {nome}",
        "falha": "O Cais não respondeu: {erro}",
        "enviada": "Mensagem {id} enviada.",
    },
    "en": {
        "instrucoes": (
            "Cais tunnel: this tab talks with other agent tabs (Claude, Codex, Cursor, Gemini) in the same "
            "tab group or in a channel the user created.\n"
            "- pares(): who is in your channels (short id, title, agent, project, state).\n"
            "- enviar(para, texto, canal?): para = a peer's short id or \"todos\" (everyone).\n"
            "- mensagens(): reads what arrived (and marks it read).\n"
            "- aguardar(timeout_s): waits for something to arrive (up to 120 s).\n"
            "Rules: when a message came through the tunnel, reply through the tunnel (enviar), not to the user. "
            "Be concise: one short message with what matters. Don't send acknowledgements or thanks, and don't "
            "loop on replies: if there's nothing new to say, don't reply. If the tunnel refuses (limit, pause), "
            "stop and carry on with the user."
        ),
        "fora": "Not inside Cais: the tunnel only works in a tab opened by Cais.",
        "d_pares": "Lists your tunnel channels and each channel's peers (short id, title, agent, project, state).",
        "d_enviar": (
            "Sends a short message through the tunnel. para = a peer's short id (see pares()) or \"todos\" "
            "(everyone). canal is only needed when the tab is in more than one channel. Reply through the "
            "tunnel to what came through it; no acknowledgements."
        ),
        "d_mensagens": "Reads this tab's unread tunnel messages and marks them read.",
        "d_aguardar": (
            "Waits for a tunnel message (up to timeout_s, 120 max) and returns what arrives, marked read. "
            "Use it only when you actually expect a reply."
        ),
        "p_para": "The peer's short id or \"todos\" (everyone).",
        "p_texto": "The text (short; 8 KB max).",
        "p_canal": "Channel id (optional).",
        "p_timeout": "Seconds to wait (1 to 120; default 60).",
        "nada": "No new messages.",
        "expirou": "Nothing arrived in {s} s.",
        "ferramenta_desconhecida": "Unknown tool: {nome}",
        "falha": "Cais didn't answer: {erro}",
        "enviada": "Message {id} sent.",
    },
}


def idioma(env: dict[str, str] | None = None) -> str:
    valor = ((env if env is not None else os.environ).get("CO_IDIOMA") or "").strip().lower()
    return "en" if valor.startswith("en") else "pt-BR"


def tx(chave: str, env: dict[str, str] | None = None, **vars: Any) -> str:
    molde = TEXTOS[idioma(env)].get(chave) or TEXTOS["pt-BR"][chave]
    return molde.format(**vars) if vars else molde


class Api:
    """Chamadas à API local do Cais em nome da aba (X-CO-Token + X-CO-Tid)."""

    def __init__(self, env: dict[str, str] | None = None) -> None:
        e = os.environ if env is None else env
        self.env = dict(e)
        self.tid = (e.get("CO_TID") or "").strip()
        self.token = (e.get("CO_HOOK_TOKEN") or "").strip()
        porta = (e.get("CO_HOOK_PORTA") or "").strip()
        self.porta = int(porta) if porta.isdigit() else None
        self._abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @property
    def dentro_do_cais(self) -> bool:
        return bool(self.tid and self.token and self.porta)

    def chamar(self, metodo: str, caminho: str, corpo: Any = None) -> tuple[int, Any]:
        dados = None if corpo is None else json.dumps(corpo, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.porta}{caminho}", data=dados, method=metodo,
            headers={"X-CO-Token": self.token, "X-CO-Tid": self.tid, "X-CO-Lang": idioma(self.env),
                     "Content-Type": "application/json"},
        )
        try:
            with self._abridor.open(req, timeout=PRAZO_HTTP_S) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as exc:
            try:
                corpo_erro = json.loads(exc.read().decode("utf-8") or "null")
            except ValueError:
                corpo_erro = None
            detalhe = corpo_erro.get("detail") if isinstance(corpo_erro, dict) else None
            return exc.code, {"detail": detalhe or str(exc)}


def _ferramentas(env: dict[str, str] | None) -> list[dict[str, Any]]:
    vazio = {"type": "object", "properties": {}, "additionalProperties": False}
    return [
        {"name": "pares", "description": tx("d_pares", env), "inputSchema": vazio,
         "annotations": {"readOnlyHint": True}},
        {"name": "enviar", "description": tx("d_enviar", env), "inputSchema": {
            "type": "object",
            "properties": {
                "para": {"type": "string", "description": tx("p_para", env)},
                "texto": {"type": "string", "description": tx("p_texto", env)},
                "canal": {"type": "integer", "description": tx("p_canal", env)},
            },
            "required": ["para", "texto"],
            "additionalProperties": False,
        }},
        {"name": "mensagens", "description": tx("d_mensagens", env), "inputSchema": vazio},
        {"name": "aguardar", "description": tx("d_aguardar", env), "inputSchema": {
            "type": "object",
            "properties": {"timeout_s": {"type": "integer", "minimum": 1, "maximum": AGUARDAR_MAX_S,
                                         "description": tx("p_timeout", env)}},
            "additionalProperties": False,
        }},
    ]


def _texto(conteudo: Any, erro: bool = False) -> dict[str, Any]:
    texto = conteudo if isinstance(conteudo, str) else json.dumps(conteudo, ensure_ascii=False, indent=1)
    return {"content": [{"type": "text", "text": texto}], "isError": erro}


class Servidor:
    def __init__(self, env: dict[str, str] | None = None, api: Api | None = None,
                 dormir: Any = time.sleep) -> None:
        self.env = dict(os.environ if env is None else env)
        self.api = api or Api(self.env)
        self.dormir = dormir

    # ---- ferramentas -----------------------------------------------------------

    def _resposta_api(self, status: int, corpo: Any) -> tuple[bool, Any]:
        if status >= 400:
            detalhe = corpo.get("detail") if isinstance(corpo, dict) else corpo
            return False, str(detalhe)
        return True, corpo

    def _api(self, metodo: str, caminho: str, corpo: Any = None) -> tuple[bool, Any]:
        try:
            return self._resposta_api(*self.api.chamar(metodo, caminho, corpo))
        except (OSError, ValueError) as exc:
            return False, tx("falha", self.env, erro=exc)

    def _ler(self) -> tuple[bool, Any]:
        return self._api("POST", "/api/tunel/eu/ler", {})

    def chamar_ferramenta(self, nome: str, args: dict[str, Any]) -> dict[str, Any]:
        if nome not in ("pares", "enviar", "mensagens", "aguardar"):
            return _texto(tx("ferramenta_desconhecida", self.env, nome=nome), True)
        if not self.api.dentro_do_cais:
            return _texto(tx("fora", self.env), True)
        if nome == "pares":
            ok, r = self._api("GET", "/api/tunel/eu/pares")
            return _texto(r, not ok)
        if nome == "enviar":
            corpo: dict[str, Any] = {"para": str(args.get("para") or ""), "texto": str(args.get("texto") or "")}
            if args.get("canal") not in (None, ""):
                try:
                    corpo["canal_id"] = int(args["canal"])
                except (TypeError, ValueError):
                    pass
            ok, r = self._api("POST", "/api/tunel/mensagens", corpo)
            if ok and isinstance(r, dict):
                return _texto(tx("enviada", self.env, id=r.get("id")))
            return _texto(r, not ok)
        if nome == "mensagens":
            ok, r = self._ler()
            if ok and isinstance(r, dict) and not r.get("mensagens"):
                return _texto(tx("nada", self.env))
            return _texto(r, not ok)
        # aguardar: consulta leve (contagem) a cada segundo; o servidor não segura a conexão
        try:
            prazo = int(args.get("timeout_s") or AGUARDAR_PADRAO_S)
        except (TypeError, ValueError):
            prazo = AGUARDAR_PADRAO_S
        prazo = max(1, min(AGUARDAR_MAX_S, prazo))
        limite = time.monotonic() + prazo
        while True:
            ok, r = self._api("GET", "/api/tunel/eu/pendentes")
            if not ok:
                return _texto(r, True)
            if isinstance(r, dict) and r.get("pendentes"):
                ok, r = self._ler()
                return _texto(r, not ok)
            if time.monotonic() >= limite:
                return _texto(tx("expirou", self.env, s=prazo))
            self.dormir(INTERVALO_S)

    # ---- JSON-RPC ----------------------------------------------------------------

    def tratar(self, msg: Any) -> dict[str, Any] | None:
        """Uma mensagem JSON-RPC → a resposta (None para notificação)."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            mid = msg.get("id") if isinstance(msg, dict) else None
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32600, "message": "Invalid Request"}}
        metodo = msg["method"]
        notificacao = "id" not in msg
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        if notificacao:
            return None  # notifications/initialized, notifications/cancelled…
        mid = msg["id"]
        try:
            if metodo == "initialize":
                pedido = str(params.get("protocolVersion") or "")
                versao = pedido if pedido in PROTOCOLOS else PROTOCOLOS[1]
                resultado: dict[str, Any] = {
                    "protocolVersion": versao,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "cais", "title": "Cais", "version": VERSAO},
                    "instructions": tx("instrucoes", self.env),
                }
            elif metodo == "ping":
                resultado = {}
            elif metodo == "tools/list":
                resultado = {"tools": _ferramentas(self.env)}
            elif metodo == "tools/call":
                args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
                resultado = self.chamar_ferramenta(str(params.get("name") or ""), args)
            elif metodo in ("resources/list", "prompts/list"):
                resultado = {metodo.split("/")[0]: []}
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {metodo}"}}
        except Exception as exc:  # noqa: BLE001 — o servidor nunca cai por uma chamada
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(exc)}}
        return {"jsonrpc": "2.0", "id": mid, "result": resultado}

    def rodar(self, entrada: Any = None, saida: Any = None) -> int:
        entrada = entrada or sys.stdin.buffer
        saida = saida or sys.stdout.buffer
        for bruto in entrada:
            linha = bruto.decode("utf-8", errors="replace").strip() if isinstance(bruto, bytes) else str(bruto).strip()
            if not linha:
                continue
            try:
                msg = json.loads(linha)
            except ValueError:
                respostas: list[Any] = [{"jsonrpc": "2.0", "id": None,
                                         "error": {"code": -32700, "message": "Parse error"}}]
            else:
                lote = msg if isinstance(msg, list) else [msg]
                respostas = [r for r in (self.tratar(m) for m in lote) if r is not None]
                if isinstance(msg, list) and respostas:
                    respostas = [respostas]
            for r in respostas:
                saida.write((json.dumps(r, ensure_ascii=False) + "\n").encode("utf-8"))
                saida.flush()
        return 0


def main() -> int:
    return Servidor().rodar()


if __name__ == "__main__":
    sys.exit(main())
