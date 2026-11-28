"""Anexos do terminal: arquivos e imagens viram um caminho no disco, citado no prompt.

O Claude no terminal não recebe arquivo pela área de transferência. O app faz um
"anexo" do seu lado: Ctrl+V com arquivos copiados no Explorer (ou com uma imagem,
como um print) e arquivos soltos na aba vão para uma pasta no disco e o caminho entra
no prompt — o Claude lê pelo caminho (imagem por caminho ele anexa como imagem).

Pasta: `CO_ANEXOS_DIR` > `<unidade do sistema>\\CentroOperacoes\\anexos` (o pedido foi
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

from . import area_transferencia, config

ENV_PASTA = "CO_ANEXOS_DIR"
MAX_BYTES = 500 * 1024 * 1024  # por arquivo
MAX_NOME = 80


def pasta_base() -> Path:
    preferida = os.environ.get(ENV_PASTA)
    if preferida:
        candidatas = [Path(preferida)]
    else:
        unidade = os.environ.get("SystemDrive") or "C:"
        candidatas = [Path(unidade + os.sep) / "CentroOperacoes" / "anexos"]
    candidatas.append(config.data_dir() / "anexos")
    for p in candidatas:
        try:
            p.mkdir(parents=True, exist_ok=True)
            return p
        except OSError:
            continue
    raise OSError("Não foi possível criar a pasta de anexos.")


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
    raise OSError("Nomes demais iguais na pasta de anexos.")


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
            avisos.append(f"{p.name}: não encontrado")
            continue
        if p.stat().st_size > MAX_BYTES:
            avisos.append(f"{p.name}: maior que {MAX_BYTES // (1024 * 1024)} MB — vai o caminho original")
            itens.append(_item(p, p.name, "original"))
            continue
        destino = destino_livre(pasta, p.name)
        shutil.copy2(p, destino)
        itens.append(_item(destino, p.name, "arquivo"))
    return {"arquivos": itens, "avisos": avisos, "pasta": str(pasta)}


def salvar_bytes(nome: str, dados: bytes, hub_nome: str | None) -> dict[str, Any]:
    """Arquivo solto na aba (o navegador não dá o caminho de origem: os bytes vêm na requisição)."""
    if len(dados) > MAX_BYTES:
        raise ValueError(f"{nome}: maior que {MAX_BYTES // (1024 * 1024)} MB")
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
    return {"arquivos": [], "avisos": ["A área de transferência não tem arquivos nem imagem."], "pasta": str(pasta)}


def texto_para_o_prompt(arquivos: list[dict[str, Any]]) -> str:
    """Caminhos separados por espaço (com aspas só se tiver espaço) e um espaço no fim."""
    partes = []
    for a in arquivos:
        c = a["caminho"]
        partes.append(f'"{c}"' if " " in c else c)
    return (" ".join(partes) + " ") if partes else ""
