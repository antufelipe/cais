"""Estado de turno do Codex lido da saída do PTY (hooks="turno", co/clis).

O Codex 0.162 não dá hooks sem pedir confiança (o "Hooks need review" grava o aceite no
~/.codex/config.toml do usuário) e o `notify` do config já é usado por outro programa. O que ele
dá sem tocar em nada do usuário, e passa pela ConPTY:

- o título da janela (OSC 0), padrão do TUI: começa com um spinner braille (U+2800..U+28FF)
  enquanto trabalha, vira "[ . ] Action Required | …" / "[ ! ] …" (pisca a cada 1 s) quando
  pede aprovação ou pergunta, e volta ao nome da conversa/pasta quando para;
- as notificações do TUI (OSC 9), ligadas pela linha da aba (`-c tui.notifications=true
  -c tui.notification_method='osc9' -c tui.notification_condition='always'`, co/launcher.py):
  no fim do turno o texto é a última resposta (ou "Agent turn complete"); num pedido de
  aprovação, "Approval requested: …".

O título decide (ATIVO / AGUARDA / parado); o OSC 9 dá o texto e separa "terminou" de
"interrompido" (o Esc não gera OSC 9). A ordem entre os dois não é fixa (o OSC 9 do fim pode vir
antes do título parado, com 0,6 s de spinner no meio, ou logo depois dele), daí as janelas curtas.
Sem título reconhecível por perto (o usuário trocou o `[tui].terminal_title`), o OSC 9 sozinho
decide pelo prefixo.

Custo no leitor do PTY: um `in` por leitura; regex só no pedaço que tem "ESC ]". O detector
(`DetectorCodex`) é puro (o tempo entra por parâmetro); a gravação no banco roda numa thread
própria (`Vigia`), nunca na leitora.
"""

from __future__ import annotations

import queue
import re
import threading
import time
from typing import Any, Callable

FONTE_CODEX = "codex"  # Lancamento.extra["sinais"] (co/launcher.py, PerfilCLI.fonte_sinais)
PREFIXO_OSC = "\x1b]"
_OSC = re.compile(r"\x1b\]([029]);([^\x07\x1b]*)(?:\x07|\x1b\\)")
# Sequência partida entre duas leituras do PTY. O OSC 9 do fim traz a última resposta inteira (pode ter KB):
# passado o limite, guarda só o começo (o texto é cortado em MAX_TEXTO de todo jeito) e pula o resto até o BEL/ST.
CAUDA_MAX = 2048
# OSC 9 do ConEmu/Windows Terminal que não é notificação: 9;4 (progresso) e 9;9 (pasta atual)
_OSC9_CONEMU = re.compile(r"4;[0-4](?:;\d*)?$|9;")

TITULO_TRABALHANDO = "trabalhando"
TITULO_AGUARDA = "aguarda"
TITULO_PARADO = "parado"
MARCA_AGUARDA = "Action Required"
# OSC 9 sem título por perto: estes prefixos são pedido (aprovação, plano, pergunta); o resto, fim do turno
PREFIXOS_PEDIDO = ("Approval requested", "Plan mode prompt", "Question requested", "Codex wants")
FIM_SEM_TEXTO = "Agent turn complete"

JANELA_FIM_S = 1.5  # título parado: espera o OSC 9 do fim antes de dizer "interrompido"
JANELA_AGUARDA_S = 1.0  # título "Action Required": espera o OSC 9 com o texto do pedido
JANELA_OSC_S = 2.0  # OSC 9 sem mudança de título: depois disso decide pelo prefixo
PRONTO_SEM_SPINNER_S = 15.0  # sem spinner de carga na subida, conta como pronto depois disso
# O spinner da carga (servidores MCP) vem 0,4-0,6 s depois do primeiro título do Codex (capturas 0.162);
# um spinner mais tarde que isso é turno (o usuário digitou), mesmo antes dos 15 s.
JANELA_CARGA_S = 1.5
MAX_TEXTO = 300


def classe_titulo(titulo: str) -> str:
    t = titulo.lstrip()
    if t and "⠀" <= t[0] <= "⣿":
        return TITULO_TRABALHANDO
    if MARCA_AGUARDA in t:
        return TITULO_AGUARDA
    return TITULO_PARADO


def eh_pedido(texto: str) -> bool:
    return texto.startswith(PREFIXOS_PEDIDO) or "needs your approval" in texto


class Extrator:
    """Tira (tipo, valor) dos OSC 0/2 (título) e 9 (notificação) da saída, com sequência partida."""

    __slots__ = ("_cauda", "_pulando")

    def __init__(self) -> None:
        self._cauda = ""
        self._pulando = False  # no meio de um OSC longo cujo começo já está na cauda

    def alimentar(self, dado: str) -> list[tuple[str, str]]:
        if self._pulando:
            i = min((j for j in (dado.find("\x07"), dado.find("\x1b")) if j != -1), default=-1)
            if i == -1:
                return []  # o OSC longo continua: nada de novo nesta leitura
            self._pulando = False
            dado = dado[i:]
        if not self._cauda and PREFIXO_OSC not in dado:
            if dado.endswith("\x1b"):
                self._cauda = "\x1b"  # o "]" pode vir na próxima leitura
            return []  # caminho rápido (quase toda leitura)
        texto = self._cauda + dado
        self._cauda = ""
        saida: list[tuple[str, str]] = []
        fim = 0
        for m in _OSC.finditer(texto):
            fim = m.end()
            codigo, valor = m.group(1), m.group(2)
            if codigo == "9":
                if _OSC9_CONEMU.match(valor):
                    continue  # 9;4 (progresso), 9;9 (pasta) do ConEmu/Windows Terminal: não é notificação
                saida.append(("osc9", valor))
            else:
                saida.append(("titulo", valor))
        resto = texto[fim:]
        i = resto.rfind(PREFIXO_OSC)
        aberto = resto[i:] if i != -1 else ""
        # aberto de verdade: sem BEL e sem ESC no meio (um ESC no fim é o começo do ST)
        if aberto and "\x07" not in aberto and "\x1b" not in aberto[2:-1]:
            if len(aberto) <= CAUDA_MAX:
                self._cauda = aberto
            else:
                st = aberto.endswith("\x1b")
                self._cauda = aberto[:CAUDA_MAX] + ("\x1b" if st else "")
                self._pulando = not st
        elif resto.endswith("\x1b"):
            self._cauda = "\x1b"
        return saida


class DetectorCodex:
    """Máquina de estados do turno do Codex. `sinal`/`tick` devolvem [(tipo, payload)] canônicos:

    UserPromptSubmit {origem:"pty"[, continuacao]} → ATIVO; Stop {last_assistant_message | interrompido}
    → PRONTO; Notification {notification_type:"permission_prompt", message} → AGUARDA; SessionStart
    {origem:"pty"} → ocioso (Codex aberto de novo na aba, ou o "turno" da subida era só a carga)."""

    def __init__(self, agora: float | None = None, turno_inicial: bool = False) -> None:
        self.reiniciar(agora, turno_inicial)

    def reiniciar(self, agora: float | None = None, turno_inicial: bool = False) -> None:
        """Codex novo na aba (ou saiu): esquece o turno; a carga da subida não conta como trabalho.

        `turno_inicial`: aba aberta com prompt — o primeiro spinner já é o turno (nas capturas, carga e turno
        formam um spinner contínuo), não carga."""
        self.inicio = time.time() if agora is None else agora
        self.titulo: str | None = None
        self.titulo_bruto: str | None = None
        self.parado_em: float | None = None  # última troca de título parado antes do primeiro spinner
        self.viu_carga = turno_inicial
        self.engolido = False  # spinner tratado como carga desde a última emissão (pode ter sido turno)
        self.provisorio = False  # turno deduzido na subida: parado sem OSC 9 = era a carga (volta a ocioso)
        self.emitiu = False  # algum evento desde o reinício
        self.pronto = False
        self.fase = "inicio"  # inicio | trabalhando | aguardando | parado
        self.osc: tuple[float, str] | None = None  # OSC 9 ainda não atribuído a uma mudança de título
        self.pendente: tuple[str, float] | None = None  # ("fim"|"aguarda", prazo)

    # ---- entradas ---------------------------------------------------------
    def sinal(self, tipo: str, valor: str, agora: float) -> list[tuple[str, dict[str, Any]]]:
        saida = self.tick(agora)
        if tipo == "titulo":
            classe = classe_titulo(valor)
            if not self.pronto and classe == TITULO_PARADO and valor != self.titulo_bruto:
                self.parado_em = agora  # o Codex põe o título dele logo antes do spinner da carga
            self.titulo_bruto = valor
            saida += self._marcar(self._titulo(classe, agora))
        elif tipo == "osc9":
            saida += self._marcar(self._osc9(valor.strip()[:MAX_TEXTO], agora))
        return saida

    def _marcar(self, saida: list[tuple[str, dict[str, Any]]]) -> list[tuple[str, dict[str, Any]]]:
        if saida:
            self.emitiu = True
            self.engolido = False
        return saida

    def ciclo(self, agora: float) -> list[tuple[str, dict[str, Any]]]:
        """Um codex.exe novo apareceu na aba depois de outro (vigia de processos). Sem evento do novo ainda,
        grava o início do ciclo: o estado da rodada anterior (Stop velho, turno preso) deixa de valer."""
        if self.emitiu:
            return []  # o novo já emitiu (o reinício veio na saída do anterior): ele é o mais novo
        if not self.pronto:
            self.inicio = agora
        return self._marcar([("SessionStart", {"origem": "pty", "source": "pty"})])

    def tick(self, agora: float) -> list[tuple[str, dict[str, Any]]]:
        return self._marcar(self._tick(agora))

    def _tick(self, agora: float) -> list[tuple[str, dict[str, Any]]]:
        saida: list[tuple[str, dict[str, Any]]] = []
        if self.pendente and agora >= self.pendente[1]:
            tipo, _ = self.pendente
            self.pendente = None
            if tipo == "fim":
                saida += self._fim(None, agora)
            else:
                saida += self._aguarda(None)
        if self.osc and agora - self.osc[0] >= JANELA_OSC_S:
            texto = self.osc[1]
            self.osc = None
            # nenhum título explicou o OSC 9 (título personalizado): o prefixo decide
            saida += self._aguarda(texto) if eh_pedido(texto) else self._fim(texto, agora)
        return saida

    def prazo(self) -> float | None:
        """Próximo instante em que `tick` pode emitir algo (None = nada pendente)."""
        prazos = [p for p in (self.pendente[1] if self.pendente else None,
                              self.osc[0] + JANELA_OSC_S if self.osc else None) if p is not None]
        return min(prazos) if prazos else None

    # ---- regras -------------------------------------------------------------
    def _titulo(self, classe: str, agora: float) -> list[tuple[str, dict[str, Any]]]:
        anterior, self.titulo = self.titulo, classe
        if classe == anterior:
            return []
        if not self.pronto:
            if classe == TITULO_TRABALHANDO and not self.viu_carga:
                self.viu_carga = True
                na_subida = agora - self.inicio < PRONTO_SEM_SPINNER_S
                if na_subida and (self.parado_em is None or agora - self.parado_em < JANELA_CARGA_S):
                    self.engolido = True  # spinner da subida (servidores MCP carregando): não é turno
                    return []
                self.provisorio = na_subida  # tarde demais para ser a carga: turno (o usuário digitou)
            if classe == TITULO_PARADO and self.viu_carga:
                self.pronto = True
                self.fase = "parado"
                return []
            if classe == TITULO_PARADO:
                return []
            self.pronto = True
        if classe == TITULO_TRABALHANDO:
            self.pendente = None
            self.osc = None  # um OSC 9 que nenhum título explicou ficou para trás
            if self.fase == "trabalhando":
                return []
            continuacao = self.fase == "aguardando"
            self.fase = "trabalhando"
            return [("UserPromptSubmit", {"origem": "pty", **({"continuacao": True} if continuacao else {})})]
        if classe == TITULO_AGUARDA:
            if self.osc:
                texto = self.osc[1]
                self.osc = None
                return self._aguarda(texto)
            self.pendente = ("aguarda", agora + JANELA_AGUARDA_S)
            return []
        # parado
        if self.fase not in ("trabalhando", "aguardando") and not (self.engolido and self.osc):
            return []
        if self.osc:
            texto = self.osc[1]
            self.osc = None
            return self._fim(texto, agora)
        self.pendente = ("fim", agora + JANELA_FIM_S)
        return []

    def _osc9(self, texto: str, agora: float) -> list[tuple[str, dict[str, Any]]]:
        self.pronto = True
        if self.engolido and self.titulo == TITULO_PARADO and not eh_pedido(texto):
            return self._fim(texto, agora)  # o "spinner da carga" já parou e o fim chegou: era o turno
        if self.pendente:
            tipo, _ = self.pendente
            self.pendente = None
            return self._fim(texto, agora) if tipo == "fim" else self._aguarda(texto)
        self.osc = (agora, texto)  # o título que vier depois diz o que ele é
        return []

    def _fim(self, texto: str | None, agora: float) -> list[tuple[str, dict[str, Any]]]:
        fim = {"origem": "pty", "last_assistant_message": None if texto == FIM_SEM_TEXTO else texto}
        if self.fase not in ("trabalhando", "aguardando") and texto is not None and self.engolido:
            # o spinner tomado por carga era o turno (aba com prompt, ou digitou cedo): o OSC 9 do fim prova
            self.fase = "parado"
            return [("UserPromptSubmit", {"origem": "pty"}), ("Stop", fim)]
        if self.fase == "parado":
            return []
        self.fase = "parado"
        provisorio, self.provisorio = self.provisorio, False
        if texto is None:
            if provisorio:  # o "turno" da subida parou sem fim de turno: era a carga
                return [("SessionStart", {"origem": "pty", "source": "pty"})]
            return [("Stop", {"origem": "pty", "interrompido": True})]
        return [("Stop", fim)]

    def _aguarda(self, texto: str | None) -> list[tuple[str, dict[str, Any]]]:
        if self.fase == "aguardando":
            return []
        self.fase = "aguardando"
        self.provisorio = False  # um pedido de aprovação prova que é turno
        return [("Notification", {"origem": "pty", "notification_type": "permission_prompt", "message": texto})]


class Vigia:
    """Uma thread para todas as abas: recebe os sinais da leitora do PTY (fila, sem bloquear) e chama
    `emitir(tid, tipo, payload)` com os eventos canônicos — quem grava no banco é ela, não a leitora."""

    def __init__(self, emitir: Callable[[str, str, dict[str, Any]], None]) -> None:
        self.emitir = emitir
        self.fila: queue.SimpleQueue = queue.SimpleQueue()
        self.detectores: dict[str, DetectorCodex] = {}
        self.fechados: set[str] = set()  # sobras da leitora depois do "fechar" não recriam o detector
        self._thread: threading.Thread | None = None
        self._trava = threading.Lock()

    def enviar(self, tid: str, sinais: list[tuple[str, str]] | str, agora: float | None = None) -> None:
        """`sinais`: [(tipo, valor)] do Extrator, ou "reiniciar" / "reiniciar_prompt" (aba aberta com prompt) /
        "ciclo" (codex.exe novo depois de outro, pelo vigia de processos) / "fechar"."""
        self.fila.put((tid, sinais, time.time() if agora is None else agora))
        self._garantir()

    def _garantir(self) -> None:
        with self._trava:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._laco, daemon=True, name="sinais-pty")
                self._thread.start()

    def _laco(self) -> None:
        while True:
            prazos = [p for p in (d.prazo() for d in self.detectores.values()) if p is not None]
            espera = max(0.05, min(prazos) - time.time()) if prazos else None
            try:
                item = self.fila.get(timeout=espera)
            except queue.Empty:
                item = None
            if item is not None:
                self.processar(*item)
            agora = time.time()
            for tid, det in list(self.detectores.items()):
                if det.prazo() is not None:
                    self._soltar(tid, det.tick(agora))

    def processar(self, tid: str, sinais: list[tuple[str, str]] | str, agora: float) -> None:
        if tid in self.fechados:
            return
        if sinais == "fechar":
            self.detectores.pop(tid, None)
            self.fechados.add(tid)
            return
        if sinais in ("reiniciar", "reiniciar_prompt"):
            prompt = sinais == "reiniciar_prompt"
            det = self.detectores.get(tid)
            if det is None:
                self.detectores[tid] = DetectorCodex(agora, prompt)
            else:
                det.reiniciar(agora, prompt)
            return
        det = self.detectores.get(tid)
        if det is None:
            return  # só o "reiniciar" da abertura cria o detector
        if sinais == "ciclo":
            self._soltar(tid, det.ciclo(agora))
            return
        for tipo, valor in sinais:
            self._soltar(tid, det.sinal(tipo, valor, agora))

    def _soltar(self, tid: str, eventos: list[tuple[str, dict[str, Any]]]) -> None:
        for tipo, payload in eventos:
            try:
                self.emitir(tid, tipo, payload)
            except Exception:  # noqa: BLE001 — o estado é acessório: nunca derruba a thread
                pass
