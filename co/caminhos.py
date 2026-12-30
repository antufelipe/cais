"""Comparar caminhos do jeito que o disco do sistema compara.

Windows: sem diferenciar maiúsculas nem barras (`os.path.normcase`, como sempre foi). macOS: o disco também ignora maiúsculas, e ainda a
forma do acento (o Finder pode entregar "ã" como "a" + til); o `normcase` de lá não faz nada, e a mesma pasta viraria dois Projetos.
Linux: diferencia, nada muda. Serve só para comparar: o resultado não é um caminho para abrir."""

from __future__ import annotations

import os
import sys
import unicodedata


def chave(caminho: str, plataforma: str | None = None) -> str:
    caminho = os.path.normcase(caminho)
    if (plataforma or sys.platform) == "darwin":
        return unicodedata.normalize("NFC", caminho).casefold()
    return caminho


def chaves_da_pasta(pasta: str) -> list[str]:
    """As chaves que valem para uma pasta do Cais. Fora do Windows são duas quando ela passa por um link (no macOS, /tmp e /var já são):
    a pessoa escolhe o link, e o agente informa a pasta de verdade. No Windows ele a informa como a recebeu, e fica só uma."""
    chaves = [chave(pasta)]
    if os.name != "nt" and os.path.isabs(pasta):
        real = chave(os.path.realpath(pasta))
        if real != chaves[0]:
            chaves.append(real)
    return chaves


def raiz_de(alvo: str, chaves: list[str]) -> str | None:
    """Qual das chaves de uma pasta contém `alvo` (já em chave), a mais longa; None se ele está fora."""
    achadas = [c for c in chaves if alvo == c or alvo.startswith(c.rstrip("\\/") + os.sep)]
    return max(achadas, key=len, default=None)
