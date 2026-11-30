"""Camada AG-UI (spec 1.0, https://docs.ag-ui.com/spec/1.0) do Cais, sem dependência externa.

O Cais fala com agentes de fontes diferentes; esta camada dá a eles um formato só de eventos, o do AG-UI:
- `evento(tipo, **campos)`: um BaseEvent em camelCase; campo opcional sem valor é omitido (nunca null).
- `ler_sse(linhas)`: o binding HTTP+SSE (um evento JSON por `data:`; ignora `event:`/`id:`/`retry:` e
  comentários; junta `data:` de várias linhas; tolera CRLF; tipo desconhecido é descartado com aviso).
- `rodar_http(url, entrada, ...)`: POST de um RunAgentInput lido por SSE (para um agente AG-UI de verdade).
  Conexão que cai sem evento terminal é um run truncado: nada de RUN_FINISHED inventado.

O OpenBot do openbot.run NÃO fala AG-UI: co/openbot.py traduz o polling da API de scripts locais nestes
eventos para o front (static/openbot.js), que tem um redutor AG-UI genérico.
"""

from __future__ import annotations

import http.client
import json
import logging
import urllib.error
import urllib.request
import uuid
from typing import Any, Iterable, Iterator

log = logging.getLogger("cais.agui")

PROTOCOLO = "1.0"

EVENTOS = frozenset({
    "RUN_STARTED", "RUN_FINISHED", "RUN_ERROR", "STEP_STARTED", "STEP_FINISHED",
    "TEXT_MESSAGE_START", "TEXT_MESSAGE_CONTENT", "TEXT_MESSAGE_END", "TEXT_MESSAGE_CHUNK",
    "TOOL_CALL_START", "TOOL_CALL_ARGS", "TOOL_CALL_END", "TOOL_CALL_CHUNK", "TOOL_CALL_RESULT",
    "REASONING_START", "REASONING_MESSAGE_START", "REASONING_MESSAGE_CONTENT", "REASONING_MESSAGE_END",
    "REASONING_MESSAGE_CHUNK", "REASONING_END", "REASONING_ENCRYPTED_VALUE",
    "STATE_SNAPSHOT", "STATE_DELTA", "MESSAGES_SNAPSHOT", "ACTIVITY_SNAPSHOT", "ACTIVITY_DELTA",
    "SUBAGENT_STARTED", "SUBAGENT_FINISHED", "SUBAGENT_ERROR", "RAW", "CUSTOM",
})
TERMINAIS = frozenset({"RUN_FINISHED", "RUN_ERROR"})


class ErroAgui(Exception):
    """Falha de protocolo (JSON malformado ou bytes inválidos num `data:`), HTTP antes do stream, redirect
    recusado ou falha de rede ao abrir a conexão."""

    def __init__(self, mensagem: str, status: int | None = None) -> None:
        super().__init__(mensagem)
        self.status = status


class _SemRedirect(urllib.request.HTTPRedirectHandler):
    """Recusa todo 3xx: o urllib copiaria os headers (inclusive Authorization) para o host novo.
    Devolver None faz o urllib levantar HTTPError com o próprio 3xx."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401, ANN001
        return None


def abridor_local() -> urllib.request.OpenerDirector:
    """Opener sem proxy e sem seguir redirects (usado aqui e em co/openbot.py)."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _SemRedirect())


def evento(tipo: str, **campos: Any) -> dict[str, Any]:
    """Um evento AG-UI. Campos None são omitidos, como a spec manda."""
    if tipo not in EVENTOS:
        raise ValueError(f"tipo de evento AG-UI desconhecido: {tipo}")
    ev: dict[str, Any] = {"type": tipo}
    ev.update({k: v for k, v in campos.items() if v is not None})
    return ev


def run_iniciado(thread_id: str, run_id: str, **extra: Any) -> dict[str, Any]:
    return evento("RUN_STARTED", threadId=thread_id, runId=run_id, protocolVersion=PROTOCOLO, **extra)


def texto_completo(message_id: str, texto: str, role: str = "assistant") -> list[dict[str, Any]]:
    """START/CONTENT/END de uma mensagem que chegou inteira (sem stream de tokens)."""
    evs = [evento("TEXT_MESSAGE_START", messageId=message_id, role=role)]
    if texto:
        evs.append(evento("TEXT_MESSAGE_CONTENT", messageId=message_id, delta=texto))
    evs.append(evento("TEXT_MESSAGE_END", messageId=message_id))
    return evs


def run_input(thread_id: str, mensagens: list[dict[str, Any]], *, run_id: str | None = None,
              resume: list[dict[str, Any]] | None = None, **extra: Any) -> dict[str, Any]:
    """RunAgentInput mínimo (threadId, runId, messages; resume só se houver)."""
    entrada = {"threadId": thread_id, "runId": run_id or uuid.uuid4().hex, "protocolVersion": PROTOCOLO,
               "messages": mensagens, **extra}
    if resume:
        entrada["resume"] = resume
    return entrada


def ler_sse(linhas: Iterable[str | bytes]) -> Iterator[dict[str, Any]]:
    """Eventos AG-UI de um stream SSE (linhas sem ou com o terminador)."""
    dados: list[str] = []

    def despachar() -> Iterator[dict[str, Any]]:
        if not dados:
            return
        bruto = "\n".join(dados)
        dados.clear()
        try:
            ev = json.loads(bruto)
        except ValueError as exc:  # valor malformado é fatal (spec: processing)
            raise ErroAgui(f"evento SSE com JSON inválido: {exc}") from exc
        if not isinstance(ev, dict) or not isinstance(ev.get("type"), str):
            raise ErroAgui("evento SSE sem type")
        if ev["type"] not in EVENTOS:
            log.warning("AG-UI: evento de tipo desconhecido descartado: %s", ev["type"][:60])
            return
        yield ev

    for linha in linhas:
        if isinstance(linha, bytes):
            try:
                linha = linha.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ErroAgui("stream SSE com bytes que não são UTF-8") from exc
        linha = linha.rstrip("\r\n")
        if linha == "":
            yield from despachar()
            continue
        if linha.startswith(":"):
            continue  # comentário (keep-alive)
        campo, _, valor = linha.partition(":")
        if valor.startswith(" "):
            valor = valor[1:]
        if campo == "data":
            dados.append(valor)
        # event:, id:, retry: e campos desconhecidos: ignorados
    yield from despachar()


class Resultado:
    """O que um run AG-UI devolveu: eventos em ordem, se terminou e se foi truncado."""

    def __init__(self) -> None:
        self.eventos: list[dict[str, Any]] = []
        self.terminal: dict[str, Any] | None = None

    @property
    def truncado(self) -> bool:
        return self.terminal is None


def rodar_http(url: str, entrada: dict[str, Any], headers: dict[str, str] | None = None,
               timeout: float = 60.0, ao_evento: Any = None) -> Resultado:
    """POST de RunAgentInput; lê o SSE até o fim. Só levanta ErroAgui: HTTP de erro antes do stream (status),
    redirect (recusado: os headers, inclusive Authorization, iriam para outro host), falha de rede ao abrir,
    JSON ou UTF-8 inválido no stream. Conexão que cai no meio do stream = run truncado (sem exceção)."""
    corpo = json.dumps(entrada, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=corpo, method="POST", headers={
        "Content-Type": "application/json", "Accept": "text/event-stream", **(headers or {})})
    res = Resultado()
    try:
        resp = abridor_local().open(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        exc.close()
        if 300 <= exc.code < 400:
            raise ErroAgui(f"redirect HTTP {exc.code} recusado", exc.code) from None
        raise ErroAgui(f"HTTP {exc.code}", exc.code) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:  # TimeoutError é OSError
        raise ErroAgui(f"falha de conexão: {type(exc).__name__}") from None
    with resp:
        try:
            for ev in ler_sse(resp):
                res.eventos.append(ev)
                if ao_evento:
                    ao_evento(ev)
                if ev["type"] in TERMINAIS:
                    res.terminal = ev
                    break  # um run por POST
        except (OSError, http.client.HTTPException):
            pass  # caiu no meio: res.truncado continua True (nada de RUN_FINISHED inventado)
    return res
