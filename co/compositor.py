"""Compositor: a caixa de mensagem embaixo do terminal.

Duas peças de servidor:
- `listar_arquivos`: os arquivos da pasta da aba para o autocompletar de `@arquivo` (git ls-files quando é
  repositório, senão uma varredura curta que pula pastas pesadas), com cache curto por pasta.
- `normalizar_prefs`: snippets, histórico e opções do compositor, guardados nas preferências (a janela nativa
  roda em modo privado: o localStorage não sobrevive a reabrir o app).
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any

from . import caminhos, git_leitura

MAX_ARQUIVOS = 20000  # por pasta (lista em memória)
MAX_RESULTADOS = 40
CACHE_S = 20.0
PULAR = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    "dist", "build", ".next", ".nuxt", "target", "bin", "obj", ".idea", ".vs", ".gradle", "coverage", ".cache",
}

_cache: dict[str, tuple[float, list[str]]] = {}
_trava = threading.Lock()


def _varrer(pasta: str) -> list[str]:
    saida: list[str] = []
    for raiz, dirs, arquivos in os.walk(pasta):
        dirs[:] = sorted(d for d in dirs if d not in PULAR and not d.startswith("."))
        rel = os.path.relpath(raiz, pasta)
        for nome in sorted(arquivos):
            saida.append(nome if rel == "." else os.path.join(rel, nome).replace("\\", "/"))
            if len(saida) >= MAX_ARQUIVOS:
                return saida
    return saida


def _do_git(pasta: str) -> list[str] | None:
    try:
        bruto, _ = git_leitura.rodar(pasta, ["ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                     limite=8 * 1024 * 1024)
    except git_leitura.ErroGit:
        return None
    nomes = [n for n in bruto.decode("utf-8", "replace").split("\0") if n]
    return nomes[:MAX_ARQUIVOS]


def arquivos_da_pasta(pasta: str) -> list[str]:
    """Caminhos relativos (com /) dos arquivos de `pasta`. Cache de CACHE_S segundos."""
    if not pasta or not os.path.isdir(pasta):
        return []
    chave = caminhos.chave(os.path.normpath(pasta))
    agora = time.monotonic()
    with _trava:
        c = _cache.get(chave)
        if c and agora - c[0] < CACHE_S:
            return c[1]
    nomes = _do_git(pasta)
    if nomes is None:
        nomes = _varrer(pasta)
    with _trava:
        _cache[chave] = (agora, nomes)
    return nomes


def _pontuar(caminho: str, q: str) -> int | None:
    """Maior = melhor. None = não casa. Subsequência, com bônus para nome do arquivo e trechos contíguos."""
    c = caminho.lower()
    nome = c.rsplit("/", 1)[-1]
    if not q:
        return 1000 - min(c.count("/") * 10 + len(c), 999)
    if q in nome:
        return 5000 - nome.index(q) * 5 - len(c)
    if q in c:
        return 3000 - c.index(q) - len(c)
    i = 0
    pontos = 0
    seguidos = 0
    for ch in q:
        j = c.find(ch, i)
        if j < 0:
            return None
        seguidos = seguidos + 1 if j == i else 0
        pontos += 10 + seguidos * 5
        i = j + 1
    return pontos - len(c)


def listar_arquivos(pasta: str, q: str = "", limite: int = MAX_RESULTADOS) -> list[str]:
    q = (q or "").strip().lower().replace("\\", "/")
    limite = max(1, min(int(limite or MAX_RESULTADOS), 200))
    pontuados = []
    for caminho in arquivos_da_pasta(pasta):
        p = _pontuar(caminho, q)
        if p is not None:
            pontuados.append((p, caminho))
    pontuados.sort(key=lambda x: (-x[0], x[1]))
    return [c for _, c in pontuados[:limite]]


# ---- preferências ------------------------------------------------------------------------------------

MAX_SNIPPETS = 100
MAX_SNIPPET_TEXTO = 8000
MAX_HISTORICO = 200
MAX_HISTORICO_TEXTO = 8000
ENVIO = ("enter", "ctrl_enter")
MAX_CHAT_SESSOES = 300
CHAT_LETRA = ("pequena", "normal", "grande")
PADRAO: dict[str, Any] = {"envio": "enter", "fila": True, "altura": 0, "snippets": [], "historico": [],
                          "chat_padrao": False, "chat_sessoes": {}, "chat_letra": "normal", "chat_passos": False}


def normalizar_prefs(bruto: Any) -> dict[str, Any]:
    d = bruto if isinstance(bruto, dict) else {}
    out = dict(PADRAO)
    out["fila"] = bool(d.get("fila", PADRAO["fila"]))
    out["envio"] = d.get("envio") if d.get("envio") in ENVIO else PADRAO["envio"]
    try:
        out["altura"] = max(0, min(int(d.get("altura") or 0), 600))
    except (TypeError, ValueError):
        out["altura"] = 0
    snippets = []
    for s in d.get("snippets") or []:
        if not isinstance(s, dict):
            continue
        nome = str(s.get("nome") or "").strip()[:80]
        texto = str(s.get("texto") or "")[:MAX_SNIPPET_TEXTO]
        if nome and texto.strip():
            snippets.append({"nome": nome, "texto": texto})
        if len(snippets) >= MAX_SNIPPETS:
            break
    out["snippets"] = snippets
    hist = [str(h)[:MAX_HISTORICO_TEXTO] for h in (d.get("historico") or []) if isinstance(h, str) and h.strip()]
    out["historico"] = hist[-MAX_HISTORICO:]
    # modo Chat: padrão das abas novas de Claude e a escolha por sessão (o tid muda na restauração; o
    # session_id não). As mais recentes ficam no fim (dict mantém a ordem de inserção).
    out["chat_padrao"] = bool(d.get("chat_padrao", False))
    out["chat_letra"] = d.get("chat_letra") if d.get("chat_letra") in CHAT_LETRA else PADRAO["chat_letra"]
    out["chat_passos"] = bool(d.get("chat_passos", False))  # True: os passos do agente já vêm abertos
    sessoes = d.get("chat_sessoes") if isinstance(d.get("chat_sessoes"), dict) else {}
    validas = [(str(k)[:80], bool(v)) for k, v in sessoes.items() if isinstance(k, str) and k.strip()]
    out["chat_sessoes"] = dict(validas[-MAX_CHAT_SESSOES:])
    return out
