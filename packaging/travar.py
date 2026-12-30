"""Writes packaging/requirements.lock: the exact version and SHA-256 of every wheel that goes into the installer.
Also packaging/montagem.lock: the tool that builds the one package published only as source.
And packaging/requirements-mac.lock: what cais.py installs on macOS (every supported Python, Apple silicon and Intel).
And co/voz.lock: what the app downloads when the user turns voice on.

    python packaging/travar.py            rewrite the lock from the versions installed in this environment (the ones just tested)
    python packaging/travar.py --mac       rewrite requirements-mac.lock: the versions of requirements.lock, plus what only macOS needs
    python packaging/travar.py --voz <dir> rewrite co/voz.lock from the packages in <dir> (pip install --target, just tested)
    python packaging/travar.py --check    list known vulnerabilities published on PyPI for the locked versions; exit 1 if any

Only package metadata is read from pypi.org; nothing is downloaded or installed. The build uses the lock with --require-hashes,
so a package replaced on the index, or a new release nobody tested, cannot get into the installer.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from importlib import metadata
from pathlib import Path

from pip._vendor.packaging.requirements import Requirement
from pip._vendor.packaging.tags import cpython_tags, compatible_tags, mac_platforms
from pip._vendor.packaging.utils import canonicalize_name, parse_wheel_filename
from pip._vendor.packaging.version import Version

RAIZ = Path(__file__).resolve().parent.parent
LOCK = Path(__file__).with_name("requirements.lock")
LOCK_MONTAGEM = Path(__file__).with_name("montagem.lock")
LOCK_MAC = Path(__file__).with_name("requirements-mac.lock")
LOCK_VOZ = RAIZ / "co" / "voz.lock"
MONTAGEM = {"setuptools": "84.2.1"}  # runs only on the build machine, never ships
PYTHON = (3, 14)
TAGS = {*cpython_tags(PYTHON, platforms=["win_amd64"]), *compatible_tags(PYTHON, "cp314", ["win_amd64"])}
MACS = [((3, menor), cpu) for menor in (12, 13, 14, 15) for cpu in ("arm64", "x86_64")]
MACOS = (12, 0)  # the oldest one Cais accepts
SO_TESTES = {"httpx"}
SO_PURO = {"websockets"}  # also has a pure Python wheel: that one goes in, without the optional unsigned accelerator
SO_FONTE = {"proxy-tools"}  # pywebview needs it and it was only ever published as source (pure Python)


def pypi(nome: str, versao: str) -> dict:
    with urllib.request.urlopen(f"https://pypi.org/pypi/{nome}/{versao}/json", timeout=30) as r:
        return json.load(r)


def fechar(raizes: list[str]) -> dict[str, str]:
    """Name -> installed version, following the requirements that apply to this platform."""
    achados: dict[str, str] = {}
    vistos: set[tuple[str, str]] = set()
    fila = [Requirement(x) for x in raizes]
    while fila:
        req = fila.pop()
        nome = canonicalize_name(req.name)
        dist = metadata.distribution(nome)
        achados[nome] = dist.version
        for extra in ("", *sorted(req.extras)):
            if (nome, extra) in vistos:
                continue
            vistos.add((nome, extra))
            for texto in dist.requires or ():
                filho = Requirement(texto)
                if filho.marker is None:
                    if not extra:
                        fila.append(filho)
                elif filho.marker.evaluate({"extra": extra}):
                    fila.append(filho)
    return dict(sorted(achados.items()))


def travar() -> None:
    linhas = [re.sub(r"\s+#.*", "", x).strip() for x in (RAIZ / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    raizes = [x for x in linhas if x and not x.startswith("#") and canonicalize_name(Requirement(x).name) not in SO_TESTES
              and (Requirement(x).marker is None or Requirement(x).marker.evaluate())]  # what only macOS needs stays out of the installer
    gravar(LOCK, fechar([*raizes, "pip"]))
    gravar(LOCK_MONTAGEM, MONTAGEM)


def travar_mac() -> None:
    """Follows the requirements published on PyPI, because no Mac is needed to read them. Shared packages keep the version of the Windows lock."""
    fixos = dict(re.findall(r"^([a-z0-9-]+)==(\S+)", LOCK.read_text(encoding="utf-8"), re.M))
    linhas = [re.sub(r"\s+#.*", "", x).strip() for x in (RAIZ / "requirements.txt").read_text(encoding="utf-8").splitlines()]
    raizes = [Requirement(x) for x in linhas if x and not x.startswith("#") and canonicalize_name(Requirement(x).name) not in SO_TESTES]
    dados: dict[str, dict] = {}
    alvos: dict[str, set] = {}
    for (maior, menor), cpu in MACS:
        amb = {"sys_platform": "darwin", "platform_system": "Darwin", "os_name": "posix", "platform_machine": cpu, "platform_release": "21.0.0",
               "implementation_name": "cpython", "platform_python_implementation": "CPython", "extra": "",
               "python_version": f"{maior}.{menor}", "python_full_version": f"{maior}.{menor}.0", "implementation_version": f"{maior}.{menor}.0"}
        fila, vistos = [*raizes, Requirement("pip")], set()
        while fila:
            req = fila.pop()
            nome = canonicalize_name(req.name)
            if req.marker is not None and not req.marker.evaluate(amb):
                continue
            if nome not in dados:
                versao = fixos.get(nome) or next((s.version for s in req.specifier if s.operator == "=="), None)
                if versao is None:
                    with urllib.request.urlopen(f"https://pypi.org/pypi/{nome}/json", timeout=30) as r:
                        versao = max((v for v, arqs in json.load(r)["releases"].items() if arqs and not Version(v).is_prerelease), key=Version)
                dados[nome] = pypi(nome, versao)
            if Version(dados[nome]["info"]["version"]) not in req.specifier:
                sys.exit(f"{nome} {dados[nome]['info']['version']} does not satisfy {req}")
            alvos.setdefault(nome, set()).add(((maior, menor), cpu))
            if nome not in vistos:
                vistos.add(nome)
                fila += [Requirement(x) for x in dados[nome]["info"]["requires_dist"] or ()]
    saida = ["# Generated by packaging/travar.py --mac (Python 3.12 to 3.15, Apple silicon and Intel). Do not edit by hand."]
    for nome in sorted(alvos):
        versao, hashes = dados[nome]["info"]["version"], set()
        rodas = [(u["digests"]["sha256"], parse_wheel_filename(u["filename"])[3]) for u in dados[nome]["urls"] if u["packagetype"] == "bdist_wheel"]
        if nome in SO_PURO:
            rodas = [(h, t) for h, t in rodas if all(x.platform == "any" for x in t)]
        for py, cpu in sorted(alvos[nome]):
            plataformas = [*mac_platforms(MACOS, cpu)]
            ordem = [*cpython_tags(py, platforms=plataformas), *compatible_tags(py, f"cp{py[0]}{py[1]}", plataformas)]
            boa = next((h for tag in ordem for h, tags in rodas if tag in tags), None)  # the one pip would pick
            if boa is None and nome not in SO_FONTE:
                sys.exit(f"{nome} {versao}: no wheel for Python {py[0]}.{py[1]} on macOS {MACOS[0]} {cpu}")
            if boa:
                hashes.add(boa)
        if not hashes:
            hashes = {u["digests"]["sha256"] for u in dados[nome]["urls"] if u["packagetype"] == "sdist"}
        saida.append(f"{nome}=={versao} " + " ".join(f"--hash=sha256:{h}" for h in sorted(hashes)))
    LOCK_MAC.write_text("\n".join(saida) + "\n", encoding="utf-8", newline="\n")
    print(f"{LOCK_MAC.name}: {len(saida) - 1} packages")


def travar_voz(pasta: str) -> None:
    sys.path.insert(0, pasta)  # the versions in that folder win over the ones in this environment
    sys.path.insert(0, str(RAIZ))
    from co import voz
    gravar(LOCK_VOZ, fechar(list(voz.PACOTES)))


def gravar(arq: Path, pacotes: dict[str, str]) -> None:
    saida = ["# Generated by packaging/travar.py (Python 3.14, Windows x64). Do not edit by hand."]
    for nome, versao in pacotes.items():
        urls = pypi(nome, versao)["urls"]
        rodas = {u["digests"]["sha256"]: parse_wheel_filename(u["filename"])[3] for u in urls if u["packagetype"] == "bdist_wheel"}
        # pip only takes a wheel whose hash is in the lock: leaving out the compiled one is what keeps it out
        hashes = sorted(h for h, tags in rodas.items() if tags & TAGS and (nome not in SO_PURO or all(t.platform == "any" for t in tags)))
        if not hashes and nome in SO_FONTE:
            hashes = [u["digests"]["sha256"] for u in urls if u["packagetype"] == "sdist"]
        if not hashes:
            sys.exit(f"{nome} {versao}: no wheel for Python 3.14 on Windows x64")
        saida.append(f"{nome}=={versao} " + " ".join(f"--hash=sha256:{h}" for h in hashes))
    arq.write_text("\n".join(saida) + "\n", encoding="utf-8", newline="\n")
    print(f"{arq.name}: {len(saida) - 1} packages")


def conferir() -> int:
    ruins = 0
    for nome, versao in re.findall(r"^([a-z0-9-]+)==(\S+)", "".join(x.read_text(encoding="utf-8") for x in (LOCK, LOCK_MAC, LOCK_MONTAGEM, LOCK_VOZ)), re.M):
        for v in pypi(nome, versao).get("vulnerabilities") or ():
            if not v.get("withdrawn"):
                ruins += 1
                print(f"{nome} {versao}: {v['id']} {' '.join(v.get('aliases') or ())} fixed in {', '.join(v.get('fixed_in') or ['?'])}")
    print(f"{ruins} known vulnerabilities")
    return 1 if ruins else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--mac"]:
        sys.exit(travar_mac())
    if sys.argv[1:2] == ["--voz"]:
        sys.exit(travar_voz(sys.argv[2]))
    sys.exit(conferir() if sys.argv[1:] == ["--check"] else travar())
