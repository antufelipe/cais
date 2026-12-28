"""Chaves da API local, uma para cada uso.

- **principal** (`app.state.token`): sorteada a cada partida, abre tudo e existe só na janela do Cais. Não vai para arquivo nem
  para o ambiente das abas: um agente que a tivesse aprovaria o próprio pedido de permissão ou digitaria em outra aba.
- **da aba** (`da_aba`): vai no ambiente da aba e no servidor MCP do túnel. Só abre os hooks e o túnel, e só em nome daquela aba.
- **do foco** (`do_foco`): vai no `instancia.json`. Só traz a janela para a frente (clique no aviso do Windows).

As duas últimas saem da principal por HMAC: nada para guardar, e quem tem uma não chega à principal nem à de outra aba."""

from __future__ import annotations

import base64
import hashlib
import hmac

ROTAS_DA_ABA = frozenset({("POST", "/api/hook"), ("POST", "/api/hook/permissao"), ("POST", "/api/tunel/mensagens"),
                          ("POST", "/api/torre/ponte")})
PREFIXOS_DA_ABA = ("/api/tunel/eu/", "/api/torre/eu/")
ROTA_DO_FOCO = ("POST", "/api/protocolo/focar")


def _derivar(principal: str, uso: str) -> str:
    bruto = hmac.new(principal.encode("utf-8"), uso.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(bruto).decode("ascii").rstrip("=")


def da_aba(principal: str, tid: str) -> str:
    return _derivar(principal, f"aba:{tid}")


def do_foco(principal: str) -> str:
    return _derivar(principal, "foco")


def igual(enviado: str | None, certo: str) -> bool:
    return bool(enviado) and hmac.compare_digest(enviado.encode("utf-8", "surrogateescape"), certo.encode("utf-8"))


def permite(principal: str, enviado: str | None, metodo: str, caminho: str, tid: str | None) -> bool:
    """`tid`: o X-CO-Tid da chamada. A chave de uma aba não serve com o tid de outra, nem sem tid."""
    if igual(enviado, principal):
        return True
    if (metodo, caminho) == ROTA_DO_FOCO:
        return igual(enviado, do_foco(principal))
    if tid and ((metodo, caminho) in ROTAS_DA_ABA or caminho.startswith(PREFIXOS_DA_ABA)):
        return igual(enviado, da_aba(principal, tid))
    return False
