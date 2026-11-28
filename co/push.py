"""Push de mudanças para o front (SSE em GET /api/eventos/stream).

O payload é pequeno de propósito ({tipo, tid}): o front continua buscando
/api/terminais para saber o estado. O push só diz "algo mudou nesta aba, busque
já" — o polling continua como rede de segurança.

Quem publica roda em qualquer thread (hook em `asyncio.to_thread`, rotas
síncronas, Timers do túnel). Cada assinante é uma fila asyncio limitada,
alimentada por `loop.call_soon_threadsafe` (como `ponte_async` do PTY). Fila
cheia = o assinante ficou para trás: as mensagens novas são descartadas e ele
recebe um único {"tipo": "ressincronizar"} quando voltar a ler.
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any

MAX_FILA = 256
RESSINCRONIZAR = "ressincronizar"


class Assinatura:
    def __init__(self, loop: asyncio.AbstractEventLoop, maximo: int = MAX_FILA) -> None:
        self.loop = loop
        self.fila: asyncio.Queue = asyncio.Queue(maxsize=maximo)
        self.transbordou = False

    def _colocar(self, item: dict[str, Any]) -> None:  # roda no loop do assinante
        try:
            self.fila.put_nowait(item)
        except asyncio.QueueFull:
            self.transbordou = True

    async def proximo(self, timeout: float | None) -> dict[str, Any] | None:
        """O próximo item, ou None se o prazo acabou. Sem tarefa extra: só um wait_for na fila."""
        if self.transbordou and self.fila.empty():
            self.transbordou = False
            return {"tipo": RESSINCRONIZAR}
        try:
            return await asyncio.wait_for(self.fila.get(), timeout)
        except asyncio.TimeoutError:
            return None


class Barramento:
    def __init__(self) -> None:
        self._assinantes: set[Assinatura] = set()
        self._trava = threading.Lock()

    @property
    def assinantes(self) -> int:
        with self._trava:
            return len(self._assinantes)

    def assinar(self, maximo: int = MAX_FILA) -> Assinatura:
        """Chamar de dentro do loop asyncio que vai ler a fila."""
        sub = Assinatura(asyncio.get_running_loop(), maximo)
        with self._trava:
            self._assinantes.add(sub)
        return sub

    def cancelar(self, sub: Assinatura) -> None:
        with self._trava:
            self._assinantes.discard(sub)

    def publicar(self, tipo: str, tid: str | None = None, **extra: Any) -> int:
        """Entrega {tipo, tid, ...} a cada assinante. Nunca levanta; devolve quantos receberam."""
        item = {"tipo": tipo, "tid": tid, **{k: v for k, v in extra.items() if v is not None}}
        with self._trava:
            subs = list(self._assinantes)
        n = 0
        for sub in subs:
            try:
                sub.loop.call_soon_threadsafe(sub._colocar, item)
                n += 1
            except RuntimeError:  # loop fechado: assinante morto
                self.cancelar(sub)
        return n


def formatar(item: dict[str, Any]) -> str:
    """Uma mensagem SSE (`data:` com JSON numa linha só)."""
    return f"data: {json.dumps(item, ensure_ascii=False, separators=(',', ':'))}\n\n"
