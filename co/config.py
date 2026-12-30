r"""Nome do produto e onde o app guarda seus dados (fora do git por padrão).

Dados em `%LOCALAPPDATA%\Cais` por padrão, `~/Library/Application Support/Cais` no macOS (override: `CO_DATA_DIR`)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import privado

PACOTE = Path(__file__).resolve().parent
RAIZ = PACOTE.parent
STATIC = RAIZ / "static"

# Marca: o único lugar do código com o nome visível do produto.
NOME_PRODUTO = "Cais"
TAGLINE = "Onde seus agentes de IA atracam."


def pasta_de_dados_do_sistema(plataforma: str | None = None) -> Path:
    """Onde cada sistema guarda dados de aplicativo. LOCALAPPDATA definido vale em qualquer um (é como os testes se isolam)."""
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local)
    plataforma = plataforma or sys.platform
    if plataforma == "darwin":
        return Path.home() / "Library" / "Application Support"
    if plataforma != "win32":
        return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return Path.home() / "AppData" / "Local"


def data_dir() -> Path:
    """%LOCALAPPDATA%\\Cais (macOS: ~/Library/Application Support/Cais), ou CO_DATA_DIR se definido. Fora do Windows, 0700."""
    override = os.environ.get("CO_DATA_DIR")
    if not override:
        return privado.pasta(pasta_de_dados_do_sistema() / NOME_PRODUTO)
    base = Path(override)
    if not base.is_dir():
        return privado.pasta(base)
    return base  # pasta escolhida pela pessoa e que já existia: as permissões são dela; os arquivos do Cais nascem 0600


def db_path() -> Path:
    return data_dir() / "centro.db"


def espelhos_dir() -> Path:
    return privado.pasta(data_dir() / "sessoes")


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
