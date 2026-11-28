"""Registro global do servidor MCP do túnel ("cais") nos CLIs que só leem configuração em disco.

Cursor Agent lê `~/.cursor/mcp.json`; Gemini CLI lê `~/.gemini/settings.json`. Os dois usam
`{"mcpServers": {"<nome>": {"command", "args", ...}}}`. A entrada é genérica (sem env): o
servidor usa o ambiente da aba (CO_TID, CO_HOOK_TOKEN, CO_HOOK_PORTA); com o CLI rodando fora
do Cais ele responde "não está dentro do Cais".

Regras: preserva todas as outras chaves e servidores; JSON inválido = recusa sem tocar no
arquivo; cópia de segurança com data e hora antes de qualquer mudança (só quando muda).
O caminho é sempre passado por quem chama (testes usam pasta temporária).
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from .i18n import M

NOME = "cais"
CHAVE = "mcpServers"


class RegistroInvalido(ValueError):
    """O arquivo existe mas não é um JSON objeto (409: nada foi alterado)."""


def _ler(caminho: Path) -> dict[str, Any] | None:
    """Conteúdo do arquivo; None se não existe. RegistroInvalido se não for um objeto JSON."""
    if not caminho.exists():
        return None
    try:
        texto = caminho.read_text(encoding="utf-8-sig")
        dados = json.loads(texto) if texto.strip() else {}
    except (OSError, ValueError) as exc:
        raise RegistroInvalido(M("tunel.json_invalido", caminho=str(caminho))) from exc
    if not isinstance(dados, dict) or not isinstance(dados.get(CHAVE, {}), dict):
        raise RegistroInvalido(M("tunel.json_invalido", caminho=str(caminho)))
    return dados


def estado(caminho: Path, esperada: dict[str, Any]) -> dict[str, Any]:
    """{caminho, existe, registrado, atualizado, entrada, esperada, invalido}."""
    caminho = Path(caminho)
    try:
        dados = _ler(caminho)
        invalido = False
    except RegistroInvalido:
        dados, invalido = None, True
    entrada = ((dados or {}).get(CHAVE) or {}).get(NOME)
    return {
        "caminho": str(caminho),
        "existe": caminho.exists(),
        "invalido": invalido,
        "registrado": entrada is not None,
        "atualizado": entrada == esperada,
        "entrada": entrada,
        "esperada": esperada,
    }


def _backup(caminho: Path) -> str | None:
    if not caminho.exists():
        return None
    carimbo = datetime.now().strftime("%Y%m%d-%H%M%S")
    destino = caminho.with_name(f"{caminho.name}.bak-{carimbo}")
    n = 1
    while destino.exists():
        n += 1
        destino = caminho.with_name(f"{caminho.name}.bak-{carimbo}-{n}")
    shutil.copy2(caminho, destino)
    return str(destino)


def _gravar(caminho: Path, dados: dict[str, Any]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_name(caminho.name + ".tmp-cais")
    tmp.write_text(json.dumps(dados, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, caminho)


def registrar(caminho: Path, entrada: dict[str, Any]) -> dict[str, Any]:
    """Grava/atualiza mcpServers.cais. Devolve o estado + `backup` (caminho ou None) e `mudou`."""
    caminho = Path(caminho)
    dados = _ler(caminho)
    novo = dict(dados or {})
    servidores = dict(novo.get(CHAVE) or {})
    mudou = servidores.get(NOME) != entrada
    backup = None
    if mudou:
        servidores[NOME] = entrada
        novo[CHAVE] = servidores
        backup = _backup(caminho)
        _gravar(caminho, novo)
    return {**estado(caminho, entrada), "backup": backup, "mudou": mudou}


def remover(caminho: Path, esperada: dict[str, Any]) -> dict[str, Any]:
    """Tira mcpServers.cais (as outras entradas ficam). Sem a entrada, não toca no arquivo."""
    caminho = Path(caminho)
    dados = _ler(caminho)
    servidores = dict((dados or {}).get(CHAVE) or {})
    backup = None
    mudou = NOME in servidores
    if mudou:
        servidores.pop(NOME)
        novo = dict(dados or {})
        novo[CHAVE] = servidores
        backup = _backup(caminho)
        _gravar(caminho, novo)
    return {**estado(caminho, esperada), "backup": backup, "mudou": mudou}
