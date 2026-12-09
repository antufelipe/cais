"""Perfil genérico (nível básico): qualquer CLI de IA aberto numa aba.

Só os modos "novo" e "shell": sem ID de conversa conhecido, não há retomar nem duplicar.
O estado da aba vem só do ciclo de vida (marcador de fim + vigia de processos).
"""

from __future__ import annotations

from .base import CAPS_BASICO, Capacidades, PerfilCLI, dividir_comando
from .. import processos
from ..i18n import M


class Generico(PerfilCLI):
    def __init__(
        self,
        id: str,
        nome: str,
        comando: str,
        processos: str | None = "",
        prompt_posicional: bool = False,
        personalizado: bool = False,
        caps: Capacidades = CAPS_BASICO,
        flags_workspace: bool = False,
        tunel_codex: bool = False,
        sinais_codex: bool = False,
    ) -> None:
        self.id = id
        self.nome = nome or id
        self._comando = (comando or "").strip()
        self._processos = processos  # "" = deduzir do executável; None = vigia desligado
        self.prompt_posicional = prompt_posicional
        self.personalizado = personalizado
        self.caps = caps
        # Workspace: `--cd <principal> --add-dir <demais>` (Codex). Os outros só abrem no cwd.
        self.flags_workspace = flags_workspace
        # Túnel: `-c mcp_servers.cais.*` na linha (Codex). Cursor/Gemini: registro global.
        self.tunel_codex = tunel_codex
        # Estado de turno: `-c tui.notification*` (OSC 9) na linha e o título lido do PTY (co/sinais_pty.py).
        self.sinais_codex = sinais_codex

    @property
    def comando(self) -> str:
        return self._comando

    def aceita_prompt(self) -> bool:
        return self.prompt_posicional

    def suporta_tunel(self) -> bool:
        return self.tunel_codex

    def fonte_sinais(self) -> str | None:
        return "codex" if self.sinais_codex else None

    def nomes_processo(self) -> set[str] | None:
        if self._processos is None:
            return None
        if self._processos.strip():
            return processos.normalizar_nomes(self._processos)
        return super().nomes_processo()

    def linha(self, modo, session_id=None, nome=None, settings=None, prompt=None, workspace=None, tunel=None) -> str:
        from .. import launcher  # import tardio: o launcher importa este pacote

        if modo != "novo":
            raise ValueError(M("clis.so_novo", agente=self.nome))
        partes = dividir_comando(self._comando)
        if not partes:
            raise ValueError(M("clis.comando_vazio", agente=self.nome))
        saida = launcher.op_chamada() + [launcher.ps_quote(p) for p in partes]
        if workspace and self.flags_workspace:
            saida += ["--cd", launcher.ps_quote(workspace["cwd"])]
            for pasta in workspace.get("add_dirs") or []:
                saida += ["--add-dir", launcher.ps_quote(pasta)]
        if self.sinais_codex:
            saida += [launcher.ps_quote(x) for x in launcher.flags_codex_sinais()]
        if tunel and self.tunel_codex:
            saida += [launcher.ps_quote(x) for x in launcher.flags_codex_tunel(tunel)]
        if prompt:
            if not self.prompt_posicional:
                raise ValueError(M("launcher.sem_prompt", agente=self.nome))
            saida.append(launcher.ps_quote(launcher.prompt_seguro(prompt)))
        return " ".join(saida)
