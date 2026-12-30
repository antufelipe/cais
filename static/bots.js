/*
 * Bots do OpenBot na aba: quem está aqui agora, quem foi chamado e o que respondeu (co/bots.py), mais as Provas do Bordo.
 *
 * A mesma informação em quatro lugares, com o rosto do bot:
 *   - Bordo, seção OpenBot: ao vivo, "Chamar um bot", chamados com a resposta, o que os bots fizeram aqui;
 *   - cartão da aba: "Hal está lendo a conversa", clique abre a seção;
 *   - lista de abas (Partidas) e Modo Torre: o rosto ao lado do título.
 *
 * Os dois sentidos: `sentido: "bot"` (o bot usa uma ferramenta nesta aba), "voce" (você chamou) e "aba" (o agente da aba
 * chamou pelo túnel). Nada aqui é âmbar: bot trabalhando não espera por você.
 * Texto do bot é dado: só entra por textContent (el) ou renderMarkdown, que já é seguro.
 *
 * Depende das globais do app.js (el, icone, tx, txp, api, toast, estado, …) e de OpenBotAvatar.
 */
"use strict";

(() => {
  const rascunhos = new Map(); // tid → texto ainda não enviado
  const escolhas = new Map();  // tid → agente escolhido no "Chamar um bot"
  const formularios = new Map(); // tid → { no, sig }: o mesmo nó a cada repintura, para não perder o foco nem o texto
  const abertas = new Set();   // chamados com a resposta inteira à vista
  let histAberto = true; // o que os bots fizeram é o que se quer saber; quem fechar, fica fechado

  const vivos = (t) => (Array.isArray(t?.info?.bots) ? t.info.bots : []);
  const sigDe = (lista) => lista.map((b) => [b.agente_id, b.nome, b.sentido, b.o_que, b.desde]);
  const passaram = (t) => (Array.isArray(t?.info?.bots_passaram) ? t.info.bots_passaram : []);
  const sig = (t) => [sigDe(vivos(t)), passaram(t).map((b) => [b.agente_id, tempoCurto(b.em)])];
  const recem = (b) => Date.now() - Date.parse(b.em) < 60e3;
  const frasePassou = (b) => (recem(b) ? tx("botPassouAgora", { nome: b.nome }) : tx("botPassou", { nome: b.nome, tempo: tempoCurto(b.em) }));
  const rosto = (aid, tamanho = 18, humor = "ocioso") => {
    if (!window.OpenBotAvatar) return icone("plug");
    return window.OpenBotAvatar.svg(aid, { tamanho, humor });
  };
  const chaveFaz = (q) => {
    const c = `botFaz_${q}`;
    const r = tx(c);
    return r === c ? tx("botFaz_outro") : r;
  };
  /** "Hal está lendo a conversa" · "Hal está pensando (você chamou)". */
  function frase(b) {
    if (b.o_que === "pensando") return tx(b.sentido === "aba" ? "botPensandoAba" : "botPensandoVoce", { nome: b.nome });
    return tx("botEstaFazendo", { nome: b.nome, o_que: chaveFaz(b.o_que) });
  }
  const fraseTodos = (t) => vivos(t).map(frase).join("\n");

  /** Rostos dos bots que estão na aba agora (Partidas, Torre); null sem nenhum. */
  function rostos(t, tamanho = 16) {
    const l = vivos(t);
    if (!l.length) {
      const p = passaram(t);
      if (!p.length) return null;
      const dito = p.map(frasePassou).join("\n");
      return el("span", { class: "bots-rostos passou", role: "img", "aria-label": dito, title: dito }, ...p.slice(0, 2).map((b) => rosto(b.agente_id, tamanho)));
    }
    const dica = fraseTodos(t);
    return el("span", { class: "bots-rostos", role: "img", "aria-label": dica, title: dica }, ...l.slice(0, 3).map((b) => rosto(b.agente_id, tamanho, "trabalhando")));
  }

  /** O segmento do cartão da aba: rosto + o que faz. Clique abre a seção no Bordo. */
  function segmento(t) {
    const l = vivos(t);
    const p = l.length ? [] : passaram(t);
    if (!l.length && !p.length) return null;
    const b = l[0] || p[0];
    const n = (l.length || p.length) - 1;
    const texto = l.length ? frase(b) : tx(recem(b) ? "botRastroAgora" : "botRastro", { tempo: tempoCurto(b.em) });
    const dica = l.length ? fraseTodos(t) : p.map(frasePassou).join("\n");
    const no = el("button", { class: "ps-seg ps-bot" + (l.length ? "" : " passou"), type: "button", title: `${dica}\n${tx("botVerNoBordo")}`, "data-sentido": b.sentido },
      el("span", { class: "ps-rot" }, "OpenBot"),
      el("span", { class: "ps-val" }, rosto(b.agente_id, 18, l.length ? "trabalhando" : "ocioso"), el("span", { class: "ps-bot-txt" }, texto + (n ? ` +${n}` : ""))));
    no.addEventListener("click", () => {
      if (estado.abaAtiva !== t.info.tid) ativarAba(t.info.tid);
      abrirBordoEm("openbot");
    });
    return no;
  }

  // =====================================================================
  // Bordo › OpenBot
  // =====================================================================
  const URL_TID = (t) => `/api/terminais/${encodeURIComponent(t.info.tid)}`;

  async function chamar(t, aid, texto) {
    try {
      await api("POST", `${URL_TID(t)}/bots/chamar`, { agente_id: aid, texto });
      return true;
    } catch (e) {
      toast(e.message, e.status === 503 ? "aviso" : "erro");
      return false;
    } finally { carregarBordo(t, { forcar: true }); }
  }

  function formulario(t, agentes) {
    const tid = t.info.tid;
    const s = JSON.stringify([agentes.map((a) => [a.id, a.nome, a.estado, a.kit, a.le_projeto]), idiomaAtual()]);
    const pronto = formularios.get(tid);
    if (pronto?.sig === s) return pronto.no;
    const podem = agentes.filter((a) => a.le_projeto);
    let atual = podem.find((a) => a.id === escolhas.get(tid)) || podem[0];
    if (!atual) return el("p", { class: "bo-vazio" }, tx("botNenhumLe"));
    const cara = el("span", { class: "bots-cara", "aria-hidden": "true" });
    const dica = el("p", { class: "bots-dica" });
    const pintarEscolha = () => {
      cara.replaceChildren(rosto(atual.id, 30, atual.estado === "trabalhando" ? "trabalhando" : "ocioso"));
      dica.replaceChildren(...(atual.kit
        ? [tx("botComKit", { nome: atual.nome })]
        : [tx("botSemKit", { nome: atual.nome }), " ", el("button", { class: "btn btn-sm", type: "button",
          onclick: () => window.Ferramental?.abrir(atual.id, atual.nome) }, icone("plug"), tx("fmDarBoasVindas"))]));
    };
    const sel = podem.length > 1
      ? el("select", { class: "bots-select", "aria-label": tx("botQual"), onchange: (ev) => { atual = podem.find((a) => a.id === ev.target.value) || atual; escolhas.set(tid, atual.id); pintarEscolha(); } },
        ...podem.map((a) => el("option", { value: a.id, selected: a === atual }, a.nome)))
      : el("strong", { class: "bots-nome" }, atual.nome);
    const ta = el("textarea", { class: "bots-texto", rows: "2", maxlength: "4000", placeholder: tx("botPedidoDica"), "aria-label": tx("botPedidoRotulo"),
      oninput: () => rascunhos.set(tid, ta.value) });
    ta.value = rascunhos.get(tid) || "";
    const bt = el("button", { class: "btn btn-sm", type: "submit" }, icone("send"), tx("botChamar"));
    const no = el("form", { class: "bots-form" },
      el("div", { class: "bots-form-cab" }, cara, sel), ta,
      el("div", { class: "bots-form-pe" }, dica, bt));
    no.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const texto = ta.value.trim();
      if (!texto || bt.disabled) { ta.focus(); return; }
      bt.disabled = true;
      const ok = await chamar(t, atual.id, texto);
      bt.disabled = false;
      if (ok) { ta.value = ""; rascunhos.delete(tid); }
    });
    ta.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); no.requestSubmit(); }
    });
    pintarEscolha();
    formularios.set(tid, { no, sig: s });
    return no;
  }

  const SITUACAO = { enviando: "botSitEnviando", fila: "botSitFila", trabalhando: "botSitTrabalhando", falhou: "botSitFalhou", perdido: "botSitPerdido" };

  function chamado(t, c) {
    const vivo = ["enviando", "fila", "trabalhando"].includes(c.situacao);
    const inteiro = abertas.has(c.id);
    const longa = (c.resposta || "").length > 280 || (c.resposta || "").split("\n").length > 5;
    const usar = () => {
      if (Compositor.receberAnexo(t, c.resposta)) return; // no modo Chat: a caixa de mensagem
      if (Compositor.dialogoAberto(t)) { toast(tx("cmpDialogoAberto", { aba: t.info.titulo_sessao || t.info.titulo }), "aviso"); return; }
      t.term.paste(c.resposta); // no terminal: o campo do próprio CLI, sem Enter
      t.term.focus();
    };
    return el("li", { class: "bots-chamado", "data-situacao": c.situacao },
      el("div", { class: "bots-chamado-cab" }, rosto(c.agente_id, 20, vivo ? "trabalhando" : c.situacao === "respondeu" ? "respondeu" : "erro"),
        el("strong", {}, c.nome), el("span", { class: "bots-origem" }, tx(c.origem === "aba" ? "botAbaChamou" : "botVoceChamou")),
        el("time", { class: "bo-hora", datetime: c.criado_em }, horaDe(c.criado_em))),
      el("p", { class: "bots-pergunta", title: c.texto }, c.texto),
      c.resposta
        ? el("div", { class: "bots-resposta md" + (inteiro ? " inteira" : "") }, renderMarkdown(c.resposta))
        : el("p", { class: "bo-vazio" }, tx(SITUACAO[c.situacao] || "botSitTrabalhando", { nome: c.nome })),
      vivo ? null : el("div", { class: "bots-acoes" },
        c.resposta && longa ? el("button", { class: "btn btn-sm btn-fantasma", type: "button", "aria-expanded": inteiro ? "true" : "false",
          onclick: () => { inteiro ? abertas.delete(c.id) : abertas.add(c.id); renderBordo(); } }, tx(inteiro ? "botMenos" : "botTudo")) : null,
        c.resposta && !claudeSaiu(t) ? el("button", { class: "btn btn-sm btn-fantasma", type: "button", title: tx("botUsarDica"), onclick: usar }, tx("botUsar")) : null,
        el("button", { class: "btn btn-sm btn-fantasma", type: "button", onclick: () => window.OpenBot?.abrir(c.agente_id) }, tx("botConversa")),
        el("button", { class: "btn btn-sm btn-fantasma", type: "button", onclick: async () => {
          await api("DELETE", `${URL_TID(t)}/bots/chamados/${c.id}`).catch((e) => toast(e.message, "erro"));
          carregarBordo(t, { forcar: true });
        } }, tx("botTirar"))));
  }

  function secaoBots({ t, r }) {
    if (!t || t.info.modo === "shell") return { vazia: true };
    const b = r?.bots || null;
    const l = vivos(t);
    if (!b && !l.length) return { vazia: true };
    const nos = [];
    if (l.length) {
      nos.push(el("ul", { class: "bots-vivos", "aria-live": "polite" }, ...l.map((x) => el("li", { "data-sentido": x.sentido },
        rosto(x.agente_id, 30, "trabalhando"), el("span", {}, frase(x)), el("time", { class: "bo-tempo", datetime: x.desde }, tempoCurto(x.desde))))));
    }
    if (b?.ligado && !b.conectado) nos.push(el("p", { class: "bo-vazio" }, tx("botDesconectado")));
    else if (b?.ligado && b.agentes.length) nos.push(formulario(t, b.agentes));
    if (b?.chamados.length) nos.push(el("ul", { class: "bots-chamados" }, ...b.chamados.map((c) => chamado(t, c))));
    if (b?.atividade.length) {
      const det = el("details", { class: "bo-hist bots-hist", open: histAberto || undefined },
        el("summary", {}, tx("botAtividade")),
        el("ul", { class: "bo-lista" }, ...b.atividade.map((x) => el("li", { class: "bots-ativ" + (x.ok ? "" : " recusado"), title: x.detalhe || undefined },
          el("time", { class: "bo-hora", datetime: x.ts }, horaDe(x.ts)), el("span", {}, `${x.nome}: ${chaveFaz(x.ferramenta)}`),
          x.ok ? null : el("span", { class: "bots-recusado" }, tx("fmRecusado"))))));
      det.addEventListener("toggle", () => { histAberto = det.open; });
      nos.push(det);
    }
    if (!nos.length) return { vazia: true };
    return {
      titulo: "OpenBot", sub: b?.ligado ? (b.conectado ? tx("botConectado") : tx("botFechado")) : "", contador: l.length ? String(l.length) : "", nos,
      sig: [t.info.tid, sigDe(l), l.map((x) => tempoCurto(x.desde)), b && [b.ligado, b.conectado, b.agentes, b.chamados, b.atividade], [...abertas], claudeSaiu(t)],
    };
  }

  // =====================================================================
  // Bordo › Provas: o que sustenta o "terminei": o que o agente rodou de verdade e, à parte, o que um bot declarou
  // =====================================================================
  const ICONE_PROVA = { ok: "check", falhou: "alert", incerto: "info" };
  function secaoProvas({ t, r }) {
    const p = r?.provas;
    if (!conversaLegivel(t) || !p || (!p.itens.length && !p.sem_teste)) return { vazia: true };
    const nos = [];
    if (p.sem_teste) nos.push(el("p", { class: "provas-aviso" }, icone("info"), el("span", {}, tx(`provasSemTeste_${p.sem_teste_motivo || "antes"}`))));
    if (p.itens.length) {
      nos.push(el("ul", { class: "bo-lista provas" }, ...p.itens.map((x) => el("li", { class: "prova", "data-r": x.resultado, title: x.comando },
        icone(ICONE_PROVA[x.resultado] || "info"),
        el("span", { class: "prova-tipo" }, tx(`prova_${x.tipo}`)),
        el("span", { class: "prova-cmd bo-mono" }, x.comando),
        el("time", { class: "bo-hora", datetime: x.ts }, horaDe(x.ts)),
        el("span", { class: "prova-res" }, tx(`provaRes_${x.resultado}`) + (x.antes_da_edicao ? ` · ${tx("provaAntes")}` : "") + (x.origem === "externa" ? ` · ${tx("provaDeclarada", { nome: x.por || "OpenBot" })}` : ""))))));
    }
    if ((p.sem_teste || p.itens.length) && p.outros?.length) {
      nos.push(el("details", { class: "bo-hist provas-outros" }, el("summary", {}, txp("provasOutros", p.outros.length)),
        el("ul", { class: "bo-lista" }, ...p.outros.map((x) => el("li", { class: "bots-ativ" }, el("time", { class: "bo-hora", datetime: x.ts }, horaDe(x.ts)),
          el("span", {}, x.comando + (x.fundo ? ` · ${tx("provaFundo")}` : "")))))));
    }
    return { titulo: tx("provas"), sub: tx("provasSub"), contador: "", nos, sig: [p] };
  }

  // =====================================================================
  /** Push {tipo:"bots", tid, chamado?}: a resposta chegou. O resto (presença) vem com a sincronização das abas. */
  function aoPush(m) {
    const t = estado.terminais.get(m.tid);
    if (!t) return;
    if (gaveta.aberta && estado.abaAtiva === m.tid) carregarBordo(t, { forcar: true });
    const c = m.chamado;
    if (!c || c.origem !== "voce") return; // agente com bot conversam sozinhos: aparece no Bordo, sem aviso
    if (MODO_JANELA ? !abaAVista(m.tid) : t.info.janela_id) return; // só a janela que hospeda a aba avisa
    if (gaveta.aberta && olhandoAba(m.tid) && !bordo.recolhidas.has("openbot")) return; // já está vendo
    const ver = { rotulo: tx("botVer"), fn: () => { ativarAba(m.tid); abrirBordoEm("openbot"); } };
    if (c.situacao === "respondeu") toast(tx("botRespondeu", { nome: c.nome }), "ok", { sub: tituloPartida(t), acao: ver });
    else toast(tx("botNaoRespondeu", { nome: c.nome }), "aviso", { sub: tituloPartida(t), acao: ver });
  }

  function esquecer(tid) { rascunhos.delete(tid); escolhas.delete(tid); formularios.delete(tid); }

  /** Onde o bot está agora (a primeira aba em que ele age): a Equipe OpenBot mostra isto no lugar de "livre". */
  function onde(aid) {
    for (const t of estado.terminais.values()) {
      const b = vivos(t).find((x) => x.agente_id === aid);
      if (b) return { t, desde: b.desde, o_que: b.o_que };
    }
    return null;
  }

  window.BotsAba = { onde, sig, rostos, rosto, segmento, frase, fraseTodos, secaoBots, secaoProvas, aoPush, esquecer };
})();
