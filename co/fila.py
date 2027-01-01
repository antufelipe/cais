"""Fila de mensagens por aba: o que o usuário mandou com o agente ocupado espera aqui e é entregue pelo servidor.

Até a 2.1 a fila era um array no JavaScript da janela e só tentava soltar quando a aba mudava de estado. Um turno
que terminava em menos de 2,5 s, um "/comando" na frente, um menu na tela na hora errada ou o WebSocket caindo
deixavam a mensagem presa para sempre (ou sumida). Aqui:

- a mensagem mora no centro.db: recarregar a janela, destacar a aba ou fechar o app não a perde;
- quem decide é o servidor, que reconfere enquanto houver algo na fila, e não um evento que pode não vir;
- a entrega é confirmada pelo hook (UserPromptSubmit). Sem confirmação, um Enter a mais; ainda sem, a mensagem fica
  "retida", à vista, com o motivo. Nada some calado;
- quem envia pode dar uma `chave`: repetir o pedido com ela não põe outra mensagem, e `por_chave` conta o que houve com
  a primeira mesmo depois de ela sair da fila (o envio para várias abas e a distribuição de tarefas usam isto);
- a mensagem `presa` vale só para a conversa em que foi posta: a aba mudou de conversa, ela fica retida;
- o motivo da espera é público (`motivo`): o front escreve "esperando o turno acabar", "limite até 14:50"…

Situações: espera → enviando → (entregue: a linha some) | retida. Uma por vez, na ordem, por aba. Quem está em limite de
uso não recebe nada até ele voltar: antes, a fila inteira era queimada contra o erro, uma mensagem por falha.

Só vale para agentes com hooks completos (Claude Code), como a fila antiga: sem hook não há como saber que o turno acabou.
"""

from __future__ import annotations

import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import estado, ferramental
from .i18n import M

TEXTO_MAX = 100_000
MAX_POR_ABA = 50
PREVIA = 400              # o que vai no resumo da aba (GET /api/terminais); o texto inteiro só em GET …/fila
INTERVALO_S = 0.4
ESTAVEL_S = 0.8           # livre há este tempo antes de escrever: o Stop chega com o TUI ainda fechando o turno
SEM_DIGITAR_S = 2.5
REENTER_S = 5.0           # sem confirmação: um Enter a mais (o TUI engoliu o primeiro junto da colagem)
CONFIRMAR_S = 20.0        # ainda sem confirmação: retida
COMANDO_S = 2.0           # /comando, !bash e #memória não abrem turno: contam como entregues depois disto
DIAS_GUARDA = 30
MAX_FINS = 1000           # quantas mensagens com chave ainda se sabe como acabaram (em memória)
MAX_TIRADAS = 20          # as últimas que o usuário tirou, inteiras: o "Desfazer" do aviso traz de volta (em memória)
RE_CHAVE = r"^[A-Za-z0-9-]{8,64}$"
RE_CHAVE_RESPOSTA = re.compile(r"as-[0-9]{1,12}-[0-9a-f]{16}-[0-9a-f]{8}")  # a resposta de um cartão: cartão, pergunta e envio
# diálogo na tela: cauda curta (a do ferramental é longa e "erra para o lado seguro", o que aqui prenderia a fila)
CAUDA_DIALOGO = 900

_CONTROLE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")

# motivos (o front traduz: filaMotivo_<motivo>)
OCUPADA, PERMISSAO, LIMITE, ERRO, ABRINDO = "ocupada", "permissao", "limite", "erro", "abrindo"
MENU, RASCUNHO, DIGITANDO, PARADA = "menu", "rascunho", "digitando", "parada"
REABERTA, SEM_CONFIRMACAO = "reaberta", "sem_confirmacao"
OUTRA_CONVERSA = "outra_conversa"
# como acabou uma mensagem com chave que já não está na tabela
ENTREGUE, INCERTA, REMOVIDA = "entregue", "incerta", "removida"


class FilaIn(BaseModel):
    texto: str
    chave: str | None = Field(None, pattern=RE_CHAVE)


def limpar(texto: str) -> str:
    """Texto seguro para colar no TUI: quebras de linha ficam, controles (inclusive o fim da colagem) saem."""
    return _CONTROLE.sub(" ", str(texto or "").replace("\r\n", "\n").replace("\r", "\n")).strip("\n")


def colagem(texto: str) -> str:
    """Bracketed paste, com \\r nas quebras como o xterm faz: o que está dentro não envia."""
    return "\x1b[200~" + texto.replace("\n", "\r") + "\x1b[201~"


def pergunta_da_chave(chave: str | None) -> str | None:
    """O começo da chave que diz o cartão e a pergunta. None: não é a resposta de um cartão."""
    return chave.rpartition("-")[0] if chave and RE_CHAVE_RESPOSTA.fullmatch(chave) else None


def eh_comando(texto: str) -> bool:
    return texto.lstrip()[:1] in ("/", "!", "#")


class Fila:
    """Guarda e entrega. `g` são os mesmos ganchos do ferramental (co/server.py)."""

    def __init__(self, app: Any, st: Callable[[], Any], g: Any, publicar: Callable[[str], None]) -> None:
        self.app, self.st, self.g, self.publicar = app, st, g, publicar
        self.livre_desde: dict[str, float] = {}
        self.envios: dict[int, dict[str, Any]] = {}  # id → {marca, em, reenter}: só da mensagem "enviando"
        self.fins: OrderedDict[str, dict[str, Any]] = OrderedDict()  # chave → {situacao, tid}
        self.tiradas: OrderedDict[int, dict[str, Any]] = OrderedDict()  # id → {linha: como estava, de_lista: veio do Distribuir}
        self.ao_chegar: Callable[[dict[str, Any], bool], None] | None = None  # a mensagem com chave saiu para o agente; ele confirmou? (co/torre.py)
        self._trava = threading.RLock()
        self._acordar = threading.Event()
        self._parar = threading.Event()
        self._thread: threading.Thread | None = None

    # ---- guarda ------------------------------------------------------------------------------------
    def _rows(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        return self.st()._all(sql, args)

    def _exec(self, sql: str, args: tuple = ()) -> int:
        conn = self.st().conn
        n = conn.execute(sql, args).rowcount
        conn.commit()
        return n

    def da_aba(self, tid: str) -> list[dict[str, Any]]:
        return self._rows("SELECT id, texto, criada_em, situacao, motivo, de, validade FROM fila_mensagens WHERE tid = ? ORDER BY id", (tid,))

    def resumo(self, tid: str) -> list[dict[str, Any]]:
        """`assunto`: o cartão que esta mensagem responde (None = não é resposta de cartão)."""
        chaves = {m["id"]: pergunta_da_chave(m["chave"]) for m in self._rows("SELECT id, chave FROM fila_mensagens WHERE tid = ? AND chave IS NOT NULL", (tid,))}
        return [{**m, "texto": m["texto"][:PREVIA], "cortada": len(m["texto"]) > PREVIA,
                 "assunto": int(p.split("-")[1]) if (p := chaves.get(m["id"])) else None} for m in self.da_aba(tid)]

    def _ja_respondida(self, chave: str | None) -> bool:
        """A mesma pergunta já tem uma resposta na fila de uma aba aberta. Chamar com a trava."""
        pergunta = pergunta_da_chave(chave)
        if pergunta is None:
            return False
        vivas = {x.tid for x in self.app.state.terminais.listar() if not x.encerrado}
        return any(m["tid"] in vivas for m in self._rows("SELECT tid FROM fila_mensagens WHERE substr(chave, 1, ?) = ?", (len(pergunta) + 1, pergunta + "-")))

    def por_chave(self, chave: str | None) -> dict[str, Any] | None:
        """O que houve com a mensagem desta chave: a linha dela, ou como acabou. None = nunca chegou (ou é antiga demais)."""
        if not chave:
            return None
        with self._trava:
            m = self.st()._one("SELECT id, tid, situacao, motivo FROM fila_mensagens WHERE chave = ?", (chave,))
            if m is None:
                m = self.fins.get(chave) or self.st()._one("SELECT 0 AS id, tid, situacao, NULL AS motivo FROM distribuicoes "
                                                           "WHERE chave = ? AND situacao IS NOT NULL", (chave,))
            return dict(m) if m else None

    def _fim(self, m: dict[str, Any], situacao: str) -> None:
        """Chamar com a trava, junto do DELETE: entregue e tirada pelo usuário somem da tabela do mesmo jeito."""
        if m.get("chave"):
            self.fins[m["chave"]] = {"id": m["id"], "tid": m["tid"], "situacao": situacao, "motivo": None}
            self._exec("UPDATE distribuicoes SET situacao = ? WHERE chave = ?", (situacao, m["chave"]))  # sobrevive ao fim do app
            while len(self.fins) > MAX_FINS:
                self.fins.popitem(last=False)

    @staticmethod
    def _mudou_de_conversa(term: Any, m: dict[str, Any]) -> bool:
        """Chamar depois de `bloqueio`, que relê a conversa da aba."""
        return bool(m.get("presa")) and m.get("session_id") != term.lancamento.session_id

    def por(self, tid: str, texto: str, de: str | None = None, validade_s: float | None = None,
            chave: str | None = None, presa_a: str | None = None) -> dict[str, Any]:
        """`de`: o par ob:<Nome> de um bot (None = o usuário). `validade_s`: passou disto sem sair, some: o pedido de um
        bot é sobre a aba de agora, e não vale solto horas depois. `chave`: ver o começo do arquivo.
        `presa_a`: a conversa que quem chama já conferiu. A aba pode mudar de conversa até aqui: vale esta, e não a de agora."""
        limpo = limpar(texto)
        if not limpo.strip():
            raise HTTPException(400, M("fila.vazia"))
        if len(limpo) > TEXTO_MAX:
            raise HTTPException(413, M("fila.grande", n=TEXTO_MAX))
        with self._trava:
            ja = self.por_chave(chave)
            if ja is not None:
                return {"id": ja["id"], "na_frente": 0, "repetida": True}
            term = self._term(tid)
            if self._ja_respondida(chave):  # uma pergunta, uma resposta na fila: para mudar, Editar ou Tirar
                raise HTTPException(409, M("assunto.ja_na_fila"))
            if len(self.da_aba(tid)) >= MAX_POR_ABA:
                raise HTTPException(409, M("fila.cheia", n=MAX_POR_ABA))
            conn = self.st().conn
            cur = conn.execute(
                "INSERT INTO fila_mensagens (tid, session_id, texto, criada_em, motivo, de, validade, chave, presa) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, presa_a or term.lancamento.session_id, limpo, estado.iso(time.time()), self.bloqueio(term), de,
                 estado.iso(time.time() + validade_s) if validade_s else None, chave, int(bool(presa_a))))
            conn.commit()
            mid = int(cur.lastrowid)
        self.publicar(tid)
        self.acordar()
        return {"id": mid, "na_frente": len(self.da_aba(tid)) - 1}

    def editar(self, tid: str, mid: int, texto: str) -> None:
        limpo = limpar(texto)
        if not limpo.strip():
            raise HTTPException(400, M("fila.vazia"))
        with self._trava:  # "enviando" já foi para o terminal: mudar aqui não mudaria nada lá
            if not self._exec("UPDATE fila_mensagens SET texto = ? WHERE id = ? AND tid = ? AND situacao != 'enviando'", (limpo, mid, tid)):
                raise HTTPException(404, M("fila.nao_encontrada"))
        self.publicar(tid)

    def tirar_do_bot(self, mid: int, de: str) -> str:
        """O bot cancela uma mensagem que ele mesmo pôs e que ainda não foi para o terminal."""
        m = self.st()._one("SELECT tid, situacao FROM fila_mensagens WHERE id = ? AND de = ?", (mid, de))
        if m is None or m["situacao"] == "enviando":
            raise HTTPException(404, M("fila.nao_encontrada"))
        self.tirar(m["tid"], mid)
        return m["tid"]

    def tirar(self, tid: str, mid: int, guardar: bool = False) -> None:
        """`guardar`: foi o usuário, que pode se arrepender (`voltar`)."""
        with self._trava:
            m = self._linha(mid)
            inteira = self.st()._one("SELECT * FROM fila_mensagens WHERE id = ?", (mid,)) if guardar else None
            de_lista = bool(inteira) and self._vale_para_uma_lista(inteira["chave"])
            if m is None or not self._exec("DELETE FROM fila_mensagens WHERE id = ? AND tid = ?", (mid, tid)):
                raise HTTPException(404, M("fila.nao_encontrada"))
            self._fim(m, INCERTA if m["situacao"] == "enviando" or m["motivo"] == SEM_CONFIRMACAO else REMOVIDA)
            self.envios.pop(mid, None)
            if inteira:
                self.tiradas[mid] = {"linha": dict(inteira), "de_lista": de_lista}
                while len(self.tiradas) > MAX_TIRADAS:
                    self.tiradas.popitem(last=False)
        self.publicar(tid)
        self.acordar()  # se era a retida da frente, a próxima pode ir

    def _vale_para_uma_lista(self, chave: str | None) -> bool:
        return bool(chave) and self.st()._one("SELECT 1 AS x FROM distribuicoes WHERE chave = ?", (chave,)) is not None

    def voltar(self, tid: str, mid: int) -> None:
        """Desfaz um `tirar` do usuário: a mesma mensagem, no lugar e na situação em que estava. A que já tinha ido para o
        terminal volta como não confirmada, e não sai sozinha."""
        with self._trava:
            guardada = self.tiradas.get(mid) or {}
            m = guardada.get("linha")
            if m is None or m["tid"] != tid:
                raise HTTPException(404, M("fila.sem_volta"))
            self._term(tid)
            if self._ja_respondida(m["chave"]):
                raise HTTPException(409, M("assunto.ja_na_fila"))
            if guardada["de_lista"] and not self._vale_para_uma_lista(m["chave"]):  # voltar poria a segunda da mesma linha
                raise HTTPException(409, M("fila.linha_reenviada"))
            if m["situacao"] == "enviando":
                m = {**m, "situacao": "retida", "motivo": SEM_CONFIRMACAO}
            self._exec(f"INSERT INTO fila_mensagens ({', '.join(m)}) VALUES ({', '.join('?' * len(m))})", tuple(m.values()))
            if m["chave"]:
                self.fins.pop(m["chave"], None)
                self._exec("UPDATE distribuicoes SET situacao = NULL WHERE chave = ?", (m["chave"],))
            del self.tiradas[mid]
        self.publicar(tid)
        self.acordar()

    def esquecer_aba(self, tid: str) -> None:
        """Aba fechada pelo usuário: as mensagens dele ficam guardadas com a conversa e voltam, retidas, se ela for
        reaberta (`adotar`). A não confirmada continua não confirmada: o agente pode ter recebido. Vão embora as que já saíram, as de bots (têm validade) e as de uma aba sem conversa."""
        with self._trava:
            for m in self._rows("SELECT id, tid, situacao, chave FROM fila_mensagens WHERE tid = ?", (tid,)):
                self.envios.pop(m["id"], None)
                if m["situacao"] == "enviando":
                    self._fim(m, INCERTA)
            self._exec("DELETE FROM fila_mensagens WHERE tid = ? AND (session_id IS NULL OR situacao = 'enviando' OR de IS NOT NULL)", (tid,))
            self._exec("UPDATE fila_mensagens SET situacao = 'retida', motivo = CASE WHEN motivo = ? THEN motivo ELSE ? END WHERE tid = ?",
                       (SEM_CONFIRMACAO, REABERTA, tid))
            self.livre_desde.pop(tid, None)

    def adotar(self, tid: str, session_id: str | None) -> int:
        """A conversa foi reaberta (o app fechou com mensagens na fila): elas voltam na aba nova, retidas até o
        usuário mandar. Ninguém espera que um texto de ontem saia sozinho ao abrir o app. A que já tinha ido para o
        terminal volta como não confirmada: o agente pode ter recebido."""
        if not session_id:
            return 0
        vivas = [x.tid for x in self.app.state.terminais.listar() if x.tid != tid and not x.encerrado]
        marcas = ",".join("?" * len(vivas))
        fora = f" AND tid NOT IN ({marcas})" if vivas else ""
        with self._trava:
            n = self._exec("UPDATE fila_mensagens SET tid = ?, motivo = CASE WHEN situacao = 'enviando' OR motivo = ? THEN ? ELSE ? END, "
                           f"situacao = 'retida' WHERE session_id = ? AND tid != ?{fora}",
                           (tid, SEM_CONFIRMACAO, SEM_CONFIRMACAO, REABERTA, session_id, tid, *vivas))
        if n:
            self.publicar(tid)
        return n

    def soltar(self, tid: str) -> int:
        """As retidas voltam a esperar a vez (o usuário mandou). A presa a outra conversa passa a valer para a de agora."""
        term = self.app.state.terminais.obter(tid)
        with self._trava:
            if term is not None and term.lancamento.session_id:
                self._exec("UPDATE fila_mensagens SET session_id = ? WHERE tid = ? AND situacao = 'retida' AND presa = 1",
                           (term.lancamento.session_id, tid))
            n = self._exec("UPDATE fila_mensagens SET situacao = 'espera', motivo = NULL WHERE tid = ? AND situacao = 'retida'", (tid,))
        self.publicar(tid)
        self.acordar()
        return n

    def _linha(self, mid: int) -> dict[str, Any] | None:
        m = self.st()._one("SELECT id, tid, session_id, texto, situacao, motivo, chave, presa FROM fila_mensagens WHERE id = ?", (mid,))
        return dict(m) if m else None

    # ---- decisão -----------------------------------------------------------------------------------
    def _term(self, tid: str) -> Any:
        term = self.app.state.terminais.obter(tid)
        if term is None or term.encerrado:
            raise HTTPException(404, M("aba.nao_encontrada"))
        if term.lancamento.modo == "shell":
            raise HTTPException(400, M("aba.eh_terminal"))
        return term

    def _dialogo(self, term: Any) -> bool:
        try:
            cauda = ferramental.texto_da_tela(term.cauda_buffer(6000))[-CAUDA_DIALOGO:]
        except Exception:  # noqa: BLE001 — sem ler a tela, não escreve
            return True
        return bool(ferramental.confianca_na_cauda(term, cauda)
                    or (ferramental._RE_OPCAO.search(cauda) and ferramental._RE_RODAPE.search(cauda))
                    or ferramental.pergunta_aberta(term))

    def bloqueio(self, term: Any) -> str | None:
        """Por que não dá para escrever nesta aba agora (None = pode)."""
        r = self.g.resumo_terminal(term)
        if term.encerrado or not r.get("claude_ativo"):
            return PARADA
        est = r.get("estado")
        if est == "aguardando_permissao":
            return MENU if r.get("detalhe_codigo") in estado.DETALHES_ABERTURA else PERMISSAO
        if est == "trabalhando":
            return OCUPADA
        if est == "limite":
            return LIMITE
        if est == "erro" and not r.get("dispensado") and r.get("detalhe_codigo") != estado.DET_LIMITE_VOLTOU:
            return ERRO  # falha de verdade (login, API): mandar a próxima só queimaria mais uma
        if self.st().ultimo_evento_id(term.tid) <= int(getattr(term, "partida_evento_id", 0) or 0):
            return MENU if self._dialogo(term) else ABRINDO  # nenhum hook ainda: a pergunta de confiança é um menu
        if self._dialogo(term):
            return MENU
        if (getattr(term, "rascunho", None) or (0, False))[0] != 0:
            return RASCUNHO
        if time.time() - float(getattr(term, "ultima_digitacao", 0) or 0) < SEM_DIGITAR_S:
            return DIGITANDO
        return None

    # ---- entrega -----------------------------------------------------------------------------------
    def _escrever(self, term: Any, m: dict[str, Any]) -> None:
        """Chamar com app.state.tunel_trava: a entrega do túnel e a do membro usam a mesma."""
        marca = self.st().ultimo_evento_id(term.tid)
        self._exec("UPDATE fila_mensagens SET situacao = 'enviando', motivo = NULL WHERE id = ?", (m["id"],))
        self.envios[m["id"]] = {"marca": marca, "em": time.time(), "reenter": False}
        self.livre_desde.pop(term.tid, None)
        self.g.escrever_no_terminal(term, colagem(m["texto"]), automatico=True)
        term.rascunho = (0, False)
        if not eh_comando(m["texto"]):
            term.otimista = (time.time(), marca)

    def agora(self, tid: str, mid: int) -> None:
        """"Enviar já": sem esperar o turno. Com o agente trabalhando, o próprio Claude põe na fila dele. Só um diálogo
        na tela (o Enter escolheria uma opção) e o agente parado seguram."""
        term = self._term(tid)
        with self.app.state.tunel_trava, self._trava:
            m = self._linha(mid)
            if m is None or m["tid"] != tid or m["situacao"] == "enviando":
                raise HTTPException(404, M("fila.nao_encontrada"))
            motivo = self.bloqueio(term)
            if motivo in (PERMISSAO, MENU, PARADA, ABRINDO):
                raise HTTPException(409, M(f"fila.bloqueio_{motivo}"))
            if self._mudou_de_conversa(term, m):
                raise HTTPException(409, M("fila.bloqueio_outra_conversa"))
            self._escrever(term, m)
        self.publicar(tid)
        self.acordar()

    def _confirmar(self, term: Any, m: dict[str, Any]) -> bool:
        """Mensagem "enviando": True se mudou algo."""
        e = self.envios.get(m["id"])
        if e is None:  # o app reiniciou no meio do envio: não dá para saber
            self._exec("UPDATE fila_mensagens SET situacao = 'retida', motivo = ? WHERE id = ?", (SEM_CONFIRMACAO, m["id"]))
            return True
        passou = time.time() - e["em"]
        ev = self.st().ultimo_evento_do_tipo(term.tid, "UserPromptSubmit", e["marca"])
        confirmado = ev is not None and (ev["payload"] or {}).get("origem") != "task_notification"
        est = None
        if not confirmado and passou >= REENTER_S:
            est = self.g.resumo_terminal(term).get("estado")
        if confirmado or (eh_comando(m["texto"]) and passou >= COMANDO_S) or (
                # turno rodando sem o hook ter dito qual prompt: o Claude recebeu (fila dele, ou hook perdido)
                passou >= CONFIRMAR_S and est == "trabalhando"):
            self._exec("DELETE FROM fila_mensagens WHERE id = ?", (m["id"],))
            self._fim(m, ENTREGUE if confirmado else INCERTA)  # sem o hook, há turno rodando mas não se sabe de qual pedido
            self.envios.pop(m["id"], None)
            if m["chave"] and self.ao_chegar:
                try:
                    self.ao_chegar(m, confirmado)
                except Exception:  # noqa: BLE001 — a mensagem já saiu da fila: a tela tem de saber, com ou sem isto
                    from . import hook
                    hook._log_excecao()
            return True
        digitou = float(getattr(term, "ultima_digitacao", 0) or 0) > e["em"]
        if passou >= CONFIRMAR_S:
            self._exec("UPDATE fila_mensagens SET situacao = 'retida', motivo = ? WHERE id = ?", (SEM_CONFIRMACAO, m["id"]))
            self.envios.pop(m["id"], None)
            return True
        if passou >= REENTER_S and not e["reenter"] and not digitou and est != "aguardando_permissao" and not self._dialogo(term):
            e["reenter"] = True
            term.escrever("\r")
        return False

    def passo(self) -> int:
        """Uma rodada. Em cada aba: as que já foram para o terminal ("Enviar já" pula a ordem) esperam a confirmação; sem
        nenhuma dessas, a primeira. Devolve quantas linhas ainda pedem outra rodada."""
        linhas = self._rows("SELECT id, tid, texto, situacao, motivo, validade FROM fila_mensagens WHERE situacao = 'enviando' OR id IN "
                            "(SELECT MIN(id) FROM fila_mensagens GROUP BY tid HAVING SUM(situacao = 'enviando') = 0) ORDER BY id")
        vivas = 0
        agora = estado.iso(time.time())
        for m in linhas:
            if m["validade"] and m["validade"] < agora and m["situacao"] != "enviando":
                self.tirar(m["tid"], m["id"])
                vivas += 1  # pode haver outra atrás dela
                continue
            term = self.app.state.terminais.obter(m["tid"])
            if term is None or term.encerrado or m["situacao"] == "retida":
                continue
            vivas += 1
            try:
                if self._passo_da_aba(term, m):
                    self.publicar(m["tid"])
            except Exception:  # noqa: BLE001 — uma aba com problema não prende a fila das outras
                from . import hook
                hook._log_excecao()
        return vivas

    def _passo_da_aba(self, term: Any, m: dict[str, Any]) -> bool:
        with self.app.state.tunel_trava, self._trava:
            atual = self._linha(m["id"])
            if atual is None:
                return False  # tirada nesse meio-tempo
            m = atual
            if m["situacao"] == "enviando":
                return self._confirmar(term, m)
            motivo = self.bloqueio(term)
            if self._mudou_de_conversa(term, m):
                self._exec("UPDATE fila_mensagens SET situacao = 'retida', motivo = ? WHERE id = ?", (OUTRA_CONVERSA, m["id"]))
                return True
            if motivo:
                self.livre_desde.pop(m["tid"], None)
                if motivo == m["motivo"]:
                    return False
                self._exec("UPDATE fila_mensagens SET motivo = ? WHERE id = ?", (motivo, m["id"]))
                return True
            desde = self.livre_desde.setdefault(m["tid"], time.monotonic())
            if time.monotonic() - desde < ESTAVEL_S:
                return False
            self._escrever(term, m)
            return True

    # ---- thread ------------------------------------------------------------------------------------
    def acordar(self) -> None:
        if os.environ.get("CO_FILA_AUTO", "1") == "0":
            return  # testes chamam passo()
        with self._trava:
            if self._thread is None or not self._thread.is_alive():
                self._parar.clear()
                self._thread = threading.Thread(target=self._rodar, daemon=True, name="fila-mensagens")
                self._thread.start()
        self._acordar.set()

    def parar(self) -> None:
        self._parar.set()
        self._acordar.set()

    def _rodar(self) -> None:
        """Só gira enquanto há mensagem viva; vazia, dorme até alguém pôr outra."""
        try:
            while not self._parar.is_set():
                self._acordar.clear()
                vivas = self.passo()
                self._acordar.wait(INTERVALO_S if vivas else None)
                if vivas:
                    self._parar.wait(0.05)
        except Exception:  # noqa: BLE001 — banco fechado no encerramento
            pass
        finally:
            try:
                self.st().liberar_thread()
            except Exception:  # noqa: BLE001
                pass


def registrar(app: Any, st: Callable[[], Any], g: Any) -> Fila:
    fila = Fila(app, st, g, lambda tid: app.state.push.publicar("fila", tid))
    app.state.fila = fila
    corte = estado.iso(time.time() - DIAS_GUARDA * 86400)
    st().conn.execute("DELETE FROM fila_mensagens WHERE criada_em < ?", (corte,))
    st().conn.commit()

    @app.get("/api/terminais/{tid}/fila")
    def ver_fila(tid: str) -> list[dict[str, Any]]:
        return fila.da_aba(tid)

    @app.post("/api/terminais/{tid}/fila")
    def por_na_fila(tid: str, body: FilaIn) -> dict[str, Any]:
        return fila.por(tid, body.texto, chave=body.chave)

    @app.post("/api/terminais/{tid}/fila/soltar")
    def soltar_fila(tid: str) -> dict[str, Any]:
        return {"ok": True, "n": fila.soltar(tid)}

    @app.put("/api/terminais/{tid}/fila/{mid}")
    def editar_da_fila(tid: str, mid: int, body: FilaIn) -> dict[str, bool]:
        fila.editar(tid, mid, body.texto)
        return {"ok": True}

    @app.delete("/api/terminais/{tid}/fila/{mid}")
    def tirar_da_fila(tid: str, mid: int) -> dict[str, bool]:
        fila.tirar(tid, mid, guardar=True)
        return {"ok": True}

    @app.post("/api/terminais/{tid}/fila/{mid}/voltar")
    def voltar_para_a_fila(tid: str, mid: int) -> dict[str, bool]:
        fila.voltar(tid, mid)
        return {"ok": True}

    @app.post("/api/terminais/{tid}/fila/{mid}/agora")
    def enviar_da_fila_agora(tid: str, mid: int) -> dict[str, bool]:
        fila.agora(tid, mid)
        return {"ok": True}

    return fila
