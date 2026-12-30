"""Hook do Claude Code que versiona as sessões abertas pelo Cais.

Injetado via `claude --settings <data>\\hook-settings.json` para os eventos
SessionStart, UserPromptSubmit, Stop, SessionEnd, Notification e StopFailure.
Chega por três caminhos (CO_HOOK_MODO, co/launcher.py): `exec` (este módulo
via hook_entry.py, JSON no stdin), `powershell` (idem, pelo shell) e `http`
(POST /api/hook no servidor, que chama `processar` com um `Contexto` montado
dos headers e põe `pos_processar` numa fila). No modo http só o SessionStart
fica em exec (o Claude Code não chama hook http nele). Faz:

- SessionStart     registra/reabre a sessão (fork vira sessão filha)
- UserPromptSubmit guarda o prompt; o primeiro vira título provisório; pede o título
                   pelo assunto (co/titulo.py) e devolve `sessionTitle` quando há título novo
- Stop             checkpoint + cópia de segurança (espelho) do transcript quando ele mudou;
                   indexa a busca; aplica `Título da sessão: …` dado pelo Claude
- SessionEnd       espelho final e marca encerramento
- Notification     só registra (permissão/ocioso): alimenta o estado da aba
- StopFailure      só registra (turno morreu por erro de API)

Todo evento leva o CO_TID da aba: é assim que o app sabe o estado de cada aba
e segue a sessão quando o ID muda na mesma aba (fork, /clear).

Outros CLIs (`--cli` / X-CO-Cli): eventos são normalizados para os nomes do
Claude (PermissionRequest → Notification permission_prompt), o stdout fica vazio
e espelho, checkpoint, busca e título remoto só rodam se o perfil permitir.

Regras: nunca falha (exit 0), erro vai para hook.log. O stdout só leva o JSON do
UserPromptSubmit com `hookSpecificOutput.sessionTitle` (renomeia a sessão no Claude).
Imports pesados (traceback, busca, titulo, co.clis) são preguiçosos: um
Notification não paga por eles.
"""

from __future__ import annotations

import json
import re
import os
import sys
import time
from pathlib import Path
from typing import Any

from . import config, privado, sessions
from .i18n import M
from .store import Store, agora

# Variáveis que o launcher põe no ambiente do PowerShell embutido.
ENV_HUB = "CO_HUB_ID"
ENV_ORIGEM = "CO_ORIGEM"  # novo | resume | fork
ENV_ALVO = "CO_SESSAO_ALVO"  # sessão retomada/bifurcada
ENV_TID = "CO_TID"  # aba do app que lançou o claude
ENV_CLI = "CO_CLI"  # perfil do CLI (co/clis); ausente = claude

CLI_PADRAO = "claude"
RESUMO_EVENTO = 300
# Stop.background_tasks (Claude Code 2.1.332): tarefas de fundo ainda vivas quando o principal parou.
# Fonte de verdade de "aguardando subagentes" (o background_tasks do SubagentStop vem defasado).
MAX_SEGUNDO_PLANO = 10
RESUMO_SEGUNDO_PLANO = 120
NOTIFICACAO_TAREFA = "<task-notification>"
# Visibilidade de subagentes (co/workspaces.py: "alias:Nome"). Só no modo http (co/launcher.py),
# com matcher estrito: PreToolUse dispararia a cada ferramenta com um matcher amplo.
# Não vão para a tabela `eventos` (o estado da aba lê os últimos 30): vão para `subagentes`.
EVENTOS_SUBAGENTE = ("PreToolUse", "PostToolUse", "SubagentStart", "SubagentStop")
FERRAMENTAS_SUBAGENTE = ("Task", "Agent")
MATCHER_SUBAGENTE = "^(Task|Agent)$"
SUBAGENTE_PADRAO = "general-purpose"  # Task/Agent sem subagent_type
# = titulo.MAX_PROMPT (o título pelo assunto lê o prompt do evento). Literal para
# não importar co/titulo em todo evento; tests/test_hook_ctx.py confere.
RESUMO_PROMPT = 1500
# Stop indexa só o que acrescentou; o primeiro Stop de uma sessão longa sem
# índice deixa o arquivo inteiro para a busca (o hook não pode atrasar o Claude).
BUSCA_MAX_BYTES_HOOK = 2 * 1024 * 1024


def _texto(valor: Any) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto or None


class Contexto:
    """De onde veio o evento: aba, projeto, origem do lançamento e CLI.

    No modo exec/powershell vem do ambiente do processo (`do_ambiente`); no
    modo http o servidor monta com os headers X-CO-*.
    """

    __slots__ = ("tid", "hub_id", "origem", "alvo", "cli")

    def __init__(
        self,
        tid: str | None = None,
        hub_id: int | str | None = None,
        origem: str | None = None,
        alvo: str | None = None,
        cli: str | None = CLI_PADRAO,
    ) -> None:
        self.tid = _texto(tid)
        bruto = _texto(hub_id)
        self.hub_id = int(bruto) if bruto and bruto.isdigit() else None
        self.origem = _texto(origem) or "novo"
        self.alvo = _texto(alvo)
        self.cli = (_texto(cli) or CLI_PADRAO).lower()

    @classmethod
    def do_ambiente(cls, env: dict[str, str] | None = None) -> "Contexto":
        e = os.environ if env is None else env
        return cls(e.get(ENV_TID), e.get(ENV_HUB), e.get(ENV_ORIGEM), e.get(ENV_ALVO), e.get(ENV_CLI))

    def __repr__(self) -> str:
        return (f"Contexto(tid={self.tid!r}, hub_id={self.hub_id!r}, origem={self.origem!r}, "
                f"alvo={self.alvo!r}, cli={self.cli!r})")

    def __eq__(self, outro: object) -> bool:
        return isinstance(outro, Contexto) and all(getattr(self, k) == getattr(outro, k) for k in self.__slots__)


class Permissoes:
    """O que o hook faz além de registrar o evento, conforme as capacidades do CLI."""

    __slots__ = ("espelho", "busca", "titulo")

    def __init__(self, espelho: bool, busca: bool, titulo: bool) -> None:
        self.espelho, self.busca, self.titulo = espelho, busca, titulo


TUDO = Permissoes(True, True, True)
NADA = Permissoes(False, False, False)


def permissoes(cli: str | None) -> Permissoes:
    """Claude: tudo, sem importar co.clis. Outros: pelas `Capacidades` do perfil.

    Espelho e checkpoint exigem hooks completos (transcript JSONL do Claude);
    busca e título remoto, além disso, as caps `busca`/`titulo_remoto`.
    Perfil desconhecido (ou co.clis ausente): só registra.
    """
    if not cli or cli == CLI_PADRAO:
        return TUDO
    try:
        from . import clis  # type: ignore[attr-defined]

        caps = clis.obter(cli).caps
    except Exception:  # noqa: BLE001 — perfil personalizado sem store, pacote ausente…
        return NADA
    if getattr(caps, "hooks", "basico") != "completo":
        return NADA
    return Permissoes(True, bool(getattr(caps, "busca", False)), bool(getattr(caps, "titulo_remoto", False)))


def normalizar_evento(evento: Any, cli: str | None = CLI_PADRAO) -> dict[str, Any]:
    """Evento de qualquer CLI com os nomes canônicos do Claude.

    PermissionRequest (Codex) vira Notification/permission_prompt. Aceita
    `hookEventName`/`sessionId`/`transcriptPath` em camelCase. Idempotente.
    """
    if not isinstance(evento, dict):
        return {}
    ev = evento
    for canonico, alternativo in (
        ("hook_event_name", "hookEventName"), ("session_id", "sessionId"), ("transcript_path", "transcriptPath"),
    ):
        if alternativo in ev:  # sai do evento: uma segunda passagem não pode repor o que a conferência do servidor tirou
            ev = dict(ev) if ev is evento else ev
            valor = ev.pop(alternativo)
            if not ev.get(canonico) and valor:
                ev[canonico] = valor
    if ev.get("hook_event_name") == "PermissionRequest":
        ev = dict(ev) if ev is evento else ev
        ev["hook_event_name"] = "Notification"
        ev.setdefault("notification_type", "permission_prompt")
        if not ev.get("message"):
            ferramenta = ev.get("tool_name") or ev.get("toolName")
            entrada = ev.get("tool_input") or ev.get("toolInput")
            ev["message"] = (
                sessions.resumo_ferramenta(str(ferramenta), entrada) if ferramenta else "Permissão pedida"
            )
    return ev


def _hub_id(store: Store, cwd: str | None, ctx: Contexto) -> int | None:
    if ctx.hub_id is not None and store.hub(ctx.hub_id):
        return ctx.hub_id
    if cwd:
        hub = store.hub_por_pasta(cwd)
        if hub:
            return hub["id"]
    return None


def _origem(session_id: str, source: str | None, ctx: Contexto) -> tuple[str, str | None]:
    """(origem, pai) a partir do source do SessionStart e do contexto."""
    alvo = ctx.alvo
    if source == "clear":
        return "clear", None
    if (source == "fork" or ctx.origem == "fork") and session_id != alvo:
        return "fork", alvo
    if source in ("resume", "compact") or (alvo and session_id == alvo):
        return "resume", None
    return "novo", None


_RECUSADOS: set[str] = set()


def _transcript(evento: dict[str, Any], ctx: Contexto) -> str | None:
    """O caminho informado, se for mesmo o da conversa (co/sessions.py:transcript_confiavel). Recusado, o app usa o esperado."""
    caminho = evento.get("transcript_path")
    if not caminho or ctx.cli != CLI_PADRAO:  # só o Claude guarda conversa que o app lê
        return None
    if sessions.transcript_confiavel(caminho, evento["session_id"]):
        return caminho
    if evento["session_id"] not in _RECUSADOS and len(_RECUSADOS) < 500:
        _RECUSADOS.add(evento["session_id"])
        _log_erro(f"transcript fora da pasta de conversas, ignorado: {str(caminho)[:300]!r}")
    return None


def _nome_hub(store: Store, hub_id: int | None) -> str | None:
    hub = store.hub(hub_id) if hub_id else None
    return hub["nome"] if hub else None


PREF_COPIA = "copia_conversas"  # guardar uma segunda cópia de cada conversa do Claude: "1" liga; o padrão é desligada
ESPERA_RESPOSTA_S = 2.0  # quanto o fim do turno espera a última resposta chegar ao arquivo da conversa
CAUDA_RESPOSTA = 512 * 1024


def copia_ligada(store: Store) -> bool:
    return store.preferencia(PREF_COPIA) == "1"


def _marca(tamanho: int, mtime_ns: int) -> str:
    """O que vai em checkpoints.sha256: (tamanho, mtime) — sem ler o arquivo inteiro."""
    return f"size:{tamanho};mtime_ns:{mtime_ns}"


def _eh_sha_legado(valor: str | None) -> bool:
    return bool(valor) and len(valor) == 64 and all(c in "0123456789abcdef" for c in valor)


def _medir(store: Store, sessao: dict[str, Any], transcript: Path) -> tuple[str, int, int] | None:
    """O ponto da Linha do tempo com a cópia desligada: o mesmo retorno de `_espelhar`, lendo só o original."""
    try:
        with open(transcript, "rb") as fh:
            st = os.fstat(fh.fileno())
            marca = _marca(st.st_size, st.st_mtime_ns)
            ultimo = store.ultimo_checkpoint(sessao["session_id"])
            if ultimo and (ultimo["sha256"] == marca or (_eh_sha_legado(ultimo["sha256"]) and ultimo["bytes"] == st.st_size)):
                return None
            return marca, sessions.linhas_ate(fh, st.st_size, (ultimo["bytes"], ultimo["linhas"]) if ultimo else None), st.st_size
    except OSError:
        return None


def _espelhar(store: Store, sessao: dict[str, Any], transcript: Path) -> tuple[str, int, int] | None:
    """Atualiza o espelho se o transcript mudou desde o último checkpoint.

    Devolve (marca, linhas, bytes) para o checkpoint, ou None quando nada mudou
    (custa um stat). O espelho é incremental (co/sessions.py:espelhar).
    """
    try:
        st = os.stat(transcript)
    except OSError:
        return None
    if not Path(transcript).is_file():
        return None
    ultimo = store.ultimo_checkpoint(sessao["session_id"])
    espelho = sessao.get("espelho_path")
    try:  # do mesmo tamanho: com a cópia desligada por um tempo, o ponto existe e ela ficou para trás
        tem_espelho = bool(espelho) and os.stat(espelho).st_size == st.st_size
    except OSError:
        tem_espelho = False
    if ultimo and tem_espelho:
        if ultimo["sha256"] == _marca(st.st_size, st.st_mtime_ns):
            return None
        if _eh_sha_legado(ultimo["sha256"]) and ultimo["bytes"] == st.st_size:
            return None  # checkpoint da v1 (sha256 do arquivo): mesmo tamanho, append-only = igual
    destino = Path(espelho) if espelho else sessions.caminho_espelho(
        _nome_hub(store, sessao.get("hub_id")), sessao["session_id"]
    )
    base = (ultimo["bytes"], ultimo["linhas"]) if ultimo else None
    res = sessions.espelhar(transcript, destino, base=base)
    if not espelho or str(destino) != espelho:
        store.atualizar_sessao(sessao["session_id"], espelho_path=str(destino))
    try:
        depois = os.stat(transcript)
    except OSError:
        depois = None
    if depois is not None and depois.st_size == res["bytes"]:
        marca = _marca(depois.st_size, depois.st_mtime_ns)
    else:
        marca = f"size:{res['bytes']};parcial"  # cresceu durante a cópia: o próximo Stop vê
    if ultimo and ultimo["sha256"] == marca:
        return None  # só faltava o espelho: o checkpoint já existe
    return marca, res["linhas"], res["bytes"]


def _ultimo_prompt(store: Store, session_id: str) -> str | None:
    row = store.conn.execute(
        "SELECT payload_json FROM eventos WHERE session_id = ? AND tipo = 'UserPromptSubmit' "
        "ORDER BY id DESC LIMIT 1",
        (session_id,),
    ).fetchone()
    if not row:
        return None
    try:
        return json.loads(row[0]).get("prompt")
    except (TypeError, ValueError):
        return None


def segundo_plano(evento: dict[str, Any]) -> list[dict[str, Any]]:
    """Itens running de background_tasks, resumidos: [{id, type, description, agent_type|command}]."""
    itens = evento.get("background_tasks")
    if not isinstance(itens, list):
        return []
    saida = []
    for it in itens:
        if not isinstance(it, dict) or it.get("status") != "running":
            continue
        r = {"id": _texto(it.get("id")), "type": _texto(it.get("type")) or "?"}
        for k in ("description", "agent_type", "command"):
            if it.get(k):
                r[k] = sessions.resumir(it.get(k), RESUMO_SEGUNDO_PLANO)
        saida.append(r)
        if len(saida) >= MAX_SEGUNDO_PLANO:
            break
    return saida


def resumo_notificacao(prompt: Any) -> str | None:
    """<summary> de um prompt "<task-notification>…" (reinvocação após tarefa de fundo); senão None."""
    texto = str(prompt or "")
    if not texto.lstrip().startswith(NOTIFICACAO_TAREFA):
        return None
    m = re.search(r"<summary>(.*?)</summary>", texto, re.S)
    return sessions.resumir(m.group(1).strip(), RESUMO_EVENTO) if m and m.group(1).strip() else ""


def _payload(tipo: str, evento: dict[str, Any]) -> dict[str, Any]:
    """O que fica em eventos.payload_json (textos resumidos)."""
    if tipo == "UserPromptSubmit":
        p = {"prompt": sessions.resumir(evento.get("prompt"), RESUMO_PROMPT)}
        resumo = resumo_notificacao(evento.get("prompt"))
        if resumo is not None:
            p["origem"] = "task_notification"
            p["resumo"] = resumo
        return p
    payload = {k: evento.get(k) for k in ("source", "reason", "cwd", "model") if evento.get(k)}
    if tipo == "Notification":
        payload["notification_type"] = evento.get("notification_type")
        payload["message"] = sessions.resumir(evento.get("message"), RESUMO_EVENTO)
    elif tipo == "StopFailure":
        payload["error"] = evento.get("error")
        payload["error_details"] = sessions.resumir(evento.get("error_details"), RESUMO_EVENTO)
    if tipo == "Stop":
        bg = segundo_plano(evento)
        if bg:
            payload["background_tasks"] = bg
    if tipo in ("Stop", "StopFailure") and evento.get("last_assistant_message"):
        payload["last_assistant_message"] = sessions.resumir(evento.get("last_assistant_message"), RESUMO_EVENTO)
    return payload


def _indexar_busca(store: Store, session_id: str, hub_id: int | None, transcript: Path) -> None:
    try:
        from . import busca

        busca.indexar(store, session_id, transcript, hub_id, max_bytes=BUSCA_MAX_BYTES_HOOK)
    except Exception:  # noqa: BLE001 — busca é acessória; o versionamento não pode parar
        _log_excecao()


def extrair_subagente(evento: dict[str, Any]) -> dict[str, Any] | None:
    """{subagent_type, tool_use_id, descricao} de um PreToolUse/PostToolUse de Task|Agent; senão None."""
    if evento.get("tool_name") not in FERRAMENTAS_SUBAGENTE:
        return None
    entrada = evento.get("tool_input")
    entrada = entrada if isinstance(entrada, dict) else {}
    return {
        "subagent_type": _texto(entrada.get("subagent_type")) or SUBAGENTE_PADRAO,
        "tool_use_id": _texto(evento.get("tool_use_id")),
        "descricao": sessions.resumir(entrada.get("description"), RESUMO_EVENTO) if entrada.get("description") else None,
    }


def _resposta(evento: dict[str, Any]) -> dict[str, Any]:
    r = evento.get("tool_response")
    return r if isinstance(r, dict) else {}


def _subagente(evento: dict[str, Any], store: Store, ctx: Contexto, session_id: str, tipo: str) -> None:
    """Uma escrita curta por evento; nada de sessão, espelho ou título (está no caminho do Task).

    Chave: agent_id (SubagentStart/SubagentStop e PostToolUse.tool_response.agentId). Agent em segundo
    plano devolve PostToolUse na hora com status "async_launched": marca background e NÃO fecha."""
    agent_id = _texto(evento.get("agent_id"))
    if tipo == "SubagentStart":
        if agent_id:
            store.iniciar_subagente(ctx.tid, session_id, agent_id, _texto(evento.get("agent_type")))
        return
    if tipo == "SubagentStop":
        store.encerrar_subagente(ctx.tid, session_id, agent_id=agent_id, agent_type=_texto(evento.get("agent_type")))
        return
    if agent_id:
        return  # ferramenta de DENTRO de um subagente (o matcher já filtra; defesa)
    dados = extrair_subagente(evento)
    if dados is None:
        return
    if tipo == "PreToolUse":
        store.registrar_subagente(ctx.tid, session_id, dados["subagent_type"], dados["tool_use_id"], dados["descricao"])
        return
    if not dados["tool_use_id"]:
        return
    resp = _resposta(evento)
    novo_id = _texto(resp.get("agentId"))
    assincrono = bool(resp.get("isAsync")) or resp.get("status") == "async_launched"
    if novo_id:
        store.ligar_agent_id(ctx.tid, session_id, dados["tool_use_id"], novo_id, background=assincrono)
    if not assincrono:  # PostToolUse síncrono: o subagente acabou (só fecha pelo id exato)
        store.encerrar_subagente(ctx.tid, session_id, tool_use_id=dados["tool_use_id"])


def processar(
    evento: dict[str, Any], store: Store, ctx: Contexto | None = None, adiar_pesado: bool = False
) -> dict[str, Any] | None:
    """Registra o evento. Devolve a saída JSON do hook, quando há (só o sessionTitle).

    `ctx=None` lê o ambiente do processo (modo exec/powershell). Com
    `adiar_pesado=True` o espelho, o checkpoint, a busca e o título dado pelo
    Claude (Stop/SessionEnd) ficam para `pos_processar`, que o chamador roda
    depois — na mesma ordem dos eventos.
    """
    ctx = ctx or Contexto.do_ambiente()
    evento = normalizar_evento(evento, ctx.cli)
    session_id = evento.get("session_id")
    tipo = evento.get("hook_event_name")
    if not tipo or not sessions.id_valido(session_id):
        return None
    if tipo in EVENTOS_SUBAGENTE:
        _subagente(evento, store, ctx, session_id, tipo)
        return None
    cwd = evento.get("cwd")
    transcript = _transcript(evento, ctx)
    hub_id = _hub_id(store, cwd, ctx)
    perm = permissoes(ctx.cli)

    store.registrar_evento(session_id, tipo, _payload(tipo, evento), tid=ctx.tid)

    sessao = store.sessao(session_id)
    if tipo == "SessionStart" or sessao is None:
        origem, pai = _origem(session_id, evento.get("source"), ctx)
        sessao = store.registrar_sessao(
            session_id, hub_id, origem=origem, pai_session_id=pai, transcript_path=transcript
        )
        if origem == "fork" and pai and not sessao.get("titulo"):
            origem_pai = store.sessao(pai) or {}
            rotulo = origem_pai.get("titulo") or origem_pai.get("nome") or pai[:8]
            store.atualizar_sessao(
                session_id, titulo=M("fork.titulo_sessao", rotulo=sessions.resumir(rotulo, sessions.TITULO_MAX - 2))
            )
            sessao = store.sessao(session_id) or sessao
    if tipo == "SessionStart" and cwd and not sessao.get("pasta_cwd"):
        store.atualizar_sessao(session_id, pasta_cwd=str(cwd))
    if ctx.tid and (
        (tipo == "SessionStart" and evento.get("source") != "compact") or tipo == "SessionEnd"
    ):
        store.encerrar_subagentes_da_aba(ctx.tid)  # sessão nova/encerrada: nada mais roda nela
    if tipo == "Stop" and ctx.tid:
        # também com stop_hook_active (turno continuado pelo túnel): esse Stop é o que encerra o turno.
        # Sem background_tasks (CLI anterior ao campo) não dá para saber quem de fundo acabou: só os de 1º plano.
        rodando = None
        if isinstance(evento.get("background_tasks"), list):
            rodando = {x["id"] for x in segundo_plano(evento) if x.get("type") == "subagent" and x.get("id")}
        store.reconciliar_subagentes(ctx.tid, rodando)
    if tipo in ("Notification", "StopFailure"):
        return None  # só estado da aba; idle_prompt não pode reordenar a lista de sessões
    store.atualizar_sessao(session_id, ultimo_evento_em=agora())

    if tipo == "UserPromptSubmit":
        prompt = evento.get("prompt")
        if not sessao.get("titulo") and sessions.eh_prompt_humano(prompt):
            store.atualizar_sessao(session_id, titulo=sessions.resumir(prompt), titulo_fonte="prompt")
        if not perm.titulo:
            return None
        try:
            from . import titulo

            novo = titulo.avaliar_no_prompt(store, session_id, prompt)
        except Exception:  # noqa: BLE001 — título é acessório; o prompt segue
            _log_excecao()
            novo = None
        if novo:
            return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "sessionTitle": novo}}
        return None

    if tipo in ("Stop", "SessionEnd") and not adiar_pesado:
        _pesado(evento, store, perm, hub_id)

    if tipo == "SessionEnd":
        store.atualizar_sessao(session_id, encerrada_em=agora(), motivo_fim=evento.get("reason"))
    return None


def _resposta_gravada(transcript: Path, resposta: str) -> bool:
    """A última resposta do turno já está no arquivo? Só vale depois da última mensagem do usuário: "ok" se repete."""
    try:
        with open(transcript, "rb") as fh:
            tamanho = os.fstat(fh.fileno()).st_size
            fh.seek(max(0, tamanho - CAUDA_RESPOSTA))
            linhas = fh.read(CAUDA_RESPOSTA).split(b"\n")
    except OSError:
        return False
    achou = False
    for linha in linhas:
        try:
            item = json.loads(linha)
        except ValueError:  # a primeira pode vir cortada, e a última ainda estar sendo escrita
            continue
        if not isinstance(item, dict) or item.get("isSidechain") or item.get("isMeta"):
            continue
        if item.get("type") == "user":
            achou = False
        elif item.get("type") == "assistant":
            conteudo = (item.get("message") or {}).get("content")
            for bloco in conteudo if isinstance(conteudo, list) else ():
                texto = str(bloco.get("text") or "").strip() if isinstance(bloco, dict) and bloco.get("type") == "text" else ""
                achou = achou or bool(texto) and resposta.endswith(texto)
    return achou


def _esperar_resposta(transcript: Path, resposta: Any) -> None:
    """O Claude Code avisa o fim do turno antes de gravar a última resposta: sem esperar, a cópia, o ponto da Linha do
    tempo e a busca ficam sem ela. Tem prazo: passou dele, segue com o que há (o turno seguinte alcança)."""
    resposta = resposta.strip() if isinstance(resposta, str) else ""
    limite = time.monotonic() + ESPERA_RESPOSTA_S
    while resposta and not _resposta_gravada(transcript, resposta) and time.monotonic() < limite:
        time.sleep(0.05)


def _pesado(evento: dict[str, Any], store: Store, perm: Permissoes, hub_id: int | None, *, esperar: bool = False) -> None:
    session_id = evento["session_id"]
    tipo = evento["hook_event_name"]
    transcript = evento.get("transcript_path")
    if not transcript or not perm.espelho or not sessions.transcript_confiavel(transcript, session_id):
        return
    sessao = store.sessao(session_id)
    if sessao is None:
        return
    longo = sessions.caminho_longo(Path(transcript))
    if sessions.arquivo_alheio(store, longo, sessao.get("hub_id") or hub_id):  # de novo, na hora de usar: a pasta pode ter mudado
        return
    if esperar and tipo == "Stop":
        _esperar_resposta(longo, evento.get("last_assistant_message"))
        if sessions.arquivo_alheio(store, longo, sessao.get("hub_id") or hub_id):
            return
    copiar = copia_ligada(store)
    if tipo != "Stop" and not copiar:
        return
    feito = (_espelhar if copiar else _medir)(store, sessao, longo)
    if tipo != "Stop":
        return
    if feito:
        marca, linhas, tamanho = feito
        store.registrar_checkpoint(
            session_id, linhas, tamanho, marca, sessions.resumir(_ultimo_prompt(store, session_id))
        )
    if perm.titulo:
        try:
            from . import titulo

            titulo.aplicar_do_claude(store, session_id, evento.get("last_assistant_message"))
        except Exception:  # noqa: BLE001
            _log_excecao()
    if perm.busca:
        _indexar_busca(store, session_id, sessao.get("hub_id") or hub_id, longo)


def pos_processar(evento: dict[str, Any], store: Store, ctx: Contexto | None = None) -> None:
    """Trabalho pesado de Stop/SessionEnd adiado por `processar(..., adiar_pesado=True)`.

    Espelho + checkpoint, título dado pelo Claude e busca (Stop); espelho final
    (SessionEnd). Rode na ordem dos eventos (uma fila de uma thread). Nunca levanta.
    """
    try:
        ctx = ctx or Contexto.do_ambiente()
        evento = normalizar_evento(evento, ctx.cli)
        if not sessions.id_valido(evento.get("session_id")) or evento.get("hook_event_name") not in ("Stop", "SessionEnd"):
            return
        # só aqui, fora do hook: esperar dentro dele seguraria o próprio Claude, que ainda vai gravar
        _pesado(evento, store, permissoes(ctx.cli), _hub_id(store, evento.get("cwd"), ctx), esperar=True)
    except Exception:  # noqa: BLE001
        _log_excecao()


def _log_erro(msg: str) -> None:
    try:
        with open(config.hook_log_path(), "a", encoding="utf-8", opener=privado.abridor) as fh:
            fh.write(f"[{agora()}] {msg}\n")
    except OSError:
        pass


def _log_excecao() -> None:
    import traceback

    _log_erro(traceback.format_exc())


def _arg(argv: list[str], nome: str) -> str | None:
    if nome in argv:
        i = argv.index(nome)
        if i + 1 < len(argv):
            return argv[i + 1]
    return None


def main(argv: list[str] | None = None) -> int:
    """hook_entry.py [--data-dir D] [--cli ID]: JSON do evento no stdin."""
    argv = list(sys.argv[1:] if argv is None else argv)
    data_dir = _arg(argv, "--data-dir")
    if data_dir:
        os.environ["CO_DATA_DIR"] = data_dir
    cli = _arg(argv, "--cli")
    try:
        ctx = Contexto.do_ambiente()
        if cli:
            ctx.cli = cli.strip().lower() or CLI_PADRAO
        bruto = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        evento = json.loads(bruto) if bruto.strip() else {}
        store = Store(timeout=2.0)
        try:
            saida = processar(evento, store, ctx)
        finally:
            store.close()
        if saida and ctx.cli == CLI_PADRAO:
            # ASCII com escapes: o stdout do hook no Windows nem sempre é UTF-8.
            # Outros CLIs (Codex) interpretam JSON no stdout: nada para eles.
            sys.stdout.buffer.write(json.dumps(saida, ensure_ascii=True).encode("ascii"))
            sys.stdout.flush()
    except Exception:  # noqa: BLE001 — hook nunca derruba o CLI
        _log_excecao()
    return 0
