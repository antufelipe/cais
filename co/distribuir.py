"""Distribuir tarefas: cada linha de uma lista vira um pedido para a aba que a pessoa escolheu (static/distribuir.js).

A entrega é a da fila (co/fila.py): espera o turno, não escreve por cima de pergunta, menu ou rascunho, e confirma pelo
hook. Aqui fica o que é próprio da lista:

- na hora do envio o servidor confere de novo o Projeto, a aba e a conversa. O destino é a conversa (`session_id`), nunca
  o título; a mensagem fica `presa` a ela, e se a aba mudar de conversa enquanto espera a linha volta para "sem destino";
- cada linha tem uma `chave`: repetir com ela nunca entrega duas vezes;
- a tabela `distribuicoes` lembra qual mensagem vale para cada item de cada lista (conversa + lista + posição). Um item que
  já foi, ou ainda vai, não vai de novo com outra chave: recarregar a janela, abrir outra ou reiniciar o Cais não muda isso.
  Só o "Começar de novo" da pessoa (`recomecar`) esquece. O texto não é guardado ali, só um resumo SHA-256 da lista;
- o resultado é por linha: fila | enviando | entregue | falhou | conferir | sem_destino | desconhecida. `falhou` é só o que
  com certeza não saiu; o que não dá para saber é `conferir`, e quem decide é a pessoa.

Só a janela do Cais chega aqui: estas rotas não estão entre as que as chaves de aba e de membro abrem (co/chaves.py).
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Callable

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import estado, ferramental
from . import fila as fila_mod

MAX_LINHAS = 50


class ListaIn(BaseModel):
    """A lista como está na mensagem (até MAX_LINHAS itens), sem o que a pessoa mudou nas linhas: é o que se reconhece depois."""
    origem: str = Field(min_length=1, max_length=200)  # a conversa em que a lista está
    itens: list[str] = Field(min_length=1, max_length=MAX_LINHAS)


class LinhaIn(BaseModel):
    chave: str = Field(pattern=fila_mod.RE_CHAVE)
    n: int = Field(ge=0, lt=MAX_LINHAS)  # posição do item na lista
    tid: str
    session_id: str
    texto: str


class DistribuirIn(ListaIn):
    hub_id: int
    linhas: list[LinhaIn] = Field(min_length=1, max_length=MAX_LINHAS)


class ChavesIn(BaseModel):
    chaves: list[str] = Field(max_length=200)


class AndamentoIn(BaseModel):
    origem: str = Field(min_length=1, max_length=200)
    listas: list[list[str]] = Field(max_length=100)


class InserirIn(ListaIn):
    hub_id: int
    chave: str = Field(pattern=fila_mod.RE_CHAVE)
    n: int = Field(ge=0, lt=MAX_LINHAS)
    tid: str
    texto: str


def resumo_da_lista(origem: str, itens: list[str]) -> str:
    return hashlib.sha256(json.dumps([origem, itens[:MAX_LINHAS]]).encode("ascii")).hexdigest()


def _r(situacao: str, motivo: str | None = None) -> dict[str, Any]:
    return {"situacao": situacao, "motivo": motivo}


def situacao_da(m: dict[str, Any] | None) -> dict[str, Any]:
    """A mensagem da fila (ou o fim dela) nas palavras da linha."""
    if m is None:
        return _r("desconhecida")
    s, motivo = m["situacao"], m.get("motivo")
    if s == "espera":
        return _r("fila", motivo)
    if s == "retida":
        return _r("conferir", motivo) if motivo == fila_mod.SEM_CONFIRMACAO else _r("sem_destino", motivo)
    if s == fila_mod.INCERTA:
        return _r("conferir", fila_mod.SEM_CONFIRMACAO)
    return _r("sem_destino", s) if s == fila_mod.REMOVIDA else _r(s)  # enviando | entregue | inserida


def registrar(app: Any, st: Callable[[], Any], g: Any, fila: fila_mod.Fila) -> None:

    fila._exec("DELETE FROM distribuicoes WHERE criada_em < ?", (estado.iso(time.time() - fila_mod.DIAS_GUARDA * 86400),))

    def situacao_de(chave: str) -> dict[str, Any]:
        """Como `situacao_da`, e sabendo se a aba ainda existe: depois de reiniciar o Cais, a mensagem espera por uma aba que
        só volta se a pessoa a reabrir. A que já tinha ido para o terminal pode ter chegado."""
        m = fila.por_chave(chave)
        if m is not None and m["situacao"] in ("espera", "enviando") and app.state.terminais.obter(m["tid"]) is None:
            return _r("conferir", fila_mod.SEM_CONFIRMACAO) if m["situacao"] == "enviando" else _r("sem_destino", fila_mod.REABERTA)
        return situacao_da(m)

    def como_esta(reg: dict[str, Any]) -> dict[str, Any]:
        """A linha guardada. Sem notícia da mensagem dela, pode ter ido: nunca vira "pode mandar"."""
        s = situacao_de(reg["chave"])
        if s["situacao"] == "desconhecida":
            s = _r("conferir", "sem_registro")
        tid = (fila.por_chave(reg["chave"]) or reg)["tid"]
        if app.state.terminais.obter(tid) is None:  # a conversa foi reaberta noutra aba
            tid = next((x.tid for x in app.state.terminais.listar() if not x.encerrado and x.lancamento.session_id == reg["session_id"]), tid)
        return {**s, "chave": reg["chave"], "tid": tid, "session_id": reg["session_id"]}

    def ja_foi(lista: str, n: int) -> dict[str, Any] | None:
        """O item já foi, ou ainda vai: como está. None = pode ir (nunca foi, ou perdeu o destino). Chamar com a trava."""
        reg = st()._one("SELECT * FROM distribuicoes WHERE lista = ? AND n = ?", (lista, n))
        s = como_esta(dict(reg)) if reg else None
        return s if s and s["situacao"] != "sem_destino" else None

    def assumir(lista: str, x: LinhaIn | InserirIn, sid: str | None, situacao: str | None = None) -> None:
        """Esta chave passa a valer para o item; a mensagem antiga, que ficou sem destino, sai da fila. Antes de escrever:
        se o app cair no meio, sobra "confira a aba", e não uma segunda entrega."""
        largar(lista, x.n)
        fila._exec("INSERT OR REPLACE INTO distribuicoes (lista, n, chave, tid, session_id, situacao, criada_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (lista, x.n, x.chave, x.tid, sid, situacao, estado.iso(time.time())))

    def largar(lista: str, n: int) -> None:
        for reg in st()._all("SELECT chave FROM distribuicoes WHERE lista = ? AND n = ?", (lista, n)):
            m = fila.por_chave(reg["chave"])
            if m is not None and m["situacao"] in ("retida", "espera") and situacao_de(reg["chave"])["situacao"] == "sem_destino":
                fila.tirar(m["tid"], m["id"])
        fila._exec("DELETE FROM distribuicoes WHERE lista = ? AND n = ?", (lista, n))

    def uma(hub_id: int, lista: str, x: LinhaIn) -> dict[str, Any]:
        if fila.por_chave(x.chave) is not None:
            return situacao_de(x.chave)
        antes = ja_foi(lista, x.n)
        if antes is not None:
            return {**antes, "vale": antes["chave"]}  # de outra janela, ou de antes de recarregar: mandar entregaria duas vezes
        texto = fila_mod.limpar(x.texto)
        if not texto.strip():
            return _r("falhou", "vazia")
        if fila_mod.eh_comando(texto):  # "/clear", "!rm": o agente executaria em vez de ler
            return _r("falhou", "comando")
        term = app.state.terminais.obter(x.tid)
        if term is None or term.encerrado:
            return _r("sem_destino", "fechada")
        r = g.resumo_terminal(term)  # relê a conversa da aba
        if term.hub_id != hub_id:
            return _r("sem_destino", "outro_projeto")
        if not x.session_id or term.lancamento.session_id != x.session_id:
            return _r("sem_destino", "outra_conversa")
        if term.lancamento.modo == "shell" or g.perfil_do_terminal(term).caps.hooks != "completo":
            return _r("falhou", "agente")
        if not r.get("claude_ativo"):
            return _r("falhou", "parada")
        assumir(lista, x, x.session_id)
        try:
            fila.por(x.tid, texto, chave=x.chave, presa_a=x.session_id)
        except HTTPException as exc:
            largar(lista, x.n)
            return _r("falhou", {409: "cheia", 413: "grande"}.get(exc.status_code, "erro"))
        return situacao_de(x.chave)

    @app.post("/api/distribuir")
    def distribuir(body: DistribuirIn) -> dict[str, Any]:
        with fila._trava:  # duas vezes o mesmo pedido ao mesmo tempo: o segundo já encontra as chaves do primeiro
            lista = resumo_da_lista(body.origem, body.itens)
            return {"linhas": [{**uma(body.hub_id, lista, x), "chave": x.chave} for x in body.linhas]}

    @app.post("/api/distribuir/andamento")
    def andamento(body: AndamentoIn) -> dict[str, Any]:
        """O que já saiu de cada lista da mensagem, para a janela que acabou de abrir. `i`: a lista usada por último."""
        with fila._trava:
            regs = [[dict(r) for r in st()._all("SELECT rowid AS ordem, * FROM distribuicoes WHERE lista = ? ORDER BY n",
                                                (resumo_da_lista(body.origem, itens),))] for itens in body.listas]
            com = [i for i, x in enumerate(regs) if x]
            return {"i": max(com, key=lambda i: max(r["ordem"] for r in regs[i])) if com else None,
                    "listas": [[{"n": r["n"], **como_esta(r)} for r in x] for x in regs]}

    @app.post("/api/distribuir/recomecar")
    def recomecar(body: ListaIn) -> dict[str, bool]:
        """A pessoa decidiu distribuir a lista de novo. Com linha a caminho, não: ela iria duas vezes."""
        with fila._trava:
            lista = resumo_da_lista(body.origem, body.itens)
            regs = [dict(r) for r in st()._all("SELECT * FROM distribuicoes WHERE lista = ?", (lista,))]
            if any(como_esta(r)["situacao"] in ("fila", "enviando") for r in regs):
                return {"ok": False}
            for r in regs:
                largar(lista, r["n"])
            return {"ok": True}

    @app.post("/api/distribuir/situacao")
    def situacao(body: ChavesIn) -> dict[str, Any]:
        return {"linhas": [{"chave": c, **situacao_de(c)} for c in body.chaves]}

    @app.delete("/api/distribuir/{chave}")
    def cancelar(chave: str) -> dict[str, Any]:
        """Tira da fila o que ainda não foi para o terminal. Devolve como a linha ficou."""
        with fila._trava:
            m = fila.por_chave(chave)
            if m is not None and m["situacao"] == "espera":
                fila.tirar(m["tid"], m["id"])
            return {"chave": chave, **situacao_de(chave)}

    @app.post("/api/distribuir/inserir")
    def inserir(body: InserirIn) -> dict[str, Any]:
        """Agente que não confirma a entrega: o texto vai para a caixa dele, sem Enter. Quem envia é a pessoa, lá."""
        nao = lambda motivo: {"ok": False, "motivo": motivo}  # noqa: E731
        texto = fila_mod.limpar(body.texto)
        if not texto.strip():
            return nao("vazia")
        if len(texto) > fila_mod.TEXTO_MAX:
            return nao("grande")
        term = app.state.terminais.obter(body.tid)
        if term is None or term.encerrado:
            return nao("fechada")
        if term.hub_id != body.hub_id:
            return nao("outro_projeto")
        if term.lancamento.modo == "shell" or not g.perfil_do_terminal(term).caps.colar_sem_enviar:
            return nao("agente")
        with app.state.tunel_trava:
            r = g.resumo_terminal(term)
            if not r.get("claude_ativo"):
                return nao("parada")
            if r.get("estado") == "aguardando_permissao" or ferramental.dialogo_na_tela(term):
                return nao("menu")
            if r.get("estado") == "trabalhando":
                return nao("ocupada")
            # aba nova: nenhum sinal do agente ainda. Só vale se ele já pediu a colagem entre marcas; sem ela, a quebra de linha enviaria
            if ferramental.sem_sinal(st(), term) and "\x1b[?2004h" not in term.cauda_buffer(60000):
                return nao("abrindo")
            if (getattr(term, "rascunho", None) or (0, False))[0] != 0:
                return nao("rascunho")
            if time.time() - float(getattr(term, "ultima_digitacao", 0) or 0) < fila_mod.SEM_DIGITAR_S:
                return nao("digitando")
            with fila._trava:
                lista = resumo_da_lista(body.origem, body.itens)
                if ja_foi(lista, body.n) is not None:
                    return nao("ja_foi")
                assumir(lista, body, term.lancamento.session_id, "inserida")
            term.escrever(fila_mod.colagem(texto))
            term.rascunho = (len(texto), False)  # a fila e o túnel não escrevem por cima
        return {"ok": True, "motivo": None}
