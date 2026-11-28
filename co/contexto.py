"""Continuar em nova sessão: Markdown condensado das conversas de um Tópico.

Só prompts do usuário e texto das respostas (sem ferramentas), sessões mais
recentes primeiro, dentro de ~60 KB. O orçamento é repartido entre as conversas
(water-filling): sessão curta entra inteira e a sobra vai para as longas, que
perdem as mensagens mais antigas. Assim nenhuma conversa do Tópico some.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config, sessions
from .i18n import PADRAO, t

LIMITE_BYTES = 60_000
MAX_USUARIO = 2_000
MAX_ASSISTENTE = 4_000


def _b(texto: str) -> int:
    return len(texto.encode("utf-8"))


def _cortar(texto: str, limite: int) -> str:
    texto = texto.strip()
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"


def _quando(ts: str | None) -> str:
    return (ts or "")[:16].replace("T", " ")


def _mensagem(m: dict[str, Any], idioma: str = PADRAO) -> str:
    if m["papel"] == "user":
        quem, limite = t("ctx.usuario", idioma), MAX_USUARIO
    else:
        quem, limite = t("ctx.agente", idioma), MAX_ASSISTENTE
    corpo = "\n".join("> " + linha if linha else ">" for linha in _cortar(m["texto"], limite).splitlines())
    return f"**{quem}** · {_quando(m['ts'])}\n\n{corpo}\n\n"


def _teto(tamanhos: list[int], orcamento: int) -> float:
    """Maior teto por sessão tal que a soma de min(tamanho, teto) caiba no orçamento."""
    restante, n = max(orcamento, 0), len(tamanhos)
    for i, t in enumerate(sorted(tamanhos)):
        cota = restante / (n - i)
        if t > cota:
            return cota
        restante -= t
    return float("inf")


def gerar(
    grupo: dict[str, Any],
    hub: dict[str, Any],
    itens: list[tuple[dict[str, Any], Path, str | None]],
    instrucao: str | None = None,
    limite: int = LIMITE_BYTES,
    idioma: str = PADRAO,
) -> tuple[str, dict[str, int]]:
    """Markdown e estatísticas. `itens` = (sessão, transcript, título), mais recentes primeiro.

    `idioma`: o da requisição (co/i18n.py); só a moldura muda, o texto das conversas vai como está.
    """
    cab = [
        t("ctx.titulo", idioma, nome=grupo["nome"]),
        "",
        t("ctx.gerado", idioma, projeto=hub["nome"], quando=datetime.now().strftime("%Y-%m-%d %H:%M"),
          produto=config.NOME_PRODUTO),
        "",
        t("ctx.intro", idioma),
        "",
    ]
    if instrucao and instrucao.strip():
        cab += [t("ctx.instrucao", idioma), "", instrucao.strip(), ""]
    cabecalho = "\n".join(cab) + "\n"

    sessoes = []
    for s, caminho, titulo in itens:
        msgs = [_mensagem(m, idioma) for m in sessions.iterar_mensagens(caminho) if m["papel"]]
        if not msgs:
            continue
        topo = (
            f"## {titulo or s['session_id'][:8]}\n\n"
            + t("ctx.conversa", idioma, session_id=s["session_id"], inicio=_quando(s.get("iniciada_em")),
                fim=_quando(s.get("ultimo_evento_em")), n=len(msgs))
            + "\n\n"
        )
        sessoes.append((topo, msgs))

    orcamento = limite - _b(cabecalho) - sum(_b(tp) + 80 for tp, _ in sessoes)
    teto = _teto([sum(_b(x) for x in msgs) for _, msgs in sessoes], orcamento)
    partes, n_msgs = [cabecalho], 0
    for topo, msgs in sessoes:
        escolhidas, usado = [], 0
        for m in reversed(msgs):
            if usado + _b(m) > teto:
                break
            escolhidas.append(m)
            usado += _b(m)
        escolhidas.reverse()
        partes.append(topo)
        if len(escolhidas) < len(msgs):
            partes.append(t("ctx.omitidas", idioma, n=len(msgs) - len(escolhidas)) + "\n\n")
        partes += escolhidas
        n_msgs += len(escolhidas)
    texto = "".join(partes)
    return texto, {"n_sessoes": len(sessoes), "n_mensagens": n_msgs, "bytes": _b(texto)}


def salvar(grupo: dict[str, Any], texto: str) -> Path:
    pasta = config.data_dir() / "contexto"
    pasta.mkdir(parents=True, exist_ok=True)
    nome = re.sub(r"[^A-Za-z0-9._-]+", "_", grupo["nome"]).strip("_")[:60] or f"grupo{grupo['id']}"
    destino = pasta / f"{nome}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
    destino.write_text(texto, encoding="utf-8")
    return destino


def prompt_inicial(caminho: Path, grupo: dict[str, Any], idioma: str = PADRAO) -> str:
    """Frase fixa + caminho (o launcher ainda passa por launcher.prompt_seguro)."""
    nome = " ".join(str(grupo["nome"]).replace('"', "'").split())
    return t("ctx.prompt", idioma, caminho=caminho, nome=nome)
