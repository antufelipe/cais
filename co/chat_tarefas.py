"""Rodapé de tarefas do modo Chat: os workflows e subagentes da sessão, lidos do disco (só leitura).

O transcript principal só registra o lançamento e o fim; o que acontece no meio está na pasta da sessão
(`<projeto>/<sessão>/`, ao lado de `<sessão>.jsonl`):

- `subagents/agent-<id>.jsonl` + `agent-<id>.meta.json` — subagente do Agent/Task. O meta traz
  `description`, `agentType`, `toolUseId` (o tool_use que o lançou), `requestShape` (background/foreground)
  e `finished: true` quando ele termina (escrito junto com a última linha do .jsonl; se o .jsonl volta a
  crescer depois, ele foi retomado).
- `subagents/workflows/<runId>/journal.jsonl` — um workflow rodando: `{"type":"launched"}`,
  `{"type":"started", agentId, label, phase}` e `{"type":"result", agentId, result…}` por agente; os agentes
  ficam em `agent-<id>.jsonl` + meta (`description` = label, `workflowPhase`) na mesma pasta.
- `workflows/scripts/<nome>-<runId>.js` — o script (`export const meta = {name, description, phases}`).
- `workflows/<runId>.json` — só nasce quando o workflow acaba: `status`, `workflowName`, `phases` e
  `workflowProgress` (fases e agentes com `state`, `lastToolName`, `toolCalls`).
- No transcript: o tool_result do Workflow (`toolUseResult.status = async_launched`, `runId`, `taskId`) e a
  mensagem `<task-notification>` (`<task-id>`, `<tool-use-id>`, `<status>` completed/stopped/failed…). Um
  workflow morto com o Claude não deixa marca até a próxima sessão: daí o teto de inatividade.

Estados: `rodando`, `concluido`, `falhou`, `parado` (sem registro de fim e sem escrita há INATIVO_S).
O rodapé mostra o que está rodando e o que acabou há menos de RECENTE_S, com teto de quantidade.
`Tarefas.quadro()` devolve só o que mudou desde a última chamada (o WebSocket do chat manda isso).
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import chat, sessions

RECENTE_S = 15 * 60
INATIVO_S = 30 * 60
RETOMADO_S = 5.0  # .jsonl escrito tanto depois do meta `finished`: o subagente foi retomado
VARRER_S = 1.0
MAX_WF = 6
MAX_SUBS = 10
MAX_AGENTES_WF = 60
MAX_FASES = 20
JANELA_AGENTE_BYTES = 1024 * 1024
NOME_MAX = 120

RE_AGENTE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RE_RUN = re.compile(r"^wf_[A-Za-z0-9_-]{1,60}$")
RE_RUN_TEXTO = re.compile(r"\bwf_[0-9a-f]{6,12}-[0-9a-f]{2,6}\b")
_RE_META_NOME = re.compile(r"""\bname\s*:\s*(['"`])(.*?)\1""", re.S)
_RE_META_TITULO = re.compile(r"""\btitle\s*:\s*(['"`])(.*?)\1""", re.S)

ESTADOS_FIM = ("concluido", "falhou", "parado")


def _estado_de_status(status: Any) -> str:
    s = str(status or "").lower()
    if not s or s in ("completed", "done", "success", "succeeded", "finished", "cached"):
        return "concluido"
    if "fail" in s or "error" in s:
        return "falhou"
    if any(x in s for x in ("stop", "kill", "cancel", "abort", "interrupt")):
        return "parado"
    if s in ("running", "in_progress", "queued", "pending", "started"):
        return "rodando"
    return "concluido"


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _json(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _epoch(ts: Any) -> float | None:
    """'2026-11-30T10:00:00.123Z' → epoch (None se não dá)."""
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _cortar(v: Any, n: int = NOME_MAX) -> str:
    s = "" if v is None else str(v)
    return s if len(s) <= n else s[: n - 1] + "…"


def pasta_sessao(transcript: Path) -> Path:
    return Path(transcript).parent / Path(transcript).stem


def caminho_agente(transcript: Path, agente: str, wf: str | None = None) -> Path | None:
    """agent-<id>.jsonl de um subagente (ou de um agente do workflow `wf`) desta sessão; None se o id é
    inválido ou o arquivo não existe. Os ids vêm do cliente: nada de separador de caminho."""
    if not RE_AGENTE.match(agente or "") or (wf and not RE_RUN.match(wf)):
        return None
    base = pasta_sessao(transcript) / "subagents"
    if wf:
        base = base / "workflows" / wf
    p = base / f"agent-{agente}.jsonl"
    return p if p.is_file() else None


# ---- conversa de um agente (só leitura) ---------------------------------------------------------

def _itens(bloco: bytes) -> list[dict[str, Any]]:
    """Itens do chat de um bloco de linhas de subagente: as linhas são `isSidechain` (que a conversa
    principal descarta); aqui elas são a conversa."""
    itens: list[dict[str, Any]] = []
    for bruta in bloco.split(b"\n"):
        if not bruta.strip():
            continue
        try:
            d = json.loads(bruta)
        except ValueError:
            continue
        if isinstance(d, dict):
            itens.extend(chat.normalizar({**d, "isSidechain": False}))
    return itens


def janela_agente(path: Path, antes_de: int | None = None, max_bytes: int = JANELA_AGENTE_BYTES) -> dict[str, Any]:
    """{itens, inicio, fim}: até `max_bytes` de conversa antes de `antes_de` (padrão: o fim seguro). Um
    subagente não tem "turnos" (um pedido só): a janela é por bytes e `inicio` é o "carregar anteriores"."""
    path = sessions.caminho_longo(Path(path))
    fim = chat.fim_seguro(path)
    if antes_de is not None:
        fim = max(0, min(int(antes_de), fim))
    inicio = chat.inicio_da_janela(path, fim, 1_000_000, max_bytes=max_bytes)
    with open(path, "rb") as fh:
        fh.seek(inicio)
        bloco = fh.read(fim - inicio)
    return {"itens": _itens(bloco), "inicio": inicio, "fim": fim}


def desde_agente(path: Path, desde: int) -> dict[str, Any]:
    """{itens, fim} das linhas completas depois do byte `desde` (o subagente segue escrevendo). `reinicio`:
    o arquivo encolheu — recarregue a janela."""
    path = sessions.caminho_longo(Path(path))
    try:
        tamanho = os.stat(path).st_size
    except OSError:
        return {"itens": [], "fim": desde}
    desde = max(0, int(desde))
    if tamanho < desde:
        return {"itens": [], "fim": 0, "reinicio": True}
    with open(path, "rb") as fh:
        fh.seek(desde)
        dados = fh.read(min(tamanho - desde, chat.LER_MAX))
    corte = dados.rfind(b"\n")
    if corte < 0:
        return {"itens": [], "fim": desde}
    return {"itens": _itens(dados[: corte + 1]), "fim": desde + corte + 1}


# ---- estado das tarefas -----------------------------------------------------------------------------

def meta_do_script(texto: str) -> dict[str, Any]:
    """name e títulos das fases do `export const meta = {...}` de um script de workflow (leitura tolerante:
    o script é JS, não JSON)."""
    i = texto.find("meta")
    trecho = texto[i: i + 6000] if i >= 0 else texto[:6000]
    nome = _RE_META_NOME.search(trecho)
    fases: list[str] = []
    j = trecho.find("phases")
    if j >= 0:
        k = trecho.find("]", j)
        bloco = trecho[j: k if k > 0 else len(trecho)]
        fases = [m.group(2) for m in _RE_META_TITULO.finditer(bloco)][:MAX_FASES]
    return {"nome": nome.group(2) if nome else None, "fases": fases}


def _interrompido(path: Path, tamanho: int) -> bool:
    """A última linha do agente é o "[Request interrupted by user]" que o Claude Code grava ao interromper."""
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, tamanho - 4096))
            cauda = fh.read(4096)
    except OSError:
        return False
    linhas = [x for x in cauda.split(b"\n") if x.strip()]
    return bool(linhas) and b"[Request interrupted by user" in linhas[-1]


class _Agente:
    __slots__ = ("est", "mtime", "interrompido")

    def __init__(self) -> None:
        self.est: list[Any] = [0, 0, None, 0, None]  # o formato de chat.Cauda._ler_subagente
        self.mtime = 0.0
        self.interrompido = False

    def ler(self, path: Path) -> None:
        try:
            st = path.stat()
        except OSError:
            return
        self.mtime = st.st_mtime
        if st.st_mtime_ns == self.est[3] and st.st_size == self.est[0]:
            return
        self.est[3] = st.st_mtime_ns
        chat.Cauda._ler_subagente(path, self.est, st.st_size)
        self.interrompido = _interrompido(path, st.st_size)


class _Workflow:
    def __init__(self, run: str) -> None:
        self.run = run
        self.final: dict[str, Any] | None = None  # workflows/<run>.json (não muda mais)
        self.fim_ts = 0.0
        self.nome: str | None = None
        self.fases: list[str] = []
        self.script_lido = False
        self.journal_off = 0
        self.iniciados: dict[str, dict[str, Any]] = {}  # agentId → {rotulo, fase, ok}
        self.por_chave: dict[str, str] = {}  # key do journal → agentId (nova tentativa com a mesma key substitui)
        self.agentes: dict[str, _Agente] = {}
        self.atividade = 0.0
        self.frio = False
        self.frio_mt = 0.0  # mtime do journal quando esfriou: se mudar, o run foi retomado


class Tarefas:
    """Estado dos workflows e subagentes de uma sessão (um por WebSocket de chat)."""

    def __init__(self, transcript: Path, agora: Callable[[], float] = time.time) -> None:
        self.transcript = Path(transcript)
        self.pasta = pasta_sessao(self.transcript)
        self.agora = agora
        self.wfs: dict[str, _Workflow] = {}
        self.subs: dict[str, dict[str, Any]] = {}  # agentId → {agente: _Agente, meta, meta_mtime, frio}
        self.avisos: dict[str, tuple[str, float]] = {}  # task-id / runId → (estado, quando)
        self.uso_run: dict[str, str] = {}  # tool_use_id do Workflow → runId
        self.fim_uso: dict[str, tuple[bool, float]] = {}  # tool_use_id de Agent/Task em 1º plano → (erro, quando)
        self.enviado: dict[str, str] = {}
        self.proxima = 0.0
        self.ultimo: list[dict[str, Any]] = []

    # -- o que o transcript conta (itens do chat que já passam pelo WebSocket) ---------------------------
    def notar(self, itens: list[dict[str, Any]]) -> None:
        agora = self.agora()
        for it in itens:
            k = it.get("k")
            if k == "resultado":
                if it.get("run"):
                    self.uso_run[str(it.get("id"))] = str(it["run"])
                    if it.get("tarefa"):
                        self.uso_run["task:" + str(it["tarefa"])] = str(it["run"])
                elif it.get("agente") and not it.get("fundo"):
                    self.fim_uso[str(it.get("id"))] = (bool(it.get("erro")), _epoch(it.get("ts")) or agora)
            elif k == "sistema" and it.get("sub") == "notificacao" and it.get("estado"):
                estado = _estado_de_status(it["estado"])
                if estado == "concluido" and it.get("espera"):
                    continue  # "is waiting on its own background work": ainda não acabou
                quando = _epoch(it.get("ts")) or agora  # a janela inicial traz avisos antigos: vale a hora da linha
                for chave in filter(None, (it.get("tarefa"), it.get("run"), self.uso_run.get(str(it.get("uso"))),
                                           self.uso_run.get("task:" + str(it.get("tarefa"))))):
                    self.avisos[str(chave)] = (estado, quando)

    def _aviso(self, *chaves: Any) -> tuple[str, float] | None:
        achados = [self.avisos[str(c)] for c in chaves if c and str(c) in self.avisos]
        return max(achados, key=lambda x: x[1]) if achados else None

    # -- varredura do disco -----------------------------------------------------------------------------
    def _varrer_workflows(self, agora: float) -> None:
        base = self.pasta / "subagents" / "workflows"
        try:
            nomes = [e.name for e in os.scandir(base) if e.is_dir() and RE_RUN.match(e.name)]
        except OSError:
            return
        for run in nomes:
            w = self.wfs.get(run)
            if w is None:
                if len(self.wfs) >= 500:
                    continue
                w = self.wfs[run] = _Workflow(run)
            jmt = _mtime(base / run / "journal.jsonl")
            if w.frio:
                if jmt == w.frio_mt:
                    continue
                w.frio = False  # o journal mudou: retomado com o mesmo runId
            if w.final is not None and jmt > w.fim_ts + RETOMADO_S:
                w.final = None  # retomado depois do registro de fim: o .json é reescrito quando acabar de novo
            if w.final is None:
                fp = self.pasta / "workflows" / f"{run}.json"
                fmt = _mtime(fp)
                if fmt and jmt <= fmt + RETOMADO_S:
                    final = _json(fp)
                    if isinstance(final, dict):
                        w.final = final
                        w.fim_ts = fmt
            if w.final is not None and agora - w.fim_ts > RECENTE_S:
                w.frio, w.frio_mt = True, jmt  # acabou faz tempo: só confere o mtime do journal
                continue
            if not w.script_lido:
                w.script_lido = True
                for p in (self.pasta / "workflows" / "scripts").glob(f"*{run}.js"):
                    try:
                        m = meta_do_script(p.read_text(encoding="utf-8", errors="replace"))
                    except OSError:
                        continue
                    w.nome = w.nome or m["nome"]
                    w.fases = w.fases or m["fases"]
                    break
            if w.final is not None:
                continue
            self._ler_journal(w, base / run)

    def _ler_journal(self, w: _Workflow, pasta: Path) -> None:
        jp = pasta / "journal.jsonl"
        w.atividade = max(w.atividade, _mtime(jp) or _mtime(pasta))
        try:
            with open(jp, "rb") as fh:
                fh.seek(w.journal_off)
                dados = fh.read(4 * 1024 * 1024)
        except OSError:
            dados = b""
        corte = dados.rfind(b"\n")
        if corte >= 0:
            w.journal_off += corte + 1
            for bruta in dados[: corte + 1].split(b"\n"):
                try:
                    d = json.loads(bruta) if bruta.strip() else None
                except ValueError:
                    continue
                if not isinstance(d, dict) or not d.get("agentId"):
                    continue
                aid, key = str(d["agentId"]), str(d.get("key") or "")
                if d.get("type") == "started":
                    velho = w.por_chave.get(key) if key else None
                    if velho and velho != aid:  # nova tentativa (retomada) do mesmo agent(): a anterior não conta mais
                        w.iniciados.pop(velho, None)
                        w.agentes.pop(velho, None)
                    if key:
                        w.por_chave[key] = aid
                    if len(w.iniciados) < MAX_AGENTES_WF:
                        w.iniciados.setdefault(aid, {"rotulo": _cortar(d.get("label") or aid), "fase": d.get("phase"), "ok": None})
                elif d.get("type") == "result":
                    alvo = aid if aid in w.iniciados else w.por_chave.get(key)
                    if alvo in w.iniciados:
                        w.iniciados[alvo]["ok"] = True
        for aid in w.iniciados:
            if RE_AGENTE.match(aid):
                ag = w.agentes.setdefault(aid, _Agente())
                ag.ler(pasta / f"agent-{aid}.jsonl")
                w.atividade = max(w.atividade, ag.mtime)

    def _varrer_subagentes(self, agora: float) -> None:
        base = self.pasta / "subagents"
        try:
            entradas = [e for e in os.scandir(base) if e.name.startswith("agent-") and e.name.endswith(".jsonl")]
        except OSError:
            return
        for e in entradas:
            aid = e.name[len("agent-"):-len(".jsonl")]
            if not RE_AGENTE.match(aid):
                continue
            try:
                mt = e.stat().st_mtime
            except OSError:
                continue
            s = self.subs.get(aid)
            if s is None:
                if len(self.subs) >= 500:
                    continue
                s = self.subs[aid] = {"agente": _Agente(), "meta": None, "meta_mtime": 0.0, "meta_tam": -1, "frio_mt": None}
            if s["frio_mt"] == mt:
                continue  # acabou faz tempo e não mudou
            mp = base / f"agent-{aid}.meta.json"
            try:
                mst = mp.stat()
                mmt, mtam = mst.st_mtime, mst.st_size
            except OSError:
                mmt, mtam = 0.0, -1
            # hora e tamanho: duas gravações no mesmo tique do relógio ficam com a mesma hora, e o "terminou" se perdia
            if mmt and (mmt, mtam) != (s["meta_mtime"], s["meta_tam"]):
                meta = _json(mp)
                s["meta"] = meta if isinstance(meta, dict) else {}
                s["meta_mtime"], s["meta_tam"] = mmt, mtam
            if agora - mt > RECENTE_S and (s["meta"] or {}).get("finished"):
                s["frio_mt"] = mt
                continue
            s["frio_mt"] = None
            s["agente"].ler(Path(e.path))

    # -- montagem ---------------------------------------------------------------------------------------
    def _dto_workflow(self, w: _Workflow, agora: float) -> dict[str, Any] | None:
        uso = next((u for u, r in self.uso_run.items() if r == w.run and not u.startswith("task:")), None)
        if w.final is not None:
            f = w.final
            estado = _estado_de_status(f.get("status"))
            fases = [str(x.get("title") or "") for x in (f.get("phases") or []) if isinstance(x, dict)][:MAX_FASES] or w.fases
            agentes = []
            for x in f.get("workflowProgress") or []:
                if isinstance(x, dict) and x.get("type") == "workflow_agent" and len(agentes) < MAX_AGENTES_WF:
                    agentes.append({
                        "id": str(x.get("agentId") or ""), "rotulo": _cortar(x.get("label") or x.get("agentId")),
                        "fase": x.get("phaseTitle"), "estado": _estado_de_status(x.get("state")),
                        "ultima": _cortar(x.get("lastToolName"), 200) or None, "acoes": int(x.get("toolCalls") or 0),
                    })
            return {"id": w.run, "tipo": "wf", "nome": _cortar(f.get("workflowName") or w.nome or w.run),
                    "estado": estado, "fases": self._fases(fases, agentes, estado), "fase": None,
                    "ativos": 0, "total": len(agentes), "agentes": agentes, "uso": uso, "ts": w.fim_ts}
        aviso = self._aviso(w.run)
        fim = w.atividade
        if aviso and aviso[1] >= w.atividade - 2:
            estado, fim = aviso[0], aviso[1]
        elif w.atividade and agora - w.atividade > INATIVO_S:
            estado, fim = "parado", w.atividade + INATIVO_S  # "parou" quando passou do teto de inatividade
        else:
            estado = "rodando"
        if estado != "rodando" and agora - fim > RECENTE_S:
            w.frio, w.frio_mt = True, _mtime(self.pasta / "subagents" / "workflows" / w.run / "journal.jsonl")
            return None  # parou (sem registro de fim) faz tempo: só confere o mtime do journal
        agentes = []
        for aid, ini in w.iniciados.items():
            ag = w.agentes.get(aid)
            if ini["ok"]:
                est = "concluido"
            elif estado != "rodando":
                est = "parado" if estado == "concluido" else estado
            elif ag and (ag.interrompido or (ag.mtime and agora - ag.mtime > INATIVO_S)):
                est = "parado"
            else:
                est = "rodando"
            agentes.append({"id": aid, "rotulo": ini["rotulo"], "fase": ini["fase"], "estado": est,
                            "ultima": ag.est[2] if ag else None, "acoes": ag.est[1] if ag else 0,
                            "tam": ag.est[0] if ag else 0})  # bytes lidos: a vista aberta busca o que é novo
        ativos = [a for a in agentes if a["estado"] == "rodando"]
        fase = (ativos[-1]["fase"] if ativos else (agentes[-1]["fase"] if agentes else None))
        return {"id": w.run, "tipo": "wf", "nome": _cortar(w.nome or w.run), "estado": estado,
                "fases": self._fases(w.fases, agentes, estado, fase), "fase": fase, "ativos": len(ativos),
                "total": len(agentes), "agentes": agentes, "uso": uso, "ts": w.atividade}

    @staticmethod
    def _fases(titulos: list[str], agentes: list[dict[str, Any]], estado: str, atual: str | None = None) -> list[dict[str, Any]]:
        nomes = list(titulos)
        for a in agentes:
            if a.get("fase") and a["fase"] not in nomes and len(nomes) < MAX_FASES:
                nomes.append(a["fase"])
        i_atual = nomes.index(atual) if atual in nomes else -1
        out = []
        for i, n in enumerate(nomes):
            if estado == "concluido":
                e = "feita"
            elif i_atual < 0:
                e = "feita" if any(a.get("fase") == n for a in agentes) else "futura"
            else:
                e = "feita" if i < i_atual else "atual" if i == i_atual else "futura"
            out.append({"titulo": _cortar(n, 80), "estado": e})
        return out

    def _dto_sub(self, aid: str, s: dict[str, Any], agora: float) -> dict[str, Any] | None:
        if s["frio_mt"] is not None:
            return None
        meta = s["meta"] or {}
        ag: _Agente = s["agente"]
        uso = meta.get("toolUseId")
        aviso = self._aviso(aid, self.uso_run.get(str(uso)) if uso else None)
        fim_uso = self.fim_uso.get(str(uso)) if uso else None
        fim = ag.mtime
        if aviso and aviso[0] != "concluido" and aviso[1] >= ag.mtime - 2:
            estado, fim = aviso[0], aviso[1]
        elif meta.get("finished") and ag.mtime <= s["meta_mtime"] + RETOMADO_S:
            estado = "concluido"
        elif fim_uso:
            estado, fim = ("falhou" if fim_uso[0] else "concluido"), fim_uso[1]
        elif aviso and aviso[0] == "concluido" and aviso[1] >= ag.mtime - 2:
            estado, fim = "concluido", aviso[1]
        elif ag.interrompido:
            estado = "parado"
        elif ag.mtime and agora - ag.mtime > INATIVO_S:
            estado, fim = "parado", ag.mtime + INATIVO_S
        else:
            estado = "rodando"
        if estado != "rodando" and agora - fim > RECENTE_S:
            return None
        return {"id": aid, "tipo": "sub", "nome": _cortar(meta.get("description") or meta.get("agentType") or aid),
                "agente": _cortar(meta.get("agentType"), 80) or None, "estado": estado, "ultima": ag.est[2],
                "acoes": ag.est[1], "tam": ag.est[0], "fundo": meta.get("requestShape") == "background", "uso": uso,
                "ts": ag.mtime}

    def ler(self) -> list[dict[str, Any]]:
        """Varre o disco e devolve as tarefas visíveis (rodando primeiro, depois as mais recentes)."""
        agora = self.agora()
        self._varrer_workflows(agora)
        self._varrer_subagentes(agora)
        wfs = [d for d in (self._dto_workflow(w, agora) for w in self.wfs.values() if not w.frio) if d]
        subs = [d for d in (self._dto_sub(a, s, agora) for a, s in self.subs.items()) if d]
        ordem = lambda d: (d["estado"] != "rodando", -(d["ts"] or 0))  # noqa: E731
        wfs.sort(key=ordem)
        subs.sort(key=ordem)
        self.ultimo = wfs[:MAX_WF] + subs[:MAX_SUBS]
        return self.ultimo

    def quadro(self, inicial: bool = False, forcar: bool = False) -> dict[str, Any] | None:
        """Frame {"t":"tarefas", itens, removidos, todos?} só com o que mudou (None: nada mudou). Varre o
        disco no máximo a cada VARRER_S (o laço do chat roda a cada 0,1–0,35 s)."""
        agora = time.monotonic()
        if not (inicial or forcar) and agora < self.proxima:
            return None
        self.proxima = agora + VARRER_S
        itens = self.ler()
        novos: dict[str, str] = {}
        mudados = []
        for d in itens:
            chave = f"{d['tipo']}:{d['id']}"
            corpo = {k: v for k, v in d.items() if k != "ts"}
            sig = json.dumps(corpo, sort_keys=True, ensure_ascii=False)
            novos[chave] = sig
            if inicial or self.enviado.get(chave) != sig:
                mudados.append(corpo)
        removidos = [k for k in self.enviado if k not in novos]
        self.enviado = novos
        if inicial:
            return {"t": "tarefas", "todos": True, "itens": mudados, "removidos": []}
        if not mudados and not removidos:
            return None
        return {"t": "tarefas", "itens": mudados, "removidos": removidos}
