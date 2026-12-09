"""Nome do produto e onde o app guarda seus dados (fora do git por padrão).

Dados em `%LOCALAPPDATA%\Cais` por padrão (override: `CO_DATA_DIR`)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

PACOTE = Path(__file__).resolve().parent
RAIZ = PACOTE.parent
STATIC = RAIZ / "static"

# Marca: o único lugar do código com o nome visível do produto.
NOME_PRODUTO = "Cais"
TAGLINE = "Onde seus agentes de IA atracam."


def data_dir() -> Path:
    """%LOCALAPPDATA%\\Cais, ou CO_DATA_DIR se definido."""
    override = os.environ.get("CO_DATA_DIR")
    if override:
        base = Path(override)
    elif sys.platform == "darwin" and not os.environ.get("LOCALAPPDATA"):
        base = Path.home() / "Library" / "Application Support" / NOME_PRODUTO
    else:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        base = Path(local) / NOME_PRODUTO
    base.mkdir(parents=True, exist_ok=True)
    return base


def db_path() -> Path:
    return data_dir() / "centro.db"


def espelhos_dir() -> Path:
    d = data_dir() / "sessoes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def hook_settings_path() -> Path:
    return data_dir() / "hook-settings.json"


def hook_log_path() -> Path:
    return data_dir() / "hook.log"


def claude_projects_dir() -> Path:
    """Onde o Claude Code grava e lê os transcripts.

    Ordem: CO_CLAUDE_PROJECTS (só para testes: o Claude real não lê dali, então
    retomar e bifurcar de verdade quebram) > CLAUDE_CONFIG_DIR/projects (a mesma
    variável que o Claude respeita; os terminais herdam o ambiente do app) >
    ~/.claude/projects.
    """
    override = os.environ.get("CO_CLAUDE_PROJECTS")
    if override:
        return Path(override)
    config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
    if config_dir and config_dir.strip():
        return Path(os.path.expanduser(config_dir.strip())) / "projects"
    return Path.home() / ".claude" / "projects"
