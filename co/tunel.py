"""Túnel de conversa entre abas (multi-CLI): canais, membros, mensagens e as regras anti-loop.

Modelo (tabelas em co/store.py):
- tunel_canais(id, nome, cor, origem "grupo"|"manual", grupo_aba_id, criado_em, pausado)
- tunel_membros(canal_id, tid): só dos canais manuais. O canal de um grupo de abas é
  implícito: nasce sob demanda e os membros são as abas vivas do grupo (terminais_abertos).
- tunel_mensagens(id, canal_id, de_tid | "voce", para_tid | NULL = todos, texto, criada_em,
  entregue_em, lida_em, saltos)
- tunel_entregas(mensagem_id, tid, entregue_em, lida_em): uma linha por destinatário (uma
  mensagem para "todos" é lida por cada um no seu tempo). entregue_em/lida_em da mensagem
  ficam preenchidos quando todos os destinatários chegaram lá.

Segurança/anti-loop (só para mensagens de agente; o humano "voce" passa): membro do canal,
canal não pausado, limite por minuto por canal e por par, contador de saltos com teto e
tamanho máximo. Aba solta (sem grupo) só participa de canais manuais.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

from .i18n import M

VOCE = "voce"
TODOS = "todos"
ORIGEM_GRUPO = "grupo"
ORIGEM_MANUAL = "manual"
ORIGEM_OPENBOT = "openbot"  # canal de um membro externo (co/membros.py): o bot + as abas que ele pode ler
PREFIXO_BOT = "ob:"

MAX_BYTES = 8 * 1024  # texto da mensagem, em UTF-8
LIMITE_CANAL_MIN = 30  # mensagens de agentes por canal por minuto
LIMITE_PAR_MIN = 10  # mensagens de um agente para o mesmo destino por minuto
MAX_SALTOS = 12  # resposta de agente para agente em cadeia; a do humano zera
JANELA_SALTOS_S = 600  # uma mensagem recebida há mais que isso não conta como "respondendo"
MAX_BLOQUEIOS_STOP = 3  # Stop bloqueado seguidas vezes sem a aba ler o túnel
AUTO_TENTATIVAS = 40  # entrega automática a Claude ocioso: tentativas (usuário digitando, permissão pendente)
TAM_ID_CURTO = 6
MAX_MENSAGENS_CANAL = 200
TAM_RESUMO = 160

# Paleta do túnel (selo e linhas do canal): longe do âmbar, do vermelho de erro, do verde ok,
# do azul ativo, das cores de agente e das cores de Projeto (CORES_PROJETO) — ΔE76 >= 17 no
# tema escuro, >= 15 no claro (tests/test_tunel.py confere). (chave, hex escuro, hex claro).
CORES_TUNEL: tuple[tuple[str, str, str], ...] = (
    ("lavanda", "#dfb3ee", "#9c7da6"),
    ("uva", "#9675bc", "#9675bc"),
    ("orquidea", "#d447ea", "#d447ea"),
    ("rosa_antigo", "#df9fb0", "#a77784"),
    ("gelo", "#acf5f5", "#5e8686"),
    ("pervinca", "#b3bbee", "#7d82a6"),
    ("ardosia", "#7583bc", "#7583bc"),
    ("malva", "#bc759b", "#b26f93"),
)
_COR = {c[0]: c for c in CORES_TUNEL}
_CONTROLE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\x80-\x9f]")


class TunelErro(ValueError):
    """Erro do túnel com o status HTTP que a rota devolve (Mensagem i18n em args[0])."""

    def __init__(self, msg: Any, status: int = 400) -> None:
        super().__init__(msg)
        self.status = status


def eh_bot(tid: str | None) -> bool:
    return str(tid or "").startswith(PREFIXO_BOT)


def id_curto(tid: str | None) -> str:
    if eh_bot(tid):
        return str(tid)  # par de membro externo: "ob:Nome" inteiro (é o nome que se digita)
    return (tid or "")[:TAM_ID_CURTO]


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat(timespec="seconds")


def cor_dto(chave: str | None) -> dict[str, Any]:
    c = _COR.get(chave or "") or CORES_TUNEL[0]
    return {"cor": c[1], "cor_claro": c[2], "cor_chave": c[0]}


def linha_terminal(texto: str) -> str:
    """Uma linha segura para digitar no terminal: sem quebra de linha nem caracteres de controle."""
    return " ".join(_CONTROLE.sub(" ", str(texto or "")).split())


class Tunel:
    """Regras do túnel sobre o Store (mesma conexão por thread)."""

    def __init__(self, store: Any, execucao: str, bots: Any = None) -> None:
        """`bots()`: os membros externos ativos com nível de conversa ([{par, nome, projetos}], projetos None =
        todos). Sem ele (testes antigos, CLI), o túnel é só entre abas."""
        self.store = store
        self.execucao = execucao
        self._bots_fn = bots
        self._bots_cache: dict[str, dict[str, Any]] | None = None

    # ---- membros externos (pares ob:) ------------------------------------------
    def bots(self) -> dict[str, dict[str, Any]]:
        if self._bots_cache is None:
            lista = []
            if self._bots_fn is not None:
                try:
                    lista = list(self._bots_fn() or [])
                except Exception:  # noqa: BLE001 — sem bots, o túnel segue entre abas
                    lista = []
            self._bots_cache = {b["par"]: b for b in lista if eh_bot(b.get("par"))}
        return self._bots_cache

    def bot_ativo(self, par: str | None) -> bool:
        return bool(par) and par in self.bots()

    def _abas_do_bot(self, bot: dict[str, Any]) -> list[str]:
        """Abas de agente (não Terminal) vivas nesta execução, nos projetos que o bot pode ler."""
        linhas = self._all(
            "SELECT tid, hub_id FROM terminais_abertos WHERE execucao = ? AND fechado_em IS NULL AND modo != 'shell' "
            "ORDER BY COALESCE(grupo_aba_id, 0), COALESCE(posicao, 0), ordem, rowid",
            (self.execucao,),
        )
        projetos = bot.get("projetos")
        return [r["tid"] for r in linhas if projetos is None or (r["hub_id"] is not None and int(r["hub_id"]) in projetos)]

    def canal_do_bot(self, par: str) -> dict[str, Any] | None:
        """O canal implícito do bot (cria na primeira vez): o bot + as abas que ele pode ler."""
        b = self.bots().get(par)
        if b is None:
            return None
        c = self._one("SELECT id FROM tunel_canais WHERE origem = ? AND par = ?", (ORIGEM_OPENBOT, par))
        if c is None:
            self.conn.execute(
                "INSERT OR IGNORE INTO tunel_canais (nome, cor, origem, grupo_aba_id, criado_em, pausado, par) "
                "VALUES (?, ?, ?, NULL, ?, 0, ?)",
                (f"OpenBot · {b.get('nome') or par}", self._proxima_cor(), ORIGEM_OPENBOT, _iso(time.time()), par),
            )
            self.conn.commit()
            c = self._one("SELECT id FROM tunel_canais WHERE origem = ? AND par = ?", (ORIGEM_OPENBOT, par))
            if c is None:
                return None
        return self.canal(c["id"])

    def participante_vivo(self, tid: str | None) -> bool:
        return self.bot_ativo(tid) if eh_bot(tid) else self.aba_viva(tid)

    # ---- leitura básica ------------------------------------------------------

    @property
    def conn(self):
        return self.store.conn

    def _one(self, sql: str, args: tuple = ()) -> dict[str, Any] | None:
        return self.store._one(sql, args)

    def _all(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        return self.store._all(sql, args)

    def aba_viva(self, tid: str | None) -> bool:
        if not tid:
            return False
        return self._one(
            "SELECT 1 AS x FROM terminais_abertos WHERE tid = ? AND execucao = ? AND fechado_em IS NULL",
            (tid, self.execucao),
        ) is not None

    def _grupo_da_aba(self, tid: str) -> int | None:
        row = self._one(
            "SELECT grupo_aba_id FROM terminais_abertos WHERE tid = ? AND execucao = ? AND fechado_em IS NULL",
            (tid, self.execucao),
        )
        return row["grupo_aba_id"] if row else None

    def _proxima_cor(self) -> str:
        usos = {c[0]: 0 for c in CORES_TUNEL}
        for r in self._all("SELECT cor, COUNT(*) AS n FROM tunel_canais GROUP BY cor"):
            if r["cor"] in usos:
                usos[r["cor"]] = r["n"]
        return min(CORES_TUNEL, key=lambda c: usos[c[0]])[0]

    def canal(self, canal_id: int) -> dict[str, Any] | None:
        c = self._one("SELECT * FROM tunel_canais WHERE id = ?", (canal_id,))
        if c is None:
            return None
        if c["origem"] == ORIGEM_GRUPO:
            g = self._one("SELECT id, nome, execucao FROM grupos_abas WHERE id = ?", (c["grupo_aba_id"],))
            if g is None or g["execucao"] != self.execucao:
                return None  # grupo desfeito (ou de outra execução): o canal some com ele
            c["nome"] = g["nome"]
        elif c["origem"] == ORIGEM_OPENBOT:
            b = self.bots().get(c.get("par") or "")
            if b is None:
                return None  # membro revogado ou abaixo de conversa: o canal some com ele
            c["nome"] = f"OpenBot · {b.get('nome') or c['par']}"
        return c

    def canal_do_grupo(self, grupo_aba_id: int) -> dict[str, Any] | None:
        """O canal implícito do grupo de abas (cria na primeira vez)."""
        g = self._one("SELECT id, nome, execucao FROM grupos_abas WHERE id = ?", (grupo_aba_id,))
        if g is None or g["execucao"] != self.execucao:
            return None
        c = self._one("SELECT id FROM tunel_canais WHERE origem = ? AND grupo_aba_id = ?", (ORIGEM_GRUPO, grupo_aba_id))
        if c is None:
            # OR IGNORE + índice único parcial: duas consultas simultâneas não criam dois canais
            self.conn.execute(
                "INSERT OR IGNORE INTO tunel_canais (nome, cor, origem, grupo_aba_id, criado_em, pausado) "
                "VALUES (?, ?, ?, ?, ?, 0)",
                (g["nome"], self._proxima_cor(), ORIGEM_GRUPO, grupo_aba_id, _iso(time.time())),
            )
            self.conn.commit()
            c = self._one("SELECT id FROM tunel_canais WHERE origem = ? AND grupo_aba_id = ?", (ORIGEM_GRUPO, grupo_aba_id))
            if c is None:
                return None
        return self.canal(c["id"])

    def membros(self, canal: dict[str, Any]) -> list[str]:
        """tids vivos do canal (nesta execução), na ordem do grupo / de entrada."""
        if canal["origem"] == ORIGEM_GRUPO:
            linhas = self._all(
                "SELECT tid FROM terminais_abertos WHERE grupo_aba_id = ? AND execucao = ? AND fechado_em IS NULL "
                "ORDER BY COALESCE(posicao, 0), ordem, rowid",
                (canal["grupo_aba_id"], self.execucao),
            )
        elif canal["origem"] == ORIGEM_OPENBOT:
            b = self.bots().get(canal.get("par") or "")
            return [canal["par"], *self._abas_do_bot(b)] if b else []
        else:
            linhas = self._all(
                "SELECT m.tid FROM tunel_membros m LEFT JOIN terminais_abertos t ON t.tid = m.tid "
                "WHERE m.canal_id = ? AND ((t.execucao = ? AND t.fechado_em IS NULL) OR m.tid LIKE 'ob:%') "
                "ORDER BY m.rowid",
                (canal["id"], self.execucao),
            )
            return [r["tid"] for r in linhas if not eh_bot(r["tid"]) or self.bot_ativo(r["tid"])]
        return [r["tid"] for r in linhas]

    def canais_da_aba(self, tid: str) -> list[dict[str, Any]]:
        saida = []
        if eh_bot(tid):
            c = self.canal_do_bot(tid)
            if c:
                saida.append(c)
            for r in self._all(
                "SELECT c.id FROM tunel_canais c JOIN tunel_membros m ON m.canal_id = c.id "
                "WHERE m.tid = ? AND c.origem = ? ORDER BY c.id",
                (tid, ORIGEM_MANUAL),
            ):
                c = self.canal(r["id"])
                if c:
                    saida.append(c)
            return saida
        gid = self._grupo_da_aba(tid)
        if gid:
            c = self.canal_do_grupo(gid)
            if c:
                saida.append(c)
        for r in self._all(
            "SELECT c.id FROM tunel_canais c JOIN tunel_membros m ON m.canal_id = c.id "
            "WHERE m.tid = ? AND c.origem = ? ORDER BY c.id",
            (tid, ORIGEM_MANUAL),
        ):
            c = self.canal(r["id"])
            if c:
                saida.append(c)
        bots = self.bots()
        if bots:
            linha = self._one("SELECT hub_id, modo FROM terminais_abertos WHERE tid = ? AND execucao = ? AND fechado_em IS NULL",
                              (tid, self.execucao))
            if linha and linha["modo"] != "shell":
                for par, b in bots.items():
                    projetos = b.get("projetos")
                    if projetos is None or (linha["hub_id"] is not None and int(linha["hub_id"]) in projetos):
                        c = self.canal_do_bot(par)
                        if c:
                            saida.append(c)
        return saida

    def listar(self, tid: str | None = None) -> list[dict[str, Any]]:
        """Canais desta execução (ou só os da aba): grupos atuais + manuais com algum membro vivo."""
        if tid:
            canais = self.canais_da_aba(tid)
        else:
            canais = []
            for g in self._all("SELECT id FROM grupos_abas WHERE execucao = ? ORDER BY ordem, id", (self.execucao,)):
                c = self.canal_do_grupo(g["id"])
                if c:
                    canais.append(c)
            for r in self._all("SELECT id FROM tunel_canais WHERE origem = ? ORDER BY id", (ORIGEM_MANUAL,)):
                c = self.canal(r["id"])
                if c:
                    canais.append(c)
            for par in self.bots():
                c = self.canal_do_bot(par)
                if c:
                    canais.append(c)
        saida = []
        for c in canais:
            membros = self.membros(c)
            if c["origem"] == ORIGEM_MANUAL and not membros:
                continue
            saida.append(self.dto(c, membros))
        return saida

    def dto(self, c: dict[str, Any], membros: list[str] | None = None) -> dict[str, Any]:
        membros = self.membros(c) if membros is None else membros
        return {
            "id": c["id"], "nome": c["nome"], "origem": c["origem"], "grupo_aba_id": c["grupo_aba_id"],
            "par": c.get("par"),
            "pausado": bool(c["pausado"]), "criado_em": c["criado_em"], **cor_dto(c["cor"]),
            "membros": membros, "n_membros": len(membros),
        }

    # ---- canais manuais ------------------------------------------------------

    def _validar_membros(self, membros: list[str]) -> list[str]:
        vistos: list[str] = []
        for tid in membros or []:
            tid = str(tid or "").strip()
            if not tid or tid in vistos:
                continue
            if not self.participante_vivo(tid):  # aba viva ou membro externo ativo (ob:)
                raise TunelErro(M("tunel.aba_desconhecida", tid=tid))
            vistos.append(tid)
        if len(vistos) < 2:
            raise TunelErro(M("tunel.poucos_membros"))
        return vistos

    @staticmethod
    def _nome(nome: Any) -> str:
        return " ".join(str(nome or "").split())[:80]

    def criar_manual(self, nome: str | None, membros: list[str], nome_padrao: str) -> dict[str, Any]:
        tids = self._validar_membros(membros)
        nome = self._nome(nome) or nome_padrao
        cur = self.conn.execute(
            "INSERT INTO tunel_canais (nome, cor, origem, grupo_aba_id, criado_em, pausado) VALUES (?, ?, ?, NULL, ?, 0)",
            (nome, self._proxima_cor(), ORIGEM_MANUAL, _iso(time.time())),
        )
        cid = cur.lastrowid
        self.conn.executemany("INSERT INTO tunel_membros (canal_id, tid) VALUES (?, ?)", [(cid, t) for t in tids])
        self.conn.commit()
        return self.dto(self.canal(cid))  # type: ignore[arg-type]

    def editar(self, canal_id: int, campos: dict[str, Any]) -> dict[str, Any]:
        c = self.canal(canal_id)
        if c is None:
            raise TunelErro(M("tunel.canal_nao_encontrado"), 404)
        for k, v in campos.items():
            if v is None:
                raise TunelErro(M("campo.nao_nulo", campo=k))
        if "membros" in campos:
            if c["origem"] != ORIGEM_MANUAL:
                raise TunelErro(M("tunel.membros_do_grupo"))
            tids = self._validar_membros(campos["membros"])
            self.conn.execute("DELETE FROM tunel_membros WHERE canal_id = ?", (canal_id,))
            self.conn.executemany(
                "INSERT INTO tunel_membros (canal_id, tid) VALUES (?, ?)", [(canal_id, t) for t in tids]
            )
        if "nome" in campos:
            if c["origem"] != ORIGEM_MANUAL:
                raise TunelErro(M("tunel.nome_do_grupo"))
            nome = self._nome(campos["nome"])
            if not nome:
                raise TunelErro(M("tunel.nome_vazio"))
            self.conn.execute("UPDATE tunel_canais SET nome = ? WHERE id = ?", (nome, canal_id))
        if "pausado" in campos:
            self.conn.execute("UPDATE tunel_canais SET pausado = ? WHERE id = ?", (int(bool(campos["pausado"])), canal_id))
        self.conn.commit()
        return self.dto(self.canal(canal_id))  # type: ignore[arg-type]

    def remover(self, canal_id: int) -> None:
        c = self.canal(canal_id)
        if c is None:
            raise TunelErro(M("tunel.canal_nao_encontrado"), 404)
        if c["origem"] != ORIGEM_MANUAL:
            raise TunelErro(M("tunel.remover_grupo"))
        ids = [r["id"] for r in self._all("SELECT id FROM tunel_mensagens WHERE canal_id = ?", (canal_id,))]
        self.conn.executemany("DELETE FROM tunel_entregas WHERE mensagem_id = ?", [(i,) for i in ids])
        self.conn.execute("DELETE FROM tunel_mensagens WHERE canal_id = ?", (canal_id,))
        self.conn.execute("DELETE FROM tunel_membros WHERE canal_id = ?", (canal_id,))
        self.conn.execute("DELETE FROM tunel_canais WHERE id = ?", (canal_id,))
        self.conn.commit()

    # ---- mensagens -----------------------------------------------------------

    def _resolver_para(self, para: str | None, membros: list[str]) -> str | None:
        """None = todos; senão o tid do membro (aceita id curto/prefixo único de >= 4)."""
        alvo = str(para or "").strip()
        if not alvo or alvo.lower() in (TODOS, "all", "*"):
            return None
        if alvo in membros:
            return alvo
        if eh_bot(alvo):
            achados = [t for t in membros if t.lower() == alvo.lower()]
            if len(achados) == 1:
                return achados[0]
        if len(alvo) >= 4:
            achados = [t for t in membros if t.startswith(alvo)]
            if len(achados) == 1:
                return achados[0]
        raise TunelErro(M("tunel.destino_fora", para=alvo))

    def _escolher_canal(self, de: str, canal_id: int | None, para: str | None) -> dict[str, Any]:
        if canal_id is not None:
            c = self.canal(int(canal_id))
            if c is None:
                raise TunelErro(M("tunel.canal_nao_encontrado"), 404)
            return c
        if de == VOCE:
            raise TunelErro(M("tunel.canal_obrigatorio"))
        canais = self.canais_da_aba(de)
        if not canais:
            raise TunelErro(M("tunel.sem_canal"), 403)
        alvo = str(para or "").strip()
        if alvo and alvo.lower() not in (TODOS, "all", "*"):
            com_destino = []
            for c in canais:
                if c["origem"] == ORIGEM_OPENBOT and not eh_bot(de) and not eh_bot(alvo):
                    continue  # o canal do bot não liga uma aba a outra
                try:
                    self._resolver_para(alvo, self.membros(c))
                    com_destino.append(c)
                except TunelErro:
                    continue
            if com_destino:
                return com_destino[0]  # o do grupo vem primeiro
            raise TunelErro(M("tunel.destino_fora", para=alvo))
        # sem destino ("todos"): o canal de um bot não conta (ele só recebe o que é endereçado a ele)
        if len(canais) > 1 and not eh_bot(de):
            sem_bot = [c for c in canais if c["origem"] != ORIGEM_OPENBOT]
            if sem_bot:
                canais = sem_bot
        if len(canais) > 1:
            raise TunelErro(M("tunel.varios_canais", canais=", ".join(f"{c['id']} ({c['nome']})" for c in canais)))
        return canais[0]

    def _contar_desde(self, sql: str, args: tuple) -> int:
        return int(self.conn.execute(sql, args).fetchone()[0])

    def _saltos(self, de: str, canal_id: int, agora_s: float) -> int:
        """1 + saltos da última mensagem que `de` recebeu no canal (recente); 0 se nenhuma."""
        corte = _iso(agora_s - JANELA_SALTOS_S)
        row = self._one(
            "SELECT m.saltos, m.de_tid FROM tunel_entregas e JOIN tunel_mensagens m ON m.id = e.mensagem_id "
            "WHERE e.tid = ? AND m.canal_id = ? AND m.criada_em >= ? ORDER BY m.id DESC LIMIT 1",
            (de, canal_id, corte),
        )
        if row is None:
            return 0
        return int(row["saltos"] or 0) + 1

    def enviar(self, de: str, texto: str, para: str | None = None, canal_id: int | None = None,
               agora_s: float | None = None) -> dict[str, Any]:
        agora_s = time.time() if agora_s is None else agora_s
        texto = str(texto or "").strip()
        if not texto:
            raise TunelErro(M("tunel.texto_vazio"))
        if len(texto.encode("utf-8")) > MAX_BYTES:
            raise TunelErro(M("tunel.texto_grande", kb=MAX_BYTES // 1024), 413)
        agente = de != VOCE
        if agente and not self.participante_vivo(de):
            raise TunelErro(M("tunel.aba_desconhecida", tid=de), 404)
        c = self._escolher_canal(de, canal_id, para)
        membros = self.membros(c)
        if agente and de not in membros:
            raise TunelErro(M("tunel.nao_membro"), 403)
        para_tid = self._resolver_para(para, membros)
        if c["origem"] == ORIGEM_OPENBOT and para_tid is None:
            # no canal de um bot não existe "todos": a aba fala com o bot; o bot (ou você) escolhe uma aba
            if agente and not eh_bot(de):
                para_tid = c["par"]
            else:
                raise TunelErro(M("tunel.bot_escolha_aba"))
        if c["origem"] == ORIGEM_OPENBOT and agente and not eh_bot(de) and para_tid != c["par"]:
            raise TunelErro(M("tunel.destino_fora", para=para or ""))
        if para_tid == de:
            raise TunelErro(M("tunel.para_si"))
        # "todos" nunca inclui bots: eles só recebem o que for endereçado a eles
        destinos = [para_tid] if para_tid else [t for t in membros if t != de and not eh_bot(t)]
        if not destinos:
            raise TunelErro(M("tunel.sem_destino"))
        saltos = 0
        if agente:
            if c["pausado"]:
                raise TunelErro(M("tunel.pausado"), 423)
            corte = _iso(agora_s - 60)
            n_canal = self._contar_desde(
                "SELECT COUNT(*) FROM tunel_mensagens WHERE canal_id = ? AND de_tid != ? AND criada_em >= ?",
                (c["id"], VOCE, corte),
            )
            if n_canal >= LIMITE_CANAL_MIN:
                raise TunelErro(M("tunel.limite_canal", n=LIMITE_CANAL_MIN), 429)
            n_par = self._contar_desde(
                "SELECT COUNT(*) FROM tunel_mensagens WHERE canal_id = ? AND de_tid = ? AND para_tid IS ? "
                "AND criada_em >= ?",
                (c["id"], de, para_tid, corte),
            )
            if n_par >= LIMITE_PAR_MIN:
                raise TunelErro(M("tunel.limite_par", n=LIMITE_PAR_MIN), 429)
            saltos = self._saltos(de, c["id"], agora_s)
            if saltos > MAX_SALTOS:
                raise TunelErro(M("tunel.limite_saltos", n=MAX_SALTOS), 429)
        cur = self.conn.execute(
            "INSERT INTO tunel_mensagens (canal_id, de_tid, para_tid, texto, criada_em, saltos) VALUES (?, ?, ?, ?, ?, ?)",
            (c["id"], de, para_tid, texto, _iso(agora_s), saltos),
        )
        mid = cur.lastrowid
        self.conn.executemany(
            "INSERT INTO tunel_entregas (mensagem_id, tid) VALUES (?, ?)", [(mid, t) for t in destinos]
        )
        self.conn.commit()
        return self.mensagem(mid)  # type: ignore[return-value]

    def mensagem(self, mid: int) -> dict[str, Any] | None:
        m = self._one("SELECT * FROM tunel_mensagens WHERE id = ?", (mid,))
        if m is None:
            return None
        m["destinos"] = self._all(
            "SELECT tid, entregue_em, lida_em FROM tunel_entregas WHERE mensagem_id = ? ORDER BY rowid", (mid,)
        )
        m["estado"] = "lida" if m["lida_em"] else ("entregue" if m["entregue_em"] else "pendente")
        return m

    def mensagens_do_canal(self, canal_id: int, limite: int = MAX_MENSAGENS_CANAL) -> list[dict[str, Any]]:
        if self.canal(canal_id) is None:
            raise TunelErro(M("tunel.canal_nao_encontrado"), 404)
        ids = [r["id"] for r in self._all(
            "SELECT id FROM tunel_mensagens WHERE canal_id = ? ORDER BY id DESC LIMIT ?", (canal_id, int(limite))
        )]
        return [self.mensagem(i) for i in reversed(ids)]  # type: ignore[misc]

    def pendentes(self, tid: str) -> int:
        """Mensagens não lidas (nem entregues à força) da aba: uma consulta indexada."""
        return int(self.conn.execute(
            "SELECT COUNT(*) FROM tunel_entregas WHERE tid = ? AND lida_em IS NULL AND entregue_em IS NULL", (tid,)
        ).fetchone()[0])

    def nao_lidas(self, tid: str) -> list[dict[str, Any]]:
        return self._all(
            "SELECT m.id, m.canal_id, m.de_tid, m.para_tid, m.texto, m.criada_em, m.saltos "
            "FROM tunel_entregas e JOIN tunel_mensagens m ON m.id = e.mensagem_id "
            "WHERE e.tid = ? AND e.lida_em IS NULL AND e.entregue_em IS NULL ORDER BY m.id",
            (tid,),
        )

    def _fechar_mensagens(self, ids: list[int], agora_iso: str) -> None:
        """entregue_em/lida_em da mensagem quando todos os destinatários chegaram lá."""
        for mid in set(ids):
            self.conn.execute(
                "UPDATE tunel_mensagens SET entregue_em = COALESCE(entregue_em, ?) WHERE id = ? AND NOT EXISTS "
                "(SELECT 1 FROM tunel_entregas WHERE mensagem_id = ? AND entregue_em IS NULL AND lida_em IS NULL)",
                (agora_iso, mid, mid),
            )
            self.conn.execute(
                "UPDATE tunel_mensagens SET lida_em = COALESCE(lida_em, ?) WHERE id = ? AND NOT EXISTS "
                "(SELECT 1 FROM tunel_entregas WHERE mensagem_id = ? AND lida_em IS NULL)",
                (agora_iso, mid, mid),
            )

    def ler(self, tid: str) -> list[dict[str, Any]]:
        """As não lidas da aba, marcadas como lidas (mensagens())."""
        linhas = self.nao_lidas(tid)
        if linhas:
            agora_iso = _iso(time.time())
            ids = [m["id"] for m in linhas]
            self.conn.executemany(
                "UPDATE tunel_entregas SET lida_em = ? WHERE mensagem_id = ? AND tid = ?",
                [(agora_iso, i, tid) for i in ids],
            )
            self._fechar_mensagens(ids, agora_iso)
            self.conn.commit()
        return linhas

    def destinos_pendentes(self, mid: int, tid: str | None = None) -> list[str]:
        sql = "SELECT tid FROM tunel_entregas WHERE mensagem_id = ? AND lida_em IS NULL AND entregue_em IS NULL"
        args: tuple = (mid,)
        if tid:
            sql += " AND tid = ?"
            args = (mid, tid)
        return [r["tid"] for r in self._all(sql + " ORDER BY rowid", args)]

    def marcar_entregue(self, mid: int, tid: str) -> bool:
        """Entrega forçada (digitada no terminal): conta como entregue e lida para aquela aba.

        É também a reserva atômica da entrega: só marca se ainda está pendente (nem lida nem entregue) e
        devolve se ganhou. Quem digita chama ANTES de digitar e só digita com True — a entrega automática,
        o "Entregar agora" e a leitura pelo MCP nunca entregam a mesma mensagem duas vezes."""
        agora_iso = _iso(time.time())
        n = self.conn.execute(
            "UPDATE tunel_entregas SET entregue_em = ?, lida_em = ? "
            "WHERE mensagem_id = ? AND tid = ? AND lida_em IS NULL AND entregue_em IS NULL",
            (agora_iso, agora_iso, mid, tid),
        ).rowcount
        if n:
            self._fechar_mensagens([mid], agora_iso)
        self.conn.commit()
        return n == 1

    def resumo_da_aba(self, tid: str) -> dict[str, Any]:
        """Campos do resumo do terminal: tunel_pendentes e tunel_canais (leve: roda a cada poll)."""
        canais = []
        for c in self.canais_da_aba(tid):
            membros = self.membros(c)
            if c["origem"] == ORIGEM_MANUAL and not membros:
                continue
            canais.append({"id": c["id"], "nome": c["nome"], "n_membros": len(membros),
                           "origem": c["origem"], "pausado": bool(c["pausado"]), **cor_dto(c["cor"])})
        return {"tunel_pendentes": self.pendentes(tid), "tunel_canais": canais}

    def remetentes(self, linhas: list[dict[str, Any]]) -> list[str]:
        return list(dict.fromkeys(m["de_tid"] for m in linhas))


def resumo_texto(texto: str, n: int = TAM_RESUMO) -> str:
    t = linha_terminal(texto)
    return t if len(t) <= n else t[: n - 1] + "…"


__all__ = [
    "CORES_TUNEL", "LIMITE_CANAL_MIN", "LIMITE_PAR_MIN", "MAX_BLOQUEIOS_STOP", "MAX_BYTES", "MAX_SALTOS",
    "ORIGEM_GRUPO", "ORIGEM_MANUAL", "ORIGEM_OPENBOT", "PREFIXO_BOT", "TODOS", "VOCE", "Tunel", "TunelErro", "cor_dto",
    "eh_bot", "id_curto",
    "linha_terminal", "resumo_texto",
]
