"""A versão do Windows sem consulta WMI.

Do Python 3.12 em diante, `platform.uname()`, `machine()` e `win32_ver()` perguntam a versão e o processador ao WMI
(`Win32_OperatingSystem`, `Win32_Processor`). O Cais não usa nada disso, mas o pywebview chama `platform.machine()`
ao abrir a janela, e a consulta aparecia em toda partida. O que ela responde já está no próprio processo.
"""

from __future__ import annotations

import sys


def sem_wmi() -> bool:
    """Faz o módulo `platform` deste processo usar `sys.getwindowsversion()` e as variáveis de ambiente. Devolve se mudou algo.

    As duas trocas andam juntas: só desligar o WMI faz o `platform` abrir um `cmd /c ver`. Os nomes são internos do Python;
    se um deles não existir, nada muda e o app abre igual."""
    if sys.platform != "win32":
        return False
    try:
        import platform

        if not (hasattr(platform, "_wmi") and callable(getattr(platform, "_syscmd_ver", None))):
            return False
        versao = "{}.{}.{}".format(*sys.getwindowsversion()[:3])

        def ver(system: str = "", release: str = "", version: str = "", *_a: object, **_k: object) -> tuple[str, str, str]:
            return system, release, versao

        platform._syscmd_ver = ver  # type: ignore[attr-defined]
        platform._wmi = None  # type: ignore[attr-defined]
        return True
    except Exception:  # noqa: BLE001 — é só para abrir sem consulta: nunca impede a partida
        return False
