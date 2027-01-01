"""Conferir com o git: leitura sob demanda (status, diff, log) da pasta de uma aba.

Só roda quando o usuário pede no Bordo ou escolhe um arquivo com @ na mensagem (co/compositor.py); nunca em polling, nunca num hook. Só leitura:
`--no-optional-locks` impede o `status` de regravar o .git/index, e nenhum comando aqui
muda o repositório. Cada chamada é uma lista de argumentos (nunca shell), com timeout
curto e saída limitada; o caminho de arquivo pedido pelo front passa por `caminho_seguro`
(relativo, dentro da raiz, depois de `--` e com `--literal-pathspecs`).

A leitura só usa programas que a própria pessoa configurou (nível do sistema ou do usuário). O que
vem da config da pasta aberta não é iniciado: `_PREFIXO`, `_DIFF` e `_env` desligam o que tem opção
própria, e `_programas_da_pasta` devolve os filtros ao valor do usuário. Se isso não der certo (git anterior ao
2.31, nome de filtro que não é UTF-8), a pasta não é lida.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from co import caminhos, mac, processos

TIMEOUT_S = 5.0  # por comando
TIMEOUT_TOTAL_S = 10.0  # uma conferência inteira (até seis comandos) nunca passa disto
MAX_SAIDA = 2 * 1024 * 1024  # status/numstat/log
MAX_DIFF = 256 * 1024  # diff de um arquivo (o front mostra até aqui e diz "cortado")
MAX_ENTRADAS = 500
MAX_COMMITS = 30
SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# variáveis que redirecionariam o git para outro repositório/índice ou para programas externos
_ENV_FORA = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
             "GIT_NAMESPACE", "GIT_COMMON_DIR", "GIT_EXTERNAL_DIFF", "GIT_DIFF_OPTS", "GIT_PAGER", "PAGER", "GIT_EDITOR")
_PREFIXO = ["--no-pager", "--no-optional-locks", "--literal-pathspecs",
            "-c", "core.fsmonitor=false", "-c", "core.quotepath=off", "-c", "color.ui=never", "-c", "log.showSignature=false"]
_DIFF = ["--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "--submodule=short", "--ignore-submodules=dirty"]
# o `status` entraria em cada submódulo e leria a config dele; assim só compara o commit apontado.
# v2 com --branch: o HEAD e o ramo vêm junto (no Windows cada git a mais custa uns 90 ms, quase todos de abrir o processo)
_STATUS = ["status", "--porcelain=v2", "--branch", "--no-ahead-behind", "-z", "--no-renames", "--untracked-files=all", "--ignore-submodules=dirty"]
# o nome pode ser vazio: [filter ""] vale para `filter=` no .gitattributes
_FILTRO = re.compile(r"(filter|lfs\.extension)\.(.*)\.(clean|smudge|process|required)", re.S)
# o que o `git lfs install` grava: um programa do PATH da pessoa, mesmo quando a gravação foi na pasta (--local).
# `--skip` é o `git lfs install --skip-smudge`
_LFS_PADRAO = {"clean": ("git-lfs clean -- %f", "git-lfs clean %f"),
               "smudge": ("git-lfs smudge -- %f", "git-lfs smudge %f", "git-lfs smudge --skip -- %f", "git-lfs smudge --skip %f"),
               "process": ("git-lfs filter-process", "git-lfs filter-process --skip")}
MAX_FILTROS = 100
VERSAO_MINIMA = (2, 31)  # a primeira que lê GIT_CONFIG_COUNT: antes dela os filtros da pasta continuariam valendo
_versao_ok: set[str] = set()  # executáveis já conferidos (só os que servem: um git antigo pode ser atualizado)


class ErroGit(Exception):
    """motivo: sem_git | git_antigo | nao_repo | tempo | filtro | falha | caminho_invalido (o front traduz o código)."""

    def __init__(self, motivo: str, detalhe: str = "") -> None:
        super().__init__(detalhe or motivo)
        self.motivo = motivo
        self.detalhe = detalhe


def _executavel() -> str:
    git = shutil.which("git")
    if not git or not mac.git_de_verdade(git):
        raise ErroGit("sem_git")
    return git


def _env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in _ENV_FORA}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_PAGER="cat", GCM_INTERACTIVE="never",
               LC_ALL="C", LANGUAGE="C",  # mensagens em inglês: "not a git repository" é reconhecida
               GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")  # clone parcial: ler não busca no remoto o que falta
    extra = getattr(_operacao, "config", None)
    if extra:  # GIT_CONFIG_*, e não `-c`: o nome de um filtro pode ter "="
        n = int(env["GIT_CONFIG_COUNT"]) if env.get("GIT_CONFIG_COUNT", "").isdigit() else 0
        for i, (chave, valor) in enumerate(extra, n):
            env[f"GIT_CONFIG_KEY_{i}"], env[f"GIT_CONFIG_VALUE_{i}"] = chave, valor
        env["GIT_CONFIG_COUNT"] = str(n + len(extra))
    return env


def _matar_arvore(proc: subprocess.Popen, grupo: processos.Grupo) -> None:
    """O git do Windows costuma ser Git/cmd/git.exe, um lançador: matar só ele deixaria o git de verdade
    vivo, segurando o pipe. O grupo leva os filhos junto (só o que este módulo abriu)."""
    grupo.encerrar()
    try:
        proc.kill()
    except OSError:
        pass


_operacao = threading.local()  # da leitura em curso nesta thread: fim (monotonic) e config (filtros da pasta)


@contextmanager
def _leitura():
    """Uma conferência ou um diff: prazo total e config valem do começo ao fim, e só nesta thread."""
    _operacao.fim = time.monotonic() + TIMEOUT_TOTAL_S
    try:
        yield
    finally:
        _operacao.fim = _operacao.config = None


def _timeout() -> float:
    fim = getattr(_operacao, "fim", None)
    if fim is None:
        return TIMEOUT_S
    resta = fim - time.monotonic()
    if resta <= 0:
        raise ErroGit("tempo")
    return min(TIMEOUT_S, resta)


def rodar(pasta: str, args: list[str], limite: int = MAX_SAIDA, ok: tuple[int, ...] = (0,)) -> tuple[bytes, bool]:
    """(stdout até `limite` bytes, cortado?). Timeout curto; o processo morre ao passar do limite."""
    cmd = [_executavel(), *_PREFIXO, *args]
    espera = _timeout()
    try:
        proc = subprocess.Popen(cmd, cwd=pasta, env=_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, creationflags=SEM_JANELA, close_fds=True)
    except FileNotFoundError as exc:
        raise ErroGit("sem_git") from exc
    except OSError as exc:  # pasta sumiu, sem permissão
        raise ErroGit("falha", str(exc)) from exc
    grupo = processos.Grupo(proc)
    saida = bytearray()
    erro = bytearray()
    cortado = threading.Event()

    def ler_saida() -> None:
        while True:
            bloco = proc.stdout.read(65536)
            if not bloco:
                return
            falta = limite + 1 - len(saida)
            saida.extend(bloco[:max(0, falta)])
            if len(saida) > limite:
                cortado.set()
                _matar_arvore(proc, grupo)
                return

    def ler_erro() -> None:
        while True:
            bloco = proc.stderr.read(8192)
            if not bloco:
                return
            if len(erro) < 16384:
                erro.extend(bloco)

    leitores = [threading.Thread(target=ler_saida, daemon=True), threading.Thread(target=ler_erro, daemon=True)]
    for x in leitores:
        x.start()
    try:
        rc = proc.wait(timeout=espera)
    except subprocess.TimeoutExpired as exc:
        _matar_arvore(proc, grupo)
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        raise ErroGit("tempo") from exc
    finally:
        for x, f in zip(leitores, (proc.stdout, proc.stderr)):
            x.join(1)
            if x.is_alive():
                continue  # leitor ainda preso no pipe: fechar daqui bloquearia; a thread (daemon) acaba com o processo
            try:
                f.close()
            except OSError:
                pass
        grupo.soltar()
    if cortado.is_set():
        return bytes(saida[:limite]), True
    if rc not in ok:
        msg = erro.decode("utf-8", "replace").strip()
        if "not a git repository" in msg.lower():
            raise ErroGit("nao_repo")
        raise ErroGit("falha", msg.splitlines()[0][:300] if msg else f"git saiu com {rc}")
    return bytes(saida), False


def _txt(b: bytes) -> str:
    return b.decode("utf-8", "replace")


def raiz(pasta: str) -> str:
    if not pasta or not os.path.isdir(pasta):
        raise ErroGit("sem_pasta")
    saida, _ = rodar(pasta, ["rev-parse", "--show-toplevel"])
    r = _txt(saida).strip()
    if not r:
        raise ErroGit("nao_repo")
    return os.path.normpath(r)


def _conferir_versao(r: str) -> None:
    git = _executavel()
    if git in _versao_ok:
        return
    texto = _txt(rodar(r, ["version"])[0]).strip()
    m = re.match(r"git version (\d+)\.(\d+)", texto)
    if not m or (int(m[1]), int(m[2])) < VERSAO_MINIMA:
        raise ErroGit("git_antigo", texto.removeprefix("git version ")[:60] or "?")
    _versao_ok.add(git)


def _config(r: str) -> list[tuple[str, str, str]]:
    """(escopo, chave, valor) na ordem em que o git aplica: o último vale. Um byte que não é UTF-8 fica marcado
    (surrogateescape), e não trocado por outro caractere."""
    saida, cortado = rodar(r, ["config", "--show-scope", "-z", "--includes", "--list"])
    if cortado:
        raise ErroGit("falha", "config do repositório grande demais")
    partes = saida.decode("utf-8", "surrogateescape").split("\0")
    return [(escopo, *reg.partition("\n")[::2]) for escopo, reg in zip(partes[::2], partes[1::2])]


def _programas_da_pasta(r: str) -> bool:
    """Filtros (clean/smudge/process) definidos na config da pasta voltam ao valor do usuário, ou ficam vazios se só
    a pasta os define. Vale até o fim da leitura. True = algum ficou vazio: arquivo com esse filtro é comparado como
    está no disco. Filtro que não dá para desligar: ErroGit("filtro"), e nada da pasta é lido."""
    _conferir_versao(r)
    usuario: dict[tuple[str, str], str] = {}
    pasta: set[tuple[str, str]] = set()
    lfs, extensao = {"lfs"}, False
    for escopo, chave, valor in _config(r):
        m = _FILTRO.fullmatch(chave)
        if not m:
            continue
        secao, nome, campo = m.groups()
        da_pasta = escopo not in ("system", "global", "command")
        if secao != "filter":
            extensao = extensao or da_pasta
            continue
        if "lfs" in valor:
            lfs.add(nome)
        if escopo in ("system", "global"):
            usuario[nome, campo] = valor
        elif da_pasta and campo != "required" and not (nome == "lfs" and valor in _LFS_PADRAO[campo]):
            pasta.add((nome, campo))
    if extensao:  # a extensão é um programa que o próprio git-lfs iniciaria: o filtro dele fica vazio
        for nome in lfs:
            for campo in _LFS_PADRAO:
                usuario.pop((nome, campo), None)
                pasta.add((nome, campo))
    if len(pasta) > MAX_FILTROS:
        raise ErroGit("falha", "filtros demais na config do repositório")
    vazios = {k[0] for k in pasta if not usuario.get(k)}
    troca = [(f"filter.{n}.{c}", usuario.get((n, c), "")) for n, c in sorted(pasta)] \
        + [(f"filter.{n}.required", "false") for n in sorted(vazios)]  # obrigatório e vazio = erro do git
    for chave, valor in troca:
        try:
            (chave + valor).encode("utf-8")
        except UnicodeEncodeError:  # no ambiente iria com outros bytes, e o git desligaria outro filtro
            raise ErroGit("filtro") from None
    _operacao.config = troca
    if troca:  # o git aceitou mesmo? O que vale é o que ele responde, não o que foi pedido
        vale = {chave: valor for _, chave, valor in _config(r)}
        if any(vale.get(chave) != valor for chave, valor in troca):
            raise ErroGit("filtro")
    return bool(vazios)


def _status(pasta: str, *caminho: str) -> dict[str, Any]:
    """{head, branch, itens, cortado} de um `status` só. Sem detectar renomeação: uma entrada por caminho.
    head None = sem commits; branch None = HEAD destacado."""
    saida, cortado = rodar(pasta, [*_STATUS, *(("--", *caminho) if caminho else ())])
    r: dict[str, Any] = {"head": None, "branch": None, "itens": []}
    campos = {b"1": 8, b"u": 10}  # quantos vêm antes do caminho, que pode ter espaço
    for reg in saida.split(b"\0"):
        tipo, _, resto = reg.partition(b" ")
        if tipo == b"#":
            nome, _, valor = _txt(resto).partition(" ")
            campo = {"branch.oid": "head", "branch.head": "branch"}.get(nome)
            if campo and valor not in ("(initial)", "(detached)"):
                r[campo] = valor
            continue
        if tipo == b"?":
            xy, sub, arquivo = "??", False, resto
        elif tipo in campos:
            partes = reg.split(b" ", campos[tipo])
            if len(partes) <= campos[tipo]:
                continue  # registro cortado pelo limite
            xy, sub, arquivo = _txt(partes[1]).replace(".", " "), partes[2][:1] == b"S", partes[-1]
        else:
            continue
        if len(r["itens"]) >= MAX_ENTRADAS:
            cortado = True
            break
        r["itens"].append({"caminho": _txt(arquivo), "x": xy[0], "y": xy[1], "submodulo": sub})
    return {**r, "cortado": cortado}


def _tem_submodulo(r: str, itens: list[dict[str, Any]]) -> bool:
    try:
        return any(it["submodulo"] for it in itens) or os.lstat(os.path.join(r, ".gitmodules")).st_size > 0
    except OSError:
        return False


def _numstat(pasta: str, head: str | None) -> dict[str, tuple[int | None, int | None]]:
    """+/− por caminho, do HEAD até a árvore de trabalho (staged + não staged). Binário = (None, None)."""
    if not head:
        return {}
    # diff-index (plumbing): o `git diff` de porcelana regrava o .git/index mesmo com --no-optional-locks
    saida, _ = rodar(pasta, ["diff-index", "--numstat", "-z", *_DIFF, "HEAD", "--"])  # com o "--", um arquivo chamado HEAD não confunde o git
    r: dict[str, tuple[int | None, int | None]] = {}
    for reg in saida.split(b"\0"):
        partes = reg.split(b"\t", 2)
        if len(partes) != 3:
            continue
        a, d, caminho = partes
        num = lambda x: int(x) if x.isdigit() else None  # noqa: E731
        r[_txt(caminho)] = (num(a), num(d))
    return r


def _commits_desde(pasta: str, desde: datetime | None) -> list[dict[str, Any]]:
    """Commits (de qualquer autor) com data de commit a partir de `desde`, com os arquivos de cada um."""
    if desde is None:
        return []
    marca = "\x1e"
    saida, _ = rodar(pasta, ["log", "--no-color", "--no-renames", f"--since={desde.isoformat(timespec='seconds')}",
                             f"-n{MAX_COMMITS}", f"--format={marca}%h%x1f%cI%x1f%s", "--name-only", "HEAD", "--"])
    commits = []
    for bloco in _txt(saida).split(marca):
        linhas = bloco.strip("\n").split("\n")
        if not linhas or "\x1f" not in linhas[0]:
            continue
        sha, quando, assunto = (linhas[0].split("\x1f", 2) + ["", ""])[:3]
        arquivos = [x.strip().strip('"') for x in linhas[1:] if x.strip()]
        commits.append({"sha": sha, "quando": quando, "assunto": assunto, "arquivos": arquivos})
    return commits


def instante(valor: Any) -> datetime | None:
    """ISO do transcript/eventos (que o agente controla) → datetime UTC; inválido = None."""
    if not isinstance(valor, str) or not valor.strip() or len(valor) > 40:
        return None
    try:
        d = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)


def _real(caminho: str) -> str:
    """Com letra de drive passa pelo realpath: o git devolve o caminho longo e o transcript pode trazer o
    nome curto 8.3 (C:\\Users\\RUNNER~1\\...). UNC fica de fora (o realpath abriria conexão de rede)."""
    p = os.path.normpath(caminho)
    # fora do Windows o realpath não sai da máquina, e o git devolve a pasta com os links resolvidos (no macOS, /tmp é /private/tmp)
    if os.path.isabs(p) if os.name != "nt" else len(p) > 2 and p[1] == ":" and p[0].isalpha():
        try:
            p = os.path.realpath(p)
        except (OSError, ValueError):
            pass
    return p


def _chave(caminho: str) -> str:
    return caminhos.chave(_real(caminho))


def conferir(pasta: str, tocados: list[str] | None = None, *, sessao_desde: datetime | None = None,
             turno_desde: datetime | None = None) -> dict[str, Any]:
    """Estado do git na pasta da aba cruzado com os arquivos que o agente tocou (caminhos absolutos).

    `quando` de cada mudança vem do mtime do arquivo: "turno" (depois do último prompt), "sessao"
    (depois do início da conversa) ou "antes" (já estava assim antes da conversa).
    """
    with _leitura():
        return _conferir(pasta, tocados, sessao_desde, turno_desde)


def _conferir(pasta: str, tocados: list[str] | None, sessao_desde: datetime | None,
              turno_desde: datetime | None) -> dict[str, Any]:
    r = raiz(pasta)
    sem_filtro = _programas_da_pasta(r)
    estado = _status(r)
    head, status = estado["head"], estado["itens"]
    numstat = _numstat(r, head) if any(it["x"] != "?" for it in status) else {}  # só arquivo novo, ou nada: não há o que contar
    commits = _commits_desde(r, sessao_desde) if head else []
    tocados_chave = {_chave(c): c for c in (tocados or [])}
    raiz_chave = _chave(r)
    mudados_chave: set[str] = set()
    mudados = []
    for it in status:
        rel = it["caminho"]
        abs_ = os.path.normpath(os.path.join(r, rel))
        k = _chave(abs_)
        mudados_chave.add(k)
        x, y = it["x"], it["y"]
        cod = "??" if x == "?" else ("U" if "U" in (x + y) or (x + y) in ("AA", "DD") else (y if y != " " else x))
        a, d = numstat.get(rel, (None, None))
        quando = None
        if cod != "D" and (sessao_desde or turno_desde):
            try:
                mt = datetime.fromtimestamp(os.stat(abs_).st_mtime, timezone.utc)
                quando = "turno" if turno_desde and mt >= turno_desde else "sessao" if sessao_desde and mt >= sessao_desde else "antes"
            except OSError:
                quando = None
        mudados.append({
            "caminho": rel, "status": cod, "staged": x not in (" ", "?"), "adicionadas": a, "removidas": d,
            "binario": rel in numstat and a is None, "tocado": k in tocados_chave, "quando": quando,
            "dir": rel.endswith("/") or os.path.isdir(abs_),  # repositório aninhado ou submódulo: sem diff de arquivo
        })
    em_commits = {_chave(os.path.join(r, f)) for c in commits for f in c["arquivos"]}
    limpos, fora = [], 0
    for k, original in tocados_chave.items():
        if not (k == raiz_chave or k.startswith(raiz_chave.rstrip("\\/") + os.sep)):
            fora += 1
            continue
        if k in mudados_chave:
            continue
        rel = os.path.relpath(_real(original), _real(r)).replace("\\", "/")
        limpos.append({"caminho": rel, "commitado": k in em_commits, "existe": os.path.exists(original)})
    limpos.sort(key=lambda x: x["caminho"].lower())
    # tocados primeiro (o que o agente fez), depois o resto; dentro de cada grupo, por caminho
    mudados.sort(key=lambda x: (not x["tocado"], x["caminho"].lower()))
    return {
        "ok": True, "raiz": r, "branch": estado["branch"], "head": head[:8] if head else None, "sem_commits": head is None,
        "mudados": mudados, "tocados_limpos": limpos, "tocados_fora": fora, "truncado": estado["cortado"],
        "sem_filtro": sem_filtro, "submodulos": _tem_submodulo(r, status),
        "commits": [{k: v for k, v in c.items() if k != "arquivos"} | {"n_arquivos": len(c["arquivos"])} for c in commits],
        "sessao_desde": sessao_desde.isoformat(timespec="seconds") if sessao_desde else None,
        "turno_desde": turno_desde.isoformat(timespec="seconds") if turno_desde else None,
    }


def caminho_seguro(r: str, caminho: Any) -> str:
    """Caminho relativo à raiz, em barras, ou ErroGit("caminho_invalido"): nada absoluto, `..`, .git ou fora.

    A validação vale para o caminho que o sistema de arquivos resolve, não para o texto recebido: no
    Windows, `GIT~1/config` (nome curto 8.3), `.git./config` e `.git /config` abrem `.git/config`. O
    caminho resolvido tem de ser o mesmo do texto (só caixa pode mudar); qualquer reescrita é recusada.
    """
    if not isinstance(caminho, str) or not caminho.strip() or len(caminho) > 1024 or "\0" in caminho:
        raise ErroGit("caminho_invalido")
    c = caminho.strip().replace("\\", "/")
    if c.startswith("/") or os.path.isabs(c) or os.path.splitdrive(c)[0] or c.startswith("-") or c.startswith(":"):
        raise ErroGit("caminho_invalido")
    partes = [p for p in c.split("/") if p not in ("", ".")]
    if not partes or any(p == ".." or ":" in p or p.lower() == ".git" for p in partes):  # ":" = fluxo alternativo (ADS)
        raise ErroGit("caminho_invalido")
    rel = "/".join(partes)
    base = os.path.realpath(r)
    bruto = os.path.join(base, *partes)
    alvo = os.path.realpath(bruto)
    try:
        dentro = os.path.commonpath([caminhos.chave(base), caminhos.chave(alvo)]) == caminhos.chave(base)
    except ValueError:  # outro drive
        dentro = False
    if not dentro or caminhos.chave(alvo) == caminhos.chave(base):
        raise ErroGit("caminho_invalido")
    # o próprio item pode ser um link (o git mostra o link, não o alvo): resolve só a pasta dele
    resolvido = os.path.join(os.path.realpath(os.path.dirname(bruto)), os.path.basename(bruto)) if os.path.islink(bruto) else alvo
    try:
        rel_real = os.path.relpath(resolvido, base).replace("\\", "/")
    except ValueError:
        raise ErroGit("caminho_invalido") from None
    if caminhos.chave(rel_real) != caminhos.chave(rel) or any(p.lower() == ".git" for p in rel_real.split("/")):
        raise ErroGit("caminho_invalido")  # 8.3, ponto/espaço no fim, pasta que é link: o texto não é o caminho real
    return rel_real


def diff_arquivo(pasta: str, caminho: Any) -> dict[str, Any]:
    """Diff de um arquivo contra o HEAD (staged + não staged); arquivo novo = conteúdo inteiro como adição.

    Sem `git diff` de porcelana: ele atualiza o .git/index (refresh) mesmo com --no-optional-locks.
    Pasta (repositório aninhado, submódulo) volta ok=false, motivo "diretorio": não há diff de arquivo.
    """
    with _leitura():
        return _diff_arquivo(pasta, caminho)


def diff_absoluto(pasta: str, arquivo: Any) -> dict[str, Any]:
    """Diff de um arquivo dado pelo caminho absoluto (os "Arquivos" do Bordo), no repositório da pasta da aba.

    O caminho vira relativo à raiz e passa pela mesma `caminho_seguro` (e pelo mesmo limite) do diff
    relativo. Fora do repositório da aba: ErroGit("fora_do_repo").
    """
    with _leitura():
        if not isinstance(arquivo, str) or not arquivo.strip() or len(arquivo) > 1024 or "\0" in arquivo:
            raise ErroGit("caminho_invalido")
        arquivo = arquivo.strip()
        drive = os.path.splitdrive(arquivo)[0]
        if not os.path.isabs(arquivo) or (os.name == "nt" and not (len(drive) == 2 and drive[1] == ":" and drive[0].isalpha())):
            # no Windows: só com letra de drive. UNC (\\servidor\...) faria o realpath abrir conexão de rede
            raise ErroGit("caminho_invalido")
        r = raiz(pasta)
        try:
            rel = os.path.relpath(os.path.realpath(arquivo), os.path.realpath(r))
        except ValueError:  # outro drive
            raise ErroGit("fora_do_repo") from None
        partes = rel.replace("\\", "/").split("/")
        if rel in ("", ".") or partes[0] == "..":
            raise ErroGit("fora_do_repo")
        return _diff_rel(r, "/".join(partes))


def _diff_arquivo(pasta: str, caminho: Any) -> dict[str, Any]:
    return _diff_rel(raiz(pasta), caminho)


def _diff_rel(r: str, caminho: Any) -> dict[str, Any]:
    rel = caminho_seguro(r, caminho)
    if os.path.isdir(os.path.join(r, rel)):
        return {"ok": False, "motivo": "diretorio", "detalhe": None, "caminho": rel}
    _programas_da_pasta(r)
    estado = _status(r, rel)
    novo = [(it["x"], it["caminho"]) for it in estado["itens"][:1]] == [("?", rel)]  # só o próprio caminho, nada mais
    head = None if novo else estado["head"]
    if not head and not novo:
        return {"ok": True, "caminho": rel, "novo": False, "diff": "", "cortado": False, "limite": MAX_DIFF}  # limpo ou ignorado
    if head:
        # diff-index (plumbing) não regrava o índice; arquivo só com stat diferente sai vazio
        texto, cortado = rodar(r, ["diff-index", "-p", *_DIFF, "HEAD", "--", rel], limite=MAX_DIFF)
    elif os.path.isfile(os.path.join(r, rel)):
        # não rastreado (ou repositório sem commits): o conteúdo inteiro como adição; rc 1 = há diferença
        texto, cortado = rodar(r, ["diff", "--no-index", *_DIFF, "--", "/dev/null", rel], limite=MAX_DIFF, ok=(0, 1))
    else:
        texto, cortado = b"", False
    return {"ok": True, "caminho": rel, "novo": novo, "diff": _txt(texto), "cortado": cortado, "limite": MAX_DIFF}
