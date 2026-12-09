"""Árvore de processos do Windows sem dependência nova (ctypes + Toolhelp32).

Serve à rede de segurança do "agente saiu dentro da aba": o PowerShell da aba
continua vivo (-NoExit), mas o `claude.exe` filho dele pode morrer sem
`SessionEnd` (crash, kill) — inclusive um `claude` digitado à mão, que não
passa pelo marcador de fim do launcher. Um snapshot custa ~30 ms com ~400
processos, então o vigia roda no máximo a cada 3 s e só com abas de Claude.
"""

from __future__ import annotations

import ctypes
import os
import shutil
from typing import Iterable

TH32CS_SNAPPROCESS = 0x00000002

if os.name == "nt":
    from ctypes import wintypes

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _k32.Process32FirstW.restype = wintypes.BOOL
    _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _k32.Process32NextW.restype = wintypes.BOOL
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _INVALIDO = ctypes.c_void_p(-1).value
else:  # pragma: no cover — o app só roda no Windows
    _k32 = None


def _snapshot_posix() -> list[tuple[int, int, str]] | None:
    """macOS/Linux: `ps` (pid, ppid, nome do executável em minúsculas)."""
    import subprocess

    try:
        r = subprocess.run(["ps", "-axo", "pid=,ppid=,comm="], capture_output=True, text=True, timeout=5)
    except Exception:
        return None
    if r.returncode != 0:
        return None
    saida = []
    for linha in r.stdout.splitlines():
        partes = linha.strip().split(None, 2)
        if len(partes) == 3 and partes[0].isdigit() and partes[1].isdigit():
            saida.append((int(partes[0]), int(partes[1]), os.path.basename(partes[2].strip()).lower()))
    return saida


def snapshot() -> list[tuple[int, int, str]] | None:
    """[(pid, ppid, exe em minúsculas)] de todos os processos; None se falhar."""
    if os.name != "nt":
        return _snapshot_posix()
    if _k32 is None:
        return None
    h = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not h or h == _INVALIDO:
        return None
    try:
        entrada = _PROCESSENTRY32W()
        entrada.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        saida = []
        ok = _k32.Process32FirstW(h, ctypes.byref(entrada))
        while ok:
            saida.append((int(entrada.th32ProcessID), int(entrada.th32ParentProcessID), entrada.szExeFile.lower()))
            ok = _k32.Process32NextW(h, ctypes.byref(entrada))
        return saida
    finally:
        _k32.CloseHandle(h)


def descendentes(raiz: int, procs: Iterable[tuple[int, int, str]]) -> list[tuple[int, str]]:
    """(pid, exe) de todos os descendentes de `raiz` (filhos, netos...).

    Processo órfão (pai já morreu) guarda o ppid morto e não é alcançado a partir da raiz.
    """
    filhos: dict[int, list[tuple[int, str]]] = {}
    for pid, ppid, exe in procs:
        if pid != ppid:  # o "System Idle Process" é pai de si mesmo
            filhos.setdefault(ppid, []).append((pid, exe))
    saida, fila, vistos = [], [raiz], {raiz}
    while fila:
        for pid, exe in filhos.get(fila.pop(), []):
            if pid not in vistos:
                vistos.add(pid)
                saida.append((pid, exe))
                fila.append(pid)
    return saida


def nomes_de_executavel(binario: str) -> set[str] | None:
    """Nomes de executável que contam como "o CLI rodando" (ex.: {"claude.exe"}).

    None quando o binário do PATH não é um .exe (shim npm `claude.cmd` → node.exe):
    aí não dá para distinguir o CLI de outro node e a rede de segurança fica
    desligada (falha aberta — nunca declara saída por engano).
    """
    alvo = shutil.which(binario) or binario
    base = os.path.basename(alvo).lower()
    if os.name != "nt":  # sem .exe: o nome do comando (claude, codex) é o próprio executável
        return {base} if base else None
    return {base} if base.endswith(".exe") else None


def nomes_do_claude(claude_bin: str) -> set[str] | None:
    """Compatibilidade: o mesmo que nomes_de_executavel para o binário do claude."""
    return nomes_de_executavel(claude_bin)


def normalizar_nomes(texto: str | Iterable[str] | None) -> set[str] | None:
    """"codex.exe, outro" → {"codex.exe", "outro.exe"}; vazio → None (vigia desligado)."""
    if not texto:
        return None
    itens = texto.replace(";", ",").replace(",", " ").split() if isinstance(texto, str) else list(texto)
    nomes = set()
    for item in itens:
        nome = os.path.basename(str(item).strip().strip("'\"")).lower()
        if not nome:
            continue
        if os.name != "nt":
            nomes.add(nome[:-4] if nome.endswith(".exe") else nome)
        else:
            nomes.add(nome if "." in nome else nome + ".exe")
    return nomes or None


def pids_com_nome(raiz: int, nomes: set[str], procs: Iterable[tuple[int, int, str]]) -> set[int]:
    return {pid for pid, exe in descendentes(raiz, procs) if exe in nomes}
