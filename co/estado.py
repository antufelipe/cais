"""Estado vivo de uma aba de Claude a partir dos eventos do hook.

    UserPromptSubmit                         → trabalhando
    Stop                                     → concluido
    Stop com subagente de fundo running      → aguardando_subagentes (background_tasks do Stop)
    Notification permission_prompt,
      elicitation_dialog, agent_needs_input  → aguardando_permissao
    StopFailure                              → erro
    SessionStart (startup/resume/fork/clear) → ocioso (aba recém-aberta)
    SessionEnd (menos reason=clear/resume)   → claude_saiu (o claude terminou; o PowerShell continua)
    claude.exe sumiu sem SessionEnd          → claude_saiu, motivo "processo_encerrado"
    processo da aba morto                    → encerrado (vence tudo)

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

Ciclo de vida do claude na aba (onda 4): `claude_ativo`/`saida` vêm do último
SessionStart/SessionEnd da aba, do marcador de fim que o launcher imprime
quando o `claude` retorna ao PowerShell e do vigia de processos
(co/pty_bridge.py). Um novo SessionStart na mesma aba volta a `claude_ativo`.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

ESTADOS = ("trabalhando", "aguardando_subagentes", "concluido", "aguardando_permissao", "ocioso", "erro", "claude_saiu", "encerrado")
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


def _res(estado: str, ev: dict[str, Any] | None, detalhe: Any = None, desde: str | None = None) -> dict[str, Any]:
    return {
        "estado": estado,
        "estado_desde": desde or (ev or {}).get("ts"),
        "detalhe": detalhe or None,
        "evento": (ev or {}).get("tipo"),
    }


def de_eventos(eventos: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Estado pelo evento relevante mais recente (lista em ordem decrescente)."""
    for ev in eventos:
        tipo, p = ev.get("tipo"), ev.get("payload") or {}
        if tipo == "UserPromptSubmit":
            if p.get("origem") == "task_notification":  # reinvocado por tarefa de fundo que terminou
                return _res("trabalhando", ev, p.get("resumo") or "task_notification")
            return _res("trabalhando", ev, p.get("prompt"))
        if tipo == "Stop":
            # Só o background_tasks do Stop decide (o do SubagentStop vem defasado e nem entra aqui).
            # Shell de fundo sozinho não segura a aba: um servidor de dev nunca termina.
            bg = [x for x in (p.get("background_tasks") or []) if isinstance(x, dict)]
            sub = sum(1 for x in bg if x.get("type") == "subagent")
            res = _res("aguardando_subagentes" if sub else "concluido", ev, p.get("last_assistant_message"))
            if bg:
                res["segundo_plano"] = {"subagentes": sub, "shells": len(bg) - sub, "itens": bg}
            return res
        if tipo == "StopFailure":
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


def calcular(
    eventos: list[dict[str, Any]],
    vivo: bool,
    criado_em: float,
    encerrado_em: float | None = None,
    mtime_transcript: float | None = None,
    claude: dict[str, Any] | None = None,
    otimista_desde: float | None = None,
    hooks: str = "completo",
) -> dict[str, Any]:
    """Estado final da aba de Claude, com `precisa_de_voce`, `claude_ativo` e `saida`.

    `precisa_de_voce` só para aguardando_permissao e erro; concluído, ocioso
    (aba recém-aberta ou parada), claude_saiu e encerrado ficam neutros.
    `otimista_desde`: o front avisou que mandou um prompt (Enter com texto) e
    nenhum hook chegou depois — já validado pelo servidor (co/server.py).
    `hooks="basico"` (CLI sem hooks de turno, co/clis): só o ciclo de vida
    (ocioso / claude_saiu / encerrado); eventos de turno e o otimista não contam.
    """
    if hooks != "completo":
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
        if otimista_desde is not None:
            res = {"estado": "trabalhando", "estado_desde": iso(otimista_desde), "detalhe": None, "evento": "otimista"}
    res.setdefault("segundo_plano", None)
    if res["estado"] not in ("aguardando_subagentes", "concluido"):
        res["segundo_plano"] = None  # vale só enquanto o estado vem daquele Stop
    res["precisa_de_voce"] = res["estado"] in PRECISA_DE_VOCE
    res["claude_ativo"] = saida is None
    res["saida"] = {k: saida[k] for k in ("motivo", "em", "codigo")} if saida else None
    return res
