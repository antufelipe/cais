"""Terminais ConPTY (pywinpty) ligados a WebSockets.

Cada terminal tem uma thread leitora que guarda a saída num buffer circular
(para reconectar a aba sem perder a tela) e repassa aos assinantes.

Ciclo de vida do agente dentro da aba (o PowerShell continua vivo com -NoExit):
- a thread leitora reconhece o marcador que o launcher imprime quando o
  CLI retorna ao PowerShell (OSC invisível com o exit code) — cobre o
  agente que sai sem SessionEnd (ID não encontrado, crash, kill);
- um vigia (uma thread, no máximo a cada 3 s, só com abas de agente vivas)
  olha os processos do perfil da aba (ex.: `claude.exe`, `codex.exe`)
  descendentes do PowerShell: cobre o CLI digitado à mão (sem marcador) que
  morre, e reconhece um novo. Perfil sem nome de processo (node) fica de fora.

O buffer de replay é um anel (deque) que nunca passa de SCROLLBACK_MAX e, ao
descartar o começo, corta numa fronteira segura (depois de "\n" ou num ESC que
inicia sequência): a reconexão nunca começa no meio de um CSI/OSC.
"""

from __future__ import annotations

import asyncio
import re
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

if sys.platform == "win32":
    from winpty import PtyProcess
else:  # macOS e Linux: a mesma interface sobre o pty do Unix
    from .pty_posix import PtyProcess

from . import clis, diario, launcher, processos, segundo_plano, sinais_pty
from .launcher import Lancamento

SCROLLBACK_MAX = 512 * 1024
ESPERA_SAIDA_CLAUDE = 4.0  # segundos para o claude rodar o SessionEnd antes do kill
ESPERA_SAIDA_SHELL = 1.0  # e para o PowerShell da aba atender o `exit`
INTERVALO_VIGIA_S = 3.0  # snapshot de processos custa ~20-30 ms
AUSENCIA_S = 3.0  # claude.exe já visto e ausente há mais que isso = saiu
# Terminador BEL ou ST (ESC \): o ConPTY hoje repassa o BEL, mas reescreve outros OSC com ST.
_MARCADOR = re.compile(re.escape("\x1b]" + launcher.OSC_FIM) + r"(-?\d*)(?:\x07|\x1b\\)")
_CAUDA_MARCADOR = 64  # o marcador pode vir partido entre duas leituras do PTY
_PREFIXO_MARCADOR = "\x1b]633"  # caminho rápido: sem isto no pedaço, nada de regex
TAMANHO_LEITURA = 65536


def inicio_seguro(texto: str) -> int:
    """Primeiro índice de onde o replay pode começar sem cair no meio de uma sequência.

    Seguro: logo depois de um "\n", ou num ESC que inicia sequência (ESC seguido de
    "\\" é o ST que fecha um OSC, não conta; ESC no fim do texto também não, pois não
    dá para saber o que vem depois). -1 = nenhum ponto seguro.
    """
    n = len(texto)
    i_nl = texto.find("\n")
    i = texto.find("\x1b")
    while i != -1 and (i_nl == -1 or i < i_nl):
        if i + 1 < n and texto[i + 1] != "\\":
            return i
        i = texto.find("\x1b", i + 1)
    return i_nl + 1 if i_nl != -1 else -1


# Consultas ao terminal que o programa fez no passado: Device Attributes (ESC[c, ESC[0c, ESC[>c, ESC[=c)
# e Device Status / posição do cursor (ESC[5n, ESC[6n). No replay da reconexão o xterm responderia de
# novo e a resposta iria ao PTY como digitação ("[?1;2c" no prompt). Respostas já gravadas ficam.
_RE_CONSULTAS = re.compile(r"\x1b\[(?:[>=]?0?c|[56]n)")


def sem_consultas(historico: str) -> str:
    """Histórico para replay sem as consultas DA/DSR (o programa que perguntou já recebeu a resposta)."""
    return _RE_CONSULTAS.sub("", historico) if "\x1b[" in historico else historico


def aparar(buffer: deque, tamanho: int, maximo: int = SCROLLBACK_MAX) -> int:
    """Descarta o começo do anel até caber em `maximo`; devolve o tamanho novo.

    Depois de descartar, o primeiro pedaço é cortado numa fronteira segura (o pedaço
    descartado podia terminar no meio de uma sequência que continua no seguinte).
    """
    if tamanho <= maximo:
        return tamanho
    seguro_por_inteiro = False
    while buffer and tamanho > maximo:
        primeiro = buffer[0]
        excesso = tamanho - maximo
        if len(primeiro) <= excesso:
            buffer.popleft()
            tamanho -= len(primeiro)
            seguro_por_inteiro = primeiro.endswith("\n")
        else:
            buffer[0] = primeiro[excesso:]
            tamanho -= excesso
            seguro_por_inteiro = primeiro[excesso - 1] == "\n"
    while buffer and not seguro_por_inteiro:
        primeiro = buffer[0]
        i = inicio_seguro(primeiro)
        if i == 0:
            break
        if i == -1 or i >= len(primeiro):
            buffer.popleft()
            tamanho -= len(primeiro)
            seguro_por_inteiro = i != -1  # terminou em "\n": o seguinte começa limpo
            continue
        buffer[0] = primeiro[i:]
        tamanho -= i
        break
    return tamanho


@dataclass
class Terminal:
    tid: str
    hub_id: int
    titulo: str
    lancamento: Lancamento
    proc: Any
    criado_em: float = field(default_factory=time.time)
    buffer: deque = field(default_factory=deque)
    tamanho_buffer: int = 0
    total_saida: int = 0  # tudo que já saiu, mesmo o que o buffer descartou: dá para marcar um ponto da saída
    corte_resposta: int = 0  # total_saida na última tecla que responde a um diálogo: o que veio antes já foi respondido
    corte_navega: int = 0  # idem, na última seta com uma pergunta aberta (ela repinta só as opções)
    corte_confianca: int = 0  # idem, na tecla que respondeu à pergunta de confiança
    pergunta_navega: str | None = None  # a pergunta por onde a seta passou
    pergunta_antes: str | None = None  # a pergunta que estava aberta quando veio a última tecla de resposta
    assinantes: set[Callable[[str | None], None]] = field(default_factory=set)
    lock: threading.Lock = field(default_factory=threading.Lock)
    encerrado: bool = False
    encerrado_em: float | None = None
    parada: bool = False  # voltou na partida sem processo nenhum: espera a pessoa clicar em abrir (`estacionar`)
    # Ciclo atual do claude na aba: recomeça no "retomar aqui" (eventos até
    # partida_evento_id deixam de contar para o estado).
    partida_em: float = 0.0
    partida_evento_id: int = 0
    claude_pids: set[int] = field(default_factory=set)
    claude_presente: bool | None = None  # None = vigia ainda não olhou / desligado
    claude_novo_em: float | None = None  # um claude.exe ainda não visto apareceu
    claude_ausente_desde: float | None = None
    claude_sumiu_em: float | None = None  # marcador de fim ou ausência > AUSENCIA_S
    claude_codigo: int | None = None  # exit code (marcador)
    otimista: tuple | None = None  # (quando, último evento id[, teto s]) — POST /estado, túnel
    # Estado de turno lido do PTY (Codex, co/sinais_pty.py): o extrator roda na leitora, o vigia grava.
    sinais: Any = None
    vigia_sinais: Any = None
    _cauda: str = ""

    def __post_init__(self) -> None:
        self.partida_em = self.partida_em or self.criado_em

    @property
    def session_id(self) -> str | None:
        return self.lancamento.session_id

    @property
    def cli(self) -> str:
        return getattr(self.lancamento, "cli", None) or clis.PADRAO

    def estado_claude(self) -> dict[str, Any]:
        return {
            "presente": self.claude_presente,
            "novo_em": self.claude_novo_em,
            "sumiu_em": self.claude_sumiu_em,
            "codigo": self.claude_codigo,
        }

    def relancar(self, ultimo_evento_id: int, agora: float | None = None) -> None:
        """Novo ciclo do claude na mesma aba ("retomar aqui"): esquece o anterior."""
        self.partida_em = agora or time.time()
        self.partida_evento_id = ultimo_evento_id
        self.claude_presente = None
        self.claude_pids = set()
        self.claude_novo_em = self.claude_ausente_desde = self.claude_sumiu_em = None
        self.claude_codigo = None
        self.otimista = None
        self.corte_resposta, self.pergunta_antes = self.total_saida, None
        self.reiniciar_sinais(self.partida_em)

    def reiniciar_sinais(self, agora: float | None = None, prompt: bool = False) -> None:
        """O CLI da aba saiu ou é outro: o detector de turno esquece o anterior (a carga do novo não é turno).
        `prompt`: aba aberta com prompt (o primeiro spinner já é o turno)."""
        vigia = self.vigia_sinais
        if vigia is not None:
            vigia.enviar(self.tid, "reiniciar_prompt" if prompt else "reiniciar", agora)

    def ver_sinais(self, dado: str) -> None:
        """Na leitora: só tira os OSC 0/9 do pedaço (um `in` quando não há nenhum) e põe na fila do vigia."""
        extrator, vigia = self.sinais, self.vigia_sinais
        if extrator is None or vigia is None:
            return  # aba fechada (o fechar desliga os dois)
        achados = extrator.alimentar(dado)
        if achados:
            vigia.enviar(self.tid, achados)

    def ver_marcador(self, dado: str, agora: float | None = None) -> None:
        """O launcher imprime um OSC com o exit code quando o claude volta ao PowerShell."""
        if _PREFIXO_MARCADOR not in dado and _PREFIXO_MARCADOR not in self._cauda + dado[:len(_PREFIXO_MARCADOR)]:
            # caminho rápido (quase toda leitura): só guarda a cauda para um marcador partido
            if len(dado) >= _CAUDA_MARCADOR:
                self._cauda = dado[-_CAUDA_MARCADOR:]
            else:
                self._cauda = (self._cauda + dado)[-_CAUDA_MARCADOR:]
            return
        texto = self._cauda + dado
        fim = None
        for m in _MARCADOR.finditer(texto):
            fim = m
        if fim is not None:
            self.claude_sumiu_em = agora or time.time()
            bruto = fim.group(1)
            self.claude_codigo = int(bruto) if bruto.lstrip("-").isdigit() else None
            self.claude_presente = False
            self.reiniciar_sinais(self.claude_sumiu_em)
            texto = texto[fim.end():]
        self._cauda = texto[-_CAUDA_MARCADOR:]

    def observar_claude(self, pids: set[int], agora: float) -> None:
        """Uma passada do vigia: `pids` = claude.exe descendentes do PowerShell da aba agora."""
        novos = pids - self.claude_pids
        if novos and self.vigia_sinais is not None and self.claude_pids and not (pids & self.claude_pids):
            # CLI aberto de novo na aba (Codex: o estado vem do PTY, sem SessionStart de hook). Se a saída do
            # anterior não foi vista (kill e reabertura entre duas passadas), reinicia agora; o "ciclo" grava o
            # início do novo, e a rodada anterior (Stop velho, turno preso) deixa de valer.
            if self.claude_sumiu_em is None:
                self.reiniciar_sinais(agora)
            self.vigia_sinais.enviar(self.tid, "ciclo", agora)
        if novos:
            self.claude_pids |= novos
            self.claude_novo_em = agora
            self.claude_sumiu_em = None
            self.claude_codigo = None
        if pids:
            self.claude_presente = True
            self.claude_ausente_desde = None
            return
        self.claude_presente = False
        if not self.claude_pids:
            return  # nunca visto: quem cobre o claude que nem abriu é o marcador de fim
        if self.claude_ausente_desde is None:
            self.claude_ausente_desde = agora
        if self.claude_sumiu_em is None and agora - self.claude_ausente_desde > AUSENCIA_S:
            self.claude_sumiu_em = self.claude_ausente_desde
            self.reiniciar_sinais(agora)  # saiu sem marcador (crash, kill): o próximo começa do zero

    def resumo(self) -> dict[str, Any]:
        return {
            "tid": self.tid,
            "hub_id": self.hub_id,
            "titulo": self.titulo,
            "modo": self.lancamento.modo,
            "cli": self.cli,
            "session_id": self.lancamento.session_id,
            "alvo": self.lancamento.extra.get("alvo"),
            "vivo": not self.encerrado,
            "parada": self.parada,
        }

    def _publicar(self, dado: str | None) -> None:
        with self.lock:
            if dado:
                self.buffer.append(dado)
                self.total_saida += len(dado)
                self.tamanho_buffer = aparar(self.buffer, self.tamanho_buffer + len(dado))
            assinantes = list(self.assinantes)
        for cb in assinantes:
            cb(dado)

    def assinar(self, cb: Callable[[str | None], None]) -> str:
        """Registra o assinante e devolve o histórico já emitido."""
        with self.lock:
            self.assinantes.add(cb)
            return "".join(self.buffer)

    def desassinar(self, cb: Callable[[str | None], None]) -> None:
        with self.lock:
            self.assinantes.discard(cb)

    def cauda_buffer(self, n: int = 400) -> str:
        with self.lock:
            partes: list[str] = []
            total = 0
            for pedaco in reversed(self.buffer):
                partes.append(pedaco)
                total += len(pedaco)
                if total >= n:
                    break
        return "".join(reversed(partes))[-n:]

    def escrever(self, dado: str) -> None:
        if not self.encerrado:
            self.proc.write(dado)

    def redimensionar(self, cols: int, rows: int) -> None:
        if not self.encerrado and cols > 0 and rows > 0:
            self.proc.setwinsize(rows, cols)

    def encerrar(self, gracioso: bool = True) -> None:
        """Pede ao claude para sair (Ctrl+C duas vezes → SessionEnd dispara) e mata o shell."""
        if self.encerrado:
            return
        # conversa em segundo plano: a aba só a mostra. O Ctrl+C não a encerraria, só cortaria o turno dela
        if gracioso and self.lancamento.modo != "shell" and not segundo_plano.da_sessao(self.lancamento.session_id):
            try:
                self.proc.write("\x03")
                time.sleep(0.3)
                self.proc.write("\x03")
                limite = time.time() + ESPERA_SAIDA_CLAUDE
                while time.time() < limite and self.proc.isalive():
                    if self.claude_sumiu_em or (not launcher.posix() and "PS " in self.cauda_buffer(400)):
                        break  # voltou ao prompt do PowerShell (no zsh não há texto fixo: vale o marcador): o agente saiu
                    time.sleep(0.2)
                # Só com a saída confirmada (marcador ou vigia; o "PS " pode ser texto do agente): o shell sai por conta
                # própria, sem ser derrubado.
                # Fora do Windows não: quem fecha a aba é o terminate, que ainda vê o que ela deixou rodando ao fundo.
                if self.claude_sumiu_em and self.proc.isalive() and not launcher.posix():
                    self.proc.write("exit\r")
                    limite = time.time() + ESPERA_SAIDA_SHELL
                    while time.time() < limite and self.proc.isalive():
                        time.sleep(0.05)
            except Exception:  # noqa: BLE001
                pass
        if self.proc.isalive():
            try:
                self.proc.terminate(force=True)
            except Exception:  # noqa: BLE001
                pass


class GerenciadorTerminais:
    def __init__(self) -> None:
        self.terminais: dict[str, Terminal] = {}
        self.lock = threading.Lock()
        self._nomes_claude: set[str] | None = None
        self._nomes_resolvidos = False
        self._nomes_por_cli: dict[str, set[str] | None] = {}
        self._vigia: threading.Thread | None = None
        self._parar = threading.Event()
        # Quem grava os eventos de turno lidos do PTY (o servidor liga em `ao_sinal(tid, tipo, payload)`).
        self.ao_sinal: Callable[[str, str, dict[str, Any]], None] | None = None
        self._sinais: sinais_pty.Vigia | None = None
        self.ao_fechar: Callable[[Terminal], None] | None = None  # antes do Ctrl+C (o servidor anota turno cortado)

    def _avisar_fechamento(self, term: Terminal) -> None:
        if self.ao_fechar is not None and not term.encerrado:
            try:
                self.ao_fechar(term)
            except Exception:  # noqa: BLE001 — uma anotação nunca impede de fechar
                pass

    def _vigia_sinais(self) -> sinais_pty.Vigia:
        if self._sinais is None:
            self._sinais = sinais_pty.Vigia(self._emitir_sinal)
        return self._sinais

    def _emitir_sinal(self, tid: str, tipo: str, payload: dict[str, Any]) -> None:
        if self.ao_sinal is not None and tid in self.terminais:
            self.ao_sinal(tid, tipo, payload)

    def abrir(self, hub_id: int, titulo: str, lanc: Lancamento, cols: int = 120, rows: int = 30) -> Terminal:
        proc = PtyProcess.spawn(lanc.argv, cwd=lanc.cwd, env=lanc.env, dimensions=(rows, cols))
        term = Terminal(tid=lanc.tid or uuid.uuid4().hex[:12], hub_id=hub_id, titulo=titulo, lancamento=lanc, proc=proc)
        if lanc.modo != "shell" and lanc.extra.get("sinais") == sinais_pty.FONTE_CODEX:
            term.sinais = sinais_pty.Extrator()
            term.vigia_sinais = self._vigia_sinais()
            term.reiniciar_sinais(term.criado_em, prompt=bool(lanc.extra.get("sinais_prompt")))
        with self.lock:
            self.terminais[term.tid] = term
        diario.anotar("open", term.tid, getattr(proc, "pid", None), kind="shell" if lanc.modo == "shell" else term.cli)
        threading.Thread(target=self._ler, args=(term,), daemon=True, name=f"pty-{term.tid}").start()
        if lanc.modo != "shell":
            self._iniciar_vigia()
        return term

    def estacionar(self, hub_id: int, titulo: str, lanc: Lancamento) -> Terminal:
        """A aba no lugar dela, sem processo. Para o resto do app é uma aba encerrada (não digita, não vigia, não entrega nada);
        abrir de verdade = `abrir` com o mesmo tid, que a substitui."""
        term = Terminal(tid=lanc.tid, hub_id=hub_id, titulo=titulo, lancamento=lanc, proc=None, encerrado=True, parada=True)
        term.encerrado_em = term.criado_em
        with self.lock:
            self.terminais[term.tid] = term
        return term

    # ---- vigia de processos (rede de segurança do "claude saiu") -----------

    def nomes_claude(self) -> set[str] | None:
        if not self._nomes_resolvidos:
            self._nomes_claude = processos.nomes_do_claude(launcher.claude_bin())
            self._nomes_resolvidos = True
        return self._nomes_claude

    def nomes_do_terminal(self, term: Terminal) -> set[str] | None:
        """Nomes de processo que o vigia procura nesta aba (do perfil do CLI dela)."""
        lanc = term.lancamento
        if getattr(lanc, "nomes_definidos", False):
            return set(lanc.nomes_processo) if lanc.nomes_processo else None
        cli = term.cli
        if cli == clis.PADRAO:
            return self.nomes_claude()
        if cli not in self._nomes_por_cli:
            try:
                self._nomes_por_cli[cli] = clis.obter(cli).nomes_processo()
            except ValueError:  # personalizado sem a linha do banco à mão: vigia desligado
                self._nomes_por_cli[cli] = None
        return self._nomes_por_cli[cli]

    def _abas_claude_vivas(self) -> list[Terminal]:
        with self.lock:
            return [t for t in self.terminais.values() if t.lancamento.modo != "shell" and not t.encerrado]

    def vigiar(
        self,
        agora: float | None = None,
        procs: list[tuple[int, int, str]] | None = None,
        nomes: set[str] | None = None,
    ) -> bool:
        """Uma passada: marca em cada aba de agente viva se o processo do CLI dela está rodando.

        `nomes` força os mesmos nomes para todas as abas (testes); sem ele, cada aba
        usa os do seu perfil. Devolve False quando não há o que vigiar (sem aba de
        agente viva, nenhum perfil com nome de processo, ou snapshot indisponível).
        """
        abas = [t for t in self._abas_claude_vivas() if getattr(t.proc, "pid", None)]
        if not abas:
            return False
        alvos = [(t, nomes or self.nomes_do_terminal(t)) for t in abas]
        alvos = [(t, n) for t, n in alvos if n]
        if not alvos:
            return False
        procs = procs if procs is not None else processos.snapshot()
        if procs is None:
            return False
        agora = agora or time.time()
        for t, n in alvos:
            t.observar_claude(processos.pids_com_nome(int(t.proc.pid), n, procs), agora)
        return True

    def _iniciar_vigia(self) -> None:
        with self.lock:
            if self._vigia is not None and self._vigia.is_alive():
                return
            self._vigia = threading.Thread(target=self._laco_vigia, daemon=True, name="vigia-claude")
            self._vigia.start()

    def _laco_vigia(self) -> None:
        # Sem aba de Claude viva, vigiar() volta na hora sem tirar snapshot.
        while not self._parar.wait(INTERVALO_VIGIA_S):
            try:
                self.vigiar()
            except Exception:  # noqa: BLE001 — o vigia é acessório; nunca derruba o app
                pass

    def _ler(self, term: Terminal) -> None:
        while True:
            try:
                dado = term.proc.read(TAMANHO_LEITURA)
            except EOFError:
                break
            except Exception:  # noqa: BLE001
                if not term.proc.isalive():
                    break
                time.sleep(0.05)
                continue
            if dado:
                if term.lancamento.modo != "shell":
                    if term.sinais is not None:
                        term.ver_sinais(dado)
                    term.ver_marcador(dado)
                term._publicar(dado)
            elif not term.proc.isalive():
                break
        term.encerrado_em = time.time()
        term.encerrado = True
        diario.anotar("close", term.tid, getattr(term.proc, "pid", None), seconds=round(term.encerrado_em - term.criado_em))
        term._publicar("\r\n\x1b[90m[processo encerrado]\x1b[0m\r\n")
        term._publicar(None)

    def obter(self, tid: str) -> Terminal | None:
        return self.terminais.get(tid)

    def listar(self) -> list[Terminal]:
        return list(self.terminais.values())

    def fechar(self, tid: str, esperar: bool = False) -> None:
        with self.lock:
            term = self.terminais.pop(tid, None)
        if not term:
            return
        self._avisar_fechamento(term)
        vigia, term.vigia_sinais, term.sinais = term.vigia_sinais, None, None
        if vigia is not None:
            vigia.enviar(tid, "fechar")  # a leitora ainda pode ler sobras: sem vigia, elas não chegam a ele
        if esperar:
            term.encerrar()
        else:
            threading.Thread(target=term.encerrar, daemon=True, name=f"fechar-{tid}").start()

    def fechar_todos(self) -> None:
        """Na saída do app: todos em paralelo, esperando cada um terminar."""
        self._parar.set()
        with self.lock:
            termos = list(self.terminais.values())
            self.terminais.clear()
        for t in termos:
            self._avisar_fechamento(t)
        threads = [threading.Thread(target=t.encerrar, daemon=True) for t in termos]
        for th in threads:
            th.start()
        for th in threads:
            th.join(ESPERA_SAIDA_CLAUDE + ESPERA_SAIDA_SHELL + 2)


def ponte_async(loop: asyncio.AbstractEventLoop, fila: asyncio.Queue) -> Callable[[str | None], None]:
    """Callback thread-safe que empurra a saída do PTY para uma fila asyncio, por rajada.

    A thread leitora acumula num pendente e só agenda um `call_soon_threadsafe`
    quando ainda não há um agendado: uma rajada de leituras vira uma única volta no
    loop e um único item (as strings juntas) na fila. A ordem é preservada e o
    None (fim) vai sempre depois do texto que chegou antes dele.
    """
    trava = threading.Lock()
    pendente: list[str | None] = []
    agendado = False

    def drenar() -> None:
        nonlocal agendado
        with trava:
            itens = pendente[:]
            pendente.clear()
            agendado = False
        textos: list[str] = []
        for item in itens:
            if item is None:
                if textos:
                    fila.put_nowait("".join(textos))
                    textos = []
                fila.put_nowait(None)
            else:
                textos.append(item)
        if textos:
            fila.put_nowait("".join(textos))

    def cb(dado: str | None) -> None:
        nonlocal agendado
        with trava:
            pendente.append(dado)
            if agendado:
                return
            agendado = True
        try:
            loop.call_soon_threadsafe(drenar)
        except RuntimeError:  # loop já fechado (aba desconectando): nada a entregar
            pass

    return cb
