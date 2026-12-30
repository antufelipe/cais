r"""Abre o Cais a partir do código-fonte: prepara o ambiente na primeira vez e depois só abre o app.

Uso (duplo clique em Iniciar-Cais.cmd, ou Iniciar-Cais.command no macOS, faz o mesmo):
    python cais.py                      janela nativa, sem console
    python cais.py --atalho             (macOS) cria ~/Applications/Cais.app, que abre esta cópia do código
    python cais.py --atalho             (Windows) cria o atalho "Cais" na Área de Trabalho e registra o cais:// (só o seu usuário)
    python cais.py --remover-protocolo  desfaz o registro do cais:// e sai
    python cais.py --console            abre com console (para ver erros)
    python cais.py --navegador          abre no navegador padrão em vez da janela nativa

Só a biblioteca padrão: roda no Python do sistema antes de o .venv existir. O atalho aponta para o pythonw.exe (assinado
pela Python Software Foundation) com este arquivo, e o app roda neste mesmo processo: nenhum shell no meio do caminho.
Dados: %LOCALAPPDATA%\Cais, ou ~/Library/Application Support/Cais no macOS (override: CO_DATA_DIR). Se existir o banco do Centro de Operações (a versão antiga), a primeira
execução o COPIA; o original fica intacto.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
VENV = RAIZ / ".venv"
WINDOWS = sys.platform == "win32"
PY = VENV / "Scripts" / "python.exe" if WINDOWS else VENV / "bin" / "python"
PYW = VENV / "Scripts" / "pythonw.exe" if WINDOWS else PY
MAC = sys.platform == "darwin"
# No macOS, versões exatas conferidas por SHA-256 (packaging/travar.py --mac); no Windows, quem usa lock é o instalador
REQUISITOS = RAIZ / "packaging" / "requirements-mac.lock" if MAC else RAIZ / "requirements.txt"
MONTAGEM = RAIZ / "packaging" / "montagem.lock"
MARCA = VENV / ".requirements.sha256"
AGENTES = ("claude", "codex", "cursor-agent", "gemini")
MINIMO = (3, 12)
AJUDA_MAC = ("\nO Cais não foi aberto. Confira a internet e rode de novo: a instalação recomeça sozinha, e seus dados não são tocados.\n"
             "Se a mensagem acima falar em HASHES, um pacote baixado não é o esperado: não insista, avise em "
             "https://github.com/antufelipe/cais/issues\n"
             "(Packages could not be installed. Check your connection and run it again; it starts over by itself. "
             "If the message above mentions HASHES, stop and open an issue.)")
MAXIMO_MAC = (3, 15)  # o último Python que o requirements-mac.lock cobre


class Falha(Exception):
    """Mensagem pronta para quem abriu."""


def argumentos(argv: list[str]) -> argparse.Namespace:
    # as formas -Atalho, -Console... são as do antigo Iniciar-Cais.ps1
    ap = argparse.ArgumentParser(prog="cais.py", description="Abre o Cais a partir do código-fonte.")
    ap.add_argument("--atalho", "-Atalho", action="store_true", help="cria o atalho e registra o cais://")
    ap.add_argument("--remover-protocolo", "-RemoverProtocolo", action="store_true", help="desfaz o registro do cais:// e sai")
    ap.add_argument("--console", "-Console", action="store_true", help="abre com console")
    ap.add_argument("--navegador", "-Navegador", action="store_true", help="abre no navegador padrão")
    ap.add_argument("--pelo-app", action="store_true", help=argparse.SUPPRESS)  # quem chama é o Cais.app do macOS
    return ap.parse_args(argv)


def _hash() -> str:
    return hashlib.sha256(REQUISITOS.read_bytes()).hexdigest().upper()


def ambiente_pronto() -> bool:
    try:
        return PY.is_file() and MARCA.read_text(encoding="ascii").strip().upper() == _hash()
    except OSError:
        return False


def preparar_ambiente() -> None:
    """.venv e dependências: só na primeira vez ou quando a lista de pacotes muda."""
    if ambiente_pronto():
        return
    # Sem a marca, uma instalação ficou pela metade (ou nem começou). No macOS o ambiente é refeito do zero, e não remendado.
    refazer = MAC and not MARCA.is_file() and Path(sys.prefix).resolve() != VENV.resolve()
    if refazer or not PY.is_file():
        if sys.version_info < MINIMO:
            raise Falha("O Cais precisa do Python 3.12 ou mais novo: https://www.python.org/downloads/")
        if MAC and sys.version_info[:2] > MAXIMO_MAC:
            raise Falha("Este Python é mais novo do que os que esta versão do Cais conhece. Instale o 3.14: https://www.python.org/downloads/")
        print("Preparando o Cais pela primeira vez (ambiente Python)...", flush=True)
        if subprocess.run([sys.executable, "-m", "venv", *(["--clear"] if MAC else []), str(VENV)]).returncode != 0:
            raise Falha("Falha ao criar o ambiente virtual.")
    print("Instalando dependências...", flush=True)
    if not (instalar_com_hash(PY) if MAC else subprocess.run([*_pip(PY), "-r", str(REQUISITOS)]).returncode == 0):
        raise Falha(f"Falha ao instalar as dependências ({REQUISITOS.name})." + (AJUDA_MAC if MAC else ""))
    MARCA.write_text(_hash(), encoding="ascii")


def _pip(python: Path) -> list[str]:
    return [str(python), "-m", "pip", "install", "-q", "--disable-pip-version-check"]


def instalar_com_hash(python: Path) -> bool:
    """macOS: só o que está nos dois locks. O proxy-tools só existe em código-fonte; quem o monta é o setuptools do
    montagem.lock, numa pasta temporária (sozinho, o pip baixaria o mais novo, sem versão nem hash). Igual ao build.ps1."""
    travado = [*_pip(python), "--no-warn-script-location", "--require-hashes", "--no-deps", "--only-binary", ":all:"]
    with tempfile.TemporaryDirectory() as montagem:
        return (subprocess.run([*travado, "--target", montagem, "-r", str(MONTAGEM)]).returncode == 0
                and subprocess.run([*travado, "--no-binary", "proxy-tools", "--no-build-isolation", "-r", str(REQUISITOS)],
                                   env={**os.environ, "PYTHONPATH": montagem}).returncode == 0)


def preparar_dados() -> Path:
    """Pasta de dados própria. Aberto de um terminal da versão antiga, o CO_DATA_DIR herdado aponta para os dados dela:
    ignorar, senão os dois apps dividem o banco."""
    from co import config, privado

    local = config.pasta_de_dados_do_sistema()
    herdado = os.environ.get("CO_DATA_DIR") or ""
    if not herdado or Path(herdado).name.lower() == "centrooperacoes":
        os.environ["CO_DATA_DIR"] = str(local / "Cais")
    dados = Path(os.environ["CO_DATA_DIR"])
    privado.pasta(dados)
    novo, antigo = dados / "centro.db", local / "CentroOperacoes" / "centro.db"
    if not novo.exists() and antigo.is_file():
        import sqlite3

        print("Copiando seus projetos e conversas do Centro de Operações...", flush=True)
        parcial = dados / "centro.db.parcial"
        try:
            a, b = sqlite3.connect(antigo), sqlite3.connect(parcial)
            try:
                a.backup(b)
            finally:
                a.close()
                b.close()
            os.replace(parcial, novo)
        except (OSError, sqlite3.Error):
            parcial.unlink(missing_ok=True)
            print("AVISO: não foi possível copiar o banco antigo; o Cais abre vazio.", flush=True)
    return dados


def criar_app() -> None:
    """macOS: ~/Applications/Cais.app apontando para esta cópia do código."""
    pasta = RAIZ / "packaging" / "mac"
    if subprocess.run([str(PY), str(pasta / "montar_app.py"), "--source"]).returncode != 0:
        raise Falha("Não foi possível criar o Cais.app em ~/Applications.")


def abrir_pelo_app() -> int:
    """Troca este processo pelo app: para o macOS, a janela segue sendo a do Cais.app que a pessoa clicou."""
    if not ambiente_pronto():  # falta instalar algo: refaz no Terminal, para a pessoa ver o que acontece
        return subprocess.run(["/usr/bin/open", "-a", "Terminal", str(RAIZ / "Iniciar-Cais.command")]).returncode
    preparar_dados()
    os.chdir(RAIZ)
    os.execv(PY, [str(PY), str(RAIZ / "app.py")])


def criar_atalho(dados: Path) -> None:
    if not WINDOWS:
        return criar_app()
    from co import icone, protocolo

    lnk = icone.pasta_da_area_de_trabalho() / "Cais.lnk"
    if not icone.criar_atalho(lnk, PYW, f'"{RAIZ / "cais.py"}"', RAIZ, "Cais: onde seus agentes de IA atracam"):
        raise Falha(f"Não foi possível criar o atalho {lnk}")
    print(f"Atalho criado: {lnk}")
    ok, msg = protocolo.registrar_protocolo(PYW, os.path.abspath(dados))
    print("Protocolo cais:// registrado" if ok else f"AVISO: {msg}")


def main(argv: list[str]) -> int:
    op = argumentos(argv)
    if op.pelo_app and not WINDOWS:
        return abrir_pelo_app()
    if op.remover_protocolo:
        if not WINDOWS:
            print("O cais:// só existe no Windows: nada a remover.")
            return 0
        from co import protocolo

        ok, msg = protocolo.remover_protocolo(script=protocolo.SCRIPT)
        print(msg)
        return 0 if ok else 1
    sem_console = sys.stdout is None
    if sem_console and not ambiente_pronto():
        # veio do atalho e falta instalar algo: refaz num console visível, para a pessoa ver o que acontece
        subprocess.Popen([str(PY), str(RAIZ / "cais.py"), *argv], cwd=RAIZ, creationflags=subprocess.CREATE_NEW_CONSOLE)
        return 0
    preparar_ambiente()
    dados = preparar_dados()
    if not sem_console and not any(shutil.which(a) for a in AGENTES):
        print(f"AVISO: nenhum agente ({', '.join(AGENTES)}) no PATH. O Cais abre, mas só o Terminal funciona.")
    if op.atalho:
        criar_atalho(dados)
    extra = ["--browser"] if op.navegador else []
    if op.console or op.navegador:
        return subprocess.run([str(PY), str(RAIZ / "app.py"), *extra], cwd=RAIZ).returncode
    if sem_console and Path(sys.prefix).resolve() == VENV.resolve():
        sys.argv = [str(RAIZ / "app.py")]
        runpy.run_path(sys.argv[0], run_name="__main__")  # sai com o código do app
        return 0
    if not WINDOWS:  # solto do Terminal: fechar a janela dele não fecha o Cais
        nulo = subprocess.DEVNULL
        subprocess.Popen([str(PY), str(RAIZ / "app.py")], cwd=RAIZ, start_new_session=True, stdin=nulo, stdout=nulo, stderr=nulo)
        return 0
    subprocess.Popen([str(PYW), str(RAIZ / "cais.py")], cwd=RAIZ, close_fds=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Falha as exc:
        print(f"\nERRO: {exc}", flush=True)
        sys.exit(1)
