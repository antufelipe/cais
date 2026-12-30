"""Membros externos do Cais: agentes de fora (hoje, os do OpenBot) que trabalham por dentro com um token próprio.

Cada membro nasce de um agente do OpenBot (chave: o id do agente) e tem:
- um par do túnel `ob:<Nome>` (nome sem acento nem espaço, único);
- um token só dele (`cais_m_…`), guardado só como hash SHA-256; vale de uma inicialização para outra e cai no
  revogar. O token principal do Cais nunca serve nas rotas de membro, e o de membro nunca serve nas outras;
- um nível: leitura < conversa < controle (cada um inclui os anteriores);
- projetos permitidos: para leitura/conversa (None = todos) e para controle (lista; vazia = nenhum);
- a chave separada "pode responder pedidos de permissão" (desligada por padrão);
- o registro de atividade (uma linha por ação: ferramenta, aba, ok).

Kit de boas-vindas (por agente): cria o membro com o nível padrão, gera o token, instala a skill `cais` nas
pastas de skill do agente e grava a credencial em `<Agents>/<id>/.cais/membro.json`. O Cais só escreve nessas
três pastas. A pasta base dos agentes vem de quem chama (testes usam pasta temporária; o app usa
OPENBOT_AGENTS_DIR ou ~/OpenBot/Agents), e o kit recusa um agente cuja pasta ainda não existe.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shlex
import threading
import sqlite3
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import privado
from .i18n import M

NIVEIS = ("leitura", "conversa", "controle")
ORDEM_NIVEL = {n: i for i, n in enumerate(NIVEIS)}
MODOS_KIT = ("perguntar", "automatico")
PREF_KIT = "membros_kit"
KIT_PADRAO: dict[str, Any] = {"modo": "perguntar", "nivel_padrao": "leitura"}
PREFIXO_TOKEN = "cais_m_"
PREFIXO_PAR = "ob:"
HEADER = "X-Cais-Membro"
RE_AGENTE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
RE_TOKEN = re.compile(r"^cais_m_[A-Za-z0-9_-]{20,128}$")
TAM_NOME_PAR = 24
LIMITE_HORA = 120  # ações que mudam algo (enviar, escrever, abrir, interromper, responder) por membro por hora
ATIVIDADE_MAX = 2000  # linhas guardadas por membro (as mais antigas saem)
AVISO_FALTA_PROJETOS = "falta_projetos"
PASTA_SKILL = Path(__file__).resolve().parent / "recursos" / "skill-cais"
NOME_SKILL = "cais"
SUBPASTAS_SKILL = (Path(".agents") / "skills" / NOME_SKILL, Path(".claude") / "skills" / NOME_SKILL)
ARQ_CREDENCIAL = Path(".cais") / "membro.json"
_WINDOWS = os.name == "nt"
ARQ_ATALHO = Path(".cais") / ("cais.cmd" if _WINDOWS else "cais")  # as mesmas ferramentas pelo terminal: serve sem MCP configurado no OpenBot


class MembroErro(ValueError):
    """Erro com o status HTTP que a rota devolve (Mensagem i18n em args[0])."""

    def __init__(self, msg: Any, status: int = 400) -> None:
        super().__init__(msg)
        self.status = status


def agora_iso(epoch: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if epoch is None else epoch, tz=timezone.utc).isoformat(timespec="seconds")


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def novo_token() -> str:
    return PREFIXO_TOKEN + secrets.token_urlsafe(32)


def nome_do_par(nome: str) -> str:
    """"Ajudante" → "Ajudante"; "Ana Lúcia!" → "Ana-Lucia". Só ASCII, letras, dígitos, - e _ (vai digitado no terminal)."""
    ascii_ = unicodedata.normalize("NFKD", str(nome or "")).encode("ascii", "ignore").decode("ascii")
    limpo = re.sub(r"\s+", "-", ascii_.strip())
    limpo = re.sub(r"[^A-Za-z0-9_-]", "", limpo).strip("-_")
    return limpo[:TAM_NOME_PAR] or "bot"


def normalizar_kit(bruto: Any) -> dict[str, Any]:
    if isinstance(bruto, str):
        try:
            bruto = json.loads(bruto or "{}")
        except ValueError:
            bruto = {}
    salvo = bruto if isinstance(bruto, dict) else {}
    cfg = dict(KIT_PADRAO)
    if salvo.get("modo") in MODOS_KIT:
        cfg["modo"] = salvo["modo"]
    if salvo.get("nivel_padrao") in NIVEIS:
        cfg["nivel_padrao"] = salvo["nivel_padrao"]
    return cfg


def _lista_ids(bruto: Any) -> list[int] | None:
    if bruto is None:
        return None
    if isinstance(bruto, str):
        try:
            bruto = json.loads(bruto)
        except ValueError:
            return []
    if not isinstance(bruto, list):
        return []
    saida: list[int] = []
    for x in bruto:
        try:
            v = int(x)
        except (TypeError, ValueError):
            continue
        if v not in saida:
            saida.append(v)
    return saida


# =========================================================================
# pastas do agente (kit): skill e credencial
# =========================================================================

def pasta_agentes_padrao() -> Path:
    alt = os.environ.get("OPENBOT_AGENTS_DIR")
    if alt:
        return Path(alt)
    return Path.home() / "OpenBot" / "Agents"


def pasta_do_agente(base: Path, agente_id: str, exigir: bool = True) -> Path:
    """<base>/<id>, com o id conferido (nada de ../ nem separador). `exigir`: a pasta precisa existir."""
    if not RE_AGENTE.match(str(agente_id or "")) or agente_id in (".", ".."):
        raise MembroErro(M("membro.agente_invalido"))
    pasta = Path(base) / agente_id
    if exigir and not pasta.is_dir():
        raise MembroErro(M("membro.sem_pasta_agente", pasta=str(pasta)), 409)
    return pasta


def skill_instalada(pasta: Path) -> bool:
    return all((pasta / sub / "SKILL.md").is_file() for sub in SUBPASTAS_SKILL)


_TRAVA_SKILL = threading.Lock()


def sem_atalho(pasta: Path, *relativos: Path) -> None:
    """O agente manda na própria pasta: ele poderia trocar uma subpasta por um atalho (link ou junção, que no Windows não pede
    administrador) e o Cais gravaria ou apagaria do outro lado. Um trecho do caminho que seja atalho recusa a operação inteira."""
    for rel in relativos:
        trecho = pasta
        for parte in Path(rel).parts:
            trecho = trecho / parte
            if trecho.is_symlink() or trecho.is_junction():
                raise MembroErro(M("membro.pasta_com_atalho", pasta=str(trecho)), 409)


def _trocar(alvo: Path, dados: bytes, executavel: bool = False) -> None:
    """Grava num arquivo novo, de nome imprevisível, e troca. Nunca escreve por cima do que existe: um link físico posto ali pelo agente
    levaria o conteúdo para o arquivo do outro lado; a troca só desfaz o link."""
    alvo.parent.mkdir(parents=True, exist_ok=True)
    tmp = alvo.with_name(f".{alvo.name}.{secrets.token_hex(8)}")
    try:
        with open(tmp, "xb", opener=privado.abridor) as fh:
            fh.write(dados)
        if executavel and not _WINDOWS:
            os.chmod(tmp, 0o700)
        os.replace(tmp, alvo)
    finally:
        tmp.unlink(missing_ok=True)


def _caminhos_do_kit() -> list[Path]:
    """Tudo o que o kit grava na pasta do agente."""
    return [ARQ_CREDENCIAL, ARQ_ATALHO, *(sub / rel for sub in SUBPASTAS_SKILL for rel in _arquivos(PASTA_SKILL))]


def instalar_skill(pasta: Path, origem: Path = PASTA_SKILL) -> list[str]:
    """Grava os arquivos da skill nas duas pastas do agente. Só esses arquivos: o que mais houver na pasta fica como está.

    Arquivo a arquivo, sem apagar a pasta antes: no Windows ela pode seguir existindo um instante depois do rmtree, e o
    agente poderia ler a skill no meio. A trava: a atualização automática roda em outra thread (ferramental.ao_agentes)."""
    if not (origem / "SKILL.md").is_file():
        raise MembroErro(M("membro.skill_ausente"), 500)
    arquivos = {k: v for k, v in _arquivos(origem).items() if not k.endswith(".pyc")}
    feitos = []
    with _TRAVA_SKILL:
        sem_atalho(pasta, *(sub / rel for sub in SUBPASTAS_SKILL for rel in arquivos))
        for sub in SUBPASTAS_SKILL:
            destino = pasta / sub
            for rel, dados in arquivos.items():
                alvo = destino / rel
                if not alvo.is_file() or alvo.read_bytes() != dados:
                    _trocar(alvo, dados)
            feitos.append(str(destino))
    return feitos


def conteudo_atalho() -> str:
    from . import launcher  # import tardio: só o kit precisa do caminho do Python
    script = Path(__file__).resolve().parent / "cais_mcp.py"
    if not _WINDOWS:
        return ("#!/bin/sh\n# Ferramental do Cais pelo terminal. Regravado pelo Cais a cada versao: nao edite.\n"
                f'export PYTHONUTF8=1\nexec {shlex.quote(launcher.python_tunel())} {shlex.quote(str(script))} '
                '--credencial "$(dirname "$0")/membro.json" "$@"\n')
    # CAIS_LINHA: a linha de comando inteira. O cmd corta os argumentos na primeira quebra de linha; com ela o script percebe
    return ("@echo off\r\nrem Ferramental do Cais pelo terminal. Regravado pelo Cais a cada versao: nao edite.\r\n"
            'setlocal EnableDelayedExpansion\r\nset "CAIS_LINHA=!CMDCMDLINE!"\r\nsetlocal DisableDelayedExpansion\r\n'
            f'set "PYTHONUTF8=1"\r\n"{launcher.python_tunel()}" "{script}" --credencial "%~dp0membro.json" %*\r\n')


def gravar_atalho(pasta: Path) -> Path:
    sem_atalho(pasta, ARQ_ATALHO)
    alvo = pasta / ARQ_ATALHO
    _trocar(alvo, conteudo_atalho().encode("utf-8"), executavel=True)
    return alvo


# Os exemplos da skill são do PowerShell. Fora do Windows ela é instalada com os mesmos exemplos para o sh.
_NO_SH = ((b"```powershell", b"```sh"),
          ("\"Texto longo, com aspas\" | & \".cais\\cais.cmd\" enviar para=a1b2c3 texto=-      # várias linhas: SEMPRE texto=- (o cmd corta na primeira quebra)".encode(),
           "printf '%s\\n' 'Texto longo, com \"aspas\"' | .cais/cais enviar para=a1b2c3 texto=-      # várias linhas: texto=-".encode()),
          (b'& ".cais\\cais.cmd"', b".cais/cais"))


def _para_o_sistema(dados: bytes) -> bytes:
    if _WINDOWS:
        return dados
    dados = dados.replace(b"\r\n", b"\n")
    for a, b in _NO_SH:
        dados = dados.replace(a, b)
    return dados


def _arquivos(pasta: Path) -> dict[str, bytes]:
    return {p.relative_to(pasta).as_posix(): _para_o_sistema(p.read_bytes()) for p in sorted(pasta.rglob("*"))
            if p.is_file() and "__pycache__" not in p.parts}


def kit_em_dia(pasta: Path, origem: Path = PASTA_SKILL) -> bool:
    """A skill e o atalho do agente são os desta versão do Cais? Compara o conteúdo: não há número para esquecer de subir."""
    try:
        atual = _arquivos(origem)
        return (all((pasta / sub / rel).read_bytes() == dados for sub in SUBPASTAS_SKILL for rel, dados in atual.items())
                and (pasta / ARQ_ATALHO).read_bytes() == conteudo_atalho().encode("utf-8"))
    except OSError:
        return False


def remover_skill(pasta: Path) -> list[str]:
    feitos = []
    for sub in SUBPASTAS_SKILL:
        destino = pasta / sub
        if not destino.is_dir():
            continue
        arquivos = _arquivos(PASTA_SKILL)
        sem_atalho(pasta, *(sub / rel for rel in arquivos))
        for rel in arquivos:
            (destino / rel).unlink(missing_ok=True)
        try:
            destino.rmdir()  # só se ficou vazia: o que o agente guardou ali é dele
        except OSError:
            pass
        feitos.append(str(destino))
    return feitos


def caminho_credencial(pasta: Path) -> Path:
    return pasta / ARQ_CREDENCIAL


def gravar_credencial(pasta: Path, dados: dict[str, Any]) -> Path:
    sem_atalho(pasta, ARQ_CREDENCIAL)
    alvo = caminho_credencial(pasta)
    _trocar(alvo, (json.dumps(dados, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return alvo


def apagar_credencial(pasta: Path) -> bool:
    alvo = caminho_credencial(pasta)
    sem_atalho(pasta, ARQ_CREDENCIAL, ARQ_ATALHO)
    try:
        alvo.unlink()
    except FileNotFoundError:
        return False
    (pasta / ARQ_ATALHO).unlink(missing_ok=True)
    try:
        alvo.parent.rmdir()  # só se ficou vazia
    except OSError:
        pass
    return True


# =========================================================================
# membros (SQLite: tabelas membros_externos e membros_atividade em co/store.py)
# =========================================================================

class Membros:
    def __init__(self, store: Any) -> None:
        self.store = store

    @property
    def conn(self):
        return self.store.conn

    def _one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        return self.store._one(sql, args)

    def _all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        return self.store._all(sql, args)

    # ---- leitura -----------------------------------------------------------------------------------
    def obter(self, mid: int) -> dict[str, Any] | None:
        return self._one("SELECT * FROM membros_externos WHERE id = ?", (int(mid),))

    def por_agente(self, agente_id: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM membros_externos WHERE agente_id = ?", (str(agente_id),))

    def por_par(self, par: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM membros_externos WHERE par = ?", (str(par),))

    def por_token(self, token: str | None) -> dict[str, Any] | None:
        """O membro ativo dono do token (comparação pelo hash, em tempo constante)."""
        token = (token or "").strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        if not RE_TOKEN.match(token):
            return None
        h = hash_token(token)
        m = self._one("SELECT * FROM membros_externos WHERE token_hash = ? AND revogado_em IS NULL", (h,))
        if m is None or not secrets.compare_digest(m["token_hash"] or "", h):
            return None
        return m

    def listar(self, ativos: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM membros_externos"
        if ativos:
            sql += " WHERE revogado_em IS NULL"
        return self._all(sql + " ORDER BY nome COLLATE NOCASE, id")

    def ativos_no_tunel(self) -> list[dict[str, Any]]:
        """Membros ativos com nível de conversa ou mais: os pares `ob:` do túnel."""
        return [m for m in self.listar(ativos=True) if ORDEM_NIVEL.get(m["nivel"], 0) >= ORDEM_NIVEL["conversa"]]

    @staticmethod
    def projetos_leitura(m: dict[str, Any]) -> list[int] | None:
        return _lista_ids(m.get("projetos_leitura"))

    @staticmethod
    def projetos_controle(m: dict[str, Any]) -> list[int]:
        return _lista_ids(m.get("projetos_controle")) or []

    @staticmethod
    def tem_nivel(m: dict[str, Any], minimo: str) -> bool:
        return ORDEM_NIVEL.get(m.get("nivel"), 0) >= ORDEM_NIVEL[minimo]

    def pode_ler_projeto(self, m: dict[str, Any], hub_id: int | None) -> bool:
        lista = self.projetos_leitura(m)
        return lista is None or (hub_id is not None and int(hub_id) in lista)

    def pode_controlar_projeto(self, m: dict[str, Any], hub_id: int | None) -> bool:
        return self.tem_nivel(m, "controle") and hub_id is not None and int(hub_id) in self.projetos_controle(m)

    def dto(self, m: dict[str, Any], base_agentes: Path | None = None) -> dict[str, Any]:
        """O que o front vê (nunca o hash do token)."""
        d = {k: m.get(k) for k in ("id", "agente_id", "nome", "par", "nivel", "criado_em", "kit_em", "skill_em",
                                   "revogado_em", "aviso", "estrutura_em", "ultimo_uso_em")}
        d.update(projetos_leitura=self.projetos_leitura(m), projetos_controle=self.projetos_controle(m),
                 responder_pedidos=bool(m.get("responder_pedidos")), orfao=bool(m.get("orfao")),
                 ativo=m.get("revogado_em") is None and bool(m.get("token_hash")))
        if base_agentes is not None:
            try:
                pasta = pasta_do_agente(base_agentes, m["agente_id"], exigir=False)
                d["skill_instalada"] = skill_instalada(pasta)
                d["credencial"] = caminho_credencial(pasta).is_file()
                d["kit_em_dia"] = kit_em_dia(pasta) if d["ativo"] and d["skill_instalada"] else None
            except MembroErro:
                d["skill_instalada"] = d["credencial"] = False
                d["kit_em_dia"] = None
        return d

    # ---- escrita ----------------------------------------------------------------------------------
    def _par_livre(self, nome: str, ignorar_id: int | None = None) -> str:
        base = PREFIXO_PAR + nome_do_par(nome)
        par, n = base, 1
        while True:
            dono = self.por_par(par)
            if dono is None or dono["id"] == ignorar_id:
                return par
            n += 1
            par = f"{base}-{n}"

    def criar_ou_reativar(self, agente_id: str, nome: str, nivel: str = "leitura",
                          projetos_controle: list[int] | None = None) -> tuple[dict[str, Any], str]:
        """Membro ativo para o agente, com token novo (devolvido só aqui). Um membro revogado volta com o
        nível pedido e os projetos zerados para controle."""
        if not RE_AGENTE.match(str(agente_id or "")):
            raise MembroErro(M("membro.agente_invalido"))
        if nivel not in NIVEIS:
            raise MembroErro(M("membro.nivel_invalido", nivel=nivel))
        nome = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(nome or agente_id)).split())[:80] or agente_id
        token = novo_token()
        agora = agora_iso()
        existente = self.por_agente(agente_id)
        controle = json.dumps(_lista_ids(projetos_controle or []) or [])
        if existente is None:
            par = self._par_livre(nome)
            try:
                cur = self.conn.execute(
                    "INSERT INTO membros_externos (agente_id, nome, par, token_hash, nivel, projetos_leitura, "
                    "projetos_controle, responder_pedidos, criado_em) VALUES (?, ?, ?, ?, ?, NULL, ?, 0, ?)",
                    (agente_id, nome, par, hash_token(token), nivel, controle, agora),
                )
            except sqlite3.IntegrityError:
                # corrida (kit automático e botão no mesmo agente novo): o outro inseriu; reativa o dele
                self.conn.rollback()
                if self.por_agente(agente_id) is None:
                    raise
                return self.criar_ou_reativar(agente_id, nome, nivel, projetos_controle)
            mid = cur.lastrowid
        else:
            mid = existente["id"]
            par = existente["par"] if existente["nome"] == nome else self._par_livre(nome, mid)
            self.conn.execute(
                "UPDATE membros_externos SET nome = ?, par = ?, token_hash = ?, nivel = ?, projetos_controle = ?, "
                "responder_pedidos = 0, revogado_em = NULL, orfao = 0, aviso = NULL WHERE id = ?",
                (nome, par, hash_token(token), nivel, controle, mid),
            )
        self.conn.commit()
        return self.obter(mid), token  # type: ignore[return-value]

    def linha(self, agente_id: str) -> dict[str, Any] | None:
        r = self.conn.execute("SELECT * FROM membros_externos WHERE agente_id = ?", (agente_id,)).fetchone()
        return dict(r) if r else None

    def repor(self, mid: int, antes: dict[str, Any] | None) -> None:
        """Desfaz `criar_ou_reativar`: a linha volta ao que era, ou some se o membro era novo."""
        if antes is None:
            self.conn.execute("DELETE FROM membros_externos WHERE id = ?", (mid,))
        else:
            self.conn.execute(f"UPDATE membros_externos SET {', '.join(f'{c} = ?' for c in antes)} WHERE id = ?", (*antes.values(), mid))
        self.conn.commit()

    def trocar_token(self, mid: int) -> str:
        m = self.obter(mid)
        if m is None or m["revogado_em"]:
            raise MembroErro(M("membro.nao_encontrado"), 404)
        token = novo_token()
        self.conn.execute("UPDATE membros_externos SET token_hash = ? WHERE id = ?", (hash_token(token), mid))
        self.conn.commit()
        return token

    def atualizar(self, mid: int, campos: dict[str, Any]) -> dict[str, Any]:
        m = self.obter(mid)
        if m is None:
            raise MembroErro(M("membro.nao_encontrado"), 404)
        sets: list[str] = []
        args: list[Any] = []
        if "nivel" in campos:
            if campos["nivel"] not in NIVEIS:
                raise MembroErro(M("membro.nivel_invalido", nivel=campos["nivel"]))
            sets.append("nivel = ?")
            args.append(campos["nivel"])
        if "projetos_controle" in campos:
            sets.append("projetos_controle = ?")
            args.append(json.dumps(_lista_ids(campos["projetos_controle"] or []) or []))
        if "projetos_leitura" in campos:
            sets.append("projetos_leitura = ?")
            lista = _lista_ids(campos["projetos_leitura"])
            args.append(None if lista is None else json.dumps(lista))
        if "responder_pedidos" in campos:
            sets.append("responder_pedidos = ?")
            args.append(int(bool(campos["responder_pedidos"])))
        elif "nivel" in campos and campos["nivel"] != "controle":
            sets.append("responder_pedidos = 0")  # a chave só vale no Controle: descer de nível a desliga
        if not sets:
            return m
        self.conn.execute(f"UPDATE membros_externos SET {', '.join(sets)} WHERE id = ?", (*args, mid))
        novo = self.obter(mid)
        # o aviso "falta escolher projetos" some quando o controle tem projetos (ou o nível deixa de ser alvo)
        if novo and novo["aviso"] == AVISO_FALTA_PROJETOS and (
                self.projetos_controle(novo) or "nivel" in campos):
            self.conn.execute("UPDATE membros_externos SET aviso = NULL WHERE id = ?", (mid,))
        self.conn.commit()
        return self.obter(mid)  # type: ignore[return-value]

    def marcar(self, mid: int, **campos: Any) -> None:
        validos = {"kit_em", "skill_em", "aviso", "estrutura_em", "ultimo_uso_em", "orfao"}
        pares = [(k, v) for k, v in campos.items() if k in validos]
        if not pares:
            return
        self.conn.execute(f"UPDATE membros_externos SET {', '.join(k + ' = ?' for k, _ in pares)} WHERE id = ?",
                          (*[v for _, v in pares], mid))
        self.conn.commit()

    def revogar(self, mid: int) -> dict[str, Any]:
        m = self.obter(mid)
        if m is None:
            raise MembroErro(M("membro.nao_encontrado"), 404)
        self.conn.execute("UPDATE membros_externos SET token_hash = NULL, revogado_em = ?, kit_em = NULL WHERE id = ?",
                          (agora_iso(), mid))
        self.conn.commit()
        return self.obter(mid)  # type: ignore[return-value]

    def marcar_orfaos(self, agentes_vivos: set[str]) -> list[dict[str, Any]]:
        """Depois de uma lista de agentes que deu certo: quem sumiu do OpenBot vira órfão (e quem voltou deixa de ser).
        Devolve os que mudaram."""
        mudaram = []
        for m in self.listar():
            orfao = m["agente_id"] not in agentes_vivos
            if bool(m["orfao"]) != orfao:
                self.conn.execute("UPDATE membros_externos SET orfao = ? WHERE id = ?", (int(orfao), m["id"]))
                mudaram.append({**m, "orfao": int(orfao)})
        if mudaram:
            self.conn.commit()
        return mudaram

    # ---- atividade ---------------------------------------------------------------------------------
    def registrar(self, mid: int, ferramenta: str, tid: str | None = None, ok: bool = True,
                  detalhe: str | None = None, escrita: bool = False) -> None:
        self.conn.execute(
            "INSERT INTO membros_atividade (membro_id, ts, ferramenta, tid, ok, detalhe, escrita) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (mid, agora_iso(), str(ferramenta)[:40], (tid or None) and str(tid)[:64], int(bool(ok)),
             (detalhe or None) and str(detalhe)[:240], int(bool(escrita))),
        )
        self.conn.execute("UPDATE membros_externos SET ultimo_uso_em = ? WHERE id = ?", (agora_iso(), mid))
        # poda: só as últimas ATIVIDADE_MAX do membro
        self.conn.execute(
            "DELETE FROM membros_atividade WHERE membro_id = ? AND id <= COALESCE((SELECT id FROM membros_atividade "
            "WHERE membro_id = ? ORDER BY id DESC LIMIT 1 OFFSET ?), -1)",
            (mid, mid, ATIVIDADE_MAX),
        )
        self.conn.commit()

    def atividade(self, mid: int, limite: int = 50) -> list[dict[str, Any]]:
        linhas = self._all(
            "SELECT id, ts, ferramenta, tid, ok, detalhe FROM membros_atividade WHERE membro_id = ? ORDER BY id DESC LIMIT ?",
            (mid, max(1, min(500, int(limite)))),
        )
        for x in linhas:
            x["ok"] = bool(x["ok"])
        return linhas

    def escritas_na_hora(self, mid: int, agora_s: float | None = None) -> int:
        corte = agora_iso((time.time() if agora_s is None else agora_s) - 3600)
        return int(self.conn.execute(
            "SELECT COUNT(*) FROM membros_atividade WHERE membro_id = ? AND escrita = 1 AND ok = 1 AND ts >= ?",
            (mid, corte),
        ).fetchone()[0])

    def exigir_cota(self, m: dict[str, Any]) -> None:
        if self.escritas_na_hora(m["id"]) >= LIMITE_HORA:
            raise MembroErro(M("membro.limite_hora", n=LIMITE_HORA), 429)


# =========================================================================
# kit de boas-vindas
# =========================================================================

def credencial_dto(m: dict[str, Any], token: str, data_dir: Path) -> dict[str, Any]:
    """O membro.json: só o token do membro (nunca o principal) e onde achar o Cais."""
    return {"versao": 1, "produto": "Cais", "agente_id": m["agente_id"], "nome": m["nome"], "par": m["par"],
            "token": token, "data_dir": str(data_dir), "gravado_em": agora_iso()}


def dar_boas_vindas(membros: Membros, base_agentes: Path, agente_id: str, nome: str, nivel: str,
                    data_dir: Path, projetos_controle: list[int] | None = None,
                    instalar: bool = True) -> dict[str, Any]:
    """Aplica o kit. Controle sem projetos fica em Conversa com o aviso "falta escolher projetos".
    Devolve {membro, aviso, skill, credencial}. A pasta do agente precisa existir (MembroErro 409)."""
    pasta = pasta_do_agente(base_agentes, agente_id, exigir=True)
    aviso = None
    projetos = _lista_ids(projetos_controle or []) or []
    if nivel == "controle" and not projetos:
        nivel, aviso = "conversa", AVISO_FALTA_PROJETOS
    sem_atalho(pasta, *_caminhos_do_kit())  # antes de criar o membro: recusado, nada muda
    skill: list[str] = []
    if instalar:
        skill = instalar_skill(pasta)
        gravar_atalho(pasta)
    antes = membros.linha(agente_id)
    m, token = membros.criar_ou_reativar(agente_id, nome, nivel, projetos)
    try:
        cred = gravar_credencial(pasta, credencial_dto(m, token, data_dir))
    except (OSError, MembroErro):  # arquivo em uso, pasta no lugar dele: a chave que está lá continua valendo
        membros.repor(m["id"], antes)
        raise
    membros.marcar(m["id"], kit_em=agora_iso(), aviso=aviso, **({"skill_em": agora_iso()} if instalar else {}))
    return {"membro": membros.obter(m["id"]), "aviso": aviso, "skill": skill, "credencial": str(cred)}


def atualizar_kits(membros: Membros, base_agentes: Path) -> list[int]:
    """Quem já tem o kit recebe a skill e o atalho desta versão. Só nas pastas do kit, e só se a credencial de lá é a
    deste Cais: um segundo Cais (o de desenvolvimento) não troca o atalho do agente do outro."""
    feitos = []
    for m in membros.listar(ativos=True):
        if not (m["kit_em"] and m["skill_em"] and m["token_hash"]):
            continue
        try:
            pasta = pasta_do_agente(base_agentes, m["agente_id"])
            sem_atalho(pasta, *_caminhos_do_kit())
            token = json.loads(caminho_credencial(pasta).read_text(encoding="utf-8")).get("token")
            if hash_token(str(token)) != m["token_hash"] or kit_em_dia(pasta):
                continue
            instalar_skill(pasta)
            gravar_atalho(pasta)
        except (MembroErro, OSError, ValueError, AttributeError):
            continue  # agente sem pasta, arquivo em uso: fica o botão "Atualizar kit"
        membros.marcar(m["id"], skill_em=agora_iso())
        membros.registrar(m["id"], "kit_atualizado", None, ok=True)
        feitos.append(m["id"])
    return feitos


def revogar_kit(membros: Membros, base_agentes: Path, mid: int, remover_skill_tambem: bool = False) -> dict[str, Any]:
    m = membros.revogar(mid)
    apagou = removidas = None
    try:
        pasta = pasta_do_agente(base_agentes, m["agente_id"], exigir=False)
    except MembroErro:
        pasta = None
    if pasta is not None and pasta.is_dir():
        try:
            apagou = apagar_credencial(pasta)
            if remover_skill_tambem:
                removidas = remover_skill(pasta)
                membros.marcar(mid, skill_em=None)
        except MembroErro:
            pass  # pasta trocada por atalho: o token já não vale; os arquivos ficam onde estão
    return {"membro": membros.obter(mid), "credencial_apagada": bool(apagou), "skill_removida": removidas or []}


def estado_kit(membros: Membros, agente_id: str) -> dict[str, Any]:
    """Para o cartão do bot: "sem_kit" (agente novo), "recebido", "revogado". `orfao` não se aplica aqui (o agente existe)."""
    m = membros.por_agente(agente_id)
    if m is None:
        return {"estado": "sem_kit"}
    if m["revogado_em"]:
        return {"estado": "revogado", "membro_id": m["id"]}
    return {"estado": "recebido" if m["kit_em"] else "sem_kit", "membro_id": m["id"], "nivel": m["nivel"],
            "par": m["par"], "aviso": m["aviso"]}


__all__ = [
    "ARQ_ATALHO", "AVISO_FALTA_PROJETOS", "HEADER", "KIT_PADRAO", "LIMITE_HORA", "MODOS_KIT", "Membros", "MembroErro", "NIVEIS",
    "PASTA_SKILL", "PREF_KIT", "PREFIXO_PAR", "SUBPASTAS_SKILL", "atualizar_kits", "caminho_credencial", "dar_boas_vindas",
    "estado_kit", "gravar_atalho", "hash_token", "instalar_skill", "kit_em_dia", "nome_do_par", "normalizar_kit", "pasta_agentes_padrao", "pasta_do_agente", "remover_skill",
    "revogar_kit", "skill_instalada",
]
