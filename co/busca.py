"""Busca full-text em prompts e respostas (texto do assistente) dos transcripts.

Índice no próprio centro.db: FTS5 (`busca_fts`) quando o SQLite tem o módulo,
senão uma tabela comum (`busca_txt`) consultada por LIKE. `CO_BUSCA_SEM_FTS=1`
força o LIKE (usado nos testes). O estado de cada sessão fica em
`busca_arquivos` (caminho, mtime, tamanho, byte já indexado): a indexação é
incremental, lendo só o que foi acrescentado ao transcript. Nunca indexa
tool_result, tool_use, thinking, isMeta nem sidechain.
"""

from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from pathlib import Path
from typing import Any

from . import sessions

LIMITE = 50
TEXTO_MAX = 50_000  # por mensagem
TRECHO_MAX = 200
ABRE, FECHA = "«", "»"

_DDL_ARQUIVOS = """
CREATE TABLE IF NOT EXISTS busca_arquivos (
    session_id    TEXT PRIMARY KEY,
    caminho       TEXT NOT NULL,
    hub_id        INTEGER,
    mtime         REAL NOT NULL,
    tamanho       INTEGER NOT NULL,
    offset        INTEGER NOT NULL,
    n_prompts     INTEGER NOT NULL DEFAULT 0,
    atualizado_em TEXT
);
CREATE INDEX IF NOT EXISTS ix_busca_arquivos_hub ON busca_arquivos(hub_id);
"""
_DDL_FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS busca_fts USING fts5(
    session_id UNINDEXED, papel UNINDEXED, ts UNINDEXED, turno UNINDEXED, texto,
    tokenize = 'unicode61 remove_diacritics 2'
);
"""
_DDL_TXT = """
CREATE TABLE IF NOT EXISTS busca_txt (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    papel      TEXT NOT NULL,
    ts         TEXT,
    turno      INTEGER,
    dobrado    TEXT NOT NULL,  -- minúsculas sem acento: o LIKE ignora acento como o FTS5
    texto      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_busca_txt_sessao ON busca_txt(session_id);
"""


def preparar(conn: sqlite3.Connection) -> str:
    """Cria as tabelas do índice e devolve o modo: 'fts' ou 'like'."""
    conn.executescript(_DDL_ARQUIVOS)
    if not os.environ.get("CO_BUSCA_SEM_FTS"):
        try:
            conn.executescript(_DDL_FTS)
            return "fts"
        except sqlite3.OperationalError:
            pass
    conn.executescript(_DDL_TXT)
    return "like"


def _tabela(modo: str) -> str:
    return "busca_fts" if modo == "fts" else "busca_txt"


def desatualizado(store, session_id: str, caminho: Path | str) -> bool:
    """O transcript tem algo que o índice ainda não viu (só um stat)."""
    try:
        st = os.stat(caminho)
    except OSError:
        return False
    row = store.conn.execute(
        "SELECT caminho, mtime, tamanho FROM busca_arquivos WHERE session_id = ?", (session_id,)
    ).fetchone()
    return not (row and row["caminho"] == str(caminho) and row["mtime"] == st.st_mtime and row["tamanho"] == st.st_size)


def indexar(
    store, session_id: str, caminho: Path | str, hub_id: int | None, max_bytes: int | None = None
) -> int:
    """Indexa o que falta do transcript; devolve quantas mensagens entraram.

    Sem mudança em (caminho, mtime, tamanho): nada a fazer. Arquivo cresceu:
    continua do último byte indexado. Encolheu ou trocou de caminho (transcript
    → espelho): reindexa a sessão. `max_bytes` limita o trabalho (o hook usa
    para não atrasar o Claude; o resto fica para a próxima busca).
    """
    conn = store.conn
    tabela = _tabela(store.modo_busca)
    caminho = str(caminho)
    try:
        st = os.stat(caminho)
    except OSError:
        return 0
    row = conn.execute("SELECT * FROM busca_arquivos WHERE session_id = ?", (session_id,)).fetchone()
    if row and row["caminho"] == caminho and row["mtime"] == st.st_mtime and row["tamanho"] == st.st_size:
        if row["hub_id"] != hub_id:
            conn.execute("UPDATE busca_arquivos SET hub_id = ? WHERE session_id = ?", (hub_id, session_id))
            conn.commit()
        return 0
    if row and row["caminho"] == caminho and st.st_size >= row["offset"]:
        inicio, turno = row["offset"], row["n_prompts"]
    else:
        inicio, turno = 0, 0
    if max_bytes is not None and st.st_size - inicio > max_bytes:
        return 0
    if inicio == 0:
        conn.execute(f"DELETE FROM {tabela} WHERE session_id = ?", (session_id,))

    linhas, fim = [], inicio
    try:
        for m in sessions.iterar_mensagens(Path(caminho), inicio):
            fim = m["fim_byte"]
            if not m["papel"]:
                continue
            if m["papel"] == "user":
                turno += 1
            linhas.append((m["texto"][:TEXTO_MAX], session_id, m["papel"], m["ts"], turno))
    except OSError:
        return 0
    if tabela == "busca_fts":
        conn.executemany("INSERT INTO busca_fts (texto, session_id, papel, ts, turno) VALUES (?, ?, ?, ?, ?)", linhas)
    else:
        conn.executemany(
            "INSERT INTO busca_txt (texto, dobrado, session_id, papel, ts, turno) VALUES (?, ?, ?, ?, ?, ?)",
            [(t, _dobrar(t)[0], *resto) for t, *resto in linhas],
        )
    # mtime/tamanho do stat de antes da leitura: se o arquivo cresceu no meio,
    # a próxima chamada vê a diferença e continua de `fim`.
    conn.execute(
        """INSERT INTO busca_arquivos (session_id, caminho, hub_id, mtime, tamanho, offset, n_prompts, atualizado_em)
           VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
           ON CONFLICT(session_id) DO UPDATE SET
               caminho = excluded.caminho, hub_id = excluded.hub_id, mtime = excluded.mtime,
               tamanho = excluded.tamanho, offset = excluded.offset, n_prompts = excluded.n_prompts,
               atualizado_em = excluded.atualizado_em""",
        (session_id, caminho, hub_id, st.st_mtime, st.st_size, fim, turno),
    )
    conn.commit()
    return len(linhas)


def _termos(q: str) -> list[str]:
    return [t for t in (q or "").split() if t.strip()]


def _consulta_fts(termos: list[str]) -> str:
    return " ".join('"' + t.replace('"', '""') + '"*' for t in termos)


def _dobrar(texto: str) -> tuple[str, list[int]]:
    """Minúsculas sem acento + mapa de cada caractere dobrado para o índice original."""
    dobrado, mapa = [], []
    for i, c in enumerate(texto):
        for d in unicodedata.normalize("NFD", c):
            if not unicodedata.combining(d):
                for x in d.lower():
                    dobrado.append(x)
                    mapa.append(i)
    return "".join(dobrado), mapa


def _marcar(texto: str, termos: list[str]) -> str:
    """Trecho de até ~200 caracteres em volta do primeiro termo, termos entre «».

    Ignora caixa e acento, como o FTS5 (remove_diacritics).
    """
    plano = " ".join(texto.split())
    dob, mapa = _dobrar(plano)
    padrao = re.compile("|".join(re.escape(_dobrar(t)[0]) for t in sorted(termos, key=len, reverse=True)))
    spans = [(mapa[m.start()], mapa[m.end() - 1] + 1) for m in padrao.finditer(dob) if m.end() > m.start()]
    inicio = max(0, (spans[0][0] if spans else 0) - 60)
    fim = min(len(plano), inicio + TRECHO_MAX)
    partes, pos = [], inicio
    for a, b in spans:
        if a < pos or b > fim:
            continue
        partes += [plano[pos:a], ABRE, plano[a:b], FECHA]
        pos = b
    partes.append(plano[pos:fim])
    return ("…" if inicio > 0 else "") + "".join(partes) + ("…" if fim < len(plano) else "")


def buscar(store, q: str, hub_ids: list[int] | None = None, limite: int = LIMITE) -> list[dict[str, Any]]:
    """Trechos que contêm todos os termos, mais recentes primeiro.

    `hub_ids=None` = todos os hubs. Cada item: session_id, hub_id, papel,
    turno, ts, trecho (termos entre «»).
    """
    termos = _termos(q)
    if not termos:
        return []
    limite = max(1, min(int(limite or LIMITE), LIMITE))
    filtro_hub, args_hub = "", []
    if hub_ids is not None:
        if not hub_ids:
            return []
        filtro_hub = f" AND a.hub_id IN ({','.join('?' * len(hub_ids))})"
        args_hub = list(hub_ids)

    cols = "f.rowid AS rid, f.session_id, a.hub_id, a.caminho, f.papel, f.turno, f.ts"
    linhas = None
    if store.modo_busca == "fts":
        try:
            linhas = store.conn.execute(
                f"""SELECT {cols} FROM busca_fts f JOIN busca_arquivos a ON a.session_id = f.session_id
                    WHERE busca_fts MATCH ?{filtro_hub} ORDER BY f.ts DESC LIMIT ?""",
                (_consulta_fts(termos), *args_hub, limite),
            ).fetchall()
        except sqlite3.OperationalError:
            linhas = None  # sintaxe que o FTS5 recusa: cai no LIKE abaixo
    tabela = _tabela(store.modo_busca)
    if linhas is None:
        # Só a busca_txt tem `dobrado`; o FTS que recusou a sintaxe cai no LIKE sobre `texto`.
        coluna = "f.dobrado" if tabela == "busca_txt" else "f.texto"
        conds = " AND ".join(f"{coluna} LIKE ? ESCAPE '\\'" for _ in termos)
        args = [
            "%" + _dobrar(t)[0].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            for t in termos
        ]
        linhas = store.conn.execute(
            f"""SELECT {cols} FROM {tabela} f JOIN busca_arquivos a ON a.session_id = f.session_id
                WHERE {conds}{filtro_hub} ORDER BY f.ts DESC LIMIT ?""",
            (*args, *args_hub, limite),
        ).fetchall()
    # O texto (grande) só dos escolhidos.
    rids = [r["rid"] for r in linhas]
    textos = dict(
        store.conn.execute(
            f"SELECT rowid, texto FROM {tabela} WHERE rowid IN ({','.join('?' * len(rids))})", rids
        ).fetchall()
    ) if rids else {}
    return [_item(r, textos.get(r["rid"], ""), termos) for r in linhas]


def _item(r, texto: str, termos: list[str]) -> dict[str, Any]:
    return {
        "session_id": r["session_id"],
        "hub_id": r["hub_id"],
        "caminho": r["caminho"],
        "papel": r["papel"],
        "turno": r["turno"],
        "ts": r["ts"],
        "trecho": _marcar(texto, termos),
    }
