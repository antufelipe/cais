"""Modo Chat da aba: a conversa como itens incrementais e os pedidos de permissão que o chat responde.

O PTY continua sendo a fonte da verdade (o terminal fica montado por baixo). Aqui ficam:

- `normalizar(linha)`: uma linha do transcript JSONL do Claude Code vira 0..N itens do chat
  (`user`, `texto`, `ferramenta`, `resultado`, `sistema`). Itens têm `id` estável: o `resultado` usa o
  `tool_use_id` da `ferramenta` e o front remenda a linha da ferramenta em vez de redesenhar.
- `janela(path, fim, turnos)`: os itens dos últimos N turnos antes de `fim`, lendo o arquivo de trás
  para a frente (um transcript de 100 MB não é lido inteiro ao abrir o chat). `inicio` volta junto: é o
  ponto do "carregar anteriores".
- `Cauda`: leitura incremental por offset com âncora (arquivo reescrito ou encolhido = reinício), mais a
  atividade dos subagentes (`<sessão>/subagents/agent-*.jsonl`) em itens `subagente` compactos.
- `Pendentes` + `segurar`: o PermissionRequest do hook HTTP (`POST /api/hook/permissao`). O pedido fica
  visível no chat; só um clique explícito devolve allow/deny ao Claude. Prazo, terminal respondido, chat
  fechado ou aba fechada devolvem `{}` (o menu do TUI decide, como sem o Cais).

Tudo com teto de tamanho: nada de `originalFile`, conteúdo inteiro de Write, base64 de imagem ou stdout sem fim.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from . import sessions

TURNOS_INICIAIS = 12
TURNOS_ANTERIORES = 12
BLOCO_REVERSO = 256 * 1024
JANELA_MAX_BYTES = 4 * 1024 * 1024  # uma janela (inicial ou "anteriores") nunca lê mais que isto do arquivo
LINHA_PROMPT_MAX = 1024 * 1024  # linha maior que isto não é prompt humano: a leitura reversa não a guarda
LER_MAX = 16 * 1024 * 1024  # por leitura da cauda; o resto vem na próxima
ANCORA = 64
TEXTO_MAX = 60_000
SAIDA_MAX = 4000
SAIDA_CABECA = 3000
CAMPO_MAX = 6000
JSON_MAX = 2000
PATCH_LINHAS_MAX = 400
LINHA_MAX = 400
TODOS_MAX = 60
EDICOES_MAX = 20
OPCOES_MAX = 12
PERGUNTAS_MAX = 4
SUBAGENTES_MAX = 20
SUBAGENTE_CAUDA = 64 * 1024

# Ferramentas que o hook nunca responde: a resposta vai por tecla (número da opção) ou fica no terminal.
SO_TECLA = ("AskUserQuestion", "ExitPlanMode")
PRAZO_PERMISSAO_S = 300.0  # < timeout do hook (co/launcher.py: TIMEOUT_PERMISSAO)
MENSAGEM_NEGAR = "The user denied this tool call from the Cais chat."
ORIENTACAO_MAX = 2000

_RE_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
_RE_TAG = re.compile(r"<([a-z-]+)>(.*?)</\1>", re.S)


# ---- cortes ------------------------------------------------------------------------------------------

def _cortar(valor: Any, limite: int) -> str:
    texto = "" if valor is None else str(valor)
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def _saida(texto: str) -> tuple[str, bool]:
    """Cabeça e cauda de uma saída longa (o fim de um comando costuma importar)."""
    if len(texto) <= SAIDA_MAX:
        return texto, False
    cauda = SAIDA_MAX - SAIDA_CABECA
    return texto[:SAIDA_CABECA] + "\n…\n" + texto[-cauda:], True


def assinatura(nome: Any, entrada: Any) -> str:
    """Liga o pedido do hook (sem tool_use_id) à linha tool_use do transcript: nome + campo principal."""
    e = entrada if isinstance(entrada, dict) else {}
    chave = next((str(e[k]) for k in ("command", "file_path", "notebook_path", "url", "pattern", "query",
                                       "description", "plan") if e.get(k)), "")
    if not chave and nome == "AskUserQuestion":
        qs = e.get("questions") if isinstance(e.get("questions"), list) else []
        chave = "|".join(str(q.get("question")) for q in qs if isinstance(q, dict))
    return hashlib.sha1(f"{nome}\x00{chave}".encode("utf-8", "replace")).hexdigest()[:12]


def entrada_resumida(nome: str, e: Any) -> dict[str, Any]:
    """O que o chat mostra da entrada de uma ferramenta (com teto por campo)."""
    if not isinstance(e, dict):
        return {}
    def campos(*nomes: str, limite: int = CAMPO_MAX) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k in nomes:
            v = e.get(k)
            if isinstance(v, bool) or isinstance(v, (int, float)):
                out[k] = v
            elif v:
                out[k] = _cortar(v, limite)
        return out

    if nome in ("Bash", "PowerShell"):
        return campos("command", "description", "run_in_background", "timeout")
    if nome == "Edit":
        return campos("file_path", "old_string", "new_string", "replace_all")
    if nome == "MultiEdit":
        edicoes = [
            {"old_string": _cortar(x.get("old_string"), CAMPO_MAX // 2), "new_string": _cortar(x.get("new_string"), CAMPO_MAX // 2)}
            for x in (e.get("edits") or [])[:EDICOES_MAX] if isinstance(x, dict)
        ]
        return {**campos("file_path"), "edits": edicoes, "n_edits": len(e.get("edits") or [])}
    if nome == "Write":
        conteudo = str(e.get("content") or "")
        return {**campos("file_path"), "content": _cortar(conteudo, CAMPO_MAX), "linhas": conteudo.count("\n") + (1 if conteudo and not conteudo.endswith("\n") else 0)}
    if nome == "NotebookEdit":
        return campos("notebook_path", "new_source", "edit_mode", "cell_type")
    if nome == "TodoWrite":
        return {"todos": _todos(e.get("todos"))}
    if nome == "AskUserQuestion":
        return {"questions": perguntas(e.get("questions"))}
    if nome == "ExitPlanMode":
        return campos("plan", limite=TEXTO_MAX)
    if nome == "Read":
        return campos("file_path", "offset", "limit")
    if nome in ("Grep", "Glob"):
        return campos("pattern", "path", "glob", "type", "output_mode")
    if nome in ("Agent", "Task"):
        return {**campos("description", "subagent_type", "run_in_background"), **campos("prompt", limite=JSON_MAX)}
    if nome in ("WebFetch", "WebSearch"):
        return campos("url", "query", "prompt", limite=JSON_MAX)
    if nome == "Skill":
        return campos("skill", "args", limite=JSON_MAX)
    try:
        bruto = json.dumps(e, ensure_ascii=False, indent=1)
    except (TypeError, ValueError):
        bruto = str(e)
    return {"json": _cortar(bruto, JSON_MAX)}


def _todos(lista: Any) -> list[dict[str, Any]]:
    out = []
    for t in (lista or [])[:TODOS_MAX] if isinstance(lista, list) else []:
        if isinstance(t, dict):
            out.append({"content": _cortar(t.get("content") or t.get("activeForm"), 300),
                        "status": t.get("status") if t.get("status") in ("pending", "in_progress", "completed") else "pending"})
    return out


def perguntas(lista: Any) -> list[dict[str, Any]]:
    """questions[] do AskUserQuestion (do transcript ou do payload do hook), com teto."""
    out = []
    for q in (lista or [])[:PERGUNTAS_MAX] if isinstance(lista, list) else []:
        if not isinstance(q, dict):
            continue
        opcoes = [
            {"label": _cortar(o.get("label"), 200), "description": _cortar(o.get("description"), 400)}
            for o in (q.get("options") or [])[:OPCOES_MAX] if isinstance(o, dict)
        ]
        out.append({"question": _cortar(q.get("question"), 1000), "header": _cortar(q.get("header"), 60),
                    "multiSelect": bool(q.get("multiSelect")), "options": opcoes})
    return out


def _patch(hunks: Any) -> tuple[list[dict[str, Any]], bool]:
    out, total, cortado = [], 0, False
    for h in hunks if isinstance(hunks, list) else []:
        if not isinstance(h, dict):
            continue
        linhas = [str(x)[:LINHA_MAX] for x in (h.get("lines") or []) if isinstance(x, str)]
        if total + len(linhas) > PATCH_LINHAS_MAX:
            linhas = linhas[: max(0, PATCH_LINHAS_MAX - total)]
            cortado = True
        total += len(linhas)
        out.append({"oldStart": h.get("oldStart"), "newStart": h.get("newStart"), "lines": linhas})
        if cortado:
            break
    return out, cortado


def _texto_resultado(conteudo: Any) -> tuple[str, int]:
    if isinstance(conteudo, str):
        return conteudo, 0
    partes, imagens = [], 0
    for b in conteudo if isinstance(conteudo, list) else []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            partes.append(str(b.get("text") or ""))
        elif b.get("type") == "image":
            imagens += 1
        elif b.get("type") == "tool_reference" and b.get("tool_name"):
            partes.append(str(b["tool_name"]))
    return "\n".join(partes), imagens


def resultado(bloco: dict[str, Any], tur: Any) -> dict[str, Any]:
    """tool_result (+ toolUseResult da linha, quando é dele) como remendo da linha da ferramenta."""
    item: dict[str, Any] = {"k": "resultado", "id": bloco.get("tool_use_id"), "erro": bool(bloco.get("is_error"))}
    texto, imagens = _texto_resultado(bloco.get("content"))
    if imagens:
        item["imagens"] = imagens
    if isinstance(tur, dict):
        if isinstance(tur.get("structuredPatch"), list) and tur["structuredPatch"]:
            item["patch"], cortado = _patch(tur["structuredPatch"])
            if cortado:
                item["patch_cortado"] = True
        if tur.get("type") == "create":
            item["criado"] = True
        if "stdout" in tur or "stderr" in tur:
            texto = "\n".join(x for x in (str(tur.get("stdout") or ""), str(tur.get("stderr") or "")) if x) or texto
            if tur.get("interrupted"):
                item["interrompido"] = True
        if isinstance(tur.get("answers"), dict):
            item["respostas"] = {_cortar(k, 300): _cortar(v, 500) for k, v in list(tur["answers"].items())[:PERGUNTAS_MAX]}
        if tur.get("agentId"):
            item["agente"] = str(tur["agentId"])
        if tur.get("status") == "async_launched" or tur.get("isAsync"):
            item["fundo"] = True
        if tur.get("runId"):  # Workflow lançado: liga a linha da ferramenta ao rodapé de tarefas (co/chat_tarefas.py)
            item["run"] = _cortar(tur["runId"], 80)
            if tur.get("taskId"):
                item["tarefa"] = _cortar(tur["taskId"], 80)
        if isinstance(tur.get("newTodos"), list):
            item["todos"] = _todos(tur["newTodos"])
    texto = _RE_ANSI.sub("", texto)
    if texto:
        item["saida"], cortada = _saida(texto)
        if cortada:
            item["saida_cortada"] = len(texto)
    return item


def _comando(texto: str) -> str | None:
    """'/model opus' de um <command-name>/model</command-name><command-args>opus</command-args>."""
    tags = dict((m.group(1), m.group(2).strip()) for m in _RE_TAG.finditer(texto))
    nome = tags.get("command-name")
    if not nome:
        return None
    return f"{nome} {tags.get('command-args', '')}".strip()


def _stdout_comando(texto: str) -> str | None:
    tags = dict((m.group(1), m.group(2)) for m in _RE_TAG.finditer(texto))
    saida = tags.get("local-command-stdout") or tags.get("local-command-stderr")
    return _RE_ANSI.sub("", saida).strip() if saida else None


_RE_RUN = re.compile(r"\bwf_[0-9a-f]{6,12}-[0-9a-f]{2,6}\b")


def _dados_notificacao(texto: str, resumo: str) -> dict[str, Any]:
    """task-id, tool-use-id, status e runId de um <task-notification> (o rodapé de tarefas usa para saber o
    que acabou, parou ou falhou). `espera`: o agente parou, mas com trabalho de fundo dele ainda rodando."""
    out: dict[str, Any] = {}
    cabeca = texto[:2000]  # as tags vêm antes do <result> (que pode ser longo)
    for tag, chave in (("task-id", "tarefa"), ("tool-use-id", "uso"), ("status", "estado")):
        m = re.search(rf"<{tag}>(.*?)</{tag}>", cabeca, re.S)
        if m and m.group(1).strip():
            out[chave] = _cortar(m.group(1).strip(), 80)
    fim_res = texto.rfind("</result>")
    run = _RE_RUN.search(resumo) or _RE_RUN.search(texto[fim_res:] if fim_res >= 0 else texto[:8000])
    if run:
        out["run"] = run.group(0)
    if "waiting on its own background work" in resumo:
        out["espera"] = True
    return out


def normalizar(d: Any) -> list[dict[str, Any]]:
    """Uma linha do transcript → itens do chat (lista vazia: ruído, metadado, subagente inline)."""
    if not isinstance(d, dict) or d.get("isSidechain"):
        return []
    tipo = d.get("type")
    uid = str(d.get("uuid") or "")
    ts = d.get("timestamp")
    msg = d.get("message") if isinstance(d.get("message"), dict) else {}
    conteudo = msg.get("content")
    if tipo == "user":
        if d.get("isCompactSummary"):
            texto = sessions._texto_do_conteudo(conteudo) or ""
            return [{"k": "sistema", "id": uid, "sub": "resumo", "texto": _cortar(texto, SAIDA_MAX * 2), "ts": ts}]
        if d.get("isMeta"):
            return []
        if isinstance(conteudo, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in conteudo):
            blocos = [b for b in conteudo if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id")]
            tur = d.get("toolUseResult") if len(blocos) == 1 else None
            return [resultado(b, tur) for b in blocos]
        prompt = sessions.prompt_da_linha(d)
        imagens = sum(1 for b in conteudo if isinstance(b, dict) and b.get("type") == "image") if isinstance(conteudo, list) else 0
        if prompt is not None and sessions.eh_interrupcao(prompt):  # não é fala do usuário: vira uma linha do sistema
            return [{"k": "sistema", "id": uid, "sub": "interrompido", "texto": _cortar(prompt, 300), "ts": ts}]
        if prompt is not None:
            item = {"k": "user", "id": uid, "texto": _cortar(prompt, TEXTO_MAX), "ts": ts}
            if imagens:
                item["imagens"] = imagens
            return [item]
        texto = (sessions._texto_do_conteudo(conteudo) or "").strip()
        if texto.startswith("<command-name>") or texto.startswith("<command-message>"):
            cmd = _comando(texto)
            return [{"k": "sistema", "id": uid, "sub": "comando", "texto": _cortar(cmd, 300), "ts": ts}] if cmd else []
        if texto.startswith("<local-command-std"):
            saida = _stdout_comando(texto)
            return [{"k": "sistema", "id": uid, "sub": "saida", "texto": _cortar(saida, SAIDA_MAX), "ts": ts}] if saida else []
        if texto.startswith("<task-notification>"):
            m = re.search(r"<summary>(.*?)</summary>", texto, re.S)
            resumo = m.group(1).strip() if m else ""
            return [{"k": "sistema", "id": uid, "sub": "notificacao", "texto": _cortar(resumo, 500), "ts": ts,
                     **_dados_notificacao(texto, resumo)}]
        if imagens and not texto:
            return [{"k": "user", "id": uid, "texto": "", "imagens": imagens, "ts": ts}]
        return []
    if tipo == "assistant":
        if d.get("isMeta"):
            return []
        blocos = [{"type": "text", "text": conteudo}] if isinstance(conteudo, str) else (conteudo or [])
        itens = []
        for i, b in enumerate(blocos if isinstance(blocos, list) else []):
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and str(b.get("text") or "").strip():
                item = {"k": "texto", "id": f"{uid}:{i}", "texto": _cortar(b["text"], TEXTO_MAX), "ts": ts}
                if d.get("isApiErrorMessage"):
                    item["erro"] = True
                itens.append(item)
            elif b.get("type") in ("tool_use", "server_tool_use") and b.get("id"):
                nome = str(b.get("name") or "?")
                entrada = b.get("input")
                itens.append({
                    "k": "ferramenta", "id": b["id"], "nome": nome, "ts": ts,
                    "resumo": sessions.resumo_ferramenta(nome, entrada, d.get("cwd")),
                    "entrada": entrada_resumida(nome, entrada), "ass": assinatura(nome, entrada),
                })
        return itens
    if tipo == "system":
        sub = d.get("subtype")
        if sub == "compact_boundary":
            meta = d.get("compactMetadata") if isinstance(d.get("compactMetadata"), dict) else {}
            return [{"k": "sistema", "id": uid, "sub": "compact", "texto": str(meta.get("trigger") or ""), "ts": ts}]
        if sub == "local_command":
            texto = str(d.get("content") or "")
            cmd = _comando(texto)
            if cmd:
                return [{"k": "sistema", "id": uid, "sub": "comando", "texto": _cortar(cmd, 300), "ts": ts}]
            saida = _stdout_comando(texto)
            return [{"k": "sistema", "id": uid, "sub": "saida", "texto": _cortar(saida, SAIDA_MAX), "ts": ts}] if saida else []
        if sub == "informational" and d.get("content"):
            return [{"k": "sistema", "id": uid, "sub": "aviso", "texto": _cortar(d.get("content"), 500), "ts": ts}]
    return []


def _itens_do_bloco(bloco: bytes) -> list[dict[str, Any]]:
    itens: list[dict[str, Any]] = []
    for bruta in bloco.split(b"\n"):
        if not bruta.strip():
            continue
        try:
            d = json.loads(bruta)
        except ValueError:
            continue
        itens.extend(normalizar(d))
    return itens


# ---- janela (últimos N turnos) --------------------------------------------------------------------

def _eh_prompt(bruta: bytes) -> bool:
    # tool_result tem "tool_use_id": (num texto digitado as aspas viriam escapadas: \"tool_use_id\")
    if b'"user"' not in bruta or b'"tool_use_id":' in bruta:
        return False
    try:
        return sessions.prompt_da_linha(json.loads(bruta)) is not None
    except ValueError:
        return False


def fim_seguro(path: Path) -> int:
    """Byte logo depois da última linha completa (uma última linha sem \\n fica de fora)."""
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        while pos > 0:
            n = min(BLOCO_REVERSO, pos)
            fh.seek(pos - n)
            bloco = fh.read(n)
            i = bloco.rfind(b"\n")
            if i >= 0:
                return pos - n + i + 1
            pos -= n
    return 0


def inicio_da_janela(path: Path, fim: int, turnos: int, max_bytes: int | None = None) -> int:
    """Byte onde começa o `turnos`-ésimo prompt humano antes de `fim` (0 se não há tantos).

    Nunca volta mais que `max_bytes` (JANELA_MAX_BYTES): numa sessão de poucos prompts e muito trabalho
    (GBs), a janela para no começo de uma linha e o "carregar anteriores" continua dali."""
    if fim <= 0:
        return 0
    teto = JANELA_MAX_BYTES if max_bytes is None else max_bytes
    achados = 0
    with open(path, "rb") as fh:
        pos = fim
        cauda = b""  # o começo já lido (de trás para a frente) da linha que continua antes de `pos`
        inteira = True  # False: a linha passou de LINHA_PROMPT_MAX — não é prompt e o conteúdo é descartado
        while pos > 0:
            n = min(BLOCO_REVERSO, pos)
            pos -= n
            fh.seek(pos)
            dados = fh.read(n)
            partes = dados.split(b"\n")
            if len(partes) == 1:  # o bloco inteiro está dentro de uma linha longa (saída de ferramenta)
                if inteira and len(cauda) + n <= LINHA_PROMPT_MAX:
                    cauda = dados + cauda
                else:
                    cauda, inteira = b"", False
                continue
            off = pos + len(dados)
            candidatas = []
            ultima = partes[-1]
            ini = off - len(ultima)
            candidatas.append((ini, ultima + cauda if inteira else None))
            off = ini - 1
            for p in reversed(partes[1:-1]):
                ini = off - len(p)
                candidatas.append((ini, p))
                off = ini - 1
            for ini, linha in candidatas:
                if ini >= fim:
                    continue  # a parte vazia depois do último \n
                if linha and _eh_prompt(linha):
                    achados += 1
                    if achados >= turnos:
                        return ini
                if fim - ini >= teto:
                    return ini
            cauda, inteira = partes[0], len(partes[0]) <= LINHA_PROMPT_MAX
            if not inteira:
                cauda = b""
    return 0


def janela(path: Path, fim: int | None = None, turnos: int = TURNOS_INICIAIS) -> dict[str, Any]:
    """{itens, inicio, fim}: os itens dos últimos `turnos` turnos antes de `fim` (padrão: o fim seguro)."""
    path = sessions.caminho_longo(Path(path))
    fim = fim_seguro(path) if fim is None else max(0, int(fim))
    inicio = inicio_da_janela(path, fim, max(1, turnos))
    with open(path, "rb") as fh:
        fh.seek(inicio)
        bloco = fh.read(fim - inicio)
    return {"itens": _itens_do_bloco(bloco), "inicio": inicio, "fim": fim}


# ---- cauda --------------------------------------------------------------------------------------------

class Cauda:
    """Leitura incremental do transcript a partir de `offset`, com âncora contra arquivo reescrito."""

    def __init__(self, path: Path, offset: int = 0) -> None:
        self.path = sessions.caminho_longo(Path(path))
        self.offset = int(offset)
        self.ancora = self._ancora_em(self.offset)
        self.subagentes: dict[str, list[Any]] = {}  # nome → [offset, acoes, ultima, mtime_ns, tool_use_id]
        self.subdir = self.path.parent / self.path.stem / "subagents"

    def _ancora_em(self, off: int) -> bytes:
        if off <= 0:
            return b""
        try:
            with open(self.path, "rb") as fh:
                fh.seek(max(0, off - ANCORA))
                return fh.read(min(ANCORA, off))
        except OSError:
            return b""

    def ler(self) -> tuple[list[dict[str, Any]], bool]:
        """(itens novos, reiniciou). `reiniciou`: o arquivo encolheu ou foi reescrito — recarregue a janela."""
        try:
            tamanho = os.stat(self.path).st_size
        except OSError:
            return [], False
        if tamanho < self.offset:
            return [], True
        if tamanho == self.offset:
            return [], False
        with open(self.path, "rb") as fh:
            if self.offset:
                fh.seek(max(0, self.offset - ANCORA))
                if fh.read(min(ANCORA, self.offset)) != self.ancora:
                    return [], True
            fh.seek(self.offset)
            dados = fh.read(min(tamanho - self.offset, LER_MAX))
        corte = dados.rfind(b"\n")
        if corte < 0:
            return [], False  # o Claude ainda escreve a linha
        bloco = dados[: corte + 1]
        self.offset += len(bloco)
        self.ancora = bloco[-ANCORA:] if len(bloco) >= ANCORA else self._ancora_em(self.offset)
        return _itens_do_bloco(bloco), False

    # -- subagentes ---------------------------------------------------------------------------------

    def ler_subagentes(self, inicial: bool = False) -> list[dict[str, Any]]:
        """Itens `subagente` ({id, acoes, ultima}) dos arquivos de subagente que mudaram."""
        try:
            entradas = [e for e in os.scandir(self.subdir) if e.name.startswith("agent-") and e.name.endswith(".jsonl")]
        except OSError:
            return []
        if inicial:
            entradas.sort(key=lambda e: e.stat().st_mtime_ns, reverse=True)
            entradas = entradas[:SUBAGENTES_MAX]
        itens = []
        for e in entradas:
            try:
                st = e.stat()
            except OSError:
                continue
            est = self.subagentes.get(e.name)
            if est is None:
                if not inicial and len(self.subagentes) >= 200:
                    continue
                est = self.subagentes[e.name] = [0, 0, None, 0, None]
            if st.st_mtime_ns == est[3] and st.st_size == est[0]:
                continue
            est[3] = st.st_mtime_ns
            if not est[4]:
                est[4] = self._uso_do_meta(Path(e.path))
            if not self._ler_subagente(Path(e.path), est, st.st_size):
                continue
            item = {"k": "subagente", "id": e.name[len("agent-"):-len(".jsonl")], "acoes": est[1], "ultima": est[2]}
            if est[4]:
                item["uso"] = est[4]  # o tool_use do Agent/Task que o lançou: a linha mostra a atividade já durante a execução
            itens.append(item)
        return itens

    @staticmethod
    def _uso_do_meta(path: Path) -> str | None:
        """toolUseId de agent-<id>.meta.json (Claude Code 2.1.332), ao lado do .jsonl do subagente."""
        try:
            meta = json.loads(path.with_name(path.stem + ".meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        uso = meta.get("toolUseId") if isinstance(meta, dict) else None
        return str(uso) if uso else None

    @staticmethod
    def _ler_subagente(path: Path, est: list[Any], tamanho: int) -> bool:
        if tamanho <= est[0]:
            if tamanho < est[0]:
                est[:3] = [0, 0, None]
            else:
                return False
        try:
            with open(path, "rb") as fh:
                if est[0] == 0 and tamanho > SUBAGENTE_CAUDA * 4:
                    # arquivo grande visto pela primeira vez: conta as ferramentas sem parsear tudo
                    dados = fh.read()
                    corte = dados.rfind(b"\n")
                    if corte < 0:
                        return False
                    est[1] = dados.count(b'"type":"tool_use"')
                    est[0] = corte + 1
                    novos = dados[max(0, corte + 1 - SUBAGENTE_CAUDA): corte + 1]
                    contar = False
                else:
                    fh.seek(est[0])
                    dados = fh.read()
                    corte = dados.rfind(b"\n")
                    if corte < 0:
                        return False
                    novos = dados[: corte + 1]
                    est[0] += corte + 1
                    contar = True
        except OSError:
            return False
        for bruta in novos.split(b"\n"):
            if b'"tool_use"' not in bruta:
                continue
            try:
                d = json.loads(bruta)
            except ValueError:
                continue
            conteudo = ((d.get("message") or {}).get("content")) if isinstance(d, dict) else None
            for b in conteudo if isinstance(conteudo, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    if contar:
                        est[1] += 1
                    est[2] = sessions.resumo_ferramenta(str(b.get("name") or "?"), b.get("input"), d.get("cwd"))
        return True


# ---- permissões -----------------------------------------------------------------------------------

class Pedido:
    __slots__ = ("id", "tid", "tipo", "ferramenta", "resumo", "entrada", "sugestoes", "ass", "criado",
                 "segurando", "decisao", "fechado", "motivo", "orientacao")

    def __init__(self, tid: str, evento: dict[str, Any], segurar: bool) -> None:
        nome = str(evento.get("tool_name") or "?")
        entrada = evento.get("tool_input")
        self.id = secrets.token_hex(6)
        self.tid = tid
        self.tipo = "pergunta" if nome == "AskUserQuestion" else "plano" if nome == "ExitPlanMode" else "permissao"
        self.ferramenta = nome
        self.resumo = sessions.resumo_ferramenta(nome, entrada, evento.get("cwd"))
        self.entrada = entrada_resumida(nome, entrada)
        sug = evento.get("permission_suggestions")
        self.sugestoes = len(sug) if isinstance(sug, list) else 0
        self.ass = assinatura(nome, entrada)
        self.criado = time.time()
        self.segurando = bool(segurar) and nome not in SO_TECLA
        self.decisao: str | None = None
        self.fechado = False
        self.motivo: str | None = None
        self.orientacao: str | None = None  # "Negar e orientar": o que o usuário quer no lugar

    def dto(self) -> dict[str, Any]:
        return {"id": self.id, "tipo": self.tipo, "ferramenta": self.ferramenta, "resumo": self.resumo,
                "entrada": self.entrada, "sugestoes": self.sugestoes, "ass": self.ass, "criado": self.criado,
                "segurando": self.segurando}


class Pendentes:
    """Pedidos de permissão por aba (em memória: tids morrem com o processo). Thread-safe.

    `ao_mudar(tid)` roda a cada mudança (o servidor avisa o WebSocket do chat daquela aba)."""

    MAX_POR_ABA = 20

    def __init__(self, ao_mudar: Callable[[str], Any] | None = None) -> None:
        self._trava = threading.Lock()
        self._por_id: dict[str, Pedido] = {}
        self.ao_mudar = ao_mudar

    def _avisar(self, tid: str) -> None:
        if self.ao_mudar:
            try:
                self.ao_mudar(tid)
            except Exception:  # noqa: BLE001 — aviso nunca derruba o hook
                pass

    def abrir(self, tid: str, evento: dict[str, Any], segurar: bool) -> Pedido:
        p = Pedido(tid, evento, segurar)
        with self._trava:
            da_aba = sorted((x for x in self._por_id.values() if x.tid == tid), key=lambda x: x.criado)
            for velho in da_aba[: max(0, len(da_aba) - self.MAX_POR_ABA + 1)]:
                velho.fechado, velho.motivo = True, "excesso"
                self._por_id.pop(velho.id, None)
            self._por_id[p.id] = p
        self._avisar(tid)
        return p

    def obter(self, pid: str) -> Pedido | None:
        with self._trava:
            return self._por_id.get(pid)

    def decidir(self, tid: str, pid: str, decisao: str, orientacao: str | None = None) -> bool:
        """Só um clique num pedido ainda segurado vira decisão do hook. False: tarde demais (use a tecla)."""
        if decisao not in ("allow", "deny"):
            return False
        with self._trava:
            p = self._por_id.get(pid)
            if p is None or p.tid != tid or p.fechado or not p.segurando:
                return False
            p.decisao, p.fechado, p.motivo = decisao, True, "chat"
            p.orientacao = (orientacao or "").strip()[:ORIENTACAO_MAX] or None
            self._por_id.pop(pid, None)
        self._avisar(tid)
        return True

    def fechar(self, pid: str, motivo: str) -> None:
        with self._trava:
            p = self._por_id.pop(pid, None)
            if p is None:
                return
            p.fechado, p.motivo = True, motivo
        self._avisar(p.tid)

    def soltar(self, pid: str, motivo: str) -> None:
        """Para de segurar (o hook devolve {}) mas o cartão fica, agora respondido por tecla."""
        with self._trava:
            p = self._por_id.get(pid)
            if p is None or not p.segurando:
                return
            p.segurando, p.motivo = False, motivo
        self._avisar(p.tid)

    def soltar_aba(self, tid: str, motivo: str) -> int:
        with self._trava:
            alvos = [p for p in self._por_id.values() if p.tid == tid and p.segurando]
            for p in alvos:
                p.segurando, p.motivo = False, motivo
        if alvos:
            self._avisar(tid)
        return len(alvos)

    def liberar_aba(self, tid: str, motivo: str) -> int:
        """Fecha todos os pedidos da aba (turno acabou, prompt novo, aba fechada)."""
        with self._trava:
            alvos = [p for p in self._por_id.values() if p.tid == tid]
            for p in alvos:
                p.fechado, p.motivo = True, motivo
                self._por_id.pop(p.id, None)
        if alvos:
            self._avisar(tid)
        return len(alvos)

    def fechar_por_assinatura(self, tid: str, ass: str) -> int:
        """A ferramenta do pedido ganhou resultado no transcript: o diálogo acabou (por tecla ou pelo hook)."""
        with self._trava:
            alvos = [p for p in self._por_id.values() if p.tid == tid and p.ass == ass]
            for p in alvos:
                p.fechado, p.motivo = True, "resultado"
                self._por_id.pop(p.id, None)
        if alvos:
            self._avisar(tid)
        return len(alvos)

    def abertos(self, tid: str) -> list[dict[str, Any]]:
        with self._trava:
            return [p.dto() for p in sorted(self._por_id.values(), key=lambda x: x.criado) if p.tid == tid]

    def soltar_todos(self, motivo: str) -> None:
        with self._trava:
            tids = {p.tid for p in self._por_id.values() if p.segurando}
            for p in self._por_id.values():
                p.segurando = False
        for tid in tids:
            self._avisar(tid)


def resposta_hook(p: Pedido) -> dict[str, Any]:
    """Saída do hook PermissionRequest: decisão só com clique explícito; o resto é {} (o TUI decide)."""
    if p.decisao == "allow":
        return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}
    if p.decisao == "deny":
        return {"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                       "decision": {"behavior": "deny", "message": MENSAGEM_NEGAR + (
                                           f" Do this instead, in the user's words: {p.orientacao}" if p.orientacao else "")}}}
    return {}


async def segurar(
    pend: Pendentes,
    p: Pedido,
    desconectou: Callable[[], Awaitable[bool]],
    ativo: Callable[[], bool],
    prazo_s: float = PRAZO_PERMISSAO_S,
    passo: float = 0.1,
) -> dict[str, Any]:
    """Segura o hook no loop asyncio (nenhuma thread parada) até um clique, o prazo, o chat fechar ou o
    Claude desistir da requisição (o usuário respondeu no menu do TUI: o Claude aborta a conexão)."""
    fim = time.monotonic() + max(0.0, prazo_s)
    while not p.fechado and p.segurando:
        if time.monotonic() >= fim:
            pend.soltar(p.id, "prazo")
            break
        if not ativo():
            pend.soltar(p.id, "sem_chat")
            break
        try:
            if await desconectou():
                pend.fechar(p.id, "terminal")
                break
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(passo)
    return resposta_hook(p)
