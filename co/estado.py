"""Estado vivo de uma aba de Claude a partir dos eventos do hook.

    UserPromptSubmit                         → trabalhando
    Stop                                     → concluido
    Stop com subagente de fundo running      → aguardando_subagentes (background_tasks do Stop)
    Notification permission_prompt,
      elicitation_dialog, agent_needs_input  → aguardando_permissao
    StopFailure rate_limit com hora de volta → limite (o Claude retoma sozinho; não pede ação)
    StopFailure (o resto)                    → erro
    SessionStart (startup/resume/fork/clear) → ocioso (aba recém-aberta)
    SessionEnd (menos reason=clear/resume)   → claude_saiu (o claude terminou; o PowerShell continua)
    claude.exe sumiu sem SessionEnd          → claude_saiu, motivo "processo_encerrado"
    processo da aba morto                    → encerrado (vence tudo)

Redes de segurança (sem hook que as dispare):
    aguardando_subagentes sem evento nenhum há > SUBAG_TETO_S e nenhum
      <sessão>/subagents/*.jsonl mexido nesse tempo  → concluido, detalhe "subagentes_sem_atividade"
      (tarefa de fundo morta sem task-notification: o último Stop diria "running" para sempre).
      Se algum dos subagentes running do último Stop segue aberto por hook (SubagentStart/PostToolUse
      com agent_id e sem SubagentStop: ver Store.subagentes_confirmados), ele está calado mas vivo
      (ex.: uma ferramenta longa, que só grava no transcript quando volta): o teto passa a
      SUBAG_TETO_CONFIRMADO_S. Fica um teto mesmo assim, para o SubagentStop perdido (app fechado).
    trabalhando (do hook, não otimista), transcript parado há > ESC_PARADO_S e a
      cauda do JSONL terminando em "[Request interrupted by user"  → concluido, detalhe "interrompido"
      (Esc no meio do turno não gera Stop)
    concluido por um Stop, o transcript andou depois dele (o túnel continuou o turno) e parou há
      > ESC_PARADO_S com a mesma cauda  → concluido, detalhe "interrompido" — vence o otimista longo
      do túnel (OTIMISTA_TUNEL_S) quando a marca é depois dele

`detalhe_codigo`: quando o detalhe é um código (não texto do agente), o mesmo
valor vai neste campo e o front traduz: task_notification (reinvocado por
tarefa de fundo sem <summary>), interrompido, subagentes_sem_atividade, limite_voltou.

    limite cuja hora já passou há > LIMITE_FOLGA_S sem a aba retomar → erro, detalhe "limite_voltou"
      (o Claude Code retoma sozinho 1 a 2 min depois; se não retomou, aí sim precisa de você)

Ignorados: SessionStart source=compact (dispara no meio do turno), SessionEnd
reason=clear e reason=resume (o /clear e o /resume trocam de sessão no mesmo
processo e vêm seguidos do SessionStart da sessão nova na mesma aba) e
Notification de outros tipos — inclusive idle_prompt.

idle_prompt ("Claude is waiting for your input") chega ~60 s depois de TODO fim
de turno. Até a onda 2 ele virava `ocioso` com `precisa_de_voce`, então toda
sessão concluída acendia o alerta e o contador perdia o sentido. Agora é
ignorado: a aba continua `concluido` (o Stop anterior) e só permissão/pergunta
pendente e erro pedem ação. O launcher também deixou de assinar idle_prompt.

CLIs com hooks "basico" (co/clis, V2): `calcular(..., hooks="basico")` usa só
o ciclo de vida (SessionStart/SessionEnd, marcador de fim e vigia de processos);
os nomes dos estados continuam os mesmos.

hooks "turno" (Codex): os eventos de turno vêm do PTY (co/sinais_pty.py) com os nomes
canônicos (UserPromptSubmit, Stop, Notification permission_prompt) e `origem: "pty"`; não há
transcript nem otimista. Stop com `interrompido` (o turno parou sem a notificação de fim:
Esc, pedido recusado) vira concluido com detalhe "interrompido".

Ciclo de vida do claude na aba (onda 4): `claude_ativo`/`saida` vêm do último
SessionStart/SessionEnd da aba, do marcador de fim que o launcher imprime
quando o `claude` retorna ao PowerShell e do vigia de processos
(co/pty_bridge.py). Um novo SessionStart na mesma aba volta a `claude_ativo`.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import limite, sessions

HOOKS_TURNO = "turno"  # co/clis.HOOKS_TURNO (sem importar co.clis aqui)
ESTADOS = ("trabalhando", "aguardando_subagentes", "concluido", "aguardando_permissao", "ocioso", "erro", "limite", "claude_saiu", "encerrado")
NOTIF_BLOQUEIO = {"permission_prompt", "elicitation_dialog", "agent_needs_input"}
# Estados que pedem ação do usuário (contador na janela, badge do hub).
PRECISA_DE_VOCE = {"aguardando_permissao", "erro"}
# Depois de aprovar uma permissão nada dispara até o Stop; se o transcript mudou
# mais de N s depois do pedido, o Claude voltou a trabalhar.
FOLGA_PERMISSAO_S = 3.0
# SessionEnd que não é saída do claude: /clear e /resume trocam a sessão no mesmo processo.
FIM_SEM_SAIDA = {"clear", "resume"}
MOTIVO_PROCESSO = "processo_encerrado"  # claude.exe sumiu sem SessionEnd (crash, kill, não abriu)
MOTIVO_TERMINAL = "terminal_encerrado"  # o PowerShell da aba morreu
SUBAG_TETO_S = 15 * 60.0  # aguardando_subagentes sem sinal de vida por mais que isso = tarefa de fundo morta
SUBAG_TETO_CONFIRMADO_S = 2 * 3600.0  # idem, com o subagente aberto por hook (sem SubagentStop): calado, não morto
LIMITE_FOLGA_S = 5 * 60.0  # passou da hora da volta há mais que isso e a aba não retomou: precisa de você
ESC_PARADO_S = 20.0  # trabalhando com o transcript parado há mais que isso: confere se foi Esc
CAUDA_BYTES = 8192
MARCA_INTERRUPCAO = "[Request interrupted by user"
# Detalhes que são códigos (o front traduz), não texto do agente.
DET_TASK_NOTIFICATION = "task_notification"
DET_INTERROMPIDO = "interrompido"
DET_SUBAG_SEM_ATIVIDADE = "subagentes_sem_atividade"
DET_LIMITE_VOLTOU = "limite_voltou"
DET_TURNO_CORTADO = "turno_cortado"  # posto pelo servidor na aba reaberta (co/server.py)
# pergunta do agente ao abrir, antes do primeiro hook: lida da tela pelo servidor (co/server.py)
DET_CONFIANCA = "confianca_pasta"
DET_MENU_ABERTURA = "menu_abertura"
DETALHES_ABERTURA = (DET_CONFIANCA, DET_MENU_ABERTURA)
CODIGOS_DETALHE = {DET_TASK_NOTIFICATION, DET_INTERROMPIDO, DET_SUBAG_SEM_ATIVIDADE, DET_LIMITE_VOLTOU, DET_TURNO_CORTADO}


def _res(estado: str, ev: dict[str, Any] | None, detalhe: Any = None, desde: str | None = None) -> dict[str, Any]:
    return {
        "estado": estado,
        "estado_desde": desde or (ev or {}).get("ts"),
        "detalhe": detalhe or None,
        "evento": (ev or {}).get("tipo"),
    }


def _volta(ev: dict[str, Any]) -> float | None:
    """Epoch da volta quando `ev` é um StopFailure de limite com hora legível."""
    p = ev.get("payload") or {}
    if ev.get("tipo") != "StopFailure" or p.get("error") != limite.ERRO:
        return None
    return limite.volta_em(p.get("last_assistant_message"), _ts(ev.get("ts")))


def _limite(eventos: list[dict[str, Any]], i: int, volta: float) -> dict[str, Any]:
    """O estado "limite" do evento `i`. estado_desde = a primeira batida deste mesmo limite na lista: tarefa de
    fundo e /goal insistem durante a espera, e cada nova falha não pode parecer um limite novo."""
    desde = eventos[i].get("ts")
    for ev in eventos[i + 1:]:
        outra = _volta(ev)
        if outra is None:
            continue
        if abs(outra - volta) > 60:
            break
        desde = ev.get("ts")
    res = _res("limite", eventos[i], (eventos[i].get("payload") or {}).get("last_assistant_message"), desde)
    res["limite_volta_em"] = iso(volta)
    return res


def de_eventos(eventos: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Estado pelo evento relevante mais recente (lista em ordem decrescente)."""
    for i, ev in enumerate(eventos):
        tipo, p = ev.get("tipo"), ev.get("payload") or {}
        if tipo == "UserPromptSubmit":
            if p.get("origem") == "task_notification":  # reinvocado por tarefa de fundo que terminou
                return _res("trabalhando", ev, p.get("resumo") or DET_TASK_NOTIFICATION)
            return _res("trabalhando", ev, p.get("prompt"))
        if tipo == "Stop":
            # Só o background_tasks do Stop decide (o do SubagentStop vem defasado e nem entra aqui).
            # Shell de fundo sozinho não segura a aba: um servidor de dev nunca termina.
            bg = [x for x in (p.get("background_tasks") or []) if isinstance(x, dict)]
            sub = sum(1 for x in bg if x.get("type") == "subagent")
            texto = p.get("last_assistant_message") or (DET_INTERROMPIDO if p.get("interrompido") else None)
            res = _res("aguardando_subagentes" if sub else "concluido", ev, texto)
            if bg:
                res["segundo_plano"] = {"subagentes": sub, "shells": len(bg) - sub, "itens": bg}
            return res
        if tipo == "StopFailure":
            volta = _volta(ev)
            if volta is not None:
                return _limite(eventos, i, volta)
            erro = " — ".join(str(x) for x in (p.get("error"), p.get("error_details")) if x)
            return _res("erro", ev, erro or "falha no turno")
        if tipo == "Notification":
            nt = p.get("notification_type")
            if nt in NOTIF_BLOQUEIO:
                return _res("aguardando_permissao", ev, p.get("message"))
            continue  # idle_prompt e outros: não mudam o estado
        if tipo == "SessionStart":
            if p.get("source") == "compact":
                continue
            return _res("ocioso", ev)
        if tipo == "SessionEnd":
            if p.get("reason") in FIM_SEM_SAIDA:
                continue
            return _res("claude_saiu", ev, p.get("reason") or "other")
    return None


def _ciclo(eventos: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Último SessionStart/SessionEnd que conta para o ciclo de vida do claude na aba."""
    for ev in eventos:
        tipo, p = ev.get("tipo"), ev.get("payload") or {}
        if tipo == "SessionStart" and p.get("source") != "compact":
            return ev
        if tipo == "SessionEnd" and p.get("reason") not in FIM_SEM_SAIDA:
            return ev
    return None


def saida_do_claude(eventos: list[dict[str, Any]], claude: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """{motivo, em, codigo, evento} se o claude da aba terminou; None se ele está (ou deve estar) rodando.

    `claude` vem do terminal (co/pty_bridge.py): `sumiu_em` (marcador de fim ou
    vigia de processos), `novo_em` (um claude.exe novo apareceu na aba),
    `presente` e `codigo` (exit code do claude, pelo marcador).
    """
    c = claude or {}
    sumiu, novo, codigo = c.get("sumiu_em"), c.get("novo_em"), c.get("codigo")
    ciclo = _ciclo(eventos)
    if ciclo is not None and ciclo["tipo"] == "SessionEnd":
        fim = _ts(ciclo["ts"]) or 0.0
        if novo is not None and novo > fim + 1:
            # `claude` digitado à mão depois da saída (sem --settings do app: sem hooks)
            if sumiu is not None and sumiu >= novo:
                return {"motivo": MOTIVO_PROCESSO, "em": iso(sumiu), "codigo": codigo, "evento": "processo"}
            return None
        motivo = (ciclo.get("payload") or {}).get("reason") or "other"
        cod = codigo if sumiu is not None and sumiu + 1 >= fim else None
        return {"motivo": motivo, "em": ciclo["ts"], "codigo": cod, "evento": "SessionEnd"}
    if sumiu is not None:
        inicio = _ts(ciclo["ts"]) if ciclo is not None else None
        # SessionStart depois do sumiço (o ts do banco é truncado no segundo): o claude voltou
        if inicio is None or inicio <= sumiu:
            return {"motivo": MOTIVO_PROCESSO, "em": iso(sumiu), "codigo": codigo, "evento": "processo"}
    return None


def _ts(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat(timespec="seconds")


def _textos_mensagem(conteudo: Any) -> list[str]:
    if isinstance(conteudo, str):
        return [conteudo]
    if isinstance(conteudo, list):
        return [b["text"] for b in conteudo
                if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)]
    return []


def cauda_interrompida(caminho: str | os.PathLike | None, nbytes: int = CAUDA_BYTES) -> bool:
    """A última mensagem (user/assistant) do transcript é o "[Request interrupted by user…]" do Esc?"""
    return marca_interrupcao(caminho, nbytes) is not False


def marca_interrupcao(caminho: str | os.PathLike | None, nbytes: int = CAUDA_BYTES) -> float | bool:
    """Como cauda_interrompida, mas devolve o instante (epoch) da linha da marca, pelo campo "timestamp"
    do JSON: False = a cauda não termina no Esc; True = termina, mas a linha não tem timestamp legível.

    O instante da própria marca é o estado_desde estável do "terminou (interrompido)": o mtime do arquivo
    anda com qualquer gravação tardia (título, resumo, metadado) e trocaria o estado_desde, perdendo o visto.

    Lê só os últimos `nbytes` (seek), descarta a 1ª linha (pode vir cortada) e anda para trás pulando
    as linhas que não são mensagem (attachment, last-prompt, api-request…, que o Claude grava depois)."""
    if not caminho:
        return False
    try:
        with open(caminho, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            tamanho = fh.tell()
            inicio = max(0, tamanho - nbytes)
            fh.seek(inicio)
            bloco = fh.read()
    except OSError:
        return False
    linhas = bloco.decode("utf-8", errors="replace").splitlines()
    if inicio > 0 and linhas:
        linhas = linhas[1:]
    for linha in reversed(linhas):
        if not linha.strip():
            continue
        try:
            obj = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") not in ("user", "assistant"):
            continue
        if obj.get("type") != "user":
            return False
        msg = obj.get("message")
        textos = _textos_mensagem(msg.get("content") if isinstance(msg, dict) else None)
        if not any(t.lstrip().startswith(MARCA_INTERRUPCAO) for t in textos):
            return False
        ts = _ts(obj.get("timestamp")) if isinstance(obj.get("timestamp"), str) else None
        return ts if ts is not None else True
    return False


_RESPOSTAS: dict[str, tuple[tuple[int, int], dict[str, Any] | None]] = {}


def _procurar_resposta(bruto: bytes, cortado: bool) -> tuple[bool, dict[str, Any] | None]:
    """(achou a última fala?, {texto, ts} se ela é uma resposta que fechou o turno)."""
    linhas = bruto.decode("utf-8", errors="replace").splitlines()
    for linha in reversed(linhas[1:] if cortado else linhas):
        try:
            obj = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") not in ("user", "assistant") or obj.get("isSidechain") or obj.get("isMeta"):
            continue
        if obj.get("isCompactSummary"):  # compactar não é um pedido: vale o que veio antes
            continue
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        blocos = msg.get("content") if isinstance(msg.get("content"), list) else []
        if obj["type"] == "user":
            # "/model", "/compact" e "!comando" gravam linhas de usuário que não pedem nada: vale a resposta de antes.
            # Só esses: texto colado e comandos de skill também começam com "<", e são pedidos
            inicio = "".join(_textos_mensagem(msg.get("content"))).lstrip()
            if inicio.startswith(("<local-command", "<bash-", "<command-name>")) and not sessions.pedido_por_comando(obj):
                continue
            return True, None
        if msg.get("stop_reason") == "tool_use" or any(isinstance(b, dict) and b.get("type") == "tool_use" for b in blocos):
            return True, None
        partes = _textos_mensagem(msg.get("content"))
        texto = "\n".join(partes).strip()
        if texto:
            return True, {"texto": texto, "ts": obj.get("timestamp"), "partes": partes}
    return False, None


def resposta_final(caminho: str | os.PathLike | None) -> dict[str, Any] | None:
    """{texto, ts, partes} da resposta que fechou o último turno; None se depois dela veio um pedido, ou se o turno não
    acabou. `partes`: os blocos de texto como foram gravados, que é como o Chat os mostra.

    Vale para qualquer conversa, com ou sem evento de fim (segundo plano, turno que acabou com o Cais fechado)."""
    if not caminho:
        return None
    try:
        i = os.stat(caminho)
        marca = (i.st_mtime_ns, i.st_size)
        achado = _RESPOSTAS.get(str(caminho))
        if achado is not None and achado[0] == marca:
            return achado[1]
        r = None
        with open(caminho, "rb") as fh:
            for nbytes in (64 * 1024, 2 * 1024 * 1024, i.st_size):  # depois de compactar há centenas de KB de anexos no fim
                inicio = max(0, i.st_size - nbytes)
                fh.seek(inicio)
                achou, r = _procurar_resposta(fh.read(), inicio > 0)
                if achou or not inicio:
                    break
    except OSError:
        return None
    if len(_RESPOSTAS) > 400:
        _RESPOSTAS.clear()
    _RESPOSTAS[str(caminho)] = (marca, r)
    return r


_RE_LISTA = re.compile(r"^\s*(?:[-*+•]|\d+[.)]|[a-zA-Z][.)])\s+")
# o RE_ITEM de static/distribuir.js, que lê linha a linha: o espaço daqui não pode passar de uma linha para outra, senão milhares
# de linhas vazias seguidas custam segundos
_RE_ITEM = re.compile(r"(?:^|(?<=\r))[^\S\r\n]*(?:[-*+•]|\d{1,9}[.)])[^\S\r\n]+\S", re.M)
_RE_FIM_PERGUNTA = re.compile(r"\?[\s*_`\"'”’)\]]*$")


def pode_ter_lista(texto: str) -> bool:
    """Peneira barata: pelo menos dois itens. Quem diz se é uma lista que se distribui é static/distribuir.js."""
    itens = _RE_ITEM.finditer(texto)
    return next(itens, None) is not None and next(itens, None) is not None


def pergunta_final(texto: str | None, maximo: int = 400) -> str | None:
    """A pergunta com que a resposta terminou: o último parágrafo, se acaba em "?" (ou a pergunta logo antes das opções)."""
    t = re.sub(r"```.*?(?:```|$)", "", texto or "", flags=re.S).strip()
    if not t:
        return None
    linhas = [x for x in t.splitlines() if x.strip()]
    if not _RE_FIM_PERGUNTA.search(linhas[-1]):
        while linhas and _RE_LISTA.match(linhas[-1]):  # "Qual prefere?" seguido das opções em lista
            linhas.pop()
        if not linhas or linhas[-1].lstrip().startswith("#") or not _RE_FIM_PERGUNTA.search(linhas[-1]):
            return None
    alvo = re.sub(r"[*_`]{1,3}", "", _RE_LISTA.sub("", linhas[-1])).strip()
    return alvo if len(alvo) <= maximo else "…" + alvo[-(maximo - 1):].lstrip()


# Quem escreveu não foi a pessoa: bot do OpenBot, outra aba pelo túnel (as duas marcas são do Cais, às vezes dentro da
# moldura de texto colado) ou o aviso de tarefa ao fundo do Claude Code. O front separa os mesmos em pedidoDe (app.js).
_RE_DE_OUTRO = re.compile(r"\s*(?:<pasted_content[^>]*>\s*)?(?:\[OpenBot · |\[(?:Cais · )?(?:túnel|tunnel)\] |<task-notification>)", re.I)
_PERGUNTAS: dict[str, tuple[tuple[int, int], dict[str, Any] | None]] = {}
PERGUNTA_BYTES = 2 * 1024 * 1024  # até onde procurar atrás dos turnos de bots


def de_outro(texto: str | None) -> bool:
    """O pedido veio de um bot, de outra aba ou do próprio Claude Code: não é resposta da pessoa."""
    t = texto or ""
    # colou a mensagem do bot e escreveu embaixo: aí é a pessoa
    return bool(_RE_DE_OUTRO.match(t)) and not t.partition("</pasted_content>")[2].strip()


def _pergunta_atras(linhas: list[str]) -> dict[str, Any] | None:
    """A pergunta mais nova feita depois do último pedido da pessoa. Só conta o fim de cada turno."""
    fim = True  # a próxima fala do agente, andando para trás, é a que fechou um turno
    for linha in reversed(linhas):
        try:
            obj = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") not in ("user", "assistant") or obj.get("isSidechain") or obj.get("isMeta"):
            continue
        if obj.get("isCompactSummary"):
            continue
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        blocos = [b for b in msg.get("content") if isinstance(b, dict)] if isinstance(msg.get("content"), list) else []
        texto = "\n".join(_textos_mensagem(msg.get("content"))).strip()
        if obj["type"] == "user":
            if any(b.get("type") == "tool_result" for b in blocos):
                fim = False
            elif texto.startswith(("<local-command", "<bash-", "<command-name>")) and not sessions.pedido_por_comando(obj):
                continue
            elif not de_outro(texto):
                return None
            else:
                fim = True
        elif msg.get("stop_reason") == "tool_use" or any(b.get("type") == "tool_use" for b in blocos):
            fim = False
        elif texto and fim:
            if pergunta := pergunta_final(texto):
                return {"texto": pergunta, "em": obj.get("timestamp")}
            fim = False
    return None


def pergunta_aberta(caminho: str | os.PathLike | None) -> dict[str, Any] | None:
    """{texto, em} da pergunta que espera a pessoa. Mensagem de bot, do túnel ou aviso de tarefa no meio não dá baixa: só
    um pedido da pessoa dá. None também enquanto o último turno não acabou."""
    fala = resposta_final(caminho)
    if not fala:
        return None
    if texto := pergunta_final(fala["texto"]):
        return {"texto": texto, "em": fala["ts"]}
    try:
        i = os.stat(caminho)
        marca = (i.st_mtime_ns, i.st_size)
        achado = _PERGUNTAS.get(str(caminho))
        if achado is not None and achado[0] == marca:
            return achado[1]
        with open(caminho, "rb") as fh:
            inicio = max(0, i.st_size - PERGUNTA_BYTES)
            fh.seek(inicio)
            linhas = fh.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    r = _pergunta_atras(linhas[1:] if inicio else linhas)
    if len(_PERGUNTAS) > 400:
        _PERGUNTAS.clear()
    _PERGUNTAS[str(caminho)] = (marca, r)
    return r


def turno_aberto(caminho: str | os.PathLike | None, nbytes: int = CAUDA_BYTES) -> bool:
    """A conversa parou no meio de um turno? True se a última fala é um pedido, um resultado de ferramenta ou uma resposta
    que ainda chamava ferramenta. Esc, resposta completa, resumo de compactação e comando local (/model…): False."""
    if not caminho:
        return False
    try:
        with open(caminho, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            inicio = max(0, fh.tell() - nbytes)
            fh.seek(inicio)
            linhas = fh.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return False
    for linha in reversed(linhas[1:] if inicio else linhas):
        try:
            obj = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(obj, dict) or obj.get("type") not in ("user", "assistant") or obj.get("isSidechain") or obj.get("isMeta"):
            continue
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        if obj["type"] == "assistant":
            return msg.get("stop_reason", "") in ("tool_use", None)  # null: bloco gravado antes de a resposta acabar
        textos = _textos_mensagem(msg.get("content"))
        if obj.get("isCompactSummary") or any(t.lstrip().startswith((MARCA_INTERRUPCAO, "<command-", "<local-command")) for t in textos):
            return False
        return True
    return False


def mtime_subagentes(transcript: str | os.PathLike | None, session_id: str | None) -> float | None:
    """Maior mtime de <pasta do transcript>/<session_id>/subagents/*.jsonl (None se não há nenhum)."""
    if not transcript or not session_id:
        return None
    pasta = Path(transcript).parent / session_id / "subagents"
    maior = None
    try:
        with os.scandir(pasta) as it:
            for e in it:
                if e.name.endswith(".jsonl"):
                    try:
                        m = e.stat().st_mtime
                    except OSError:
                        continue
                    maior = m if maior is None or m > maior else maior
    except OSError:
        return None
    return maior


def calcular(
    eventos: list[dict[str, Any]],
    vivo: bool,
    criado_em: float,
    encerrado_em: float | None = None,
    mtime_transcript: float | None = None,
    claude: dict[str, Any] | None = None,
    otimista_desde: float | None = None,
    hooks: str = "completo",
    agora: float | None = None,
    subagentes_mtime: Callable[[], float | None] | None = None,
    interrompido: Callable[[], float | bool] | None = None,
    subagentes_confirmados: Callable[[list[str]], bool] | None = None,
    permissao_respondida: str | None = None,
) -> dict[str, Any]:
    """Estado final da aba de Claude, com `precisa_de_voce`, `claude_ativo` e `saida`.

    `precisa_de_voce` só para aguardando_permissao e erro; concluído, ocioso
    (aba recém-aberta ou parada), claude_saiu e encerrado ficam neutros.
    `otimista_desde`: o front avisou que mandou um prompt (Enter com texto) e
    nenhum hook chegou depois — já validado pelo servidor (co/server.py).
    `hooks="basico"` (CLI sem hooks de turno, co/clis): só o ciclo de vida
    (ocioso / claude_saiu / encerrado); eventos de turno e o otimista não contam.
    `hooks="turno"` (Codex, eventos lidos do PTY): os eventos de turno contam; sem otimista nem transcript.
    Redes de segurança (só leem arquivo quando o estado pede, por isso callables):
    `subagentes_mtime()` = maior mtime dos transcripts de subagentes (SUBAG preso);
    `subagentes_confirmados(ids)` = algum dos ids running do último Stop segue aberto por hook (sem
    SubagentStop): estende o teto para SUBAG_TETO_CONFIRMADO_S (só consultado com ids; Stop sem id de
    subagente fica no teto curto); None = só o teto curto (modo exec);
    `interrompido()` = a cauda do transcript termina no Esc (trabalhando preso): False, True ou o instante
    (epoch) da linha da marca, que vira o estado_desde (sem ele, o mtime do transcript). `agora`: testes.
    `permissao_respondida`: o estado_desde da Notification cujo diálogo já recebeu a tecla que o fecha
    (co/server.py, `term.permissao_respondida`). O diálogo respondido não segura mais o AGUARDA: volta o
    estado de antes dele — "trabalhando" ou, com o pedido vindo de um subagente de fundo, "aguardando_subagentes"
    (V6: aprovado o Bash longo de um subagente, nem o transcript principal nem o do subagente mudam até a
    ferramenta voltar, e o AGUARDA ficava até a task-notification). Diálogos anteriores ao respondido não voltam
    (o mais novo implica que fecharam); antes dele um Stop/StopFailure/SessionStart (o túnel continuou o turno sem
    UserPromptSubmit) vira "trabalhando" desde o pedido, evento "Notification".
    """
    if hooks != "completo":
        if hooks != HOOKS_TURNO:
            eventos = [ev for ev in eventos if ev.get("tipo") in ("SessionStart", "SessionEnd")]
        otimista_desde = None
        mtime_transcript = None
    saida = saida_do_claude(eventos, claude)
    if not vivo:
        res = _res("encerrado", None, desde=iso(encerrado_em or criado_em))
        res["evento"] = "processo"
        saida = saida or {"motivo": MOTIVO_TERMINAL, "em": res["estado_desde"], "codigo": None, "evento": "processo"}
    elif saida is not None:
        res = {"estado": "claude_saiu", "estado_desde": saida["em"], "detalhe": saida["motivo"], "evento": saida["evento"]}
    else:
        res = de_eventos(eventos) or _res("ocioso", None, desde=iso(criado_em))
        if res["estado"] == "aguardando_permissao" and permissao_respondida and res["estado_desde"] == permissao_respondida:
            i = next((n for n, ev in enumerate(eventos) if ev.get("tipo") == "Notification"
                      and (ev.get("payload") or {}).get("notification_type") in NOTIF_BLOQUEIO), None)
            # só o diálogo de permissão (opções 1-9/y/n): numa pergunta (elicitation_dialog, agent_needs_input)
            # o "1"/Enter pode ser texto da resposta, e a pergunta segue aberta
            if i is not None and (eventos[i].get("payload") or {}).get("notification_type") == "permission_prompt":
                # um diálogo mais novo implica que os anteriores fecharam: eles não voltam como AGUARDA
                antes = [ev for ev in eventos[i + 1:] if not (ev.get("tipo") == "Notification" and (
                    ev.get("payload") or {}).get("notification_type") in NOTIF_BLOQUEIO)]
                res = de_eventos(antes)
                if res is None or res["estado"] not in ("trabalhando", "aguardando_subagentes"):
                    # Stop/StopFailure/SessionStart antes do pedido: o turno seguiu sem UserPromptSubmit (o túnel
                    # continuou o Stop) e o pedido prova isso. estado_desde = o pedido (estável entre consultas)
                    res = _res("trabalhando", eventos[i])
        if res["estado"] == "claude_saiu":  # claude novo sem hooks depois do SessionEnd
            novo = (claude or {}).get("novo_em")
            res = _res("ocioso", None, desde=iso(novo) if novo else None)
            res["evento"] = "processo"
        desde = _ts(res["estado_desde"])
        if (
            res["estado"] == "aguardando_permissao"
            and mtime_transcript is not None
            and desde is not None
            and mtime_transcript > desde + FOLGA_PERMISSAO_S
        ):
            res = {"estado": "trabalhando", "estado_desde": iso(mtime_transcript), "detalhe": None, "evento": "transcript"}
            desde = mtime_transcript
        momento = time.time() if agora is None else agora
        if res["estado"] == "limite":
            volta = _ts(res["limite_volta_em"]) or 0.0
            if momento > volta + LIMITE_FOLGA_S:  # estado_desde estável: um aviso só, não um por consulta
                res = {"estado": "erro", "estado_desde": iso(volta + LIMITE_FOLGA_S), "detalhe": DET_LIMITE_VOLTOU,
                       "evento": DET_LIMITE_VOLTOU}
        if res["estado"] == "aguardando_subagentes" and desde is not None:
            sinais = [desde, _ts(eventos[0].get("ts")) if eventos else None, mtime_transcript]
            ultimo = max(x for x in sinais if x is not None)
            # o scandir dos subagentes só quando os sinais baratos já passaram do teto (só ele pode adiar)
            if momento - ultimo > SUBAG_TETO_S and subagentes_mtime is not None:
                sub = subagentes_mtime()
                if sub is not None and sub > ultimo:
                    ultimo = sub
            teto = SUBAG_TETO_S
            if momento - ultimo > teto and subagentes_confirmados is not None:
                itens = (res.get("segundo_plano") or {}).get("itens") or []
                ids = [str(x["id"]) for x in itens if x.get("type") == "subagent" and x.get("id")]
                # sem id no Stop não há o que confirmar: "qualquer linha aberta" contaria uma antiga com o
                # SubagentStop perdido, e o teto encolheria quando a rede a fechasse (estado_desde mudaria)
                if ids and subagentes_confirmados(ids):
                    teto = SUBAG_TETO_CONFIRMADO_S
            if momento - ultimo > teto:
                # estado_desde estável (não "agora"): senão o front veria um "terminou" novo a cada consulta
                itens = (res.get("segundo_plano") or {}).get("itens") or []
                shells = [x for x in itens if x.get("type") != "subagent"]
                res = {"estado": "concluido", "estado_desde": iso(ultimo + teto),
                       "detalhe": DET_SUBAG_SEM_ATIVIDADE, "evento": "subagentes_sem_atividade",
                       "segundo_plano": {"subagentes": 0, "shells": len(shells), "itens": shells} if shells else None}
        if (
            res["estado"] == "trabalhando"
            and res.get("evento") in ("UserPromptSubmit", "transcript", "Notification")
            and mtime_transcript is not None
            and desde is not None
            and mtime_transcript + 2 >= desde  # o ts do banco é truncado no segundo
            and momento - mtime_transcript > ESC_PARADO_S
            and interrompido is not None
            and (marca := interrompido())
        ):
            # o instante da linha da marca, não o mtime: gravação tardia no JSONL não troca o estado_desde
            quando = marca if isinstance(marca, (int, float)) and not isinstance(marca, bool) else mtime_transcript
            res = {"estado": "concluido", "estado_desde": iso(quando), "detalhe": DET_INTERROMPIDO,
                   "evento": "interrompido"}
        elif (
            res["estado"] == "concluido"
            and res.get("evento") == "Stop"
            and mtime_transcript is not None
            and desde is not None
            and mtime_transcript > desde + 2  # o turno andou depois do Stop (o túnel o continuou)
            and momento - mtime_transcript > ESC_PARADO_S
            and interrompido is not None
            and (marca := interrompido())
        ):
            # Esc na continuação do túnel: o Stop devolveu additionalContext e o turno seguiu sem
            # UserPromptSubmit; o Esc não gera Stop. Vale com ou sem o otimista (estado_desde estável).
            quando = marca if isinstance(marca, (int, float)) and not isinstance(marca, bool) else mtime_transcript
            if quando > desde:
                res = {"estado": "concluido", "estado_desde": iso(quando), "detalhe": DET_INTERROMPIDO,
                       "evento": "interrompido"}
        esc_depois = res.get("evento") == "interrompido" and otimista_desde is not None and (
            (_ts(res["estado_desde"]) or 0) + 2 >= otimista_desde)  # ts truncado no segundo
        if otimista_desde is not None and not esc_depois:
            res = {"estado": "trabalhando", "estado_desde": iso(otimista_desde), "detalhe": None, "evento": "otimista"}
    res.setdefault("segundo_plano", None)
    res.setdefault("limite_volta_em", None)
    if res["estado"] not in ("aguardando_subagentes", "concluido"):
        res["segundo_plano"] = None  # vale só enquanto o estado vem daquele Stop
    res["detalhe_codigo"] = res["detalhe"] if res.get("detalhe") in CODIGOS_DETALHE else None
    res["precisa_de_voce"] = res["estado"] in PRECISA_DE_VOCE
    res["claude_ativo"] = saida is None
    res["saida"] = {k: saida[k] for k in ("motivo", "em", "codigo")} if saida else None
    return res
