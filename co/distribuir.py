"""Distribuir tarefas: cada linha de uma lista vira um pedido para a aba que a pessoa escolheu (static/distribuir.js).

A entrega é a da fila (co/fila.py): espera o turno, não escreve por cima de pergunta, menu ou rascunho, e confirma pelo
hook. Aqui fica o que é próprio da lista:

- na hora do envio o servidor confere de novo o Projeto, a aba e a conversa. O destino é a conversa (`session_id`), nunca
  o título; a mensagem fica `presa` a ela, e se a aba mudar de conversa enquanto espera a linha volta para "sem destino";
- cada linha tem uma `chave`: repetir com ela nunca entrega duas vezes;
- o resultado é por linha: fila | enviando | entregue | falhou | conferir | sem_destino | desconhecida. `falhou` é só o que
  com certeza não saiu; o que não dá para saber é `conferir`, e quem decide é a pessoa.

Só a janela do Cais chega aqui: estas rotas não estão entre as que as chaves de aba e de membro abrem (co/chaves.py).
"""

from __future__ import annotations

import time
from typing import Any, Callable

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import ferramental
from . import fila as fila_mod

MAX_LINHAS = 50


class LinhaIn(BaseModel):
    chave: str = Field(pattern=fila_mod.RE_CHAVE)
    tid: str
    session_id: str
    texto: str
    anterior: str | None = Field(None, pattern=fila_mod.RE_CHAVE)  # a linha trocou de destino: a mensagem antiga sai da fila


class DistribuirIn(BaseModel):
    hub_id: int
    linhas: list[LinhaIn] = Field(min_length=1, max_length=MAX_LINHAS)


class ChavesIn(BaseModel):
    chaves: list[str] = Field(max_length=200)


class InserirIn(BaseModel):
    hub_id: int
    tid: str
    texto: str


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
    return _r("sem_destino", s) if s == fila_mod.REMOVIDA else _r(s)  # enviando | entregue


def registrar(app: Any, st: Callable[[], Any], g: Any, fila: fila_mod.Fila) -> None:

    def uma(hub_id: int, x: LinhaIn) -> dict[str, Any]:
        ja = fila.por_chave(x.chave)
        if ja is not None:
            return situacao_da(ja)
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
        antiga = fila.por_chave(x.anterior)
        if antiga is not None:
            s = situacao_da(antiga)
            if s["situacao"] != "sem_destino":
                return {**s, "vale": x.anterior}  # já saiu, ou ainda vai: trocar o destino agora entregaria duas vezes
            if antiga["situacao"] == "retida":
                fila.tirar(antiga["tid"], antiga["id"])
        try:
            fila.por(x.tid, texto, chave=x.chave, presa_a=x.session_id)
        except HTTPException as exc:
            return _r("falhou", {409: "cheia", 413: "grande"}.get(exc.status_code, "erro"))
        return situacao_da(fila.por_chave(x.chave))

    @app.post("/api/distribuir")
    def distribuir(body: DistribuirIn) -> dict[str, Any]:
        with fila._trava:  # duas vezes o mesmo pedido ao mesmo tempo: o segundo já encontra as chaves do primeiro
            return {"linhas": [{"chave": x.chave, **uma(body.hub_id, x)} for x in body.linhas]}

    @app.post("/api/distribuir/situacao")
    def situacao(body: ChavesIn) -> dict[str, Any]:
        return {"linhas": [{"chave": c, **situacao_da(fila.por_chave(c))} for c in body.chaves]}

    @app.delete("/api/distribuir/{chave}")
    def cancelar(chave: str) -> dict[str, Any]:
        """Tira da fila o que ainda não foi para o terminal. Devolve como a linha ficou."""
        with fila._trava:
            m = fila.por_chave(chave)
            if m is not None and m["situacao"] == "espera":
                fila.tirar(m["tid"], m["id"])
                m = fila.por_chave(chave)
            return {"chave": chave, **situacao_da(m)}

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
            term.escrever(fila_mod.colagem(texto))
            term.rascunho = (len(texto), False)  # a fila e o túnel não escrevem por cima
        return {"ok": True, "motivo": None}
