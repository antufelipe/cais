"""Transcripts do Claude Code: localizar, ler título, espelhar e restaurar."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from . import caminhos, config
from .i18n import M

TITULO_MAX = 80
PEDIDO_MAX = 280  # o último pedido: cabe quem mandou e o começo do que foi pedido


def slug_da_pasta(pasta: str) -> str:
    """Nome do diretório que o Claude usa em ~/.claude/projects para uma pasta.

    Todo caractere não alfanumérico vira '-' sobre o caminho absoluto longo
    (ex.: C:\\a\\Meu.Hub -> C--a-Meu-Hub).
    """
    absoluto = os.path.realpath(os.path.abspath(pasta))
    if sys.platform == "darwin":  # "ã" pode vir como "a" + til, e viraria dois caracteres no nome
        absoluto = unicodedata.normalize("NFC", absoluto)
    return re.sub(r"[^A-Za-z0-9]", "-", absoluto)


def caminho_longo(path: Path) -> Path:
    """No Windows, caminho de 250+ caracteres ganha o prefixo \\\\?\\ (senão o open falha no MAX_PATH).

    O slug de uma pasta profunda somado ao nome do transcript passa fácil de 260;
    o Claude (Node) grava assim mesmo, então o app precisa conseguir ler e escrever.
    """
    texto = os.path.abspath(str(path))
    if os.name == "nt" and len(texto) >= 250 and not texto.startswith("\\\\?\\"):
        return Path("\\\\?\\" + texto)
    return path


def dir_projeto(pasta: str) -> Path:
    return config.claude_projects_dir() / slug_da_pasta(pasta)


def transcript_esperado(pasta: str, session_id: str) -> Path:
    return dir_projeto(pasta) / f"{session_id}.jsonl"


def _texto_do_conteudo(conteudo: Any) -> str | None:
    if isinstance(conteudo, str):
        return conteudo
    if isinstance(conteudo, list):
        partes = [b.get("text", "") for b in conteudo if isinstance(b, dict) and b.get("type") == "text"]
        texto = "\n".join(p for p in partes if p)
        return texto or None
    return None


def resumir(texto: str | None, limite: int = TITULO_MAX) -> str | None:
    if not texto:
        return None
    uma_linha = " ".join(texto.split())
    if len(uma_linha) <= limite:
        return uma_linha
    return uma_linha[: limite - 1].rstrip() + "…"


def eh_prompt_humano(texto: str | None) -> bool:
    """Descarta tags de comando/sistema injetadas como mensagem de usuário."""
    if not texto or not texto.strip():
        return False
    return not texto.lstrip().startswith("<")


def eh_interrupcao(texto: str | None) -> bool:
    """A marca que o Claude Code grava no lugar de um prompt quando o turno é cortado: não é fala de ninguém."""
    return bool(texto) and texto.lstrip().startswith("[Request interrupted by user")


_RE_CMD = re.compile(r"\s*<command-name>\s*(\S+?)\s*</command-name>.*?<command-args>(.*?)</command-args>", re.S)


def pedido_por_comando(d: Any) -> str | None:
    """"/goal conserte a fila e…": comando com um texto seu dentro é pedido; "/model opus" é ajuste. Não conta como turno."""
    if not isinstance(d, dict) or d.get("type") != "user" or d.get("isMeta") or d.get("isSidechain"):
        return None
    m = _RE_CMD.match(_texto_do_conteudo((d.get("message") or {}).get("content")) or "")
    return f"{m.group(1)} {m.group(2).strip()}" if m and len(m.group(2).split()) >= 4 else None


def prompt_da_linha(d: Any) -> str | None:
    """Texto do prompt humano da linha, ou None.

    Regra única de "turno" (nº do prompt humano) para busca, metadados, leitor
    de conversa, checkpoints e bifurcar-em: `type=user`, sem isMeta, fora de
    subagente, com texto que não é tag de comando/sistema (tool_result não tem texto).
    """
    if not isinstance(d, dict) or d.get("type") != "user" or d.get("isMeta") or d.get("isSidechain"):
        return None
    texto = _texto_do_conteudo((d.get("message") or {}).get("content"))
    return texto if eh_prompt_humano(texto) else None


def linhas_completas(transcript: Path) -> Iterator[tuple[bytes, Any]]:
    """(linha bruta, JSON) de cada linha terminada em \\n; JSON None se não parseia.

    A última linha sem quebra (o Claude ainda escrevendo) fica de fora.
    """
    with open(caminho_longo(transcript), "rb") as fh:
        for bruta in fh:
            if not bruta.endswith(b"\n"):
                break
            try:
                yield bruta, json.loads(bruta)
            except ValueError:
                yield bruta, None


# ---- metadados incrementais -------------------------------------------------
#
# O painel relê a lista a cada poucos segundos e os transcripts passam de
# 100 MB. Cada arquivo guarda um estado: `offset` (fim da última linha completa
# lida), `acc` (metadados até ali), `ancora` (os bytes logo antes do offset) e
# o (mtime_ns, tamanho) do último stat. Arquivo cresceu e a âncora bate: lê só
# [offset, fim). Encolheu ou a âncora mudou (reescrito): reparse do zero. A
# última linha sem \n (o Claude ainda escrevendo) entra no resultado, mas não
# no acumulador: o offset não passa dela.
#
# O estado também vai para a tabela `meta_transcripts` do centro.db (DDL aqui,
# como co/busca.py): a partida fria lê a tabela inteira de uma vez e não
# reparseia centenas de MB. O cache persistente é acessório: erro de SQLite
# cai no cache em memória.

ANCORA_META = 256
VERSAO_META = 6  # 2: a marca de interrupção não é pedido; 3: nem o resumo da compactação; 4: "/goal …" é; 5: `fim` é a última fala; 6: último pedido mais longo. suba ao mudar `_aplicar_linha` ou `_meta_vazio`: o cache antigo é ignorado
_TRAVA_CARGA = threading.Lock()
_CACHE_META: dict[str, dict[str, Any]] = {}
_TRAVA_META = threading.Lock()
_TRAVAS_ARQUIVO: dict[str, threading.Lock] = {}

_DDL_META = """
CREATE TABLE IF NOT EXISTS meta_transcripts (
    caminho       TEXT PRIMARY KEY,
    mtime_ns      INTEGER NOT NULL,
    tamanho       INTEGER NOT NULL,
    offset        INTEGER NOT NULL,
    ancora        BLOB,
    acc_json      TEXT NOT NULL,
    versao        INTEGER NOT NULL DEFAULT 1,  -- VERSAO_META: linha de outra versão é ignorada
    atualizado_em TEXT
);
"""
_PERSIST_PREPARADO: set[str] = set()  # db_paths com a tabela criada
_PERSIST_CARREGADO: set[str] = set()  # db_paths cuja tabela já foi lida para a memória
_PERSIST_DESLIGADO = os.environ.get("CO_META_SEM_CACHE") == "1"


def _meta_vazio() -> dict[str, Any]:
    return {
        "titulo_custom": None,
        "titulo_ai": None,
        "primeiro_prompt": None,
        "ultimo_prompt": None,
        "n_prompts": 0,
        "inicio": None,
        "fim": None,
        "git_branch": None,
        "modelo": None,
        "pr_url": None,
        "pr_numero": None,
        "custo_usd": None,
        "linhas_mais": None,
        "linhas_menos": None,
    }


def _aplicar_linha(meta: dict[str, Any], d: Any) -> None:
    """Redutor único dos metadados (parse completo e incremental usam o mesmo)."""
    if not isinstance(d, dict):
        return
    tipo = d.get("type")
    ts = d.get("timestamp")
    if ts:
        meta["inicio"] = meta["inicio"] or ts
        # só fala conta: ao reabrir uma conversa parada o Claude grava linhas internas (frame-link…) com a hora de agora
        if tipo in ("user", "assistant") and not d.get("isMeta") and not d.get("isSidechain"):
            meta["fim"] = ts
    if d.get("gitBranch") and not d.get("isSidechain"):
        # Fora de repositório (ou HEAD destacado) o Claude grava "HEAD": não é branch.
        meta["git_branch"] = None if d["gitBranch"] == "HEAD" else d["gitBranch"]
    if tipo == "custom-title" and d.get("customTitle"):
        meta["titulo_custom"] = d["customTitle"]
    elif tipo == "ai-title" and d.get("aiTitle"):
        meta["titulo_ai"] = d["aiTitle"]
    elif tipo == "pr-link" and d.get("prUrl"):
        meta["pr_url"], meta["pr_numero"] = d["prUrl"], d.get("prNumber")
    elif tipo == "cost-state":
        meta["custo_usd"] = d.get("totalCostUSD", meta["custo_usd"])
        meta["linhas_mais"] = d.get("totalLinesAdded", meta["linhas_mais"])
        meta["linhas_menos"] = d.get("totalLinesRemoved", meta["linhas_menos"])
    elif tipo == "assistant" and not d.get("isSidechain"):
        modelo = (d.get("message") or {}).get("model")
        if modelo and not modelo.startswith("<"):  # "<synthetic>" = mensagem de erro
            meta["modelo"] = modelo
    elif tipo == "user":
        texto = prompt_da_linha(d)
        if texto:
            meta["n_prompts"] += 1
            if not eh_interrupcao(texto) and not d.get("isCompactSummary"):  # conta como turno (a numeração é a mesma dos checkpoints), mas não é um pedido
                meta["primeiro_prompt"] = meta["primeiro_prompt"] or resumir(texto)
                meta["ultimo_prompt"] = resumir(texto, PEDIDO_MAX)
        elif comando := pedido_por_comando(d):
            meta["ultimo_prompt"] = resumir(comando, PEDIDO_MAX)


def _json_da_linha(bruta: bytes) -> Any:
    try:
        return json.loads(bruta.decode("utf-8", errors="replace"))
    except ValueError:
        return None


def _trava_de(chave: str) -> threading.Lock:
    with _TRAVA_META:
        trava = _TRAVAS_ARQUIVO.get(chave)
        if trava is None:
            trava = _TRAVAS_ARQUIVO[chave] = threading.Lock()
        return trava


def _abrir_persistente():
    """Conexão curta ao centro.db atual (o caminho muda nos testes), ou None.

    Abre e fecha a cada uso: só há escrita quando um transcript cresceu, e uma
    conexão presa por thread do threadpool vazaria (e trava a pasta no Windows).
    """
    if _PERSIST_DESLIGADO:
        return None
    import sqlite3

    try:
        db = str(config.db_path())
        conn = sqlite3.connect(db, timeout=1.0)
    except (sqlite3.Error, OSError):
        return None
    try:
        if db not in _PERSIST_PREPARADO:
            conn.executescript(_DDL_META)
            _PERSIST_PREPARADO.add(db)
    except sqlite3.Error:
        conn.close()
        return None
    return db, conn


def fechar_cache_persistente() -> None:
    """Compatibilidade: as conexões do cache persistente já são curtas."""


def _carregar_persistente() -> None:
    """Na primeira chamada para este centro.db, lê a tabela inteira para a memória."""
    if _PERSIST_DESLIGADO:
        return
    try:
        db = str(config.db_path())
    except OSError:
        return
    if db in _PERSIST_CARREGADO:
        return
    # Trava própria durante toda a carga: outra requisição espera as linhas
    # chegarem à memória em vez de reparsear do zero.
    with _TRAVA_CARGA:
        if db in _PERSIST_CARREGADO:
            return
        try:
            par = _abrir_persistente()
            if par is None:
                return
            import sqlite3

            _db, conn = par
            try:
                linhas = conn.execute(
                    "SELECT caminho, mtime_ns, tamanho, offset, ancora, acc_json FROM meta_transcripts WHERE versao = ?",
                    (VERSAO_META,),
                ).fetchall()
            except sqlite3.Error:
                return
            finally:
                conn.close()
            for caminho, mtime_ns, tamanho, offset, ancora, acc_json in linhas:
                if caminho in _CACHE_META:
                    continue
                try:
                    acc = json.loads(acc_json)
                except ValueError:
                    continue
                _CACHE_META[caminho] = {
                    "mtime_ns": mtime_ns, "tamanho": tamanho, "offset": offset,
                    "ancora": bytes(ancora or b""), "acc": acc, "meta": None,
                }
        finally:
            _PERSIST_CARREGADO.add(db)


def _salvar_persistente(chave: str, est: dict[str, Any]) -> None:
    par = _abrir_persistente()
    if par is None:
        return
    import sqlite3

    _db, conn = par
    try:
        conn.execute(
            """INSERT INTO meta_transcripts (caminho, mtime_ns, tamanho, offset, ancora, acc_json, versao, atualizado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT(caminho) DO UPDATE SET
                   mtime_ns = excluded.mtime_ns, tamanho = excluded.tamanho, offset = excluded.offset,
                   ancora = excluded.ancora, acc_json = excluded.acc_json, versao = excluded.versao,
                   atualizado_em = excluded.atualizado_em""",
            (chave, est["mtime_ns"], est["tamanho"], est["offset"], est["ancora"],
             json.dumps(est["acc"], ensure_ascii=False), VERSAO_META),
        )
        conn.commit()
    except sqlite3.Error:
        pass
    finally:
        conn.close()


def _avancar(transcript: Path, offset: int, acc: dict[str, Any]) -> tuple[int, bytes, dict[str, Any]]:
    """Lê as linhas completas a partir de `offset` sobre `acc`.

    Devolve (novo offset, âncora, metadados com a cauda sem \\n aplicada). `acc`
    é alterado no lugar e não leva a cauda.
    """
    cauda = b""
    with open(caminho_longo(transcript), "rb") as fh:
        fh.seek(offset)
        for bruta in fh:
            if not bruta.endswith(b"\n"):
                cauda = bruta
                break
            offset += len(bruta)
            _aplicar_linha(acc, _json_da_linha(bruta))
        fh.seek(max(0, offset - ANCORA_META))
        ancora = fh.read(offset - max(0, offset - ANCORA_META))
    meta = acc
    if cauda.strip():
        meta = dict(acc)
        _aplicar_linha(meta, _json_da_linha(cauda))
    return offset, ancora, meta


def _ancora_bate(transcript: Path, offset: int, ancora: bytes) -> bool:
    try:
        with open(caminho_longo(transcript), "rb") as fh:
            fh.seek(max(0, offset - len(ancora)))
            return fh.read(len(ancora)) == ancora
    except OSError:
        return False


def ler_metadados(transcript: Path) -> dict[str, Any]:
    """Títulos (custom-title, ai-title, primeiro prompt), nº de prompts, início e fim,
    e o contexto do repositório (branch, modelo, PR, custo, linhas +/-).

    Incremental e cacheado (memória + centro.db); um parse por arquivo de cada vez.
    """
    try:
        st = os.stat(caminho_longo(transcript))
    except OSError:
        return _meta_vazio()
    chave = str(transcript)
    est = _CACHE_META.get(chave)
    if est and est["meta"] is not None and est["mtime_ns"] == st.st_mtime_ns and est["tamanho"] == st.st_size:
        return dict(est["meta"])
    _carregar_persistente()
    with _trava_de(chave):
        try:  # de novo: quem esperou a trava pode ter um stat anterior ao offset gravado
            st = os.stat(caminho_longo(transcript))
        except OSError:
            return _meta_vazio()
        est = _CACHE_META.get(chave)
        if est and est["meta"] is not None and est["mtime_ns"] == st.st_mtime_ns and est["tamanho"] == st.st_size:
            return dict(est["meta"])
        mesmo_stat = bool(est) and est["mtime_ns"] == st.st_mtime_ns and est["tamanho"] == st.st_size
        if est and st.st_size >= est["offset"] and (mesmo_stat or _ancora_bate(transcript, est["offset"], est["ancora"])):
            offset, acc = est["offset"], dict(est["acc"])
        else:
            offset, acc = 0, _meta_vazio()
        try:
            novo_offset, ancora, meta = _avancar(transcript, offset, acc)
        except OSError:
            return _meta_vazio()
        novo = {
            "mtime_ns": st.st_mtime_ns, "tamanho": st.st_size, "offset": novo_offset,
            "ancora": ancora, "acc": acc, "meta": dict(meta),
        }
        _CACHE_META[chave] = novo
        if not est or novo_offset != est["offset"] or offset == 0:
            _salvar_persistente(chave, novo)
        return dict(meta)


def _ler_metadados(transcript: Path) -> dict[str, Any]:
    """Parse completo sem cache (o mesmo redutor do incremental)."""
    try:
        _off, _anc, meta = _avancar(transcript, 0, _meta_vazio())
    except OSError:
        return _meta_vazio()
    return dict(meta)


CAMPOS_CONTEXTO = ("git_branch", "modelo", "pr_url", "pr_numero", "custo_usd", "linhas_mais", "linhas_menos")


def titulo_automatico(meta: dict[str, Any]) -> str | None:
    """custom-title (/rename no CLI) > ai-title > primeiro prompt."""
    return meta.get("titulo_custom") or meta.get("titulo_ai") or meta.get("primeiro_prompt")


def contexto(meta: dict[str, Any] | None) -> dict[str, Any]:
    """Campos de repositório da sessão; tudo None quando não há transcript."""
    meta = meta or {}
    saida = {k: meta.get(k) for k in CAMPOS_CONTEXTO}
    saida["n_prompts"] = meta.get("n_prompts") if meta else None
    return saida


def iterar_mensagens(transcript: Path, desde_byte: int = 0) -> Iterator[dict[str, Any]]:
    """Prompts humanos e texto das respostas, a partir de um byte.

    Pula isMeta, sidechain (subagentes), tool_result, tool_use e thinking. Uma
    última linha sem quebra de linha (o Claude ainda escrevendo) não é consumida: cada item
    traz `fim_byte`, o ponto seguro para retomar a leitura.
    """
    with open(transcript, "rb") as fh:
        fh.seek(desde_byte)
        pos = desde_byte
        for bruta in fh:
            if not bruta.endswith(b"\n"):
                break
            pos += len(bruta)
            try:
                d = json.loads(bruta)
            except ValueError:
                continue
            tipo = d.get("type") if isinstance(d, dict) else None
            if tipo not in ("user", "assistant") or d.get("isMeta") or d.get("isSidechain"):
                yield {"papel": None, "fim_byte": pos}
                continue
            if tipo == "user":
                texto = prompt_da_linha(d)
            else:
                texto = _texto_do_conteudo((d.get("message") or {}).get("content"))
            yield {
                "papel": tipo if texto else None,
                "texto": texto,
                "ts": d.get("timestamp"),
                "fim_byte": pos,
            }


def digest(path: Path) -> tuple[str, int, int]:
    """(sha256, linhas, bytes) do arquivo (lê tudo; o hook não usa mais, ver `espelhar`)."""
    import hashlib

    h = hashlib.sha256()
    linhas = 0
    tamanho = 0
    with open(path, "rb") as fh:
        for bloco in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloco)
            linhas += bloco.count(b"\n")
            tamanho += len(bloco)
    return h.hexdigest(), linhas, tamanho


RE_SESSAO = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")


def id_valido(session_id: Any) -> bool:
    """O id da conversa vira nome de arquivo: só letras, números, - e _ (UUID nos quatro CLIs). Nada de caminho."""
    return isinstance(session_id, str) and RE_SESSAO.fullmatch(session_id) is not None


def transcript_confiavel(caminho: Any, session_id: str) -> bool:
    """O `transcript_path` que um hook informa só vale com o nome da própria conversa e no lugar onde o Claude guarda conversas:
    `<pasta do Claude>/projects/<projeto>/<id>.jsonl`.

    Sem isso, um evento forjado faria o app copiar para a cópia de segurança, ou mostrar, um arquivo qualquer. A pasta do Claude pode ser
    outra (o perfil do PowerShell define CLAUDE_CONFIG_DIR só para a aba); de rede, só se a do app também for. A pasta do projeto pode
    ser um atalho criado pela pessoa; o arquivo, não."""
    if not isinstance(caminho, str) or not id_valido(session_id):
        return False
    def norma(p: Any) -> str:
        t = str(p)
        if t.upper().startswith("\\\\?\\UNC\\"):
            t = "\\\\" + t[8:]
        elif t.startswith("\\\\?\\"):
            t = t[4:]
        # relativo (até "C:x" e "\\x") valeria a partir da pasta em que o app está: não é caminho de conversa
        completo = t.startswith(("\\\\", "//")) or (re.match(r"[A-Za-z]:[\\/]", t) if os.name == "nt" else os.path.isabs(t))
        return caminhos.chave(os.path.abspath(t)) if completo else ""
    alvo, raiz = norma(caminho), norma(config.claude_projects_dir())
    if not alvo:
        return False
    pasta = os.path.dirname(os.path.dirname(alvo))
    lugar = pasta == raiz or (os.path.basename(pasta) == "projects" and not alvo.startswith(("\\\\", "//")))
    return (lugar and os.path.basename(alvo) == caminhos.chave(f"{session_id}.jsonl")
            and not os.path.islink(caminho_longo(Path(caminho))))


def arquivo_alheio(store: Any, caminho: Path, hub_id: int | None) -> bool:
    """O arquivo desta conversa, na hora de ler, é na verdade de outro lugar? Sim com link no próprio arquivo, ou se a pasta de conversas virou um
    atalho para a de outro projeto do Cais. Atalho da pessoa para fora do Cais (projeto que mudou de lugar) continua valendo."""
    pasta = Path(caminho).parent
    try:
        if os.path.islink(caminho) or os.stat(caminho).st_nlink > 1:
            return True
        if not (pasta.is_symlink() or pasta.is_junction()):
            return False
        real = set(Path(caminhos.chave(os.path.realpath(pasta))).parts)  # qualquer trecho: a conversa de um subagente fica mais abaixo
    except FileNotFoundError:
        return False
    except OSError:
        return True
    donos = {h["id"] for h in store.listar_hubs()
             for p in (h.get("pasta"), *(x["pasta"] for x in store.pastas_workspace(h["id"])))
             if p and caminhos.chave(slug_da_pasta(p)) in real}
    return bool(donos) and hub_id not in donos


def caminho_espelho(hub_nome: str | None, session_id: str) -> Path:
    if not id_valido(session_id):
        raise ValueError("session_id inválido")
    pasta_hub = re.sub(r"[^A-Za-z0-9._-]", "_", hub_nome or "_sem_hub")
    destino = config.espelhos_dir() / pasta_hub
    destino.mkdir(parents=True, exist_ok=True)
    return destino / f"{session_id}.jsonl"


ANCORA_ESPELHO = 4096
BLOCO_COPIA = 1 << 20


def _contar_linhas(fh, inicio: int, fim: int) -> int:
    fh.seek(inicio)
    restante, linhas = fim - inicio, 0
    while restante > 0:
        bloco = fh.read(min(BLOCO_COPIA, restante))
        if not bloco:
            break
        linhas += bloco.count(b"\n")
        restante -= len(bloco)
    return linhas


def linhas_ate(fh, tamanho: int, base: tuple[int, int] | None = None) -> int:
    """Nº de \\n nos primeiros `tamanho` bytes. `base=(bytes, linhas)` do último ponto evita recontar o começo, se ele
    ainda termina numa linha inteira (o arquivo só cresceu)."""
    if base and 0 < base[0] <= tamanho:
        fh.seek(base[0] - 1)
        if fh.read(1) == b"\n":
            return base[1] + _contar_linhas(fh, base[0], tamanho)
    return _contar_linhas(fh, 0, tamanho)


def _prefixo_bate(origem, espelho_fh, tamanho_espelho: int) -> bool:
    """O espelho é prefixo do transcript? Compara o começo e o fim do espelho (âncoras).

    O transcript do Claude só cresce por append; reescrita (fixture, /clear que
    reaproveita arquivo, restauração) muda as âncoras e força a cópia completa.
    """
    n = min(ANCORA_ESPELHO, tamanho_espelho)
    for pos in sorted({0, tamanho_espelho - n}):
        origem.seek(pos)
        espelho_fh.seek(pos)
        if origem.read(n) != espelho_fh.read(n):
            return False
    return True


def espelhar(transcript: Path, espelho: Path, base: tuple[int, int] | None = None) -> dict[str, Any]:
    """Atualiza a cópia de segurança do transcript; devolve {modo, bytes, linhas}.

    - `igual`: o espelho já tem o tamanho do transcript e as âncoras batem.
    - `incremental`: o transcript cresceu e o espelho é prefixo dele: grava só
      [tamanho do espelho, tamanho do transcript), no offset explícito (dois
      hooks simultâneos regravam os mesmos bytes em vez de duplicar).
    - `completo`: não há espelho, o transcript encolheu ou mudou: tmp + replace.

    `linhas` é o nº exato de \\n no espelho. `base=(bytes, linhas)` de um estado
    anterior do mesmo arquivo (o último checkpoint) evita recontar o começo.
    Um arquivo por vez (trava pelo caminho do espelho).
    """
    espelho = Path(espelho)
    espelho.parent.mkdir(parents=True, exist_ok=True)
    with _trava_de("espelho:" + str(espelho)):
        with open(caminho_longo(transcript), "rb") as origem:
            tamanho = os.fstat(origem.fileno()).st_size
            try:
                tam_espelho = os.stat(espelho).st_size
            except OSError:
                tam_espelho = -1
            if 0 < tam_espelho <= tamanho:
                with open(espelho, "r+b") as dst:
                    if _prefixo_bate(origem, dst, tam_espelho):
                        modo = "igual"
                        if tamanho > tam_espelho:
                            modo = "incremental"
                            origem.seek(tam_espelho)
                            dst.seek(tam_espelho)
                            restante = tamanho - tam_espelho
                            while restante > 0:
                                bloco = origem.read(min(BLOCO_COPIA, restante))
                                if not bloco:
                                    break
                                dst.write(bloco)
                                restante -= len(bloco)
                            dst.flush()
                        final = dst.seek(0, os.SEEK_END)
                        if base is not None and 0 <= base[0] <= final:
                            linhas = base[1] + _contar_linhas(dst, base[0], final)
                        else:
                            linhas = _contar_linhas(dst, 0, final)
                        return {"modo": modo, "bytes": final, "linhas": linhas}
            # cópia completa (conta as linhas no caminho)
            tmp = espelho.with_suffix(".jsonl.tmp")
            origem.seek(0)
            copiados = linhas = 0
            with open(tmp, "wb") as dst:
                while True:
                    bloco = origem.read(BLOCO_COPIA)
                    if not bloco:
                        break
                    dst.write(bloco)
                    copiados += len(bloco)
                    linhas += bloco.count(b"\n")
        os.replace(tmp, espelho)
        return {"modo": "completo", "bytes": copiados, "linhas": linhas}


def restaurar_se_preciso(pasta_hub: str, session_id: str, espelho_path: str | None) -> bool:
    """Se o Claude já limpou o transcript original, devolve o espelho ao lugar.

    Retorna True quando restaurou.
    """
    original = caminho_longo(transcript_esperado(pasta_hub, session_id))
    if original.exists() or not espelho_path or not Path(espelho_path).exists():
        return False
    import shutil

    original.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(espelho_path, original)
    return True


def _iso_mtime(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")


def arquivos_externos(pasta_hub: str, conhecidas: set[str]) -> list[tuple[Path, float]]:
    """(transcript, mtime) da pasta do hub que o app não abriu; nenhum arquivo é lido."""
    saida = []
    try:
        for arquivo in dir_projeto(pasta_hub).glob("*.jsonl"):
            if arquivo.stem not in conhecidas:
                saida.append((arquivo, arquivo.stat().st_mtime))
    except OSError:  # pasta que não existe, ou conversa apagada no meio
        pass
    return saida


def sessao_externa(arquivo: Path) -> dict[str, Any] | None:
    """A linha de uma conversa que o app não abriu; None se ela não tem pedido nenhum."""
    meta = ler_metadados(arquivo)
    if meta["n_prompts"] == 0 and not meta["titulo_custom"]:
        return None
    return {
        **contexto(meta),
        "session_id": arquivo.stem,
        "titulo": titulo_automatico(meta),
        "titulo_manual": False,
        "origem": "externa",
        "iniciada_em": meta["inicio"],
        "encerrada_em": None,
        "ultimo_evento_em": meta["fim"] or _iso_mtime(arquivo),
        "n_checkpoints": 0,
        "transcript_path": str(arquivo),
        "pai_session_id": None,
        "grupo_id": None,
        "arquivada": False,
        "ordem_grupo": 0,
    }


def sessoes_externas(pasta_hub: str, conhecidas: set[str]) -> list[dict[str, Any]]:
    """Transcripts da pasta do hub que o app não abriu (sem hook, sem checkpoint)."""
    saida = [s for arquivo, _ in arquivos_externos(pasta_hub, conhecidas) if (s := sessao_externa(arquivo)) is not None]
    saida.sort(key=lambda s: s["ultimo_evento_em"] or "", reverse=True)
    return saida


# ---- leitor de conversa (sem retomar) ---------------------------------------

TEXTO_CONVERSA_MAX = 100_000  # por mensagem
RESUMO_FERRAMENTA_MAX = 120
_CACHE_CONVERSA: dict[str, tuple[float, int, dict[str, Any]]] = {}
_CACHE_CONVERSA_MAX = 8
_TRAVA_CACHE_CONVERSA = threading.Lock()  # rotas síncronas rodam num threadpool


def _relativo(caminho: str, base: str | None) -> str:
    """Caminho relativo à pasta da sessão quando está dentro dela (com '/')."""
    if base:
        try:
            rel = os.path.relpath(caminho, base)
        except ValueError:  # outro drive
            return caminho
        if not rel.startswith(".."):
            return rel.replace("\\", "/")
    return caminho


def resumo_ferramenta(nome: str, entrada: Any, base: str | None = None) -> str:
    """Uma linha para a ferramenta chamada (ex.: 'Bash: git status', 'Edit: co/store.py')."""
    e = entrada if isinstance(entrada, dict) else {}
    detalhe: Any = None
    if nome in ("Bash", "PowerShell"):
        detalhe = next((ln for ln in str(e.get("command") or "").splitlines() if ln.strip()), None)
    elif e.get("file_path") or e.get("notebook_path"):
        detalhe = _relativo(str(e.get("file_path") or e.get("notebook_path")), base)
    elif nome in ("Grep", "Glob"):
        detalhe = e.get("pattern")
        if detalhe and e.get("path"):
            detalhe = f"{detalhe} em {_relativo(str(e['path']), base)}"
    elif nome in ("Agent", "Task"):
        detalhe = e.get("description") or e.get("subagent_type")
    elif nome == "TodoWrite" and isinstance(e.get("todos"), list):
        detalhe = f"{len(e['todos'])} itens"
    else:
        for chave in ("description", "skill", "url", "query", "command", "pattern", "path", "prompt", "name"):
            if isinstance(e.get(chave), str) and e[chave].strip():
                detalhe = e[chave]
                break
    texto = f"{nome}: {' '.join(str(detalhe).split())}" if detalhe else nome
    return resumir(texto, RESUMO_FERRAMENTA_MAX) or nome


def _cortar_texto(texto: str) -> str:
    return texto if len(texto) <= TEXTO_CONVERSA_MAX else texto[: TEXTO_CONVERSA_MAX - 1] + "…"


def _nova_resposta(turno: int, ts: str | None) -> dict[str, Any]:
    return {"turno": turno, "ts": ts, "papel": "assistant", "texto": "", "ferramentas": []}


def _analisar_conversa(transcript: Path) -> dict[str, Any]:
    """Um passe: mensagens por turno e nº de prompts ao fim de cada linha."""
    itens: list[dict[str, Any]] = []
    prompts_ate: list[int] = [0]  # prompts_ate[i] = prompts humanos nas i primeiras linhas
    turno = 0
    atual: dict[str, Any] | None = None  # resposta do assistente em montagem
    for _bruta, d in linhas_completas(transcript):
        prompt = prompt_da_linha(d)
        if prompt is not None:
            turno += 1
            itens.append({"turno": turno, "ts": d.get("timestamp"), "papel": "user",
                          "texto": _cortar_texto(prompt), "ferramentas": []})
            atual = None
        elif (
            isinstance(d, dict) and d.get("type") == "assistant" and turno > 0
            and not d.get("isSidechain") and not d.get("isMeta")
        ):
            conteudo = (d.get("message") or {}).get("content")
            blocos = [{"type": "text", "text": conteudo}] if isinstance(conteudo, str) else (conteudo or [])
            for b in blocos:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and (b.get("text") or "").strip():
                    # texto depois de ferramentas abre outra mensagem: mantém a ordem
                    if atual is None or atual["ferramentas"]:
                        atual = _nova_resposta(turno, d.get("timestamp"))
                        itens.append(atual)
                    atual["texto"] = _cortar_texto((atual["texto"] + "\n\n" + b["text"]).strip("\n"))
                elif b.get("type") == "tool_use":
                    if atual is None:
                        atual = _nova_resposta(turno, d.get("timestamp"))
                        itens.append(atual)
                    nome = b.get("name") or "?"
                    atual["ferramentas"].append(
                        {"nome": nome, "resumo": resumo_ferramenta(nome, b.get("input"), d.get("cwd"))}
                    )
        prompts_ate.append(turno)
    return {"total_turnos": turno, "itens": itens, "prompts_ate": prompts_ate}


def analisar_conversa(transcript: Path) -> dict[str, Any]:
    """Cacheado por (mtime, tamanho): o leitor pagina a mesma sessão várias vezes."""
    st = os.stat(caminho_longo(transcript))
    chave = str(transcript)
    em_cache = _CACHE_CONVERSA.get(chave)
    if em_cache and em_cache[0] == st.st_mtime and em_cache[1] == st.st_size:
        return em_cache[2]
    res = _analisar_conversa(transcript)
    with _TRAVA_CACHE_CONVERSA:
        _CACHE_CONVERSA.pop(chave, None)
        while len(_CACHE_CONVERSA) >= _CACHE_CONVERSA_MAX:
            _CACHE_CONVERSA.pop(next(iter(_CACHE_CONVERSA)))
        _CACHE_CONVERSA[chave] = (st.st_mtime, st.st_size, res)
    return res


def pagina_conversa(
    analise: dict[str, Any], desde_turno: int = 1, limite: int = 50, ate_turno: int | None = None
) -> list[dict[str, Any]]:
    """Mensagens dos turnos [desde_turno, desde_turno + limite - 1], sem passar de ate_turno."""
    fim = desde_turno + max(limite, 1) - 1
    if ate_turno is not None:
        fim = min(fim, ate_turno)
    return [
        dict(m, ferramentas=[dict(f) for f in m["ferramentas"]])
        for m in analise["itens"]
        if desde_turno <= m["turno"] <= fim
    ]


def turno_ao_fim_da_linha(analise: dict[str, Any], linhas: int) -> int | None:
    """Turno da conversa quando o transcript tinha `linhas` linhas (checkpoint); None se não cabe."""
    prompts_ate = analise["prompts_ate"]
    if linhas < 0 or linhas >= len(prompts_ate):
        return None
    return prompts_ate[linhas]


# ---- bifurcar num turno -----------------------------------------------------

# Metadados do pai que não pertencem ao fork: o título do pai venceria o "↳ … (turno N)".
_TIPOS_FORA_DO_FORK = {"custom-title", "ai-title", "agent-name"}


def bifurcar_no_turno(origem: Path, destino: Path, turno: int, novo_id: str) -> dict[str, int]:
    """Grava em `destino` o prefixo de `origem` até o fim do turno pedido, como a sessão `novo_id`.

    O transcript é uma cadeia por parentUuid; o turno N+1 começa no prompt
    humano seguinte, cujo parentUuid aponta para a última linha do turno N.
    Cortar antes desse prompt mantém a cadeia inteira. Saem também o
    file-history-snapshot e o last-prompt que apontam para depois do corte e
    os títulos do pai; `sessionId`/`session_id` são reescritos em toda linha.
    Levanta ValueError se o turno não existe.
    """
    linhas = [d for _b, d in linhas_completas(origem)]
    inicios = [i for i, d in enumerate(linhas) if prompt_da_linha(d) is not None]
    if turno < 1 or turno > len(inicios):
        raise ValueError(M("conversa.turno_inexistente", total=len(inicios), turno=turno))
    corte = inicios[turno] if turno < len(inicios) else len(linhas)
    prefixo = [d for d in linhas[:corte] if isinstance(d, dict)]
    uuids = {d["uuid"] for d in prefixo if d.get("uuid")}
    saida = []
    for d in prefixo:
        tipo = d.get("type")
        if tipo in _TIPOS_FORA_DO_FORK:
            continue
        if tipo == "file-history-snapshot" and d.get("messageId") and d["messageId"] not in uuids:
            continue
        if d.get("leafUuid") and d["leafUuid"] not in uuids:
            continue
        d = dict(d)
        for chave in ("sessionId", "session_id"):
            if chave in d:
                d[chave] = novo_id
        saida.append(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n")
    destino = caminho_longo(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".jsonl.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.writelines(saida)
    os.replace(tmp, destino)
    return {"linhas": len(saida), "turno": turno, "total_turnos": len(inicios)}


# ---- arquivos tocados pelo agente (painel de arquivos) ------------------------
#
# Edit/Write/MultiEdit/NotebookEdit no transcript: caminho, nº de edições e horário.
# Um tool_use cujo tool_result volta com is_error (permissão negada, old_string não
# achado) não conta — e o resultado pode chegar numa leitura posterior (incremental):
# os ids sem resultado ficam em `pendentes` até lá.

FERRAMENTAS_DE_ARQUIVO = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def _arquivos_vazio() -> dict[str, Any]:
    return {"arquivos": {}, "pendentes": {}}


def _chave_arquivo(caminho: str) -> str:
    return caminhos.chave(os.path.normpath(caminho))


def aplicar_linha_arquivos(acc: dict[str, Any], d: Any) -> None:
    """Redutor: um tool_use de arquivo entra pendente; o tool_result confirma (ou descarta, se erro)."""
    if not isinstance(d, dict):
        return
    conteudo = (d.get("message") or {}).get("content")
    if not isinstance(conteudo, list):
        return
    if d.get("type") == "assistant":
        for b in conteudo:
            if not isinstance(b, dict) or b.get("type") != "tool_use" or b.get("name") not in FERRAMENTAS_DE_ARQUIVO:
                continue
            e = b.get("input") if isinstance(b.get("input"), dict) else {}
            caminho = e.get("file_path") or e.get("notebook_path")
            if not isinstance(caminho, str) or not caminho.strip():
                continue
            caminho = caminho.strip()
            if not os.path.isabs(caminho) and d.get("cwd"):
                caminho = os.path.join(str(d["cwd"]), caminho)
            caminho = os.path.normpath(caminho)
            mais, menos = contar_linhas(b["name"], e)
            op = {"caminho": caminho, "ferramenta": b["name"], "ts": d.get("timestamp"), "turno": acc.get("turno", 0),
                  "mais": mais, "menos": menos}
            if _troca_em_todas(b["name"], e):
                op["aprox"] = True  # replace_all: o transcript não diz quantas ocorrências foram trocadas
            if b.get("id"):
                acc["pendentes"][b["id"]] = op
            else:  # sem id não há como casar o resultado: conta direto
                _confirmar_op(acc, op)
    elif d.get("type") == "user":
        resultados = [b for b in conteudo if isinstance(b, dict) and b.get("type") == "tool_result"]
        # Claude Code: `toolUseResult.type` do Write diz se o arquivo nasceu ("create") ou foi reescrito
        # ("update"); só vale para a linha com um único tool_result (o campo é da linha, não do bloco)
        tur = d.get("toolUseResult")
        tipo_write = tur.get("type") if isinstance(tur, dict) and len(resultados) == 1 else None
        for b in resultados:
            op = acc["pendentes"].pop(b.get("tool_use_id"), None)
            if op is not None and not b.get("is_error"):
                if op["ferramenta"] == "Write" and tipo_write in ("create", "update"):
                    op["write"] = tipo_write
                _confirmar_op(acc, op)


def _linhas(texto: Any) -> list[str]:
    if not isinstance(texto, str) or not texto:
        return []
    partes = texto.replace("\r\n", "\n").split("\n")
    return partes[:-1] if partes[-1] == "" else partes


def _n_linhas(texto: Any) -> int:
    if not isinstance(texto, str) or not texto:
        return 0
    return texto.count("\n") + (0 if texto.endswith("\n") else 1)


def _contar_troca(antes: Any, depois: Any) -> tuple[int, int]:
    """(+, −) de uma troca old_string → new_string: as linhas iguais no começo e no fim não contam."""
    a, d = _linhas(antes), _linhas(depois)
    i = 0
    while i < len(a) and i < len(d) and a[i] == d[i]:
        i += 1
    j = 0
    while j < len(a) - i and j < len(d) - i and a[-1 - j] == d[-1 - j]:
        j += 1
    return len(d) - i - j, len(a) - i - j


def contar_linhas(ferramenta: str, entrada: dict[str, Any]) -> tuple[int, int]:
    """Linhas (+, −) de um tool_use de arquivo, só do que está no próprio transcript.

    Edit: old_string/new_string; MultiEdit: a soma das edits; Write e NotebookEdit: o conteúdo novo
    entra todo como + (o que havia antes não está no transcript). Campo ausente ou de outro tipo = 0.
    """
    if ferramenta == "Edit":
        return _contar_troca(entrada.get("old_string"), entrada.get("new_string"))
    if ferramenta == "MultiEdit":
        mais = menos = 0
        for ed in entrada.get("edits") if isinstance(entrada.get("edits"), list) else []:
            if isinstance(ed, dict):
                m, n = _contar_troca(ed.get("old_string"), ed.get("new_string"))
                mais, menos = mais + m, menos + n
        return mais, menos
    if ferramenta == "Write":
        return _n_linhas(entrada.get("content")), 0
    if ferramenta == "NotebookEdit":
        return _n_linhas(entrada.get("new_source")), 0
    return 0, 0


def _troca_em_todas(ferramenta: str, entrada: dict[str, Any]) -> bool:
    if ferramenta == "Edit":
        return entrada.get("replace_all") is True
    if ferramenta == "MultiEdit" and isinstance(entrada.get("edits"), list):
        return any(isinstance(ed, dict) and ed.get("replace_all") is True for ed in entrada["edits"])
    return False


def _confirmar_op(acc: dict[str, Any], op: dict[str, Any]) -> None:
    chave = _chave_arquivo(op["caminho"])
    item = acc["arquivos"].get(chave)
    if item is None:
        item = acc["arquivos"][chave] = {
            "caminho": op["caminho"], "edicoes": 0, "primeiro_em": op["ts"], "ultimo_em": op["ts"],
            "criado": op["ferramenta"] == "Write" and op.get("write") != "update", "ferramentas": [],
            "adicionadas": 0, "removidas": 0, "linhas_aprox": False,
        }
    # +/− do transcript: um Write sobre arquivo que já existia não diz o que saiu (a contagem vira estimativa).
    # Só é exato o Write que comprovadamente criou o arquivo (toolUseResult "create") como primeira operação.
    if op.get("aprox") or op["ferramenta"] == "NotebookEdit" or (
            op["ferramenta"] == "Write" and (item["edicoes"] or op.get("write") != "create")):
        item["linhas_aprox"] = True
    item["adicionadas"] = item.get("adicionadas", 0) + _int0(op.get("mais"))
    item["removidas"] = item.get("removidas", 0) + _int0(op.get("menos"))
    item["edicoes"] += 1
    item["ultimo_em"] = op["ts"] or item["ultimo_em"]
    item["turno"] = op.get("turno", 0)  # turno (nº do prompt humano) da última edição: filtro "neste turno"
    if isinstance(acc.get("confirmados"), list):  # o passe do Bordo conta arquivos por turno
        acc["confirmados"].append((chave, item["turno"]))
    if op["ferramenta"] not in item["ferramentas"]:
        item["ferramentas"].append(op["ferramenta"])


def _int0(v: Any) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def extrair_arquivos(linhas: Any, acc: dict[str, Any] | None = None) -> dict[str, Any]:
    """Aplica o redutor a um iterável de linhas já parseadas (dict) e devolve o acumulador."""
    acc = acc if acc is not None else _arquivos_vazio()
    for d in linhas:
        aplicar_linha_arquivos(acc, d)
    return acc


def arquivos_tocados(transcript: Path, base: str | None = None) -> list[dict[str, Any]]:
    """Arquivos que o agente editou/criou na conversa, do mais recente ao mais antigo.

    Incremental como os metadados: o transcript só cresce; encolheu (reescrito) = relê do zero.
    `base` (pasta do Projeto) dá o caminho relativo e marca o que está fora dela.
    """
    from . import bordo  # o passe do Bordo (incremental, com estado no centro.db) é o único leitor

    estado = bordo.ler(transcript, esperar=True)  # passe frio em outra thread: espera, não responde []
    if estado is None:
        return []
    return formatar_arquivos(estado["arquivos"].values(), base)


def formatar_arquivos(arquivos: Any, base: str | None = None) -> list[dict[str, Any]]:
    """Itens do acumulador → lista para o front: relativo ao Projeto, pasta/nome, mais recente primeiro."""
    itens = [dict(v, ferramentas=list(v["ferramentas"])) for v in arquivos]
    base = os.path.normpath(base) if base else None
    bases = caminhos.chaves_da_pasta(base) if base else []
    for it in itens:
        alvo = _chave_arquivo(it["caminho"])
        raiz = caminhos.raiz_de(alvo, bases)
        dentro = raiz is not None
        rel = _relativo(it["caminho"], base) if dentro else it["caminho"]
        if dentro and rel == it["caminho"]:  # outra caixa, outra forma do acento ou a pasta de verdade de um link: conta as partes
            rel = "/".join(Path(it["caminho"]).parts[len(Path(raiz).parts):]) or "."
        it["relativo"] = rel if dentro else it["caminho"].replace("\\", "/")
        it["dentro_do_projeto"] = dentro
        pasta, _, nome = it["relativo"].rpartition("/")
        it["pasta"], it["nome"] = pasta, nome
    itens.sort(key=lambda x: x["ultimo_em"] or "", reverse=True)
    return itens
