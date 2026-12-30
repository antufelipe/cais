"""Terminal da aba fora do Windows: o pty do Unix (pacote `ptyprocess`) com a mesma interface do pywinpty que o co/pty_bridge.py usa.

Diferenças que este arquivo resolve:
- no Windows, fechar o console leva junto tudo o que está ligado a ele. Aqui o zsh põe cada comando num grupo de processos próprio, e matar
  só o zsh deixaria o agente rodando solto. `terminate` encerra os processos da aba (os da sessão do terminal e os descendentes do zsh),
  menos as conversas que o Claude mantém em segundo plano, que são de outro dono e sobrevivem à aba (co/segundo_plano.py);
- um programa deixado ao fundo pode segurar o terminal aberto depois que o zsh saiu: a leitura termina assim mesmo."""

from __future__ import annotations

import codecs
import os
import select
import signal
import threading
import time
from typing import Any, Iterable

from ptyprocess import PtyProcess as _Pty
from ptyprocess import PtyProcessError

from . import processos

ESPERA_HUP_S = 1.0  # do aviso de "o terminal fechou" (SIGHUP) até derrubar quem não saiu
PASSO_S = 0.05


def _sinais_padrao() -> None:
    """No filho, antes do zsh: o Python ignora SIGPIPE, e os programas da aba herdariam isso (`yes | head` nunca pararia calado)."""
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)


def _sessao(pid: int) -> int | None:
    try:
        return os.getsid(pid)
    except OSError:
        return None


def poupados(raiz: int, procs: list[tuple[int, int, str]], fundo: Iterable[int], sessao: Any = _sessao) -> set[int]:
    """Quem não é da aba mesmo descendendo dela: cada conversa em segundo plano, o que a sustenta (os pais que já saíram da sessão do
    terminal) e o que ela abriu."""
    pais = {pid: ppid for pid, ppid, _ in procs}
    saida: set[int] = set()
    for pid in fundo:
        if pid not in pais or pid == raiz:
            continue
        topo, vistos = pid, {pid}
        while (pai := pais.get(topo, 0)) > 1 and pai != raiz and pai not in vistos and sessao(pai) != raiz:
            vistos.add(pai)
            topo = pai
        saida |= {topo, *(p for p, _ in processos.descendentes(topo, procs))}
    return saida


def da_aba(raiz: int, procs: list[tuple[int, int, str]], fundo: Iterable[int], sessao: Any = _sessao) -> set[int]:
    """Os processos a encerrar com a aba, sem o próprio zsh (`raiz`)."""
    filhos = {p for p, _ in processos.descendentes(raiz, procs)}
    da_sessao = {p for p, _, _ in procs if p not in filhos and sessao(p) == raiz}  # órfãos: o pai saiu, o terminal é o mesmo
    return (filhos | da_sessao) - poupados(raiz, procs, fundo, sessao) - {0, 1, raiz, os.getpid()}


def _sinalizar(pid: int, sinal: int) -> None:
    try:
        os.kill(pid, sinal)
    except OSError:
        pass  # já saiu, ou é de outra conta (sudo)


def _existe(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


class PtyProcess:
    def __init__(self, proc: Any) -> None:
        self._p = proc
        self.pid: int = proc.pid
        self._fd: int = proc.fd
        self._texto = codecs.getincrementaldecoder("utf-8")("replace")  # um caractere pode vir partido entre duas leituras
        self._trava = threading.Lock()  # waitpid: a leitora, o fechar e o vigia perguntam ao mesmo tempo
        self._escrita = threading.Lock()
        self._fechado = False
        self._saiu = False

    @classmethod
    def spawn(cls, argv: list[str], cwd: str | None = None, env: dict[str, str] | None = None,
              dimensions: tuple[int, int] = (24, 80)) -> "PtyProcess":
        if cwd and not os.path.isdir(cwd):
            raise FileNotFoundError(cwd)
        return cls(_Pty.spawn(argv, cwd=cwd, env=env, dimensions=dimensions, preexec_fn=_sinais_padrao))

    def isalive(self) -> bool:
        with self._trava:
            if not self._saiu:
                try:
                    self._saiu = not self._p.isalive()
                except PtyProcessError:
                    self._saiu = True  # o sistema não conhece mais o processo
            return not self._saiu

    def read(self, tamanho: int = 65536) -> str:
        """Bloqueia até haver saída. EOFError quando o terminal acabou."""
        while True:
            try:
                pronto = select.select([self._fd], [], [], 1.0)[0]
                if not pronto:
                    if self.isalive():
                        continue
                    dado = b""  # o zsh saiu e quem ficou ao fundo está calado: a aba acabou
                else:
                    dado = os.read(self._fd, tamanho)
            except (OSError, ValueError):  # Linux: EIO quando o outro lado fecha; macOS: leitura vazia
                dado = b""
            if not dado:
                self._fechar()
                raise EOFError("terminal encerrado")
            texto = self._texto.decode(dado)
            if texto:
                return texto

    def write(self, texto: str) -> int:
        dado = texto.encode("utf-8", "replace")
        with self._escrita:
            if self._fechado:
                raise EOFError("terminal encerrado")
            feito = 0
            while feito < len(dado):  # texto colado grande não cabe de uma vez no buffer do terminal
                feito += os.write(self._fd, dado[feito:])
        return len(texto)

    def setwinsize(self, linhas: int, colunas: int) -> None:
        if not self._fechado:
            self._p.setwinsize(linhas, colunas)

    def _fechar(self) -> None:
        with self._escrita:
            if self._fechado:
                return
            self._fechado = True
            try:
                self._p.fileobj.close()
            except (OSError, ValueError):
                pass
            self._p.closed, self._p.fd = True, -1
        for _ in range(20):  # recolhe o zsh (senão ele fica como processo morto na tabela)
            if not self.isalive():
                return
            time.sleep(PASSO_S)

    def terminate(self, force: bool = False) -> bool:
        """Encerra a aba inteira: aviso de terminal fechado e, com `force`, derruba quem não saiu."""
        alvos = self._alvos()
        for sinal in (signal.SIGHUP, signal.SIGCONT):  # SIGCONT: um programa parado com Ctrl+Z só recebe o aviso se acordar
            for pid in alvos:
                _sinalizar(pid, sinal)
            if self.isalive():
                _sinalizar(self.pid, sinal)
        limite = time.monotonic() + ESPERA_HUP_S
        while time.monotonic() < limite:
            if not self.isalive() and not any(_existe(pid) for pid in alvos):
                return True
            time.sleep(PASSO_S)
        if not force:
            return not self.isalive()
        agora = {pid: nome for pid, _, nome in processos.snapshot() or []}
        sobraram = {pid for pid, nome in alvos.items() if agora.get(pid) == nome}  # o número pode ter ido para outro programa
        for pid in sobraram | set(self._alvos()):
            _sinalizar(pid, signal.SIGKILL)
        if self.isalive():
            _sinalizar(self.pid, signal.SIGKILL)
        for _ in range(20):
            if not self.isalive():
                return True
            time.sleep(PASSO_S)
        return False

    def _alvos(self) -> dict[int, str]:
        """{pid: nome} do que a aba abriu e deve sair com ela."""
        from . import segundo_plano  # import tardio: só ao fechar

        procs = processos.snapshot() or []
        quais = da_aba(self.pid, procs, segundo_plano.pids())
        return {pid: nome for pid, _, nome in procs if pid in quais}
