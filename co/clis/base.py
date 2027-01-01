"""Perfil de CLI: o que o app precisa saber de cada agente de IA de terminal.

Dois níveis nesta rodada:
- completo: Claude Code (hooks, retomar, duplicar, leitor de conversa, busca, título);
- básico: qualquer outro CLI. Abre na pasta do projeto, fica numa aba e o ciclo de
  vida (ativo → encerrado) vem do marcador de fim do launcher e do vigia de processos.
"""

from __future__ import annotations

import shlex
import shutil
import sys
from dataclasses import asdict, dataclass
from typing import Any

from .. import processos

MODOS_TODOS = ("novo", "resume", "fork", "shell")
MODOS_BASICOS = ("novo", "shell")


@dataclass(frozen=True)
class Capacidades:
    id_controlavel: bool = False  # ID da conversa conhecido antes do spawn
    retomar: bool = False
    bifurcar: bool = False  # "Duplicar" na interface
    hooks: str = "basico"  # "completo" | "turno" (ATIVO/AGUARDA/PRONTO sem hooks: co/sinais_pty.py) | "basico"
    ler_conversa: bool = False
    bifurcar_em_turno: bool = False
    busca: bool = False
    titulo_remoto: bool = False  # sessionTitle de volta ao CLI
    # várias linhas coladas ficam na caixa do agente sem enviar. Só True onde foi visto funcionando (docs/agents.md)
    colar_sem_enviar: bool = False

    def como_dict(self) -> dict[str, Any]:
        return asdict(self)


CAPS_BASICO = Capacidades()
HOOKS_TURNO = "turno"
CAPS_TURNO = Capacidades(hooks=HOOKS_TURNO)
CAPS_CODEX = Capacidades(hooks=HOOKS_TURNO, colar_sem_enviar=sys.platform == "win32")  # no Mac ainda não foi visto


def dividir_comando(comando: str) -> list[str]:
    """Separa "exe arg 'outro arg'" em partes (aspas simples ou duplas agrupam)."""
    texto = (comando or "").strip()
    if not texto:
        return []
    try:
        partes = shlex.split(texto, posix=False)
    except ValueError:
        partes = texto.split()
    saida = []
    for p in partes:
        if len(p) >= 2 and p[0] == p[-1] and p[0] in "'\"":
            p = p[1:-1]
        saida.append(p)
    return saida


class PerfilCLI:
    """Base dos perfis. Subclasses definem `linha` (e, se quiserem, os demais ganchos)."""

    id: str = ""
    nome: str = ""
    caps: Capacidades = CAPS_BASICO
    personalizado: bool = False

    @property
    def comando(self) -> str:
        return ""

    def partes(self) -> list[str]:
        return dividir_comando(self.comando)

    def executavel(self) -> str:
        partes = self.partes()
        return partes[0] if partes else ""

    def disponivel(self) -> bool:
        exe = self.executavel()
        return bool(exe) and shutil.which(exe) is not None

    def modos(self) -> tuple[str, ...]:
        modos = ["novo"]
        if self.caps.retomar:
            modos.append("resume")
        if self.caps.bifurcar:
            modos.append("fork")
        modos.append("shell")
        return tuple(m for m in MODOS_TODOS if m in modos)

    def aceita_prompt(self) -> bool:
        return False

    def fonte_sinais(self) -> str | None:
        """Estado de turno lido da saída do PTY (co/sinais_pty.py); None = não lê."""
        return None

    def suporta_tunel(self) -> bool:
        """O launcher injeta o servidor MCP do túnel na linha deste CLI (co/tunel_mcp.py)."""
        return False

    def nomes_processo(self) -> set[str] | None:
        """Nomes de executável que contam como "o CLI rodando"; None desliga o vigia."""
        exe = self.executavel()
        return processos.nomes_de_executavel(exe) if exe else None

    def linha(
        self,
        modo: str,
        session_id: str | None,
        nome: str | None,
        settings: Any,
        prompt: str | None = None,
    ) -> str:
        raise NotImplementedError

    def como_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "nome": self.nome,
            "comando": self.comando,
            "disponivel": self.disponivel(),
            "personalizado": self.personalizado,
            "modos": list(self.modos()),
            "caps": self.caps.como_dict(),
        }
