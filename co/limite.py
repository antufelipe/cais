"""Limite de uso do Claude: quando ele volta, lido da frase que o próprio CLI escreve.

O StopFailure de limite traz `error: "rate_limit"` e a frase em `last_assistant_message`:

    You've hit your session limit · resets 6:10pm (America/Sao_Paulo)
    You've hit your weekly limit · resets Oct 11, 10pm (America/Sao_Paulo)

A hora é a do relógio local da máquina (o CLI usa o fuso dela), então nada aqui depende da base de fusos.
Sem hora legível devolve None: quem chama trata como erro comum, em vez de prometer uma volta que não sabe.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

ERRO = "rate_limit"
FOLGA_PASSADO = timedelta(minutes=5)   # a frase pode sair segundos depois da hora que ela mesma anuncia
MESES = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

_RESET = re.compile(
    r"resets?\s+(?:at\s+|on\s+)?"
    r"(?:(?P<mes>jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(?P<dia>\d{1,2})(?:,|\s+at)?\s+)?"
    r"(?P<hora>\d{1,2})(?::(?P<min>\d{2}))?\s*(?P<ampm>am|pm)?\b",
    re.I,
)


def volta_em(texto: str | None, quando: float | None) -> float | None:
    """Instante (epoch) em que o limite volta, a partir da frase e da hora em que ela saiu. None = não dá para saber."""
    if not texto or quando is None:
        return None
    m = _RESET.search(str(texto))
    if m is None:
        return None
    hora, minuto = int(m["hora"]), int(m["min"] or 0)
    ampm = (m["ampm"] or "").lower()
    if ampm:
        if not 1 <= hora <= 12:
            return None
        hora = hora % 12 + (12 if ampm == "pm" else 0)
    elif m["min"] is None:
        return None  # "resets 5" sozinho não é hora
    if hora > 23 or minuto > 59:
        return None
    base = datetime.fromtimestamp(quando)
    try:
        if m["mes"]:
            alvo = base.replace(month=MESES.index(m["mes"].lower()) + 1, day=int(m["dia"]),
                                hour=hora, minute=minuto, second=0, microsecond=0)
            if alvo < base - timedelta(days=1):  # "Jan 2" dito em dezembro
                alvo = alvo.replace(year=alvo.year + 1)
        else:
            alvo = base.replace(hour=hora, minute=minuto, second=0, microsecond=0)
            if alvo < base - FOLGA_PASSADO:
                alvo += timedelta(days=1)
    except ValueError:  # 31 de um mês de 30, 29/2 fora de ano bissexto
        return None
    return alvo.timestamp()
