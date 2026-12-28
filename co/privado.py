"""Pasta só do usuário no Windows (DACL). Usada nos anexos em C:\\Cais: pasta criada na raiz do disco herda leitura e
escrita para qualquer conta do computador.

Quem entra: o usuário, SYSTEM e Administradores, com controle total; e, só para ler, o grupo CodexSandboxUsers quando existe
(o Codex isolado roda os comandos como outro usuário do Windows e precisa abrir o anexo citado no pedido)."""

from __future__ import annotations

import sys
from pathlib import Path

GRUPO_LEITOR = "CodexSandboxUsers"
_DONO, _DACL, _DACL_PROTEGIDA = 0x1, 0x4, 0x80000000
_ARQUIVO = 1  # SE_FILE_OBJECT


def _api():
    import ctypes
    from ctypes import wintypes as w

    vp, p = ctypes.c_void_p, ctypes.POINTER
    a, k = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    a.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, p(w.HANDLE)]
    a.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, vp, w.DWORD, p(w.DWORD)]
    a.ConvertSidToStringSidW.argtypes = [vp, p(vp)]
    a.LookupAccountNameW.argtypes = [w.LPCWSTR, w.LPCWSTR, vp, p(w.DWORD), w.LPWSTR, p(w.DWORD), p(ctypes.c_int)]
    a.GetNamedSecurityInfoW.argtypes = [w.LPCWSTR, ctypes.c_int, w.DWORD, p(vp), p(vp), p(vp), p(vp), p(vp)]
    a.GetNamedSecurityInfoW.restype = w.DWORD
    a.SetNamedSecurityInfoW.argtypes = [w.LPWSTR, ctypes.c_int, w.DWORD, vp, vp, vp, vp]
    a.SetNamedSecurityInfoW.restype = w.DWORD
    a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [w.LPCWSTR, w.DWORD, p(vp), vp]
    a.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [vp, w.DWORD, w.DWORD, p(vp), vp]
    a.GetSecurityDescriptorDacl.argtypes = [vp, p(w.BOOL), p(vp), p(w.BOOL)]
    k.GetCurrentProcess.restype = w.HANDLE
    k.CloseHandle.argtypes = [w.HANDLE]
    k.LocalFree.argtypes = [vp]
    return ctypes, w, a, k


def _texto(ctypes, k, ponteiro) -> str:
    try:
        return ctypes.wstring_at(ponteiro.value)
    finally:
        k.LocalFree(ponteiro)


def _sid_texto(ctypes, a, k, sid) -> str:
    s = ctypes.c_void_p()
    if not a.ConvertSidToStringSidW(sid, ctypes.byref(s)):
        raise OSError("SID")
    return _texto(ctypes, k, s)


def _meu_sid(ctypes, w, a, k) -> str:
    h, n = w.HANDLE(), w.DWORD()
    if not a.OpenProcessToken(k.GetCurrentProcess(), 0x8, ctypes.byref(h)):  # TOKEN_QUERY
        raise OSError("token")
    try:
        a.GetTokenInformation(h, 1, None, 0, ctypes.byref(n))  # TokenUser
        mem = ctypes.create_string_buffer(n.value)
        if not a.GetTokenInformation(h, 1, mem, n, ctypes.byref(n)):
            raise OSError("token")
        return _sid_texto(ctypes, a, k, ctypes.cast(mem, ctypes.POINTER(ctypes.c_void_p)).contents)
    finally:
        k.CloseHandle(h)


def _sid_do_grupo(ctypes, w, a, k, nome: str) -> str | None:
    sid, dom = ctypes.create_string_buffer(128), ctypes.create_unicode_buffer(256)
    ns, nd, tipo = w.DWORD(128), w.DWORD(256), ctypes.c_int()
    if not a.LookupAccountNameW(None, nome, sid, ctypes.byref(ns), dom, ctypes.byref(nd), ctypes.byref(tipo)):
        return None
    return _sid_texto(ctypes, a, k, ctypes.cast(sid, ctypes.c_void_p)) if tipo.value in (2, 4) else None  # grupo ou grupo local


def _ler(ctypes, a, k, pasta: str) -> tuple[str, str]:
    """(SID do dono, DACL em SDDL)."""
    dono, sd, s = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    if a.GetNamedSecurityInfoW(pasta, _ARQUIVO, _DONO | _DACL, ctypes.byref(dono), None, None, None, ctypes.byref(sd)) != 0:
        raise OSError("sem descritor de segurança")
    try:
        quem = _sid_texto(ctypes, a, k, dono)
        if not a.ConvertSecurityDescriptorToStringSecurityDescriptorW(sd, 1, _DACL, ctypes.byref(s), None):
            raise OSError("SDDL")
        return quem, _texto(ctypes, k, s)
    finally:
        k.LocalFree(sd)


def e_minha(pasta: str | Path) -> bool:
    """A pasta é de verdade (não um atalho) e o dono é quem usa, o SYSTEM ou os Administradores? Só lê. Nunca levanta."""
    if sys.platform != "win32":
        return False
    try:
        p = Path(pasta)
        if p.is_symlink() or p.is_junction():
            return False
        ctypes, w, a, k = _api()
        return _ler(ctypes, a, k, str(p))[0] in (_meu_sid(ctypes, w, a, k), "S-1-5-18", "S-1-5-32-544")
    except Exception:  # noqa: BLE001
        return False


def tornar_privada(pasta: str | Path) -> bool:
    """Fecha a pasta (e o que há nela) para as outras contas. False se ela é de outra pessoa ou o disco não tem permissões:
    quem chama usa outro lugar. Já fechada, só confere. Nunca levanta."""
    if sys.platform != "win32":
        return False
    try:
        ctypes, w, a, k = _api()
        alvo = str(pasta)
        eu = _meu_sid(ctypes, w, a, k)
        dono, atual = _ler(ctypes, a, k, alvo)
        if dono not in (eu, "S-1-5-18", "S-1-5-32-544"):  # SYSTEM, Administradores (app aberto elevado)
            return False
        leitor = _sid_do_grupo(ctypes, w, a, k, GRUPO_LEITOR)
        entradas = ["(A;OICI;FA;;;SY)", "(A;OICI;FA;;;BA)", f"(A;OICI;FA;;;{eu})"] + ([f"(A;OICI;0x1200a9;;;{leitor})"] if leitor else [])
        if atual.startswith("D:P") and atual.count("(") == len(entradas) and all(e in atual for e in entradas):
            return True
        sd, dacl, tem, padrao = ctypes.c_void_p(), ctypes.c_void_p(), w.BOOL(), w.BOOL()
        if not a.ConvertStringSecurityDescriptorToSecurityDescriptorW("D:P" + "".join(entradas), 1, ctypes.byref(sd), None):
            return False
        try:
            a.GetSecurityDescriptorDacl(sd, ctypes.byref(tem), ctypes.byref(dacl), ctypes.byref(padrao))
            return bool(dacl.value) and a.SetNamedSecurityInfoW(alvo, _ARQUIVO, _DACL | _DACL_PROTEGIDA, None, None, dacl, None) == 0
        finally:
            k.LocalFree(sd)
    except Exception:  # noqa: BLE001
        return False
