"""Anexos do terminal: arquivos e imagens viram um caminho no disco, citado no prompt.

O Claude no terminal não recebe arquivo pela área de transferência. O app faz um
"anexo" do seu lado: Ctrl+V com arquivos copiados no Explorer (ou com uma imagem,
como um print) e arquivos soltos na aba vão para uma pasta no disco e o caminho entra
no prompt — o Claude lê pelo caminho (imagem por caminho ele anexa como imagem).

No macOS e no Linux a pasta é sempre `<dados do app>/anexos`, só do usuário (0700).
Pasta: `CO_ANEXOS_DIR` > `<unidade do sistema>\\Cais\\anexos` (o pedido foi
"uma pasta no disco C") > `<dados do app>\\anexos` se a primeira não puder ser criada.
Dentro: `<hub>\\<AAAA-MM-DD>\\<HHMMSS>-<nome>`. Nomes sem espaços nem acentos estranhos
(o caminho entra no prompt sem precisar de aspas) e nunca sobrescreve nada.
"""

from __future__ import annotations

import os
import re
import shutil
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from . import area_transferencia, config, privado
from .i18n import M

ENV_PASTA = "CO_ANEXOS_DIR"
MAX_BYTES = 500 * 1024 * 1024  # por arquivo
MAX_NOME = 80
_WINDOWS = os.name == "nt"


def _so_minha(p: Path) -> bool:
    """A pasta na raiz do disco nasce aberta a todas as contas do computador: fecha a de anexos. Outra conta ainda pode criar ou
    renomear a de cima (`C:\\Cais`) e pôr a dela no lugar, então as duas são conferidas a cada uso: dono e se é pasta de verdade."""
    return privado.e_minha(p.parent) and privado.e_minha(p) and privado.tornar_privada(p)


def _pasta_do_disco() -> Path:
    return Path((os.environ.get("SystemDrive") or "C:") + os.sep) / config.NOME_PRODUTO / "anexos"


def fechar_existente() -> bool:
    """Na abertura do app: a pasta que veio de uma versão anterior tem anexos guardados e segue aberta às outras contas até ser
    fechada aqui, sem esperar o próximo anexo. Não cria nada."""
    if not _WINDOWS:
        return False
    p = _pasta_do_disco()
    return not os.environ.get(ENV_PASTA) and p.is_dir() and _so_minha(p)


def pasta_base() -> Path:
    preferida = os.environ.get(ENV_PASTA)
    if preferida:
        candidatas = [Path(preferida)]  # escolhida pelo usuário: as permissões são dele
    else:
        candidatas = [_pasta_do_disco()] if _WINDOWS else []
    candidatas.append(config.data_dir() / "anexos")
    for p in candidatas:
        try:
            if preferida and p == candidatas[0]:
                p.mkdir(parents=True, exist_ok=True)
            else:
                privado.pasta(p)
        except OSError:
            continue
        if preferida or p == candidatas[-1] or _so_minha(p):
            return p
    raise OSError(M("anexo.falha_pasta"))


def _slug(texto: str, padrao: str = "anexo") -> str:
    normal = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r"[^A-Za-z0-9._-]+", "-", normal).strip("-.")
    return limpo or padrao


def nome_seguro(nome: str) -> str:
    """Só o nome do arquivo (sem pasta), sem espaços/acentos, com a extensão preservada."""
    base = Path((nome or "").replace("\\", "/")).name
    raiz, ext = os.path.splitext(base)
    ext = _slug(ext.lstrip("."), "")[:12]
    raiz = _slug(raiz)[: MAX_NOME - len(ext) - 1]
    return f"{raiz}.{ext}" if ext else raiz


def pasta_do_dia(hub_nome: str | None, agora: datetime | None = None) -> Path:
    agora = agora or datetime.now()
    p = pasta_base() / _slug(hub_nome or "", "geral") / agora.strftime("%Y-%m-%d")
    p.mkdir(parents=True, exist_ok=True)
    return p


def destino_livre(pasta: Path, nome: str, agora: datetime | None = None) -> Path:
    agora = agora or datetime.now()
    alvo = pasta / f"{agora.strftime('%H%M%S')}-{nome_seguro(nome)}"
    if not alvo.exists():
        return alvo
    raiz, ext = os.path.splitext(alvo.name)
    for i in range(2, 1000):
        candidato = pasta / f"{raiz}-{i}{ext}"
        if not candidato.exists():
            return candidato
    raise OSError(M("anexo.nomes_demais"))


def _item(caminho: Path, nome_original: str, tipo: str) -> dict[str, Any]:
    tamanho = caminho.stat().st_size if caminho.is_file() else None
    return {"caminho": str(caminho), "nome": nome_original, "tipo": tipo, "tamanho": tamanho}


def copiar_arquivos(origens: list[str], hub_nome: str | None) -> dict[str, Any]:
    """Copia arquivos para a pasta de anexos. Pasta copiada não é duplicada: vai o caminho original."""
    pasta = pasta_do_dia(hub_nome)
    itens, avisos = [], []
    for origem in origens:
        p = Path(origem)
        if p.is_dir():
            itens.append(_item(p, p.name, "pasta"))
            continue
        if not p.is_file():
            avisos.append(M("anexo.aviso_nao_encontrado", nome=p.name))
            continue
        if p.stat().st_size > MAX_BYTES:
            avisos.append(M("anexo.aviso_grande_original", nome=p.name, mb=MAX_BYTES // (1024 * 1024)))
            itens.append(_item(p, p.name, "original"))
            continue
        destino = destino_livre(pasta, p.name)
        shutil.copy2(p, destino)
        itens.append(_item(destino, p.name, "arquivo"))
    return {"arquivos": itens, "avisos": avisos, "pasta": str(pasta)}


def salvar_bytes(nome: str, dados: bytes, hub_nome: str | None) -> dict[str, Any]:
    """Arquivo solto na aba (o navegador não dá o caminho de origem: os bytes vêm na requisição)."""
    if len(dados) > MAX_BYTES:
        raise ValueError(M("anexo.grande_demais_curto", nome=nome, mb=MAX_BYTES // (1024 * 1024)))
    pasta = pasta_do_dia(hub_nome)
    destino = destino_livre(pasta, nome or "arquivo")
    destino.write_bytes(dados)
    return {"arquivos": [_item(destino, nome or destino.name, "arquivo")], "avisos": [], "pasta": str(pasta)}


def da_area_de_transferencia(hub_nome: str | None) -> dict[str, Any]:
    """Arquivos copiados no Explorer → cópias; senão imagem → PNG; senão nada."""
    origens = area_transferencia.ler_arquivos()
    if origens:
        return copiar_arquivos(origens, hub_nome)
    pasta = pasta_do_dia(hub_nome)
    destino = destino_livre(pasta, "imagem.png")
    if area_transferencia.salvar_imagem_png(str(destino)):
        return {"arquivos": [_item(destino, destino.name, "imagem")], "avisos": [], "pasta": str(pasta)}
    return {"arquivos": [], "avisos": [M("anexo.aviso_vazio")], "pasta": str(pasta)}


def texto_para_o_prompt(arquivos: list[dict[str, Any]]) -> str:
    """Caminhos separados por espaço (com aspas só se tiver espaço) e um espaço no fim."""
    partes = []
    for a in arquivos:
        c = a["caminho"]
        partes.append(f'"{c}"' if " " in c else c)
    return (" ".join(partes) + " ") if partes else ""


# ---- abrir fora do app (Bordo › Anexos) ----------------------------------------------------------
#
# Três níveis, decididos no servidor pelo nome real do arquivo (o caminho vem do registro, nunca do
# cliente): "direto" (documento e imagem comuns), "recusar" (executável, script, atalho, instalador e
# o que o PATHEXT do Windows executa) e "confirmar" (todo o resto: html, svg, zip, macro do Office...).

ABRIR_DIRETO = frozenset({
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".ico",
    ".txt", ".md", ".csv", ".tsv", ".log", ".json", ".yaml", ".yml",
    ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp",
    ".mp3", ".wav", ".mp4", ".mov", ".webm",
})
ABRIR_RECUSAR = frozenset({
    ".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".psd1", ".ps1xml", ".psc1", ".pssc", ".vbs", ".vbe",
    ".js", ".jse", ".wsf", ".wsh", ".ws", ".wsc", ".sct", ".hta", ".msi", ".msp", ".mst", ".msc", ".msix",
    ".msixbundle", ".appx", ".appxbundle", ".appinstaller", ".lnk", ".url", ".pif", ".scr", ".cpl", ".reg",
    ".inf", ".scf", ".jar", ".application", ".appref-ms", ".gadget", ".settingcontent-ms", ".library-ms",
    ".search-ms", ".searchconnector-ms", ".dll", ".ocx", ".sys", ".drv", ".chm", ".hlp", ".xbap", ".vb",
    ".shb", ".shs", ".diagcab", ".mof", ".xll", ".iqy", ".slk", ".py", ".pyw", ".pyz", ".rb", ".pl", ".sh",
    ".bash", ".lua", ".tcl", ".vhd", ".vhdx", ".iso", ".img", ".mde", ".mda", ".accde", ".ade", ".adp",
    ".mam", ".maq", ".mar", ".mas", ".mat", ".mau", ".mav", ".maw", ".mcf", ".crt", ".cer", ".der", ".ins",
    ".isp", ".its", ".job", ".plg", ".prf", ".prg", ".theme", ".themepack", ".xnk", ".website", ".partial",
    ".pyc", ".pyo", ".pyzw", ".vsto", ".jnlp", ".ps2", ".psc2", ".ps2xml", ".diagpkg", ".diagcfg",
})
# O que o macOS executa ou instala ao abrir. Lá também recusa qualquer arquivo com permissão de execução que não seja documento comum:
# sem extensão, o Finder o roda no Terminal.
ABRIR_RECUSAR_MAC = frozenset({
    ".app", ".command", ".tool", ".pkg", ".mpkg", ".dmg", ".sparseimage", ".sparsebundle", ".xip", ".scpt", ".scptd", ".applescript",
    ".terminal", ".workflow", ".action", ".shortcut", ".prefpane", ".kext", ".saver", ".webloc", ".inetloc", ".fileloc", ".afploc",
    ".mobileconfig", ".plugin", ".bundle", ".qlgenerator", ".service", ".osax", ".zsh", ".csh", ".ksh", ".fish", ".dylib",
})


def _extensao_real(caminho: str) -> str | None:
    """Extensão do nome (sem ponto ou espaço no fim, como o Windows resolve); None se o nome for suspeito."""
    nome = os.path.basename(caminho).rstrip(". ")
    if not nome or ":" in nome:  # ":" = fluxo alternativo (arquivo.pdf:x.exe)
        return None
    return os.path.splitext(nome)[1].lower()


def nivel_abrir(caminho: str) -> str:
    """"direto" | "confirmar" | "recusar" para abrir o anexo com o app padrão do Windows."""
    pathext = {e.strip().lower() for e in os.environ.get("PATHEXT", "").split(";") if e.strip().startswith(".")}
    exts = []
    for c in (caminho, os.path.realpath(caminho)):  # o nome do registro e o do alvo (link, nome curto 8.3)
        e = _extensao_real(c)
        if e is None:
            return "recusar"
        exts.append(e)
    if any(e in ABRIR_RECUSAR or e in pathext for e in exts):
        return "recusar"
    if not _WINDOWS and (any(e in ABRIR_RECUSAR_MAC for e in exts)
                         or (os.access(caminho, os.X_OK) and not all(e in ABRIR_DIRETO for e in exts))):
        return "recusar"
    if all(e in ABRIR_DIRETO for e in exts):
        return "direto"
    return "confirmar"
