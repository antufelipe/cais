/*
 * Torre no painel direito — a mesma Torre, só com o que é desta conversa, ao lado do terminal ou do Chat.
 *
 *   Esperando você   permissão, pergunta no fim da resposta, erro, pedido cortado: os cartões da sala (torre.js)
 *   Assuntos         um cartão por assunto da conversa, inteiro: a pergunta com as opções, próximo passo, achados, e
 *                    mandar mensagem, renomear, encerrar, reabrir e apagar
 *   Fila             o que espera a vez nesta aba (no Chat ela já fica em cima da caixa: aqui não repete)
 *   Segundo plano    subagentes, comandos e vigias rodando agora
 *   Últimas horas    a faixa desta aba e o que aconteceu nela
 *   Rodapé           Interromper, Encerrar a aba, Torre completa
 *
 * Diferenças da sala, de propósito:
 *   - não segura permissão (GET /api/torre sem `vista`): o menu do terminal está à vista e continua valendo;
 *   - não tem caixa de mensagem geral: quem está aqui escreve no terminal ou no Chat. Caixa só dentro de um assunto.
 *
 * Âmbar só em quem espera agora. Texto de agente é dado: só entra por textContent (el/append).
 */
"use strict";

(() => {
  const CICLO_MS = 5000, HORAS = 6, FATOS = 8;
  const P = window.Torre.pecas;
  const enc = encodeURIComponent;
  const pn = { x: null, tid: null, dados: null, em: 0, voo: false, denovo: false, debounce: 0, calma: false, voce: new Map(), assuntos: new Map(), escrevendo: new Set(), encerradosAbertos: false };

  const aberta = () => bordo.aberto && bordo.vista === "torre";
  const abaAtual = () => estado.terminais.get(estado.abaAtiva) || null;
  const conversa = (t) => !!t && t.info.modo !== "shell";
  const noChat = (t) => typeof Chat !== "undefined" && Chat.ligado(t); // lá a permissão e a fila já estão à vista, com os mesmos botões
  const podeReceber = (t) => t.info.vivo && !claudeSaiu(t) && !abaBasica(t);

  /** O que espera você nesta conversa, sem buscar nada (o selo da aba Torre com o painel noutra vista). */
  function contar(t) {
    if (!conversa(t)) return 0;
    const meus = P.assuntosEsperando().filter((a) => a.tid === t.info.tid);
    return itensDe(t, { pedidos: {}, assuntos: [] }).length + meus.length;
  }
  function itensDe(t, dados) {
    return window.Torre.itensVoce([{ t, k: codigoPartida(t) }], { ...dados, assuntos: [] }).filter((x) => x.tipo !== "bot");
  }

  // ---- montagem ---------------------------------------------------------------------------------------
  function montar() {
    if (pn.x) return pn.x;
    const p = (classe, extra = {}) => el("div", { class: classe, ...extra });
    const x = pn.x = {
      nota: el("p", { class: "bo-nota", hidden: true }), corpo: p("bo-corpo tl-corpo"),
      voceSec: null, voceTit: el("h3"), voce: p("tl-pilha"),
      assSec: null, assCab: p("tl-cab"), ass: p("tl-pilha"), fim: p("tl-fim"),
      fila: p("tl-sec tl-fila", { hidden: true }), planoSec: null, planoTit: el("h3"), plano: p("tl-plano"),
      histSec: null, histCab: p("tl-cab"), trilho: p("tw-trilho"), eixo: p("tl-eixo", { "aria-hidden": "true" }), frase: el("p", { class: "tw-frase" }), fatos: el("ul", { class: "tl-fatos" }),
      pe: el("footer", { class: "tl-pe" }),
    };
    const sec = (...f) => el("section", { class: "tl-sec", hidden: true }, ...f);
    x.corpo.append(
      x.voceSec = sec(p("tl-cab", {}), x.voce), x.assSec = sec(x.assCab, x.ass, x.fim), x.fila,
      x.planoSec = sec(p("tl-cab", {}), x.plano), x.histSec = sec(x.histCab, x.trilho, x.eixo, x.frase, x.fatos));
    x.voceSec.firstChild.append(x.voceTit);
    x.planoSec.firstChild.append(x.planoTit);
    $("#torre-vista").append(x.nota, x.corpo, x.pe);
    return x;
  }

  // ---- buscar -----------------------------------------------------------------------------------------
  async function buscar() {
    const t = abaAtual();
    if (!aberta() || !conversa(t) || conexao.fora) return;
    if (pn.voo) { pn.denovo = true; return; }
    pn.voo = true;
    const tid = t.info.tid;
    try {
      const d = await api("GET", `/api/torre?horas=${HORAS}&tid=${enc(tid)}`).catch(() => null);
      if (d && estado.abaAtiva === tid) {
        const calma = pn.tid === tid && !!pn.dados;
        Object.assign(pn, { tid, dados: d, em: Date.now() });
        pn.calma = calma; // a primeira carga da aba entra inteira; depois só se move o que chegar
        render(t);
      }
    } finally {
      pn.voo = false;
      if (pn.denovo || (aberta() && estado.abaAtiva !== tid)) { pn.denovo = false; buscar(); }
    }
  }
  /** Depois de uma ação daqui ou da sala, e no push: os dados novos já, sem esperar o ciclo. */
  function atualizar() {
    clearTimeout(pn.debounce);
    pn.debounce = setTimeout(buscar, 60);
  }
  function aoPush() {
    if (!aberta()) return;
    clearTimeout(pn.debounce);
    pn.debounce = setTimeout(buscar, 250);
  }

  // ---- desenho ----------------------------------------------------------------------------------------
  /** Repinta com o que há; se é outra aba ou o dado passou do ciclo, busca. Chamada pelo renderBordo do app.js. */
  function render(t = abaAtual()) {
    if (!aberta()) return;
    const x = montar();
    const nota = !t ? tx("bordoSemAba") : t.info.modo === "shell" ? tx("bordoTerminalSimples") : "";
    x.nota.textContent = nota;
    x.nota.hidden = !nota;
    x.corpo.hidden = x.pe.hidden = !!nota;
    if (nota) return;
    const tid = t.info.tid;
    if (pn.tid !== tid) { // outra conversa: nada da anterior fica na tela
      Object.assign(pn, { tid, dados: null, em: 0, calma: false, encerradosAbertos: false });
      x.corpo.scrollTop = 0;
    }
    if (Date.now() - pn.em > CICLO_MS - 500) buscar();
    const k = codigoPartida(t), d = pn.dados;
    P.paraPainel(() => {
      renderVoce(t, d);
      renderAssuntos(t, d);
      renderFila(t, d);
      renderPlano(t, d);
      renderHistorico(t, k, d);
      renderPe(t, k);
    });
  }

  function renderVoce(t, d) {
    const x = pn.x;
    const chat = noChat(t);
    const itens = itensDe(t, d || { pedidos: {} }).filter((i) => !(chat && ["pedido", "espera"].includes(i.tipo)));
    const enviadas = P.enviadas([{ t, k: codigoPartida(t) }]);
    x.voceSec.hidden = !itens.length && !enviadas.length;
    x.voceTit.textContent = itens.length ? `${tx("twEsperandoVoce")} (${itens.length})` : tx("twRespostaACaminho");
    P.porCartoes(x.voce, [...enviadas, ...itens.map((i) => P.CARTAO[i.tipo](i))], pn.voce, null, pn.calma);
  }

  // ---- assuntos ---------------------------------------------------------------------------------------
  const ORDEM = { voce: 0, andando: 1, terceiros: 2 };

  function cartaoAssunto(t, a) {
    const linha = (rot, texto) => (texto ? el("p", { class: "tw-as-linha" }, el("span", { class: "tw-as-rot" }, rot), " ", texto) : null);
    const mudar = (campos, ok) => P.chamar("PATCH", `/api/assuntos/${a.id}`, campos, ok);
    const pergunta = a.coluna === "voce", pode = podeReceber(t);
    const indo = P.avisoDoAssunto(a), nao = P.retidasDoCartao(a), presa = P.respostaPresa(a);
    const titulo = el("strong", {}, a.titulo);
    const cab = el("div", { class: "tl-as-cab", tabindex: "-1" }, pergunta ? celulaCodigo("aguarda") : null, titulo, el("span", { class: "tw-as-quando" }));
    const renomear = () => editarInline(titulo, { linha: cab, valor: a.titulo, rotulo: tx("tpNomeAssunto"), aoSalvar: (novo) => mudar({ titulo: novo }) });
    const encerrar = async () => {
      if (!await mudar({ fechado: true })) return;
      toast(tx("tpAssuntoEncerrado", { titulo: a.titulo }), "ok", { acao: { rotulo: tx("twReabrir"), fn: () => mudar({ fechado: false }) } });
    };
    const caixa = el("div", { class: "tl-escrever", hidden: !(pergunta || pn.escrevendo.has(a.id)) });
    const abrirCaixa = () => {
      if (!caixa.firstChild) caixa.append(P.campo(`a${a.id}`, pergunta ? tx("twResponderDica") : tx("tpSobreEste"), (texto) => mandar(texto), pergunta ? tx("twResponder") : tx("twMandar")));
    };
    const mandar = async (texto) => {
      if (pergunta) return P.responder(a, texto);
      const fica = ondeEstou();
      const r = await P.chamar("POST", `/api/assuntos/${a.id}/responder`, { texto }, tx("twEnviada"));
      if (r) { P.saiu(`a${a.id}`, texto); pn.escrevendo.delete(a.id); caixa.hidden = true; bEscrever?.setAttribute("aria-expanded", "false"); if (fica()) setTimeout(() => bEscrever?.focus({ preventScroll: true })); }
      return r;
    };
    if (pode && !caixa.hidden) abrirCaixa();
    const bEscrever = pergunta || !pode ? null : P.botao(tx("tpEscrever"), () => {
      const abrir = caixa.hidden;
      abrir ? pn.escrevendo.add(a.id) : pn.escrevendo.delete(a.id);
      caixa.hidden = !abrir;
      bEscrever.setAttribute("aria-expanded", abrir ? "true" : "false");
      if (abrir) { abrirCaixa(); $("textarea", caixa).focus(); }
    }, { classe: "btn-fantasma", titulo: tx("tpEscreverDica") });
    bEscrever?.setAttribute("aria-expanded", caixa.hidden ? "false" : "true");
    return el("article", { class: "tw-assunto tl-assunto", "data-c": a.coluna },
      cab,
      pergunta || indo.length ? el("p", { class: "tw-acao-txt" }, a.pergunta) : null, ...indo,
      nao.length ? P.naoChegou(t, `a${a.id}`) : null,
      pergunta ? P.notaDoCartao(a) : null,
      presa ? P.notaDaPresa() : null,
      pergunta && pode && !presa && a.opcoes.length ? el("div", { class: "tw-botoes" }, ...a.opcoes.map((o) => P.botao(o, () => P.responder(a, o)))) : null,
      pode && !presa ? caixa : null,
      linha(tx("twEspera"), a.espera), linha(tx("twProximo"), a.proximo), linha(tx("twContexto"), a.resumo),
      a.achados.length ? el("details", {}, el("summary", {}, txp("twAchados", a.achados.length)), el("ul", {}, ...a.achados.map((y) => el("li", {}, y)))) : null,
      el("div", { class: "tw-botoes" },
        bEscrever, pergunta ? P.botao(tx("twJaRespondi"), () => mudar({ respondida: true }), { classe: "btn-fantasma", titulo: tx("twJaRespondiDica") }) : null,
        P.botao(tx("tpRenomear"), renomear, { classe: "btn-fantasma" }),
        P.botao(tx("twEncerrar"), encerrar, { classe: "btn-fantasma", titulo: tx("tpEncerrarAssuntoDica") })));
  }

  function linhaEncerrado(a) {
    return el("li", { class: "tl-encerrado" }, el("div", {}, el("span", { class: "tl-enc-t" }, a.titulo), a.resumo ? el("span", { class: "tw-sub" }, a.resumo) : null),
      el("div", { class: "tw-botoes" },
        P.botao(tx("twReabrir"), () => P.chamar("PATCH", `/api/assuntos/${a.id}`, { fechado: false }), { classe: "btn-fantasma" }),
        P.botao(tx("twApagar"), () => P.chamar("DELETE", `/api/assuntos/${a.id}`), { classe: "btn-fantasma" })));
  }

  function renderAssuntos(t, d) {
    const x = pn.x;
    x.assSec.hidden = !d;
    if (!d) return;
    const abertos = d.assuntos.filter((a) => !a.fechado).sort((a, b) => ORDEM[a.coluna] - ORDEM[b.coluna]);
    const fechados = d.assuntos.filter((a) => a.fechado);
    const pode = podeReceber(t), tid = t.info.tid;
    P.pintar(x.assCab, [abertos.length, pode], () => [el("h3", {}, abertos.length ? `${tx("twAssuntos")} (${abertos.length})` : tx("twAssuntos")),
      pode ? P.botao(tx("tpPedirCartao"), () => P.chamar("POST", `/api/terminais/${enc(tid)}/fila`, { texto: tx("twPedirCartaoTexto") }, tx("twEnviada")),
        { classe: "btn-fantasma", ic: "plus", titulo: tx("twPedirCartaoDica") }) : null]);
    // um cartão que o agente atualizou nasce de novo: quem estava escrevendo nele continua, no mesmo ponto
    const foco = document.activeElement?.closest?.("#torre-vista") && document.activeElement.matches("textarea[data-chave]") ? document.activeElement : null;
    const pos = foco && [foco.dataset.chave, foco.selectionStart, foco.selectionEnd];
    const editando = estado.editando && x.ass.contains(estado.editando.input); // renomeando: espera acabar
    if (!editando) {
      P.porCartoes(x.ass, abertos.map((a) => [`${a.id}|${a.atualizado_em}|${a.coluna}|${a.talvez_respondida}|${a.resposta_incerta}|${pode}|${JSON.stringify(a.resposta && t.info.fila)}`, () => cartaoAssunto(t, a)]), pn.assuntos, () => {
        pn.vazio ||= el("p", { class: "tw-vazio" });
        pn.vazio.textContent = tx(pode ? "tpSemAssuntos" : "tpSemAssuntosBasica");
        return pn.vazio;
      }, pn.calma);
      if (pos && !foco.isConnected) {
        const novo = $(`textarea[data-chave="${pos[0]}"]`, x.ass);
        if (novo) { novo.focus({ preventScroll: true }); novo.setSelectionRange(pos[1], pos[2]); }
      }
    }
    abertos.forEach((a, i) => { const q = $(".tw-as-quando", x.ass.children[i]); if (q && !editando) q.textContent = quando(a.atualizado_em); });
    P.pintar(x.fim, [fechados, pn.encerradosAbertos], () => {
      if (!fechados.length) return [];
      const det = el("details", { class: "tl-encerrados", open: pn.encerradosAbertos || undefined }, el("summary", {}, txp("tpEncerradosN", fechados.length)), el("ul", {}, ...fechados.map(linhaEncerrado)));
      det.addEventListener("toggle", () => { pn.encerradosAbertos = det.open; });
      return [det];
    });
  }

  // ---- fila, segundo plano, histórico -------------------------------------------------------------------
  function renderFila(t, d) {
    // no Chat ela está em cima da caixa; a resposta a uma pergunta já está no cartão dela, a caminho ou sem ter chegado
    const nosCartoes = new Set([...(d?.assuntos || []).flatMap((a) => (P.retidasDoCartao(a).length ? P.retidas(t).map((m) => m.id) : [a.resposta?.id])), ...(t.info.respondendo ? [aCaminho(t)?.id] : []), ...(faltaResposta(t) ? P.retidas(t).map((m) => m.id) : [])]);
    const fila = noChat(t) ? [] : (t.info.fila || []).filter((m) => !nosCartoes.has(m.id));
    pn.x.fila.hidden = !fila.length;
    P.pintar(pn.x.fila, [t.info.tid, fila, t.info.limite_volta_em], () => (fila.length ? Compositor.linhasDaFila(t, null, fila) : []));
  }

  function renderPlano(t, d) {
    const x = pn.x;
    const vigias = d?.abas[t.info.tid]?.servicos || [];
    const trip = secaoTripulacao({ t, r: null }); // a mesma lista do Bordo, sem o histórico
    const vivos = trip && !trip.vazia ? trip : null;
    x.planoSec.hidden = !vivos && !vigias.length;
    x.planoTit.textContent = `${tx("tpSegundoPlano")} (${Number(vivos?.contador || 0) + vigias.length})`;
    P.pintar(x.plano, [vivos?.sig, vigias], () => [...(vivos?.nos || []),
      vigias.length ? el("ul", { class: "tl-vigias" }, ...vigias.map((s) => el("li", {}, el("strong", {}, s.nome), el("span", { class: "tw-sub" }, s.estado), s.ultima ? el("p", { class: "bo-mono" }, s.ultima) : null))) : null]);
  }

  function renderHistorico(t, k, d) {
    const x = pn.x, aba = d?.abas[t.info.tid];
    x.histSec.hidden = !aba;
    if (!aba) return;
    P.pintar(x.histCab, [Math.round(aba.trabalhou_s / 60)], () => [el("h3", {}, tx("tpUltimasHoras", { h: HORAS })),
      aba.trabalhou_s >= 60 ? el("span", { class: "tw-sub" }, tx("tpTrabalhou", { t: duracaoDe(aba.trabalhou_s) })) : null]);
    P.pintar(x.eixo, [Math.round(d.inicio / 60)], () => [el("span", {}, P.hhmm(d.inicio)), el("span", {}, tx("twAgora"))]);
    P.pintar(x.trilho, [aba.segmentos, aba.pedidos_em, Math.round(d.inicio / 15), k], () => P.faixa(aba, d.inicio, d.agora, k));
    const frase = P.fraseDe(t, k, aba).replace(/\s+/g, " ");
    if (x.frase.textContent !== frase) { x.frase.textContent = frase; x.frase.title = frase; }
    const fatos = d.feed.slice(0, FATOS);
    x.fatos.hidden = !fatos.length;
    const textoDe = (f) => (f.k === "limite" ? "" : f.texto === "permission prompt" ? tx("tpPermissao") : f.texto); // assim o Claude ao fundo descreve a espera
    P.pintar(x.fatos, [fatos], () => fatos.map((f) => el("li", { class: "tl-fato" }, el("span", { class: "tw-fato-h" }, P.hhmm(f.ts)),
      el("span", { class: "tw-fato-g", "data-f": f.k, "aria-hidden": "true" }),
      el("span", { class: "tl-fato-t", title: textoDe(f) || undefined }, el("strong", {}, tx(`twFato_${f.k}`)), textoDe(f) ? ` ${textoDe(f)}` : ""))));
  }
  const duracaoDe = (s) => { const m = Math.round(s / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`; };

  // ---- controles ----------------------------------------------------------------------------------------
  function renderPe(t, k) {
    const trabalhando = t.info.vivo && ["ativo", "subag"].includes(k), tid = t.info.tid;
    P.pintar(pn.x.pe, [tid, trabalhando], () => [
      trabalhando ? P.botao(tx("chatInterromper"), () => { const x = estado.terminais.get(tid); if (x) Compositor.tecla(x, "\x1b"); }, { titulo: tx("chatInterromperTitulo") }) : null,
      P.botao(tx("tpEncerrarAba"), () => fecharTerminal(tid), { classe: "btn-fantasma", titulo: tx("tpEncerrarAbaDica") }),
      el("span", { class: "tw-folga" }),
      MODO_JANELA ? null : P.botao(tx("tpCompleta"), () => window.Torre.abrir(), { titulo: tx("twBotaoTitulo") })]);
  }

  setInterval(() => { if (document.visibilityState === "visible" && aberta() && !window.Torre.aberta()) render(); }, CICLO_MS);
  window.TorrePainel = { render, atualizar, aoPush, contar, _pn: pn };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", () => render());
  else render();
})();
