"""Registro dos perfis de CLI de IA que o app sabe abrir numa aba.

Predefinidos: claude (completo), codex, cursor-agent e gemini (básicos). Os
personalizados vêm do banco (tabela clis_personalizados) e são passados por quem
chama — uma lista de dicts {id, nome, comando, processos} ou o próprio Store
(qualquer objeto com `clis_personalizados()`). O id de perfil de um personalizado
é "personalizado-<id da linha>".
"""

from __future__ import annotations

from typing import Any, Iterable

from .base import CAPS_BASICO, CAPS_CODEX, CAPS_TURNO, HOOKS_TURNO, MODOS_BASICOS, MODOS_TODOS, Capacidades, PerfilCLI, dividir_comando
from .claude import CAPS_CLAUDE, Claude, linha_claude
from .generico import Generico
from ..i18n import M

PADRAO = "claude"
PREFIXO_PERSONALIZADO = "personalizado-"


class CLIDesconhecido(ValueError):
    """Id de perfil que não existe (nem predefinido nem personalizado no banco)."""

    def __init__(self, cli: str) -> None:
        super().__init__(M("clis.desconhecido", cli=cli))
        self.cli = cli

PREDEFINIDOS: dict[str, PerfilCLI] = {
    "claude": Claude(),
    # --no-alt-screen: com a tela alternativa o replay da aba ao reconectar fica em branco.
    # O `codex` do PATH é um shim npm que chama o codex.exe nativo (o vigia acha o neto).
    # Estado de turno: título (OSC 0) e notificações do TUI (OSC 9) lidos do PTY (co/sinais_pty.py).
    "codex": Generico(
        "codex", "Codex CLI", "codex --no-alt-screen", processos="codex.exe", prompt_posicional=True,
        flags_workspace=True, tunel_codex=True, caps=CAPS_CODEX, sinais_codex=True,
    ),
    # cursor-agent e gemini rodam sobre node: sem nome de processo distinguível, vigia desligado.
    "cursor-agent": Generico("cursor-agent", "Cursor Agent", "cursor-agent", processos=None, prompt_posicional=True),
    "gemini": Generico("gemini", "Gemini CLI", "gemini", processos=None),
}


def id_personalizado(linha_id: Any) -> str:
    return f"{PREFIXO_PERSONALIZADO}{linha_id}"


def perfil_personalizado(cfg: dict[str, Any] | str, id: str | None = None) -> Generico:
    """Perfil a partir de uma linha de clis_personalizados (ou só do comando)."""
    if isinstance(cfg, str):
        cfg = {"comando": cfg}
    comando = str(cfg.get("comando") or "").strip()
    if not comando:
        raise ValueError(M("clis.comando_personalizado_vazio"))
    pid = id or (id_personalizado(cfg["id"]) if cfg.get("id") is not None else "personalizado")
    nome = str(cfg.get("nome") or "").strip() or (dividir_comando(comando) or [comando])[0]
    return Generico(pid, nome, comando, processos=str(cfg.get("processos") or ""), personalizado=True)


def _linhas(personalizados: Any) -> list[dict[str, Any]]:
    if personalizados is None:
        return []
    if hasattr(personalizados, "clis_personalizados"):
        personalizados = personalizados.clis_personalizados()
    return [dict(p) for p in (personalizados or [])]


def perfis(personalizados: Iterable[dict] | Any = None) -> list[PerfilCLI]:
    saida = list(PREDEFINIDOS.values())
    for cfg in _linhas(personalizados):
        try:
            saida.append(perfil_personalizado(cfg))
        except (ValueError, KeyError):
            continue  # linha quebrada no banco não derruba a lista
    return saida


def obter(id: str | None = None, personalizados: Iterable[dict] | Any = None) -> PerfilCLI:
    """Perfil pelo id. ValueError (vira 400 no servidor) se não existir."""
    cid = (id or PADRAO).strip()
    if cid in PREDEFINIDOS:
        return PREDEFINIDOS[cid]
    if cid.startswith(PREFIXO_PERSONALIZADO):
        for cfg in _linhas(personalizados):
            if id_personalizado(cfg.get("id")) == cid:
                return perfil_personalizado(cfg)
    raise CLIDesconhecido(cid)


def listar(personalizados: Iterable[dict] | Any = None) -> list[dict[str, Any]]:
    """[{id, nome, comando, disponivel, personalizado, modos, caps}] — para GET /api/clis."""
    return [p.como_dict() for p in perfis(personalizados)]


__all__ = [
    "CAPS_BASICO",
    "CAPS_TURNO",
    "CAPS_CODEX",
    "HOOKS_TURNO",
    "CAPS_CLAUDE",
    "CLIDesconhecido",
    "MODOS_BASICOS",
    "MODOS_TODOS",
    "PADRAO",
    "PREDEFINIDOS",
    "Capacidades",
    "Claude",
    "Generico",
    "PerfilCLI",
    "id_personalizado",
    "linha_claude",
    "listar",
    "obter",
    "perfil_personalizado",
    "perfis",
]
