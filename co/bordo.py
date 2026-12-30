"""Bordo: o passe incremental do transcript que alimenta o painel à direita do terminal.

Um passe só, um redutor só: arquivos tocados (com o turno da última edição), uso de tokens da
última resposta da conversa principal, compactações, recap nativo do Claude Code
(`system/away_summary`), resumo da compactação (`isCompactSummary`), última ferramenta chamada,
custo (`cost-state`) e, por turno, prompt → resposta, arquivos e comandos (o "fio da conversa").

Como os metadados (co/sessions.py), cada transcript guarda um estado: `offset` (fim da última
linha completa lida), `acc` (o acumulador até ali), `ancora` (os bytes logo antes do offset) e o
(mtime_ns, tamanho) do último stat. Cresceu e a âncora bate: lê só [offset, fim). Encolheu ou a
âncora mudou: relê do zero. A última linha sem \\n (o Claude ainda escrevendo) fica para a
próxima leitura. O estado vai para a tabela `bordo_transcripts` do centro.db: a primeira
abertura depois de reiniciar o app retoma do offset gravado em vez de reler centenas de MB.
Diferente de `meta_transcripts`, a tabela é lida uma linha por vez (o acumulador é maior).

Caminho frio (sem estado e muito a ler): `ler(..., limiar_frio=N)` devolve None e a leitura
segue numa thread própria; o painel mostra "Lendo a conversa…" e a requisição não espera.

Nada aqui chama modelo: o recap é só o que está no transcript (decisão do produto).
Formato do transcript não é contrato: campo ausente ou de outro tipo vira seção vazia.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any

from . import config, sessions

VERSAO = 6  # 2: +/− de linhas por arquivo; 3: provas (testes, checagens, commits); 4: turno interrompido; 5: pedido por comando; 6: descrição da ação. suba ao mudar `aplicar_linha` ou `acc_vazio`: o estado gravado de outra versão é ignorado
ANCORA = 256
CACHE_MAX = 32
TURNOS_MAX = 6  # turnos guardados para o fio da conversa (o painel mostra 3)
COMPACTACOES_MAX = 5
SALVAR_A_CADA_S = 5.0  # o estado vai ao banco no máximo a cada N s (a partida fria relê só o que veio depois)
PENDENTES_MAX = 500  # tool_use de arquivo sem resultado ainda (um transcript truncado não cresce sem fim)
PROMPT_MAX = 300
RESPOSTA_MAX = 600
RESUMO_COMPACTACAO_MAX = 2000
RECAP_NATIVO_MAX = 1000
COMANDOS = ("Bash", "PowerShell")
PROVAS_MAX = 12
PROVAS_EXTERNAS_MAX = 5  # declaradas por membro externo (registrar_prova): o painel mostra quem disse
OUTROS_MAX = 5  # últimos comandos do turno que não viraram prova
# provas: o que o agente rodou para conferir o próprio trabalho, reconhecido pelo começo de cada comando da linha. Só o
# que é inequívoco: um script com nome próprio não entra, e o painel diz "reconhecido" por isso.
_PREFIXO = re.compile(r"^(?:\w+=\S*\s+|(?:rtk|npx|bunx|uvx|sudo|time|uv run|poetry run|pipenv run|pnpm exec|yarn exec|bundle exec)\s+)+")
_PYTHON_M = re.compile(r"^\S*python[\d.]*(?:\.exe)?[\"']?\s+(?:-[a-zA-LN-Z]\S*\s+\S*\s*)*-m\s+", re.I)
_PROVA = (
    ("teste", re.compile(r"^(?:pytest|unittest|vitest|jest|mocha|ava|phpunit|rspec|ctest|tox|nox|playwright test|cypress run|"
                         r"(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?test\S*|npm t\b|bun test|deno test|node\s+(?:\S+\s+)*--test|cargo (?:test|nextest)|"
                         r"go test|dotnet test|mvn\S*\s.*\b(?:test|verify)\b|(?:\./)?gradlew?\S*\s.*\btest|swift test|flutter test|make test)\b", re.I)),
    ("checagem", re.compile(r"^(?:tsc|eslint|ruff|mypy|pyright|biome|flake8|pylint|prettier\s.*--check|cargo (?:check|clippy)|go vet|golangci-lint|"
                            r"(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:lint|typecheck|type-check|check)\S*)\b", re.I)),
    ("build", re.compile(r"^(?:vite build|next build|cargo build|go build|dotnet build|docker build|make|"
                         r"(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?build\S*|mvn\S*\s.*\bpackage\b)(?:\s|$)", re.I)),
    ("commit", re.compile(r"^git\s+(?:-C\s+\S+\s+)?commit\b", re.I)),
    ("push", re.compile(r"^(?:git\s+(?:-C\s+\S+\s+)?push|gh pr create)\b", re.I)),
)
_FALHOU = re.compile(r"\b[1-9]\d*\s+(?:failed|failures?|errors?|failing)\b|^FAILED\b|^FAIL\b|# fail [1-9]|Tests:\s+[1-9]\d* failed|error TS\d+", re.I | re.M)
_PASSOU = re.compile(r"\b\d+ (?:passed|passing)\b|^OK\b|# pass [1-9]|test result: ok|Tests:\s+\d+ passed", re.I | re.M)
# só linhas que podem mudar o acumulador são parseadas (snapshot, progresso, anexos do CLI ficam de fora)
_MARCAS = (b'"tool_', b'"usage"', b'"user"', b'"assistant"', b'"system"', b"cost-state")

_CACHE: dict[str, dict[str, Any]] = {}
_TRAVA_CACHE = threading.Lock()
_SEM_ESTADO: dict[str, float] = {}  # espiar: transcript sem estado gravado -> quando (não volta ao banco por SEM_ESTADO_S)
SEM_ESTADO_S = 5.0
_EM_LEITURA: set[str] = set()  # chaves com passe frio rodando numa thread
# o passe frio cede o GIL a cada tantos bytes: o event loop que bombeia o PTY não pode engasgar
CEDER_A_CADA = 4 * 1024 * 1024
CEDER_S = 0.002
_PREPARADO: set[str] = set()  # db_paths com a tabela criada
_DESLIGADO = os.environ.get("CO_META_SEM_CACHE") == "1"

DDL = """
CREATE TABLE IF NOT EXISTS bordo_transcripts (
    caminho       TEXT PRIMARY KEY,
    mtime_ns      INTEGER NOT NULL,
    tamanho       INTEGER NOT NULL,
    offset        INTEGER NOT NULL,
    ancora        BLOB,
    acc_json      TEXT NOT NULL,
    versao        INTEGER NOT NULL,
    atualizado_em TEXT
);
"""


def acc_vazio() -> dict[str, Any]:
    return {
        "arquivos": {},
        "pendentes": {},
        "confirmados": [],
        "turno": 0,
        "turnos": [],
        "uso": None,
        "max_contexto": 0,
        "compactacoes": {"n": 0, "ultimas": []},
        "recap_nativo": None,
        "resumo_compactacao": None,
        "ultima_acao": None,
        "comando": None,    # último "/goal …" (sessions.pedido_por_comando): pedido que não abre turno
        "custo_usd": None,
        "passo": 0,         # conta edições e provas, para saber qual veio depois
        "edicao": None,     # {ts, passo} da última edição de arquivo confirmada
        "provas": [],       # {tipo, comando, ts, passo, resultado: ok|falhou|incerto}
        "provas_abertas": {},  # tool_use_id → {tipo, comando}
    }


def tipo_de_prova(comando: str) -> str | None:
    """teste | checagem | build | commit | push, pelo primeiro comando da linha que se reconhece (teste ganha)."""
    achados = []
    for parte in re.split(r"&&|\|\||[;\n|]", str(comando or "")[:4000]):
        p = _PREFIXO.sub("", parte.strip().lstrip("&").strip())
        p = _PYTHON_M.sub("", p)
        achados += [tipo for tipo, rx in _PROVA if rx.match(p)]
    return next((t for t, _ in _PROVA if t in achados), None)


def resultado_da_prova(comando: str, saida: str, erro: bool) -> str:
    """O código de saída some atrás de um pipe (`pytest | tail`): aí só a contagem escrita na saída decide."""
    if erro:
        return "falhou"
    if _FALHOU.search(saida):
        return "falhou"
    if re.search(r"(?<!\|)\|(?!\|)", comando) and not _PASSOU.search(saida):
        return "incerto"
    return "ok"


def _texto_do_resultado(c: Any) -> str:
    if isinstance(c, list):
        c = "\n".join(str(x.get("text") or "") for x in c if isinstance(x, dict))
    c = str(c or "")
    return c if len(c) <= 6000 else c[:2000] + "\n" + c[-4000:]


def _fechar_provas(acc: dict[str, Any], d: dict[str, Any]) -> None:
    conteudo = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
    for b in conteudo if isinstance(conteudo, list) else []:
        if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in acc["provas_abertas"]:
            p = acc["provas_abertas"].pop(b["tool_use_id"])
            acc["passo"] += 1
            acc["provas"].append({**p, "ts": d.get("timestamp"), "passo": acc["passo"],
                                  "resultado": resultado_da_prova(p["comando"], _texto_do_resultado(b.get("content")), bool(b.get("is_error")))})
            del acc["provas"][:-PROVAS_MAX]


def _int(v: Any) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def _turno_atual(acc: dict[str, Any]) -> dict[str, Any] | None:
    t = acc["turnos"][-1] if acc["turnos"] else None
    return t if t and t["n"] == acc["turno"] else None


def _descricao(nome: str, entrada: Any) -> str | None:
    """O que o agente disse que o comando faz ("Roda os testes"): mais claro que a linha de comando."""
    d = entrada.get("description") if nome in COMANDOS and isinstance(entrada, dict) else None
    return sessions.resumir(d, 160) if isinstance(d, str) and d.strip() else None


def aplicar_linha(acc: dict[str, Any], d: Any) -> None:
    """Redutor único do Bordo (passe completo e incremental usam o mesmo)."""
    if not isinstance(d, dict):
        return
    tipo = d.get("type")
    lateral = bool(d.get("isSidechain"))
    if tipo == "user" and acc["provas_abertas"]:
        _fechar_provas(acc, d)
    if tipo == "user" and not lateral:
        texto = sessions.prompt_da_linha(d)
        if texto is not None and sessions.eh_interrupcao(texto):  # numera como o leitor, mas quem foi cortado é o turno de antes
            acc["turno"] += 1
            if acc["turnos"]:
                acc["turnos"][-1]["interrompido"] = True
        elif texto is not None:  # a regra de "turno" do leitor (nº do prompt humano)
            acc["turno"] += 1
            compactacao = bool(d.get("isCompactSummary"))
            if compactacao:
                acc["resumo_compactacao"] = {"texto": texto[:RESUMO_COMPACTACAO_MAX], "ts": d.get("timestamp")}
            acc["turnos"].append({
                "n": acc["turno"], "ts": d.get("timestamp"),
                "prompt": None if compactacao else sessions.resumir(texto, PROMPT_MAX),
                "compactacao": compactacao, "resposta": None, "arquivos": [], "comandos": 0, "outros": [],
            })
            del acc["turnos"][:-TURNOS_MAX]
        elif comando := sessions.pedido_por_comando(d):
            acc["comando"] = {"n": acc["turno"], "ts": d.get("timestamp"), "prompt": sessions.resumir(comando, PROMPT_MAX)}
    elif tipo == "assistant" and not lateral:
        msg = d.get("message") if isinstance(d.get("message"), dict) else {}
        modelo = msg.get("model")
        uso = msg.get("usage")
        if isinstance(uso, dict) and isinstance(modelo, str) and not modelo.startswith("<"):  # <synthetic> = erro
            entrada = _int(uso.get("input_tokens")) + _int(uso.get("cache_read_input_tokens")) + _int(uso.get("cache_creation_input_tokens"))
            if entrada:
                acc["uso"] = {"contexto": entrada, "entrada": _int(uso.get("input_tokens")),
                              "cache_leitura": _int(uso.get("cache_read_input_tokens")),
                              "cache_escrita": _int(uso.get("cache_creation_input_tokens")),
                              "saida": _int(uso.get("output_tokens")), "modelo": modelo, "ts": d.get("timestamp")}
                acc["max_contexto"] = max(acc["max_contexto"], entrada)
        conteudo = msg.get("content")
        blocos = [{"type": "text", "text": conteudo}] if isinstance(conteudo, str) else conteudo
        turno = _turno_atual(acc)
        for b in blocos if isinstance(blocos, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and isinstance(b.get("text"), str) and b["text"].strip() and turno is not None:
                turno["resposta"] = b["text"].strip()[:RESPOSTA_MAX]
            elif b.get("type") == "tool_use":
                nome = b.get("name") or "?"
                acc["ultima_acao"] = {"descricao": _descricao(nome, b.get("input")), "resumo": sessions.resumo_ferramenta(nome, b.get("input"), d.get("cwd")),
                                      "ferramenta": nome, "ts": d.get("timestamp")}
                if nome in COMANDOS and turno is not None:
                    turno["comandos"] += 1
                entrada_cmd = b.get("input") if nome in COMANDOS and isinstance(b.get("input"), dict) else None
                if entrada_cmd:
                    prova, fundo = tipo_de_prova(entrada_cmd.get("command")), bool(entrada_cmd.get("run_in_background"))
                    if turno is not None and (fundo or not prova):  # em 2º plano o resultado não vem na linha
                        outros = turno.setdefault("outros", [])
                        outros.append({"comando": sessions.resumir(str(entrada_cmd.get("description") or entrada_cmd.get("command") or ""), 160),
                                       "ts": d.get("timestamp"), "tipo": prova, "fundo": fundo})
                        del outros[:-OUTROS_MAX]
                    if prova and not fundo and b.get("id"):
                        acc["provas_abertas"][b["id"]] = {"tipo": prova, "comando": sessions.resumir(str(entrada_cmd["command"]), 160)}
                        while len(acc["provas_abertas"]) > PROVAS_MAX:
                            acc["provas_abertas"].pop(next(iter(acc["provas_abertas"])))
    elif tipo == "system" and not lateral:
        sub = d.get("subtype")
        if sub == "away_summary" and isinstance(d.get("content"), str) and d["content"].strip():
            acc["recap_nativo"] = {"texto": d["content"].strip()[:RECAP_NATIVO_MAX], "ts": d.get("timestamp")}
        elif sub == "compact_boundary":
            cm = d.get("compactMetadata") if isinstance(d.get("compactMetadata"), dict) else {}
            c = acc["compactacoes"]
            c["n"] += 1
            c["ultimas"].append({"antes": _int(cm.get("preTokens")) or None, "depois": _int(cm.get("postTokens")) or None,
                                 "gatilho": cm.get("trigger") if isinstance(cm.get("trigger"), str) else None,
                                 "ts": d.get("timestamp")})
            del c["ultimas"][:-COMPACTACOES_MAX]
            acc["max_contexto"] = max(acc["max_contexto"], _int(cm.get("preTokens")))
    elif tipo == "cost-state" and isinstance(d.get("totalCostUSD"), (int, float)):
        acc["custo_usd"] = d["totalCostUSD"]
    # arquivos: o redutor de co/sessions.py (o tool_result confirma; com erro, descarta)
    sessions.aplicar_linha_arquivos(acc, d)
    if acc["confirmados"]:
        acc["passo"] += 1
        acc["edicao"] = {"ts": d.get("timestamp"), "passo": acc["passo"]}
        por_turno = {t["n"]: t for t in acc["turnos"]}
        for chave, n in acc["confirmados"]:
            t = por_turno.get(n)
            if t is not None and chave not in t["arquivos"]:
                t["arquivos"].append(chave)
        acc["confirmados"] = []
    if len(acc["pendentes"]) > PENDENTES_MAX:
        for k in list(acc["pendentes"])[: len(acc["pendentes"]) - PENDENTES_MAX]:
            del acc["pendentes"][k]


def _avancar(transcript: Path, offset: int, acc: dict[str, Any], ceder: bool = False) -> tuple[int, bytes]:
    """Aplica as linhas completas a partir de `offset`; devolve (novo offset, âncora).

    `ceder` (passe frio numa thread): pausa curta a cada CEDER_A_CADA bytes, para o parse não
    monopolizar o GIL enquanto o event loop bombeia os WebSockets do terminal.
    """
    desde_pausa = 0
    with open(sessions.caminho_longo(transcript), "rb") as fh:
        fh.seek(offset)
        for bruta in fh:
            if not bruta.endswith(b"\n"):
                break
            offset += len(bruta)
            if ceder:
                desde_pausa += len(bruta)
                if desde_pausa >= CEDER_A_CADA:
                    desde_pausa = 0
                    time.sleep(CEDER_S)
            if any(m in bruta for m in _MARCAS):
                aplicar_linha(acc, sessions._json_da_linha(bruta))
        fh.seek(max(0, offset - ANCORA))
        ancora = fh.read(offset - max(0, offset - ANCORA))
    return offset, ancora


# ---- estado persistido (centro.db) ------------------------------------------------------------

def _conectar():
    if _DESLIGADO:
        return None
    import sqlite3

    try:
        db = str(config.db_path())
        conn = sqlite3.connect(db, timeout=1.0)
    except (sqlite3.Error, OSError):
        return None
    try:
        if db not in _PREPARADO:
            conn.executescript(DDL)
            _PREPARADO.add(db)
    except sqlite3.Error:
        conn.close()
        return None
    return conn


def _carregar(chave: str) -> dict[str, Any] | None:
    import sqlite3

    conn = _conectar()
    if conn is None:
        return None
    try:
        row = conn.execute(
            "SELECT mtime_ns, tamanho, offset, ancora, acc_json FROM bordo_transcripts WHERE caminho = ? AND versao = ?",
            (chave, VERSAO),
        ).fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if not row:
        return None
    try:
        acc = json.loads(row[4])
    except ValueError:
        return None
    if not isinstance(acc, dict) or set(acc_vazio()) - set(acc):
        return None
    return {"mtime_ns": row[0], "tamanho": row[1], "offset": row[2], "ancora": bytes(row[3] or b""), "acc": acc}


def _salvar(chave: str, est: dict[str, Any]) -> None:
    import sqlite3

    conn = _conectar()
    if conn is None:
        return
    try:
        conn.execute(
            """INSERT INTO bordo_transcripts (caminho, mtime_ns, tamanho, offset, ancora, acc_json, versao, atualizado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT(caminho) DO UPDATE SET
                   mtime_ns = excluded.mtime_ns, tamanho = excluded.tamanho, offset = excluded.offset,
                   ancora = excluded.ancora, acc_json = excluded.acc_json, versao = excluded.versao,
                   atualizado_em = excluded.atualizado_em""",
            (chave, est["mtime_ns"], est["tamanho"], est["offset"], est["ancora"],
             json.dumps(est["acc"], ensure_ascii=False), VERSAO),
        )
        conn.commit()
    except sqlite3.Error:
        pass
    finally:
        conn.close()


def _guardar_memoria(chave: str, est: dict[str, Any]) -> None:
    with _TRAVA_CACHE:
        _CACHE.pop(chave, None)
        while len(_CACHE) >= CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[chave] = est


def esquecer_memoria() -> None:
    """Esvazia o cache em memória (testes de partida fria: o estado do banco continua)."""
    with _TRAVA_CACHE:
        _CACHE.clear()
        _SEM_ESTADO.clear()


def _copiar(acc: dict[str, Any]) -> dict[str, Any]:
    return json.loads(json.dumps(acc))


# ---- leitura ------------------------------------------------------------------------------------

def _estado_valido(transcript: Path, est: dict[str, Any] | None, st: os.stat_result) -> bool:
    if not est or st.st_size < est["offset"]:
        return False
    if est["mtime_ns"] == st.st_mtime_ns and est["tamanho"] == st.st_size:
        return True
    return sessions._ancora_bate(transcript, est["offset"], est["ancora"])


def _ler_travado(transcript: Path, chave: str, st: os.stat_result, ceder: bool = False) -> dict[str, Any] | None:
    est = _CACHE.get(chave)
    if est is None:
        est = _carregar(chave)
    if _estado_valido(transcript, est, st):
        if est["mtime_ns"] == st.st_mtime_ns and est["tamanho"] == st.st_size:
            _guardar_memoria(chave, est)
            return est["acc"]
        offset, acc, do_zero = est["offset"], _copiar(est["acc"]), False
    else:
        offset, acc, do_zero = 0, acc_vazio(), True
    try:
        novo_offset, ancora = _avancar(transcript, offset, acc, ceder)
    except OSError:
        return None
    novo = {"mtime_ns": st.st_mtime_ns, "tamanho": st.st_size, "offset": novo_offset, "ancora": ancora, "acc": acc,
            "salvo_em": est.get("salvo_em", 0.0) if est and not do_zero else 0.0}
    if do_zero or (novo_offset != offset and time.monotonic() - novo["salvo_em"] >= SALVAR_A_CADA_S):
        _salvar(chave, novo)
        novo["salvo_em"] = time.monotonic()
    _guardar_memoria(chave, novo)
    return acc


def _trabalho(transcript: Path, chave: str, st: os.stat_result) -> int:
    """Bytes que a próxima leitura teria de processar (estimativa para o caminho frio)."""
    est = _CACHE.get(chave)
    if est is None:
        est = _carregar(chave)
        if est is not None:
            _guardar_memoria(chave, est)
    if _estado_valido(transcript, est, st):
        return st.st_size - est["offset"]
    return st.st_size


def ler(transcript: Path, limiar_frio: int | None = None, esperar: bool = False) -> dict[str, Any] | None:
    """Acumulador do Bordo atualizado até a última linha completa (não alterar: é o do cache).

    None: arquivo ilegível, ou (com `limiar_frio`) mais de `limiar_frio` bytes a ler — o passe
    segue numa thread e a próxima chamada já encontra o estado pronto. Com o passe frio já rodando,
    devolve None também, salvo com `esperar`: aí aguarda a trava da thread e devolve o resultado
    (quem não tem estado "lendo" para mostrar, como o /arquivos, nunca recebe uma lista vazia falsa).
    """
    transcript = Path(transcript)
    chave = str(transcript)
    try:
        st = os.stat(sessions.caminho_longo(transcript))
    except OSError:
        return None
    est = _CACHE.get(chave)
    if est and est["mtime_ns"] == st.st_mtime_ns and est["tamanho"] == st.st_size:
        return est["acc"]
    if chave in _EM_LEITURA and not esperar:
        return None
    if limiar_frio is not None and _trabalho(transcript, chave, st) > limiar_frio:
        _ler_em_segundo_plano(transcript, chave)
        return None
    with sessions._trava_de("bordo:" + chave):
        try:
            st = os.stat(sessions.caminho_longo(transcript))
        except OSError:
            return None
        return _ler_travado(transcript, chave, st)


def _ler_em_segundo_plano(transcript: Path, chave: str) -> None:
    with _TRAVA_CACHE:
        if chave in _EM_LEITURA:
            return
        _EM_LEITURA.add(chave)

    def rodar() -> None:
        try:
            with sessions._trava_de("bordo:" + chave):
                try:
                    st = os.stat(sessions.caminho_longo(transcript))
                except OSError:
                    return
                _ler_travado(transcript, chave, st, ceder=True)
        except Exception:  # noqa: BLE001 — o painel acessório nunca derruba o servidor
            pass
        finally:
            with _TRAVA_CACHE:
                _EM_LEITURA.discard(chave)

    threading.Thread(target=rodar, name="bordo-frio", daemon=True).start()


def registrar_prova(transcript: Path, comando: str, resultado: str, log: str, por: str | None = None) -> dict[str, Any] | None:
    """Guarda uma prova declarada por um membro externo. Lista à parte: ela não empurra para fora nem substitui o que o agente rodou
    de verdade, e não tira o aviso de edição sem teste."""
    from datetime import datetime, timezone

    chave = str(Path(transcript))
    with sessions._trava_de("bordo:" + chave):
        try:
            st = os.stat(sessions.caminho_longo(transcript))
        except OSError:
            return None
        acc = _ler_travado(Path(transcript), chave, st)
        if acc is None:
            return None
        acc["passo"] += 1
        prova = {"tipo": "teste", "comando": comando[:4000], "resultado": resultado,
                 "log": log[:6000], "ts": datetime.now(timezone.utc).isoformat(),
                 "passo": acc["passo"], "origem": "externa", "por": por}
        externas = acc.setdefault("provas_externas", [])
        externas.append(prova)
        del externas[:-PROVAS_EXTERNAS_MAX]
        _salvar(chave, _CACHE[chave])
        return prova


def espiar(transcript: Path) -> dict[str, Any] | None:
    """O acumulador que já existe (memória, senão o estado gravado no centro.db), sem tocar no transcript.

    Para cruzar abas ("tocado por outra aba"): nenhuma leitura do transcript, nenhuma thread. Pode estar
    um pouco atrás do arquivo (o passe daquela aba avança quando o cartão ou o Bordo dela pede). Não alterar.
    Sem estado gravado, a resposta None fica memorizada por SEM_ESTADO_S (o banco não é consultado a cada ciclo).
    """
    chave = str(Path(transcript))
    est = _CACHE.get(chave)
    if est is not None:
        return est["acc"]
    if chave in _EM_LEITURA:
        return None
    visto = _SEM_ESTADO.get(chave)
    if visto is not None and time.monotonic() - visto < SEM_ESTADO_S:
        return None
    est = _carregar(chave)
    if est is None:
        if len(_SEM_ESTADO) >= CACHE_MAX * 8:
            _SEM_ESTADO.clear()
        _SEM_ESTADO[chave] = time.monotonic()
        return None
    _SEM_ESTADO.pop(chave, None)
    with _TRAVA_CACHE:
        if chave not in _CACHE:  # não troca um estado mais novo que um passe tenha guardado nesse meio tempo
            while len(_CACHE) >= CACHE_MAX:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[chave] = est
    return est["acc"]


def em_leitura(transcript: Path) -> bool:
    return str(Path(transcript)) in _EM_LEITURA


# ---- vista para o painel ----------------------------------------------------------------------

JANELA_PADRAO = 200_000
JANELA_GRANDE = 1_000_000


def janela_estimada(modelo: str | None, max_visto: int) -> int:
    """Tamanho da janela de contexto (não está no transcript): 200k; 1M se o modelo diz [1m] ou se a
    conversa já passou de 200k (uma compactação com preTokens acima disso, por exemplo)."""
    if (modelo and "[1m]" in modelo.lower()) or max_visto > JANELA_PADRAO:
        return JANELA_GRANDE
    return JANELA_PADRAO


def contexto(acc: dict[str, Any], modelo_sessao: str | None = None) -> dict[str, Any]:
    """`modelo_sessao`: o `model` do SessionStart (pode trazer o [1m] que o transcript não grava)."""
    uso = acc.get("uso") or None
    c = acc.get("compactacoes") or {"n": 0, "ultimas": []}
    saida: dict[str, Any] = {
        "tokens": None, "janela": None, "pct": None, "entrada": None, "saida": None,
        "cache_leitura": None, "cache_escrita": None, "modelo": None, "em": None,
        "compactacoes": c.get("n", 0), "ultima_compactacao": (c.get("ultimas") or [None])[-1],
        "custo_usd": acc.get("custo_usd"),
        "janela_certa": False,
    }
    if uso:
        modelos = f'{uso.get("modelo") or ""} {modelo_sessao or ""}'
        janela = janela_estimada(modelos, acc.get("max_contexto") or 0)
        # 200k é o palpite padrão (o transcript não grava o [1m]): uma sessão de 1M também cai nele
        saida["janela_certa"] = janela == JANELA_GRANDE
        tokens = uso["contexto"]
        saida.update(
            tokens=tokens, janela=janela, pct=round(100 * tokens / janela, 1) if tokens <= janela else None,
            entrada=uso.get("entrada"), saida=uso.get("saida"), cache_leitura=uso.get("cache_leitura"),
            cache_escrita=uso.get("cache_escrita"), modelo=uso.get("modelo"), em=uso.get("ts"),
        )
    return saida


def provas(acc: dict[str, Any]) -> dict[str, Any]:
    """O que sustenta um "terminei": a última de cada tipo e se ela veio depois da última edição. `sem_teste`: houve
    edição e nenhum teste reconhecido passou depois dela (o painel avisa; não prova que está quebrado). `sem_teste_motivo` diz qual é o caso:
    `nenhum` (nenhum teste reconhecido), `antes` (o último rodou antes da última edição), `falhou` ou `incerto` (rodou depois dela, e falhou
    ou não deu para saber). O que um membro externo declarou vem no fim, com o nome dele, e não apaga o aviso."""
    edicao = acc.get("edicao")
    corte = edicao["passo"] if edicao else 0
    por_tipo: dict[str, dict[str, Any]] = {}
    for p in acc.get("provas") or []:
        if p.get("origem") == "externa":
            continue  # gravada junto das do agente pela 2.2.17: não vale como teste
        por_tipo[p["tipo"]] = {"tipo": p["tipo"], "comando": p["comando"], "ts": p["ts"], "resultado": p["resultado"],
                               "antes_da_edicao": p["passo"] < corte}
    itens = [por_tipo[t] for t, _ in _PROVA if t in por_tipo]
    teste = por_tipo.get("teste")
    motivo = None
    if edicao and not teste:
        motivo = "nenhum"
    elif edicao and teste["antes_da_edicao"]:
        motivo = "antes"
    elif edicao and teste["resultado"] != "ok":
        motivo = "falhou" if teste["resultado"] == "falhou" else "incerto"
    # o turno mais recente que rodou algo: um pedido recém-chegado ainda não rodou nada
    ultimo = next((t for t in reversed(acc.get("turnos") or []) if t.get("comandos")), {})
    itens += [{"tipo": p["tipo"], "comando": p["comando"], "ts": p["ts"], "resultado": p["resultado"], "antes_da_edicao": p["passo"] < corte,
               "log": p["log"], "origem": "externa", "por": p.get("por")} for p in reversed(acc.get("provas_externas") or [])]
    return {"itens": itens, "outros": list(reversed(ultimo.get("outros") or [])), "comandos_no_turno": ultimo.get("comandos", 0), "ultima_edicao_em": edicao["ts"] if edicao else None,
            "sem_teste": motivo is not None, "sem_teste_motivo": motivo}


def recap(acc: dict[str, Any], n: int = 3) -> dict[str, Any]:
    """Camada 0 (fio da conversa: os últimos `n` turnos, o mais recente primeiro) e camada 1 (o que o
    próprio Claude Code escreveu: recap ao voltar e resumo da compactação)."""
    turnos = []
    for t in reversed(acc.get("turnos") or []):
        turnos.append({"n": t["n"], "ts": t.get("ts"), "prompt": t.get("prompt"), "compactacao": bool(t.get("compactacao")),
                       "resposta": t.get("resposta"), "interrompido": bool(t.get("interrompido")), "arquivos": len(t.get("arquivos") or []), "comandos": t.get("comandos", 0)})
        if len(turnos) >= n:
            break
    return {"turnos": turnos, "total_turnos": acc.get("turno", 0),
            "nativo": acc.get("recap_nativo"), "compactacao": acc.get("resumo_compactacao")}
