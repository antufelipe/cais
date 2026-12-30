"""Projetos do tipo workspace: várias pastas, uma principal (o cwd do agente).

- alias de pasta: slug válido como nome de plugin ([a-z0-9-]), único no workspace;
- importação de `.code-workspace` (JSONC; caminhos relativos ao arquivo; name → alias);
- catálogo do que cada pasta expõe ao Claude (`.claude/agents|skills|commands`, `.mcp.json`);
- plugin sintético por pasta NÃO principal (`claude --add-dir` não carrega `.claude/agents`;
  `--plugin-dir` com `.claude-plugin/plugin.json {"name": alias}` expõe `alias:Nome`);
- contexto de lançamento: cwd, `--add-dir`, `--plugin-dir` e o mapa do `--append-system-prompt`.

Sem dependência do Store (o store importa este módulo).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import unicodedata
from pathlib import Path
from typing import Any, Callable, Iterable

from . import caminhos
from .i18n import M, t

TIPO_PASTA = "pasta"
TIPO_WORKSPACE = "workspace"
TIPOS = (TIPO_PASTA, TIPO_WORKSPACE)

ALIAS_MAX = 64
RE_ALIAS = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
ALIAS_PADRAO = "pasta"
ARQUIVO_HASH = ".cais-hash"
VERSAO_PLUGIN = "1"  # muda o hash de todos os plugins quando o formato gerado mudar
SUBPASTAS_PLUGIN = ("agents", "skills", "commands")
IGNORAR_NA_COPIA = {".git", "node_modules", "__pycache__", ".venv"}
_TRAVA_PLUGINS = threading.Lock()  # duas abas abrindo juntas não geram o mesmo plugin ao mesmo tempo


class WorkspaceInvalido(ValueError):
    """Pasta ausente, alias inválido/duplicado/reservado, .code-workspace ilegível (400)."""


# ---- alias ------------------------------------------------------------------


def slug_alias(nome: str) -> str:
    """"Back End (API)" → "back-end-api"; vazio → "pasta"."""
    ascii_ = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-")
    slug = slug[:ALIAS_MAX].strip("-")
    return slug or ALIAS_PADRAO


def alias_unico(base: str, usados: Iterable[str]) -> str:
    """`base`, ou `base-2`, `base-3`… o primeiro livre."""
    usados = set(usados)
    if base not in usados:
        return base
    n = 2
    while True:
        sufixo = f"-{n}"
        candidato = base[: ALIAS_MAX - len(sufixo)].strip("-") + sufixo
        if candidato not in usados:
            return candidato
        n += 1


def alias_valido(alias: str) -> bool:
    return bool(alias) and len(alias) <= ALIAS_MAX and RE_ALIAS.match(alias) is not None


def nome_toolkit() -> str | None:
    """Nome do plugin do app (toolkit): reservado, um alias igual colidiria com ele."""
    from . import launcher  # import tardio: launcher importa store, que importa este módulo

    caminho = launcher.TOOLKIT / ".claude-plugin" / "plugin.json"
    try:
        return str(json.loads(caminho.read_text(encoding="utf-8")).get("name") or "").strip() or None
    except (OSError, ValueError, AttributeError):
        return None


def reservados() -> set[str]:
    nome = nome_toolkit()
    return {nome} if nome else set()


def _chave_pasta(pasta: str) -> str:
    return caminhos.chave(os.path.abspath(pasta))


def _texto(valor: Any) -> str:
    return str(valor if valor is not None else "").strip()


def normalizar_pastas(
    entradas: Iterable[Any],
    normalizar_cor: Callable[[Any], str | None] | None = None,
    reservado: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Valida e completa a lista de pastas de um workspace (na ordem dada).

    Cada entrada: {pasta, alias?, principal?, cor?} (dict ou objeto com esses atributos).
    Alias ausente/vazio = slug do nome da pasta, com sufixo se colidir; alias dado
    pelo usuário que for inválido, duplicado ou reservado = WorkspaceInvalido.
    Nenhuma principal marcada = a primeira; mais de uma = WorkspaceInvalido.
    """
    reservado = set(reservados() if reservado is None else reservado)
    brutas = []
    for e in entradas or []:
        if not isinstance(e, dict):
            e = e.model_dump() if hasattr(e, "model_dump") else dict(vars(e))
        brutas.append(e)
    if not brutas:
        raise WorkspaceInvalido(M("ws.sem_pastas"))

    vistas: set[str] = set()
    saida: list[dict[str, Any]] = []
    for e in brutas:
        bruta = _texto(e.get("pasta"))
        if not bruta:
            raise WorkspaceInvalido(M("hub.pasta_vazia"))
        expandida = os.path.expandvars(os.path.expanduser(bruta))
        if not os.path.isabs(expandida):
            raise WorkspaceInvalido(M("ws.pasta_relativa", pasta=bruta))
        pasta = os.path.abspath(expandida)
        if not os.path.isdir(pasta):
            raise WorkspaceInvalido(M("pasta.nao_encontrada", pasta=pasta))
        chave = _chave_pasta(pasta)
        if chave in vistas:
            raise WorkspaceInvalido(M("ws.pasta_repetida", pasta=pasta))
        vistas.add(chave)
        cor = e.get("cor")
        if normalizar_cor is not None:
            cor = normalizar_cor(cor)
        saida.append({"pasta": pasta, "alias": _texto(e.get("alias")), "principal": bool(e.get("principal")), "cor": cor})

    # Aliases dados pelo usuário primeiro: o automático nunca rouba um explícito.
    usados: set[str] = set()
    for p in saida:
        alias = p["alias"]
        if not alias:
            continue
        if not alias_valido(alias):
            raise WorkspaceInvalido(M("ws.alias_invalido", alias=alias))
        if alias in reservado:
            raise WorkspaceInvalido(M("ws.alias_reservado", alias=alias))
        if alias in usados:
            raise WorkspaceInvalido(M("ws.alias_duplicado", alias=alias))
        usados.add(alias)
    for p in saida:
        if not p["alias"]:
            p["alias"] = alias_unico(slug_alias(Path(p["pasta"]).name), usados | reservado)
            usados.add(p["alias"])

    principais = [p for p in saida if p["principal"]]
    if len(principais) > 1:
        raise WorkspaceInvalido(M("ws.principal_multipla"))
    if not principais:
        saida[0]["principal"] = True
    for i, p in enumerate(saida):
        p["ordem"] = i
    return saida


# ---- .code-workspace (JSONC) ------------------------------------------------


def _sem_comentarios(texto: str) -> str:
    """Tira // e /* */ fora de strings e vírgulas antes de } ou ] (JSONC do VS Code)."""
    out: list[str] = []
    i, n = 0, len(texto)
    em_string = False
    while i < n:
        c = texto[i]
        if em_string:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(texto[i + 1])
                i += 2
                continue
            if c == '"':
                em_string = False
            i += 1
            continue
        if c == '"':
            em_string = True
            out.append(c)
            i += 1
        elif texto.startswith("//", i):
            fim = texto.find("\n", i)
            i = n if fim < 0 else fim
        elif texto.startswith("/*", i):
            fim = texto.find("*/", i + 2)
            i = n if fim < 0 else fim + 2
        else:
            out.append(c)
            i += 1
    limpo = "".join(out)
    # vírgula sobrando: fora de string já não há comentários, mas pode haver strings com ",}"
    return _sem_virgula_final(limpo)


def _sem_virgula_final(texto: str) -> str:
    out: list[str] = []
    em_string = False
    i, n = 0, len(texto)
    while i < n:
        c = texto[i]
        if em_string:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(texto[i + 1])
                i += 2
                continue
            if c == '"':
                em_string = False
            i += 1
            continue
        if c == '"':
            em_string = True
        elif c == ",":
            j = i + 1
            while j < n and texto[j] in " \t\r\n":
                j += 1
            if j < n and texto[j] in "}]":
                i += 1
                continue
        out.append(c)
        i += 1
    return "".join(out)


def ler_jsonc(texto: str) -> Any:
    return json.loads(_sem_comentarios(texto.lstrip("﻿")))


def importar_code_workspace(arquivo: str) -> dict[str, Any]:
    """Proposta {nome, pastas:[{alias, pasta, principal, ordem, existe}]} — não grava nada.

    `folders[].path` relativo ao arquivo; `folders[].name` vira o alias (slug).
    Entradas só com `uri` (remotas) são ignoradas. Pasta inexistente vem com existe=false.
    """
    bruto = _texto(arquivo)
    expandido = os.path.expandvars(os.path.expanduser(bruto))
    if not bruto or not os.path.isabs(expandido) or not expandido.lower().endswith(".code-workspace"):
        raise WorkspaceInvalido(M("ws.arquivo_invalido"))
    caminho = Path(os.path.abspath(expandido))
    if not caminho.is_file():
        raise WorkspaceInvalido(M("ws.arquivo_nao_encontrado", arquivo=str(caminho)))
    try:
        dados = ler_jsonc(caminho.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError) as exc:
        raise WorkspaceInvalido(M("ws.arquivo_ilegivel", erro=str(exc))) from exc
    folders = dados.get("folders") if isinstance(dados, dict) else None
    if not isinstance(folders, list):
        raise WorkspaceInvalido(M("ws.arquivo_sem_pastas"))

    base = caminho.parent
    usados = set(reservados())
    vistas: set[str] = set()
    pastas: list[dict[str, Any]] = []
    for f in folders:
        if not isinstance(f, dict) or not isinstance(f.get("path"), str) or not f["path"].strip():
            continue
        rel = os.path.expandvars(os.path.expanduser(_barras(f["path"].strip())))
        pasta = os.path.abspath(rel if os.path.isabs(rel) else os.path.join(base, rel))
        chave = _chave_pasta(pasta)
        if chave in vistas:
            continue
        vistas.add(chave)
        nome = f.get("name") if isinstance(f.get("name"), str) and f["name"].strip() else Path(pasta).name
        alias = alias_unico(slug_alias(nome), usados)
        usados.add(alias)
        pastas.append({
            "alias": alias, "pasta": pasta, "principal": not pastas, "ordem": len(pastas),
            "existe": os.path.isdir(pasta), "cor": None,
        })
    if not pastas:
        raise WorkspaceInvalido(M("ws.arquivo_sem_pastas"))
    return {"nome": caminho.stem, "pastas": pastas, "arquivo": str(caminho)}


# ---- frontmatter e catálogo ------------------------------------------------

_RE_CHAVE = re.compile(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$")


def _desaspar(valor: str) -> str:
    v = valor.strip()
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    if len(v) >= 2 and v[0] == v[-1] == '"':
        try:
            return json.loads(v)
        except ValueError:
            return v[1:-1]
    return v


def ler_frontmatter(texto: str) -> dict[str, str]:
    """Subconjunto de YAML do frontmatter (`---` … `---`): chave: valor, aspas, `|`/`>` e continuação."""
    linhas = texto.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if not linhas or linhas[0].strip() != "---":
        return {}
    corpo: list[str] = []
    for linha in linhas[1:]:
        if linha.strip() in ("---", "..."):
            break
        corpo.append(linha)
    else:
        return {}
    saida: dict[str, str] = {}
    i = 0
    while i < len(corpo):
        linha = corpo[i]
        m = _RE_CHAVE.match(linha) if linha and not linha[0].isspace() else None
        if not m:
            i += 1
            continue
        chave, valor = m.group(1), m.group(2).strip()
        i += 1
        cont: list[str] = []
        while i < len(corpo) and (not corpo[i].strip() or corpo[i][0].isspace()):
            cont.append(corpo[i])
            i += 1
        while cont and not cont[-1].strip():
            cont.pop()
        if valor[:1] in ("|", ">"):
            partes = [c.strip() for c in cont]
            saida[chave] = ("\n" if valor[0] == "|" else " ").join(partes).strip()
        elif cont and not valor.startswith(("'", '"')):
            saida[chave] = " ".join([valor] + [c.strip() for c in cont if c.strip()]).strip()
        elif cont:
            saida[chave] = _desaspar(" ".join([valor] + [c.strip() for c in cont if c.strip()]))
        else:
            saida[chave] = _desaspar(valor)
    return saida


def _frontmatter_de(caminho: Path) -> dict[str, str]:
    try:
        with open(caminho, encoding="utf-8", errors="replace") as fh:
            texto = fh.read(64 * 1024)
    except OSError:
        return {}
    return ler_frontmatter(texto)


def _item(caminho: Path, nome_padrao: str) -> dict[str, Any]:
    fm = _frontmatter_de(caminho)
    return {
        "nome": (fm.get("name") or "").strip() or nome_padrao,
        "descricao": (fm.get("description") or "").strip() or None,
        "arquivo": str(caminho),
    }


def _md(pasta: Path) -> list[Path]:
    if not pasta.is_dir():
        return []
    return sorted((p for p in pasta.rglob("*.md") if p.is_file()), key=lambda p: str(p).lower())


def ler_mcp(pasta: str | Path) -> dict[str, Any] | None:
    caminho = Path(pasta) / ".mcp.json"
    if not caminho.is_file():
        return None
    try:
        dados = ler_jsonc(caminho.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


def catalogo_pasta(pasta: str | Path) -> dict[str, Any]:
    """{agentes, skills, comandos, mcp} que a pasta expõe ao Claude."""
    raiz = Path(pasta)
    claude = raiz / ".claude"
    agentes = [_item(p, p.stem) for p in _md(claude / "agents")]
    skills = []
    pasta_skills = claude / "skills"
    if pasta_skills.is_dir():
        for sk in sorted(pasta_skills.iterdir(), key=lambda p: p.name.lower()):
            arq = sk / "SKILL.md"
            if sk.is_dir() and arq.is_file():
                skills.append(_item(arq, sk.name))
    comandos = [_item(p, p.stem) for p in _md(claude / "commands")]
    mcp = []
    dados = ler_mcp(raiz)
    servidores = (dados or {}).get("mcpServers")
    if isinstance(servidores, dict):
        for nome, cfg in servidores.items():
            cfg = cfg if isinstance(cfg, dict) else {}
            tipo = cfg.get("type") or ("http" if cfg.get("url") else "stdio")
            mcp.append({"nome": str(nome), "tipo": str(tipo)})
    return {"agentes": agentes, "skills": skills, "comandos": comandos, "mcp": mcp}


# ---- .mcp.json: caminhos relativos → absolutos na pasta de origem -----------


def _barras(relativo: str) -> str:
    """Arquivo escrito no Windows e aberto no macOS: `..\\web` é `../web`. No Windows as duas barras já valem."""
    return relativo if os.name == "nt" else relativo.replace("\\", "/")

def _eh_relativo_explicito(valor: str) -> bool:
    return valor.startswith(("./", "../", ".\\", "..\\"))


def _absolutizar(valor: Any, origem: Path, so_explicito: bool = False) -> Any:
    if not isinstance(valor, str) or not valor or os.path.isabs(valor) or "://" in valor:
        return valor
    if valor.startswith(("-", "@", "$", "%")):
        return valor
    if _eh_relativo_explicito(valor) or valor in (".", ".."):
        return os.path.normpath(os.path.join(str(origem), _barras(valor)))
    if so_explicito:
        return valor
    candidato = origem / valor
    # com separador: arquivo ou pasta que existe; sem separador, só arquivo ("server.js"),
    # para não trocar subcomandos como "run" ou "dev" que coincidam com o nome de uma pasta
    if (("/" in valor or "\\" in valor) and candidato.exists()) or candidato.is_file():
        return os.path.normpath(os.path.join(str(origem), valor))
    return valor


def reescrever_mcp(dados: dict[str, Any], origem: str | Path) -> dict[str, Any]:
    """Cópia do .mcp.json com `command`, `args` e `cwd` relativos apontando para a pasta de origem.

    Só reescreve o que é claramente caminho: começa com ./ ou ../ (ou é "." / ".."), tem
    separador e existe relativo à pasta, ou é o nome de um arquivo que existe na pasta. `npx`, `-y`, `@escopo/pacote`, URLs e absolutos ficam como estão.
    """
    origem = Path(origem)
    saida = json.loads(json.dumps(dados))  # cópia profunda
    servidores = saida.get("mcpServers")
    if not isinstance(servidores, dict):
        return saida
    for cfg in servidores.values():
        if not isinstance(cfg, dict):
            continue
        if "command" in cfg:
            cfg["command"] = _absolutizar(cfg["command"], origem)
        if isinstance(cfg.get("args"), list):
            cfg["args"] = [_absolutizar(a, origem) for a in cfg["args"]]
        if isinstance(cfg.get("cwd"), str) and cfg["cwd"] and not os.path.isabs(cfg["cwd"]):
            cfg["cwd"] = os.path.normpath(os.path.join(str(origem), _barras(cfg["cwd"])))
    return saida


# ---- plugin sintético ------------------------------------------------------


def _arquivos_fonte(pasta: Path) -> list[tuple[str, Path]]:
    """(caminho relativo no plugin, arquivo de origem) — ordenado."""
    itens: list[tuple[str, Path]] = []
    for sub in SUBPASTAS_PLUGIN:
        raiz = pasta / ".claude" / sub
        if not raiz.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(raiz):
            dirnames[:] = sorted(d for d in dirnames if d not in IGNORAR_NA_COPIA)
            for nome in sorted(filenames):
                arq = Path(dirpath) / nome
                rel = Path(sub) / arq.relative_to(raiz)
                itens.append((rel.as_posix(), arq))
    mcp = pasta / ".mcp.json"
    if mcp.is_file():
        itens.append((".mcp.json", mcp))
    return itens


def _descricao_plugin(alias: str, nome_ws: str) -> str:
    return f"Pasta {alias} do workspace {nome_ws}"


def hash_plugin(alias: str, pasta: str | Path, nome_ws: str) -> tuple[str, list[tuple[str, Path]]]:
    pasta = Path(pasta)
    itens = _arquivos_fonte(pasta)
    h = hashlib.sha256()
    for parte in (VERSAO_PLUGIN, alias, _descricao_plugin(alias, nome_ws), str(pasta)):
        h.update(parte.encode("utf-8") + b"\0")
    for rel, arq in itens:
        h.update(rel.encode("utf-8") + b"\0")
        try:
            h.update(arq.read_bytes())
        except OSError:
            h.update(b"<ilegivel>")
        h.update(b"\0")
    return h.hexdigest(), itens


def pasta_plugins(data_dir: str | Path, hub_id: int) -> Path:
    return Path(data_dir) / "workspaces" / str(int(hub_id)) / "plugins"


def gerar_plugin(destino: str | Path, alias: str, pasta: str | Path, nome_ws: str) -> tuple[Path | None, bool]:
    """Plugin sintético da pasta em `destino` (= .../plugins/<alias>). Devolve (caminho, regerado).

    Sem agentes, skills, comandos nem .mcp.json: nenhum plugin (None) — e um antigo é removido.
    Recopia só quando o hash do conteúdo de origem mudou.
    """
    destino = Path(destino)
    digest, itens = hash_plugin(alias, pasta, nome_ws)
    if not itens:
        if destino.exists():
            shutil.rmtree(destino, ignore_errors=True)
        return None, False
    marca = destino / ARQUIVO_HASH
    try:
        if marca.read_text(encoding="utf-8").strip() == digest and (destino / ".claude-plugin" / "plugin.json").is_file():
            return destino, False
    except OSError:
        pass

    tmp = destino.with_name(destino.name + ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    manifesto = {"name": alias, "description": _descricao_plugin(alias, nome_ws)}
    (tmp / ".claude-plugin" / "plugin.json").write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding="utf-8")
    for rel, arq in itens:
        alvo = tmp / rel
        alvo.parent.mkdir(parents=True, exist_ok=True)
        if rel == ".mcp.json":
            dados = ler_mcp(pasta)
            if dados is None:
                continue  # .mcp.json quebrado: não copia (o Claude reclamaria)
            alvo.write_text(json.dumps(reescrever_mcp(dados, pasta), ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            try:
                shutil.copy2(arq, alvo)
            except OSError:
                continue
    (tmp / ARQUIVO_HASH).write_text(digest, encoding="utf-8")

    shutil.rmtree(destino, ignore_errors=True)
    try:
        os.replace(tmp, destino)
    except OSError:
        # destino preso (arquivo aberto por um claude rodando): sobrescreve por cima
        shutil.copytree(tmp, destino, dirs_exist_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)
    return destino, True


def limpar_plugins(data_dir: str | Path, hub_id: int, manter: Iterable[str] = ()) -> None:
    """Remove plugins gerados de aliases que não existem mais (só dentro do diretório de dados do app)."""
    base = pasta_plugins(data_dir, hub_id)
    if not base.is_dir():
        return
    manter = set(manter)
    for p in base.iterdir():
        if p.is_dir() and p.name not in manter:
            shutil.rmtree(p, ignore_errors=True)


def remover_dados(data_dir: str | Path, hub_id: int) -> None:
    shutil.rmtree(Path(data_dir) / "workspaces" / str(int(hub_id)), ignore_errors=True)


# ---- lançamento ------------------------------------------------------------


def mapa_sistema(nome_ws: str, pastas: list[dict[str, Any]], cwd: str, idioma: str | None = None) -> str:
    """Texto curto (uma linha) do --append-system-prompt: o mapa das pastas do workspace."""
    chave_cwd = _chave_pasta(cwd)
    atual = next((p["alias"] for p in pastas if _chave_pasta(p["pasta"]) == chave_cwd), "")
    lista = "; ".join(f"{p['alias']} = {p['pasta']}" for p in pastas)
    from . import config

    return t("ws.mapa", idioma, nome=nome_ws, pastas=lista, atual=atual, produto=config.NOME_PRODUTO)


def contexto_lancamento(hub: dict[str, Any], data_dir: str | Path, idioma: str | None = None) -> dict[str, Any] | None:
    """Para um hub de tipo workspace (com `pastas` e `pasta` = o cwd desta conversa):

    {cwd, alias_cwd, add_dirs, plugin_dirs, prompt_sistema}. None se não for workspace.
    Gera (ou reaproveita) o plugin de cada pasta que não é o cwd.
    """
    if (hub.get("tipo") or TIPO_PASTA) != TIPO_WORKSPACE or not hub.get("pastas"):
        return None
    pastas = sorted(hub["pastas"], key=lambda p: p.get("ordem", 0))
    cwd = str(hub["pasta"])
    chave_cwd = _chave_pasta(cwd)
    nome_ws = str(hub.get("nome") or "") or Path(cwd).name
    base = pasta_plugins(data_dir, hub["id"])
    add_dirs: list[str] = []
    plugin_dirs: list[str] = []
    alias_cwd = None
    aliases = []
    with _TRAVA_PLUGINS:
        for p in pastas:
            aliases.append(p["alias"])
            if _chave_pasta(p["pasta"]) == chave_cwd:
                alias_cwd = p["alias"]
                continue
            add_dirs.append(p["pasta"])
            plugin, _ = gerar_plugin(base / p["alias"], p["alias"], p["pasta"], nome_ws)
            if plugin is not None:
                plugin_dirs.append(str(plugin))
        limpar_plugins(data_dir, hub["id"], aliases)
    return {
        "cwd": cwd,
        "alias_cwd": alias_cwd,
        "add_dirs": add_dirs,
        "plugin_dirs": plugin_dirs,
        "prompt_sistema": mapa_sistema(nome_ws, pastas, cwd, idioma),
    }


def separar_subagente(subagent_type: str | None) -> tuple[str | None, str]:
    """"backend:Carlos-Agente" → ("backend", "Carlos-Agente"); sem prefixo → (None, nome)."""
    valor = _texto(subagent_type)
    if ":" in valor:
        prefixo, nome = valor.split(":", 1)
        prefixo, nome = prefixo.strip(), nome.strip()
        if prefixo and nome:
            return prefixo, nome
    return None, valor
