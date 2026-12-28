r"""Abre o Cais a partir do código-fonte: prepara o ambiente na primeira vez e depois só abre o app.

Uso (duplo clique em Iniciar-Cais.cmd faz o mesmo):
    python cais.py                      janela nativa, sem console
    python cais.py --atalho             cria o atalho "Cais" na Área de Trabalho e registra o cais:// (só o seu usuário)
    python cais.py --remover-protocolo  desfaz o registro do cais:// e sai
    python cais.py --console            abre com console (para ver erros)
    python cais.py --navegador          abre no navegador padrão em vez da janela nativa

Só a biblioteca padrão: roda no Python do sistema antes de o .venv existir. O atalho aponta para o pythonw.exe (assinado
pela Python Software Foundation) com este arquivo, e o app roda neste mesmo processo: nenhum shell no meio do caminho.
Dados: %LOCALAPPDATA%\Cais (override: CO_DATA_DIR). Se existir o banco do Centro de Operações (a versão antiga), a primeira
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
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
VENV = RAIZ / ".venv"
PY = VENV / "Scripts" / "python.exe"
PYW = VENV / "Scripts" / "pythonw.exe"
REQUISITOS = RAIZ / "requirements.txt"
MARCA = VENV / ".requirements.sha256"
AGENTES = ("claude", "codex", "cursor-agent", "gemini")
MINIMO = (3, 12)


class Falha(Exception):
    """Mensagem pronta para quem abriu."""


def argumentos(argv: list[str]) -> argparse.Namespace:
    # as formas -Atalho, -Console... são as do antigo Iniciar-Cais.ps1
    ap = argparse.ArgumentParser(prog="cais.py", description="Abre o Cais a partir do código-fonte.")
    ap.add_argument("--atalho", "-Atalho", action="store_true", help="cria o atalho e registra o cais://")
    ap.add_argument("--remover-protocolo", "-RemoverProtocolo", action="store_true", help="desfaz o registro do cais:// e sai")
    ap.add_argument("--console", "-Console", action="store_true", help="abre com console")
    ap.add_argument("--navegador", "-Navegador", action="store_true", help="abre no navegador padrão")
    return ap.parse_args(argv)


def _hash() -> str:
    return hashlib.sha256(REQUISITOS.read_bytes()).hexdigest().upper()


def ambiente_pronto() -> bool:
    try:
        return PY.is_file() and MARCA.read_text(encoding="ascii").strip().upper() == _hash()
    except OSError:
        return False


def preparar_ambiente() -> None:
    """.venv e dependências: só na primeira vez ou quando o requirements.txt muda."""
    if ambiente_pronto():
        return
    if not PY.is_file():
        if sys.version_info < MINIMO:
            raise Falha("O Cais precisa do Python 3.12 ou mais novo: https://www.python.org/downloads/")
        print("Preparando o Cais pela primeira vez (ambiente Python)...", flush=True)
        if subprocess.run([sys.executable, "-m", "venv", str(VENV)]).returncode != 0:
            raise Falha("Falha ao criar o ambiente virtual.")
    print("Instalando dependências...", flush=True)
    pip = [str(PY), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(REQUISITOS)]
    if subprocess.run(pip).returncode != 0:
        raise Falha("Falha ao instalar as dependências (requirements.txt).")
    MARCA.write_text(_hash(), encoding="ascii")


def preparar_dados() -> Path:
    """Pasta de dados própria. Aberto de um terminal da versão antiga, o CO_DATA_DIR herdado aponta para os dados dela:
    ignorar, senão os dois apps dividem o banco."""
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    herdado = os.environ.get("CO_DATA_DIR") or ""
    if not herdado or Path(herdado).name.lower() == "centrooperacoes":
        os.environ["CO_DATA_DIR"] = str(local / "Cais")
    dados = Path(os.environ["CO_DATA_DIR"])
    dados.mkdir(parents=True, exist_ok=True)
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


def criar_atalho(dados: Path) -> None:
    from co import icone, protocolo

    lnk = icone.pasta_da_area_de_trabalho() / "Cais.lnk"
    if not icone.criar_atalho(lnk, PYW, f'"{RAIZ / "cais.py"}"', RAIZ, "Cais: onde seus agentes de IA atracam"):
        raise Falha(f"Não foi possível criar o atalho {lnk}")
    print(f"Atalho criado: {lnk}")
    ok, msg = protocolo.registrar_protocolo(PYW, os.path.abspath(dados))
    print("Protocolo cais:// registrado" if ok else f"AVISO: {msg}")


def main(argv: list[str]) -> int:
    op = argumentos(argv)
    if op.remover_protocolo:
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
    subprocess.Popen([str(PYW), str(RAIZ / "cais.py")], cwd=RAIZ, close_fds=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Falha as exc:
        print(f"\nERRO: {exc}", flush=True)
        sys.exit(1)
