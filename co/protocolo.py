"""Protocolo cais:// — clicar no toast do Windows leva à aba (cais://aba/<tid>).

Três peças, só biblioteca padrão (o handler roda solto, pelo pythonw do venv, chamado pelo Windows):

- Arquivo da instância viva: o app (app.py) grava `<pasta de dados>/instancia.json` com {porta, token, pid}
  depois que o servidor sobe e apaga ao sair. É o único jeito de um processo de fora achar o Cais aberto: o
  token muda a cada partida e só existia em memória e no ambiente das abas.
- Handler: `pythonw co/protocolo.py --data-dir "<pasta>" "cais://aba/<tid>"`. O texto da URL vem de fora
  (qualquer página ou programa pode chamar um esquema registrado), então: argv de forma e tamanho fixos (uma
  URL com aspas que escape do "%1" vira argumento a mais e é recusada), URL inteira casada com uma regex
  estrita (tid = 12 hex, como co/launcher.py gera), nada da URL vira caminho, comando ou parâmetro. Com
  instância viva: AllowSetForegroundWindow(pid do Cais) — o processo que o clique acabou de iniciar tem o
  direito de primeiro plano e o repassa — e POST /api/protocolo/focar só em 127.0.0.1 (http.client: sem
  proxy do ambiente), com o token do arquivo. Sem instância viva (sem arquivo, pid morto, conexão recusada,
  401 = outro Cais na porta, 404 = outro servidor sem a rota): abre o Cais normalmente nessa pasta de dados, sem parâmetro nenhum. Instância
  que aceitou a conexão e não respondeu a tempo (ou deu outro erro) NÃO ganha um segundo Cais ao lado: dois
  na mesma pasta brigariam pelo hook-settings.json e pelo registro de abas abertas. O clique só não faz nada.
- Registro: `python co/protocolo.py --registrar --data-dir "<pasta>"` grava HKCU\\Software\\Classes\\cais
  (URL Protocol, DefaultIcon, shell\\open\\command) e `--remover` apaga a árvore inteira; o Iniciar-Cais.ps1
  (-Atalho, -RemoverProtocolo) chama estes dois. Só HKCU (sem admin). Não sobrescreve nem apaga um cais://
  cujo comando não tenha exatamente a forma que este handler grava (_COMANDO_RE). Qualquer cópia do Cais casa
  essa forma: o último -Atalho (da fonte ou da instalada) fica com o protocolo, de propósito.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

ESQUEMA = "cais"
CHAVE = r"Software\Classes\cais"
ARQUIVO_INSTANCIA = "instancia.json"
TOKEN_HEADER = "X-CO-Token"
ROTA_FOCAR = "/api/protocolo/focar"
PRAZO_HTTP_S = 3.0
MAX_URL = 64

TID_RE = re.compile(r"[0-9a-f]{12}")
_URL_RE = re.compile(r"(?i:cais)://(?i:aba)/([0-9a-f]{12})/?")
_TOKEN_RE = re.compile(r"[A-Za-z0-9_\-]{16,128}")
# shell\\open\\command que este handler grava (comando_registro), casado inteiro: é o que define "é do Cais".
# Qualquer cópia do Cais casa (a fonte toma o protocolo da instalada e vice-versa: o último -Atalho vence).
_COMANDO_RE = re.compile(
    r'"[^"]+\\pythonw?\.exe" "[^"]+\\co\\protocolo\.py" --data-dir "([^"]+)" "%1"', re.IGNORECASE)

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = Path(__file__).resolve()
ICO = RAIZ / "assets" / "cais.ico"
_CREATE_NO_WINDOW = 0x08000000
_DETACHED_PROCESS = 0x00000008

# Ambiente que uma aba do Cais põe no agente: o Cais aberto pelo handler nunca herda (dados e hook de outro app).
_HERDADAS = ("CO_HOOK_PORTA", "CO_HOOK_TOKEN", "CO_TID", "CO_HUB_ID", "CO_CLI", "CO_ORIGEM", "CO_SESSAO_ALVO")


# ---- URL ---------------------------------------------------------------------------------------

def tid_valido(tid: Any) -> bool:
    return isinstance(tid, str) and TID_RE.fullmatch(tid) is not None


def url_da_aba(tid: Any) -> str | None:
    """cais://aba/<tid>, ou None se o tid não tem o formato de aba."""
    return f"{ESQUEMA}://aba/{tid}" if tid_valido(tid) else None


def tid_da_url(url: Any) -> str | None:
    """O tid de `cais://aba/<tid>` (barra final opcional, esquema sem caixa); qualquer outra coisa: None."""
    if not isinstance(url, str) or len(url) > MAX_URL:
        return None
    m = _URL_RE.fullmatch(url)
    return m.group(1) if m else None


# ---- arquivo da instância viva --------------------------------------------------------------------

def caminho_instancia(data_dir: str | Path) -> Path:
    return Path(data_dir) / ARQUIVO_INSTANCIA


def escrever_instancia(data_dir: str | Path, porta: int, token: str, pid: int | None = None) -> Path:
    """Grava {porta, token, pid, app} de forma atômica (tmp + replace). Chamado pelo app.py com o servidor de pé.
    `app` é a pasta deste Cais: quem lança o co/cais_mcp.py (o plugin torre) acha o app sem caminho fixo."""
    destino = caminho_instancia(data_dir)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(destino.name + f".{os.getpid()}.tmp")
    from . import privado  # aqui dentro: como handler, este arquivo roda sem o pacote (e não chega aqui)

    privado.escrever(tmp, json.dumps({"porta": int(porta), "token": str(token),
                                      "pid": int(os.getpid() if pid is None else pid),
                                      "app": str(Path(__file__).resolve().parent.parent)}))
    os.replace(tmp, destino)
    return destino


def remover_instancia(data_dir: str | Path, pid: int | None = None) -> bool:
    """Apaga o arquivo se ele é desta instância (outra que subiu depois na mesma pasta fica com o dela)."""
    destino = caminho_instancia(data_dir)
    dados = ler_instancia(data_dir)
    if dados is not None and dados["pid"] != int(os.getpid() if pid is None else pid):
        return False
    try:
        destino.unlink()
        return True
    except OSError:
        return False


def ler_instancia(data_dir: str | Path) -> dict[str, Any] | None:
    """{porta, token, pid} validados, ou None (sem arquivo, ilegível ou fora do formato)."""
    try:
        dados = json.loads(caminho_instancia(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(dados, dict):
        return None
    porta, token, pid = dados.get("porta"), dados.get("token"), dados.get("pid")
    if not (isinstance(porta, int) and not isinstance(porta, bool) and 0 < porta < 65536):
        return None
    if not (isinstance(token, str) and _TOKEN_RE.fullmatch(token)):
        return None
    if not (isinstance(pid, int) and not isinstance(pid, bool) and pid > 0):
        return None
    return {"porta": porta, "token": token, "pid": pid}


# ---- handler ------------------------------------------------------------------------------------

def pid_vivo(pid: int) -> bool:
    """O processo existe (Windows: OpenProcess + GetExitCodeProcess). Na dúvida, True (a porta decide)."""
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
        except Exception:
            return True
    try:
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        h = k.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5  # acesso negado = existe
        try:
            codigo = wintypes.DWORD()
            k.GetExitCodeProcess(h, ctypes.byref(codigo))
            return codigo.value == 259  # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    except Exception:
        return True


def permitir_primeiro_plano(pid: int) -> bool:
    """Repassa ao Cais o direito de primeiro plano que este processo (recém-iniciado pelo clique) tem."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.WinDLL("user32").AllowSetForegroundWindow(int(pid)))
    except Exception:
        return False


FOCADA = "focada"    # a instância atendeu (200)
AUSENTE = "ausente"  # ninguém do Cais nesta porta: conexão recusada/não aceita ou 401 (token de outra partida)
FALHOU = "falhou"    # alguém aceitou a conexão e não respondeu direito (prazo, 5xx): não abrir outro Cais


def pedir_foco(porta: int, token: str, tid: str, prazo: float = PRAZO_HTTP_S) -> str:
    """POST /api/protocolo/focar em 127.0.0.1:<porta>: FOCADA, AUSENTE ou FALHOU."""
    import http.client

    try:
        con = http.client.HTTPConnection("127.0.0.1", int(porta), timeout=prazo)
    except Exception:
        return AUSENTE
    try:
        try:
            con.connect()
        except OSError:  # recusada ou sem aceitar no prazo (o Windows insiste no SYN ~2 s): ninguém ali
            return AUSENTE
        con.request("POST", ROTA_FOCAR, body=json.dumps({"tid": tid}),
                    headers={"Content-Type": "application/json", TOKEN_HEADER: token})
        r = con.getresponse()
        r.read(65536)
        if r.status == 200:
            return FOCADA
        # 401 = Cais de outra partida (token velho); 404 = outro servidor sem a rota (pid reaproveitado, porta tomada)
        return AUSENTE if r.status in (401, 404) else FALHOU
    except Exception:
        return FALHOU
    finally:
        try:
            con.close()
        except Exception:
            pass


def abrir_cais(data_dir: str | Path) -> bool:
    """Abre o Cais normalmente na pasta de dados dada (pythonw app.py, sem argumento algum)."""
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    if pyw.is_file():
        exe = pyw
    env = {k: v for k, v in os.environ.items() if k not in _HERDADAS}
    env["CO_DATA_DIR"] = str(data_dir)
    try:
        subprocess.Popen(
            [str(exe), str(RAIZ / "app.py")], cwd=str(RAIZ), env=env, close_fds=True,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=(_CREATE_NO_WINDOW | _DETACHED_PROCESS) if sys.platform == "win32" else 0,
        )
        return True
    except Exception:
        return False


def tratar(
    url: str,
    data_dir: str | Path,
    *,
    vivo: Callable[[int], bool] = pid_vivo,
    permitir: Callable[[int], bool] = permitir_primeiro_plano,
    focar: Callable[[int, str, str], str] = pedir_foco,
    abrir: Callable[[str | Path], bool] = abrir_cais,
) -> str:
    """"invalida" (nada feito), "focada" (instância viva atendeu), "falhou" (instância viva não respondeu
    direito: nada feito, para não abrir um segundo Cais na mesma pasta) ou "aberta" (Cais aberto do zero)."""
    tid = tid_da_url(url)
    if tid is None:
        return "invalida"
    inst = ler_instancia(data_dir)
    if inst is not None and vivo(inst["pid"]):
        permitir(inst["pid"])
        r = focar(inst["porta"], inst["token"], tid)
        if r == FOCADA:
            return "focada"
        if r != AUSENTE:
            return "falhou"
    abrir(data_dir)
    return "aberta"


# ---- registro (HKCU) ----------------------------------------------------------------------------

def _entre_aspas(caminho: str) -> str:
    """Barra final dobrada antes da aspa (D:\\ vira "D:\\\\"): sem isso o CommandLineToArgvW lê a barra mais a aspa
    como aspa literal e a linha de comando muda de forma. Raiz de drive é o caso que o abspath deixa com barra."""
    return f'"{caminho}\\"' if caminho.endswith("\\") else f'"{caminho}"'


def comando_registro(pythonw: str | Path, data_dir: str | Path, script: str | Path = SCRIPT) -> str:
    """O shell\\open\\command: caminhos e "%1" entre aspas, a URL sempre por último."""
    partes = [str(pythonw), str(script), str(data_dir)]
    if any('"' in p or not p.strip() for p in partes):
        raise ValueError("caminho vazio ou com aspas")
    if partes[0].endswith("\\") or partes[1].endswith("\\"):
        raise ValueError("executável ou script terminando em barra")
    return f'"{partes[0]}" "{partes[1]}" --data-dir {_entre_aspas(partes[2])} "%1"'


def valores_registro(pythonw: str | Path, data_dir: str | Path, icone: str | Path = ICO,
                     script: str | Path = SCRIPT) -> dict[str, dict[str, str]]:
    """Subchave (relativa a CHAVE) → {nome do valor ("" = padrão): dado}."""
    return {
        "": {"": "URL:Cais", "URL Protocol": ""},
        "DefaultIcon": {"": f'"{icone}",0'},
        r"shell\open\command": {"": comando_registro(pythonw, data_dir, script)},
    }


def _winreg():
    import winreg

    return winreg


def _comando_atual(reg: Any) -> str | None:
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, CHAVE + r"\shell\open\command") as k:
            valor, _ = reg.QueryValueEx(k, "")
            return str(valor)
    except OSError:
        return None


def _existe(reg: Any) -> bool:
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, CHAVE):
            return True
    except OSError:
        return False


def _eh_nosso(comando: str | None) -> bool:
    """O comando registrado tem exatamente a forma que comando_registro grava (não basta citar protocolo.py)."""
    return isinstance(comando, str) and _COMANDO_RE.fullmatch(comando) is not None


def registrado_para(data_dir: str | Path, *, reg: Any = None) -> bool:
    """O cais:// está registrado com este handler E esta pasta de dados (o clique chega a esta instância).
    Só leitura; qualquer falha = False."""
    if reg is None and sys.platform != "win32":
        return False
    try:
        cmd = _comando_atual(reg or _winreg())
    except Exception:
        return False
    m = _COMANDO_RE.fullmatch(cmd) if isinstance(cmd, str) else None
    if m is None:
        return False
    registrada = m.group(1)
    barras = len(registrada) - len(registrada.rstrip("\\"))
    if barras % 2:  # barra solta antes da aspa: o Windows não entrega essa pasta ao handler (o clique não faz nada)
        return False
    registrada = registrada[: len(registrada) - barras // 2]  # raiz de drive gravada com a barra dobrada
    return os.path.normcase(os.path.normpath(registrada)) == os.path.normcase(os.path.normpath(str(data_dir)))


def registrar_protocolo(pythonw: str | Path, data_dir: str | Path, *, icone: str | Path = ICO,
                        script: str | Path = SCRIPT, reg: Any = None) -> tuple[bool, str]:
    """Grava HKCU\\Software\\Classes\\cais. Recusa sobrescrever um cais:// de outro programa."""
    reg = reg or _winreg()
    if _existe(reg) and not _eh_nosso(_comando_atual(reg)):
        return False, "HKCU\\Software\\Classes\\cais ja existe e nao e do Cais: nada alterado"
    for sub, valores in valores_registro(pythonw, data_dir, icone, script).items():
        caminho = CHAVE + ("\\" + sub if sub else "")
        with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, caminho, 0, reg.KEY_WRITE) as k:
            for nome, dado in valores.items():
                reg.SetValueEx(k, nome, 0, reg.REG_SZ, dado)
    return True, comando_registro(pythonw, data_dir, script)


def _apagar_arvore(reg: Any, caminho: str) -> None:
    """DeleteKey só apaga chave sem filhas: desce enumerando (EnumKey) e apaga da folha para a raiz, sem
    deixar resto. Subchave que outro programa ou o Windows gravou (ddeexec,
    shell\\edit...) vai junto: a árvore é do Cais, conferido antes pelo comando."""
    while True:
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, caminho) as k:
                filha = reg.EnumKey(k, 0)
        except OSError:  # sem mais filhas (ERROR_NO_MORE_ITEMS) ou a chave já não existe
            break
        _apagar_arvore(reg, caminho + "\\" + filha)
    try:
        reg.DeleteKey(reg.HKEY_CURRENT_USER, caminho)
    except OSError:
        pass


def remover_protocolo(*, reg: Any = None, script: str | Path | None = None) -> tuple[bool, str]:
    """Apaga HKCU\\Software\\Classes\\cais inteira (com qualquer subchave). Só se for deste handler.
    Com `script` (o desinstalador): só se o registro apontar para ESTA cópia do protocolo.py; outra
    instalação do Cais que tomou o protocolo fica como está."""
    reg = reg or _winreg()
    if not _existe(reg):
        return True, "protocolo cais:// nao estava registrado"
    atual = _comando_atual(reg)
    if not _eh_nosso(atual):
        return False, "HKCU\\Software\\Classes\\cais nao e do Cais: nada removido"
    if script is not None and f'"{os.path.normcase(str(script))}"' not in os.path.normcase(atual or ""):
        return True, "protocolo cais:// e de outra copia do Cais: nada removido"
    _apagar_arvore(reg, CHAVE)
    if _existe(reg):
        return False, "protocolo cais:// nao foi removido por inteiro"
    return True, "protocolo cais:// removido"


# ---- entrada ------------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    """Formas aceitas (exatas; qualquer outra coisa sai com 2 sem fazer nada):
        --data-dir <pasta> <url>          handler (o que o Windows chama)
        --registrar --data-dir <pasta>    instalador
        --remover                         instalador
    """
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) == 3 and a[0] == "--data-dir" and a[1]:
        return 0 if tratar(a[2], a[1]) != "invalida" else 2
    if len(a) == 3 and a[0] == "--registrar" and a[1] == "--data-dir" and a[2]:
        exe = Path(sys.executable)
        pyw = exe.with_name("pythonw.exe")
        ok, msg = registrar_protocolo(pyw if pyw.is_file() else exe, os.path.abspath(a[2]))
        print(msg)
        return 0 if ok else 1
    if a == ["--remover"]:
        ok, msg = remover_protocolo(script=SCRIPT)
        print(msg)
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    # rodado como script (co/ no sys.path[0]): o pacote não é preciso, e co/ não deve sombrear nada
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() != SCRIPT.parent]
    sys.exit(main())
