"""Perfil do Claude Code (nível completo). Comportamento idêntico ao launcher da v1."""

from __future__ import annotations

from pathlib import Path

from .. import processos
from .base import Capacidades, PerfilCLI

CAPS_CLAUDE = Capacidades(
    id_controlavel=True,
    retomar=True,
    bifurcar=True,
    hooks="completo",
    ler_conversa=True,
    bifurcar_em_turno=True,
    busca=True,
    titulo_remoto=True,
)


def linha_claude(
    modo: str, session_id: str | None, nome: str | None, settings: Path, prompt: str | None = None,
    workspace: dict | None = None, tunel: dict | None = None, anexar: str | None = None,
) -> str:
    """A chamada do claude digitada no PowerShell da aba (extraída sem mudança do launcher).

    `workspace` (co/workspaces.contexto_lancamento): --add-dir, --plugin-dir e --append-system-prompt
    antes do --settings — o --add-dir é variádico e engoliria o prompt posicional do fim.

    `tunel` (co/launcher.contexto_tunel): --mcp-config (também variádico, antes do --settings) e
    a menção curta ao túnel, somada ao mapa do workspace num único --append-system-prompt."""
    from .. import launcher  # import tardio: o launcher importa este pacote

    ps_quote = launcher.ps_quote
    partes = [*launcher.op_chamada(), ps_quote(launcher.claude_bin())]
    if modo == "resume" and anexar:  # a conversa roda em segundo plano: a aba só a mostra (co/segundo_plano.py)
        return " ".join([*partes, "attach", ps_quote(anexar)])
    if modo == "novo":
        partes += ["--session-id", ps_quote(session_id or ""), "-n", ps_quote(nome or "")]
    elif modo == "resume":
        partes += ["--resume", ps_quote(session_id or "")]
    elif modo == "fork":
        partes += ["--resume", ps_quote(session_id or ""), "--fork-session"]
    toolkit = launcher.pasta_toolkit()
    if toolkit:
        partes += ["--plugin-dir", ps_quote(str(toolkit))]  # skills do app
    sistema: list[str] = []
    if workspace:
        for pasta in workspace.get("add_dirs") or []:
            partes += ["--add-dir", ps_quote(pasta)]
        for plugin in workspace.get("plugin_dirs") or []:
            partes += ["--plugin-dir", ps_quote(plugin)]
        sistema.append(workspace.get("prompt_sistema") or "")
    if tunel:
        partes += ["--mcp-config", ps_quote(str(tunel["mcp_config"]))]
        sistema.append(tunel.get("prompt") or "")
    mapa = launcher.prompt_seguro(" ".join(x for x in sistema if x))
    if mapa:
        partes += ["--append-system-prompt", ps_quote(mapa)]
    partes += ["--settings", ps_quote(str(settings))]
    if prompt and modo == "novo":
        partes.append(ps_quote(launcher.prompt_seguro(prompt)))  # `claude [options] [prompt]`: sessão interativa
    return " ".join(partes)


class Claude(PerfilCLI):
    id = "claude"
    nome = "Claude Code"
    caps = CAPS_CLAUDE

    @property
    def comando(self) -> str:
        from .. import launcher

        return launcher.claude_bin()

    def partes(self) -> list[str]:
        return [self.comando]  # CO_CLAUDE_BIN é um caminho, não uma linha com argumentos

    def aceita_prompt(self) -> bool:
        return True

    def suporta_tunel(self) -> bool:
        return True

    def nomes_processo(self) -> set[str] | None:
        return processos.nomes_do_claude(self.comando)

    def linha(self, modo, session_id, nome, settings, prompt=None, workspace=None, tunel=None, anexar=None) -> str:
        return linha_claude(modo, session_id, nome, settings, prompt, workspace=workspace, tunel=tunel, anexar=anexar)
