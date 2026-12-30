"""Conversa do Claude Code que roda em segundo plano (`claude --bg`, ou uma sessão mandada para o fundo).

Ela é de um processo do daemon do Claude, não da aba: sobrevive ao fechamento do Cais. Duas consequências:

- `--resume` não a reabre enquanto ela roda (o Claude recusa ou abre uma cópia). O caminho é `claude attach <id>`, que
  mostra a mesma sessão na aba (co/clis/claude.py escolhe).
- Os hooks dela levam a porta, o token e a aba de quando nasceu. Depois de um reinício do Cais nenhum chega. O Claude
  grava a situação de cada sessão viva em `<config>/sessions/<pid>.json` (`status`: busy | idle | waiting); o `Vigia`
  lê esse arquivo e registra na aba os mesmos eventos que os hooks registrariam, e daí em diante cartão, fila, Torre e
  avisos funcionam sem saber da diferença.

O que não volta: o túnel e os cartões vindos do agente, porque o servidor MCP da sessão também guarda o endereço antigo.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import config, estado, protocolo, sessions

INTERVALO_S = 0.7
PRONTA_S = 6.0  # do `attach` até a tela da conversa aceitar texto, com folga
MARCA = "segundo_plano"  # em payload e em lancamento.extra
RE_JOB = re.compile(r"[A-Za-z0-9_-]{4,64}")


def pasta_sessoes() -> Path:
    return config.claude_projects_dir().parent / "sessions"


def pids() -> set[int]:
    """Os processos das conversas em segundo plano. Fechar uma aba não pode levá-las junto (co/pty_posix.py)."""
    try:
        arquivos = [p for p in pasta_sessoes().glob("*.json") if p.stem.isdigit()]
    except OSError:
        return set()
    lidos = (_ler(p) for p in arquivos)
    return {d["pid"] for d in lidos if d and d.get("kind") == "bg" and isinstance(d.get("pid"), int)}


def _ler(arq: Path) -> dict[str, Any] | None:
    try:
        d = json.loads(arq.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # sumiu, ou o Claude estava gravando
        return None
    return d if isinstance(d, dict) else None


def da_sessao(session_id: str | None, arquivo: Path | None = None) -> dict[str, Any] | None:
    """{job, status, desde, espera, arquivo} se a conversa roda em segundo plano agora; None se não.

    `arquivo`: onde ela estava na última leitura (evita varrer a pasta a cada volta)."""
    if not session_id:
        return None
    if arquivo is not None:
        candidatos = [arquivo]
    else:
        try:
            candidatos = [p for p in pasta_sessoes().glob("*.json") if p.stem.isdigit()]
        except OSError:
            return None
    for arq in candidatos:
        d = _ler(arq)
        if not d or d.get("sessionId") != session_id or d.get("kind") != "bg":
            continue
        job, pid = str(d.get("jobId") or ""), d.get("pid")
        if not RE_JOB.fullmatch(job) or not isinstance(pid, int) or not protocolo.pid_vivo(pid):
            continue
        ms = d.get("statusUpdatedAt") or d.get("updatedAt")
        return {"job": job, "status": d.get("status"), "desde": ms / 1000 if isinstance(ms, (int, float)) else None,
                "espera": d.get("waitingFor"), "arquivo": arq}
    return None


# "shell": o turno acabou, mas um comando dele segue rodando ao fundo. Para quem escreve na aba é o mesmo que parada.
PARADA = ("idle", "shell")


class Vigia:
    """Uma thread só, viva enquanto alguma aba mostra uma conversa em segundo plano."""

    def __init__(self, app: Any, st: Callable[[], Any], cutucar: Callable[[], None]) -> None:
        self.app, self.st, self.cutucar = app, st, cutucar
        self.vistos: dict[str, tuple[Any, Any]] = {}  # tid → (status, desde) já registrado
        self.sem_sinal: set[str] = set()  # reabertas já paradas: falta dizer que a conversa está de pé
        self._trava = threading.Lock()
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None

    def abas(self) -> list[Any]:
        return [t for t in self.app.state.terminais.listar() if not t.encerrado and t.lancamento.extra.get(MARCA)]

    def _evento(self, term: Any, s: dict[str, Any], primeira: bool) -> tuple[str, dict[str, Any]] | None:
        sid = term.lancamento.session_id
        base = {"session_id": sid, MARCA: True}
        if s["status"] == "busy":
            meta = sessions.ler_metadados(sessions.transcript_esperado(term.lancamento.cwd, sid))
            return "UserPromptSubmit", {**base, "prompt": meta.get("ultimo_prompt")}
        if s["status"] == "waiting":
            return "Notification", {**base, "notification_type": "permission_prompt", "message": s["espera"]}
        if s["status"] in PARADA and not primeira:  # parada desde antes de a aba abrir: segue "livre"
            return "Stop", base
        return None

    def passo(self) -> int:
        """Uma volta. Devolve quantas abas ainda pedem vigia."""
        abas, novos = self.abas(), 0
        for tid in set(self.vistos) - {t.tid for t in abas}:
            self.vistos.pop(tid, None)
            self.sem_sinal.discard(tid)
        for term in abas:
            marca = term.lancamento.extra[MARCA]
            s = da_sessao(term.lancamento.session_id, marca.get("arquivo"))
            if s is None:
                continue  # terminou (o attach sai e a aba conta que o Claude saiu) ou o arquivo estava no meio da gravação
            antes, chave = self.vistos.get(term.tid), (s["status"], s["desde"])
            if antes == chave:
                novos += self._de_pe(term)
                continue
            self.vistos[term.tid] = chave
            if antes is None and s["status"] in PARADA:
                self.sem_sinal.add(term.tid)
            if antes is not None and antes[0] in PARADA and s["status"] in PARADA:
                novos += 1  # só o comando ao fundo começou ou acabou: a tela muda, mas não é um "terminou" novo
                continue
            ev = self._evento(term, s, antes is None)
            if ev is None or self._hook_contou(term.tid, ev[0], s["desde"]):
                continue
            ts = None
            if antes is None and ev[0] == "UserPromptSubmit":  # a aba reabriu com o turno já rodando: vale a hora em que ele começou
                ev[1]["reaberta"] = True
                inicio = max(s["desde"] or 0, estado._ts(self.st().ultimo_sinal(term.lancamento.session_id)) or 0)
                ts = estado.iso(inicio) if 0 < inicio < time.time() else None
            self.st().registrar_evento(term.lancamento.session_id, ev[0], ev[1], term.tid, ts=ts)
            term.otimista = None
            novos += 1
        if novos:
            self.cutucar()
        return len(abas)

    def com_comando(self, tid: str) -> bool:
        """O turno acabou e um comando dele segue rodando ao fundo (o arquivo não diz qual)."""
        visto = self.vistos.get(tid)
        return bool(visto and visto[0] == "shell")

    def _de_pe(self, term: Any) -> int:
        """O `attach` não dispara SessionStart. Sem nenhum evento, a fila e os bots tratam a aba como recém-aberta (a pergunta
        de confiança pode estar na tela) e não escrevem nela até o próximo turno. Aqui o arquivo já provou que a conversa roda
        e está parada: quando a tela dela aparece, a aba ganha o mesmo evento que uma reabertura comum."""
        if term.tid not in self.sem_sinal or not term.tamanho_buffer or time.time() - term.partida_em < PRONTA_S:
            return 0
        self.sem_sinal.discard(term.tid)
        if self.st().ultimo_evento_id(term.tid) > term.partida_evento_id:
            return 0
        sid = term.lancamento.session_id
        self.st().registrar_evento(sid, "SessionStart", {"session_id": sid, "source": "resume", MARCA: True}, term.tid)
        return 1

    def _hook_contou(self, tid: str, tipo: str, desde: float | None) -> bool:
        """O hook de verdade já registrou esta mudança (a sessão foi para o fundo nesta mesma execução do Cais)."""
        e = self.st().ultimo_evento_do_tipo(tid, tipo)
        ts = estado._ts(e["ts"]) if e and not e["payload"].get(MARCA) else None
        return ts is not None and desde is not None and ts >= desde - 3

    def acordar(self) -> None:
        with self._trava:
            if self._parar.is_set() or (self._thread is not None and self._thread.is_alive()):
                return
            self._thread = threading.Thread(target=self._rodar, daemon=True, name="segundo-plano")
            self._thread.start()

    def parar(self) -> None:
        self._parar.set()

    def _rodar(self) -> None:
        try:
            while not self._parar.is_set():
                if not self.passo():
                    with self._trava:  # uma aba aberta neste instante acorda outra thread
                        if not self.abas():
                            self._thread = None
                            return
                self._parar.wait(INTERVALO_S)
        except Exception:  # noqa: BLE001 — banco fechado no encerramento
            if not self._parar.is_set():
                from . import hook
                hook._log_excecao()
        finally:
            try:
                self.st().liberar_thread()
            except Exception:  # noqa: BLE001
                pass
