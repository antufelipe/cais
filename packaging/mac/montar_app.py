"""Builds Cais.app for macOS.

    python packaging/mac/montar_app.py --source                    a small app that opens this copy of the source code (what
                                                                   `python3 cais.py --atalho` puts in ~/Applications)
    python packaging/mac/montar_app.py --runtime <python folder>   a self-contained app in dist/, with its own Python

--runtime takes a relocatable Python (bin/python3 inside), already downloaded and checked by you: this script never downloads one. The
packages come from packaging/requirements-mac.lock, checked by SHA-256.

THE --runtime MODE WAS NEVER RUN ON A REAL MAC, and its result is not signed or notarized: see docs/macos.md for what is missing. Only the
standard library is used, and the source mode works on any system (that is how the tests check it).
"""

from __future__ import annotations

import argparse
import os
import plistlib
import re
import shlex
import shutil
import struct
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
IDENTIFICADOR = "io.github.antufelipe.cais"
PASTAS = ("co", "static", "toolkit", "assets")
ARQUIVOS = ("app.py", "hook_entry.py", "LICENSE")
MINIMO = "12.0"


def versao() -> str:
    return re.search(r'__version__\s*=\s*"([^"]+)"', (RAIZ / "co" / "__init__.py").read_text(encoding="utf-8")).group(1)


def info_plist() -> bytes:
    return plistlib.dumps({
        "CFBundleName": "Cais", "CFBundleDisplayName": "Cais", "CFBundleIdentifier": IDENTIFICADOR, "CFBundleExecutable": "Cais",
        "CFBundlePackageType": "APPL", "CFBundleIconFile": "Cais", "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleShortVersionString": versao(), "CFBundleVersion": versao(), "LSMinimumSystemVersion": MINIMO,
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": "Cais uses the microphone only while you hold the voice key, to write what you say.",
    })


def icns(png: bytes) -> bytes:
    """The icon container of macOS around one square PNG (128 to 1024 px)."""
    largura, altura = struct.unpack(">II", png[16:24])
    tipo = {128: b"ic07", 256: b"ic08", 512: b"ic09", 1024: b"ic10"}.get(largura)
    if tipo is None or largura != altura:
        raise ValueError(f"icon must be 128, 256, 512 or 1024 px square, not {largura}x{altura}")
    bloco = tipo + struct.pack(">I", len(png) + 8) + png
    return b"icns" + struct.pack(">I", len(bloco) + 8) + bloco


AVISO_SEM_PASTA = ('display alert "Cais: folder not found / pasta não encontrada" message "This app only points to the folder of Cais, and that '
                   'folder was moved or deleted. Your data is safe. In Terminal, go to the new folder and run: sh Iniciar-Cais.command --atalho'
                   '\\n\\nEste app só aponta para a pasta do Cais, que foi movida ou apagada. Seus dados continuam salvos. No Terminal, entre na '
                   'pasta nova e rode: sh Iniciar-Cais.command --atalho"')


def lancador_da_fonte(raiz: Path) -> str:
    """Goes to cais.py, which prepares what is missing. Without the environment, it opens Terminal so the person sees the progress.
    Without the folder (moved or deleted), it says so: otherwise the app would just not open."""
    r = shlex.quote(str(raiz))
    return (f"#!/bin/sh\nRAIZ={r}\nPY=\"$RAIZ/.venv/bin/python\"\n"
            f"[ -f \"$RAIZ/cais.py\" ] || exec /usr/bin/osascript -e {shlex.quote(AVISO_SEM_PASTA)}\n"
            '[ -x "$PY" ] || exec /usr/bin/open -a Terminal "$RAIZ/Iniciar-Cais.command"\n'
            'exec "$PY" "$RAIZ/cais.py" --pelo-app\n')


LANCADOR_COMPLETO = ('#!/bin/sh\nR="$(cd "$(dirname "$0")/../Resources" && pwd)"\nexport PYTHONDONTWRITEBYTECODE=1\n'
                     'exec "$R/python/bin/python3" "$R/app/app.py"\n')


def montar(destino: Path, runtime: Path | None = None) -> Path:
    """Builds next to the target and swaps at the end, so a failure leaves the previous app as it was."""
    novo = destino.with_name(f".{destino.name}.{os.getpid()}")
    shutil.rmtree(novo, ignore_errors=True)
    recursos, binarios = novo / "Contents" / "Resources", novo / "Contents" / "MacOS"
    try:
        recursos.mkdir(parents=True)
        binarios.mkdir()
        (novo / "Contents" / "Info.plist").write_bytes(info_plist())
        (recursos / "Cais.icns").write_bytes(icns((RAIZ / "assets" / "cais.png").read_bytes()))
        if runtime is not None:
            embutir(recursos, runtime)
        lancador = binarios / "Cais"
        lancador.write_text(LANCADOR_COMPLETO if runtime else lancador_da_fonte(RAIZ), encoding="utf-8", newline="\n")
        lancador.chmod(0o755)
        trocar(novo, destino)
    finally:
        shutil.rmtree(novo, ignore_errors=True)
    return destino


def trocar(novo: Path, destino: Path) -> None:
    if destino.exists():
        try:
            dono = plistlib.loads((destino / "Contents" / "Info.plist").read_bytes()).get("CFBundleIdentifier")
        except (OSError, ValueError, plistlib.InvalidFileException):
            dono = None
        if dono != IDENTIFICADOR:
            raise SystemExit(f"{destino} is not a Cais app: nothing was changed. Rename or move it and run this again.")
        shutil.rmtree(destino)
    os.replace(novo, destino)


def embutir(recursos: Path, runtime: Path) -> None:
    python = runtime / "bin" / "python3"
    if not python.exists():
        raise SystemExit(f"{python} not found: --runtime needs the folder of a relocatable Python")
    shutil.copytree(runtime, recursos / "python", symlinks=True)
    sys.path.insert(0, str(RAIZ))
    import cais

    if not cais.instalar_com_hash(recursos / "python" / "bin" / "python3"):
        raise SystemExit("pip failed")
    app = recursos / "app"
    app.mkdir()
    for nome in ARQUIVOS:
        shutil.copy2(RAIZ / nome, app / nome)
    for nome in PASTAS:
        shutil.copytree(RAIZ / nome, app / nome, ignore=shutil.ignore_patterns("__pycache__"))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Builds Cais.app.")
    modo = ap.add_mutually_exclusive_group(required=True)
    modo.add_argument("--source", action="store_true", help="an app that opens this copy of the source code")
    modo.add_argument("--runtime", type=Path, help="folder of a relocatable Python, for a self-contained app")
    ap.add_argument("--out", type=Path, help="where to create Cais.app (default: ~/Applications for --source, dist/ for --runtime)")
    op = ap.parse_args(argv)
    pasta = op.out or (Path.home() / "Applications" if op.source else RAIZ / "dist")
    pasta.mkdir(parents=True, exist_ok=True)
    print(montar(pasta / "Cais.app", op.runtime))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
