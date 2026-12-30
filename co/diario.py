"""Diário das abas: quando cada processo de terminal abriu e fechou, em `terminais.log` na pasta de dados.

Serve a quem precisa ligar um alerta de antivírus (hora e PID) à aba do Cais que o causou. Só hora, PIDs, tipo e duração:
nada de comando, projeto, título ou conversa. Ver docs/security-software.md."""

from __future__ import annotations

import os
import threading
from datetime import datetime

from . import config, privado

ARQUIVO = "terminais.log"
MAX_BYTES = 256 * 1024
_trava = threading.Lock()


def anotar(evento: str, tid: str, pid: int | None, **campos: object) -> None:
    """Uma linha. Nunca levanta: é acessório."""
    try:
        linha = " ".join([datetime.now().astimezone().isoformat(timespec="seconds"), evento, f"tab={tid}", f"pid={pid or '?'}",
                          f"cais={os.getpid()}", *(f"{k}={v}" for k, v in campos.items())])
        arq = config.data_dir() / ARQUIVO
        with _trava:
            if arq.is_file() and arq.stat().st_size > MAX_BYTES:
                os.replace(arq, arq.with_suffix(".log.1"))
            with open(arq, "a", encoding="utf-8", opener=privado.abridor) as f:
                f.write(linha + "\n")
    except Exception:  # noqa: BLE001
        pass
