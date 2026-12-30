/*
 * Modo Chat — rodapé de tarefas: os workflows e subagentes da conversa da aba, e a conversa de cada um (só leitura).
 *
 * O servidor (co/chat_tarefas.py) lê a pasta da sessão e manda pelo mesmo WebSocket do chat só o que mudou:
 *   {t:"tarefas", itens:[...], removidos:["wf:<runId>"|"sub:<agentId>"], todos?}
 *   item wf : {id, tipo:"wf", nome, estado, fase, fases:[{titulo, estado}], ativos, total, agentes:[{id, rotulo, fase, estado, ultima, acoes}], uso}
 *   item sub: {id, tipo:"sub", nome, agente, estado, ultima, acoes, fundo, uso}
 *   estado  : rodando | concluido | falhou | parado
 * O rodapé fica entre a conversa e a caixa de mensagem, só quando há algo rodando ou recente. Clicar num subagente
 * (ou num agente de um workflow) abre a conversa dele no lugar da lista, com o mesmo visual (Chat.montarItem num
 * Object.create(t) com estado próprio). Ela segue ao vivo: quando o item muda no WebSocket, busca só as linhas novas
 * (GET /api/terminais/{tid}/chat/agente/{id}?desde=). Nada de timer.
 *
 * Teclado na vista: Esc volta um nível, [ e ] vão ao agente anterior e ao próximo. No rodapé, ← e → andam entre os chips.
 *
 * Depende das globais do app.js (tx, el, icone, api, toast) e do Chat (chat.js).
 */
"use strict";

const ChatTarefas = (() => {
  const ROTULO_ESTADO = { rodando: "ctRodando", concluido: "ctConcluido", falhou: "ctFalhou", parado: "ctParado" };
  const ROTULO_FASE = { feita: "ctFaseFeita", atual: "ctFaseAtual", futura: "ctFaseFutura" };

  const chave = (d) => `${d.tipo}:${d.id}`;
  const rotuloEstado = (e) => tx(ROTULO_ESTADO[e] || "ctRodando");

  function vivo(t) { return !!t.info?.vivo && !(typeof claudeSaiu === "function" && claudeSaiu(t)); }
  /** Claude saiu: o que estava rodando morreu junto (o servidor só perceberia pela inatividade, 30 min depois). */
  function ef(t, e) { return e === "rodando" && !vivo(t) ? "parado" : e; }

  function montar(t) {
    const ch = t.chat;
    const chips = el("ul", { class: "ct-chips", role: "list" });
    const rodape = el("div", { class: "ct-rodape", role: "region", "aria-label": tx("ctRodape"), hidden: true },
      el("span", { class: "ct-rodape-rot", "aria-hidden": "true" }, tx("ctRodapeCurto")), chips);
    const vista = el("section", { class: "ct-vista", hidden: true, tabindex: "-1" });
    ch.lista.after(vista);
    ch.no.append(rodape); // depois do status: entre a conversa e a caixa de mensagem
    chips.addEventListener("keydown", (ev) => andarChips(ev, chips));
    vista.addEventListener("keydown", (ev) => teclasVista(t, ev));
    ch.tarefas = { rodape, chips, vista, itens: new Map(), aberta: null };
  }

  function estado(t) { return t.chat?.tarefas || null; }

  /** Sessão nova (fork, /clear, arquivo reescrito): o servidor manda o quadro inteiro de novo. */
  function aoInicio(t) {
    const tf = estado(t);
    if (!tf) return;
    tf.itens.clear();
    if (tf.aberta) voltar(t, { focar: false });
    pintarChips(t);
  }

  function receber(t, m) {
    const tf = estado(t);
    if (!tf) return;
    if (m.todos) tf.itens.clear();
    for (const k of m.removidos || []) tf.itens.delete(k);
    const mudou = new Set();
    for (const d of m.itens || []) { tf.itens.set(chave(d), d); mudou.add(chave(d)); }
    pintarChips(t);
    if (tf.aberta) atualizarVista(t, mudou);
  }

  // ---- rodapé ---------------------------------------------------------------------------------------
  function ordenados(tf) {
    const todos = [...tf.itens.values()];
    const peso = (d) => (d.estado === "rodando" ? 0 : 2) + (d.tipo === "wf" ? 0 : 1);
    return todos.map((d, i) => [d, i]).sort((a, b) => peso(a[0]) - peso(b[0]) || a[1] - b[1]).map((x) => x[0]);
  }

  function marcaEstado(e, cls = "ct-est") {
    if (e === "rodando") return el("span", { class: "girador ct-gir", "aria-hidden": "true" });
    return icone(e === "falhou" ? "x" : e === "parado" ? "square" : "check", `ic ${cls} ${e}`);
  }

  function detalheWf(d, e = d.estado) {
    const ag = e === "rodando" ? tx("ctAgentes", { ativos: d.ativos || 0, total: d.total || 0 }) : tx("ctAgentesTotal", { n: d.total || 0 });
    return [e === "rodando" ? d.fase : null, ag].filter(Boolean).join(" · ");
  }

  function detalheSub(d) {
    return d.ultima || (d.fundo ? tx("chatSegundoPlano") : "");
  }

  /** Atualiza o chip no lugar (o botão continua o mesmo: um clique no meio de uma atualização não se perde). */
  function pintarChip(t, tf, d, b) {
    const e = ef(t, d.estado);
    const det = d.tipo === "wf" ? detalheWf(d, e) : detalheSub(d);
    const tipo = d.tipo === "wf" ? tx("ctWorkflow") : tx("ctSubagente");
    const rotulo = tx("ctChipRotulo", { tipo, nome: d.nome, estado: rotuloEstado(e), detalhe: det || "—" });
    b.dataset.estado = e;
    b.title = rotulo;
    b.setAttribute("aria-label", rotulo);
    if (tf.aberta?.chave === chave(d)) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
    const sig = JSON.stringify([e, d.nome, det]);
    if (b.dataset.sig === sig) return;
    b.dataset.sig = sig;
    b.replaceChildren(marcaEstado(e), icone(d.tipo === "wf" ? "branch" : "tunel", "ic ct-tipo"),
      el("span", { class: "ct-nome" }, d.nome), det ? el("span", { class: "ct-det" }, det) : "");
  }

  function pintarChips(t) {
    const tf = estado(t);
    if (!tf) return;
    const focada = document.activeElement?.closest?.(".ct-chip")?.dataset.chave;
    const sobra = new Map([...tf.chips.children].map((li) => [li.firstChild?.dataset.chave, li]));
    const lis = ordenados(tf).map((d) => {
      const k = chave(d);
      let li = sobra.get(k);
      sobra.delete(k);
      if (!li) {
        const b = el("button", { class: "ct-chip", type: "button", "data-chave": k, "data-tipo": d.tipo });
        b.addEventListener("click", () => abrirChip(t, k));
        li = el("li", {}, b);
      }
      pintarChip(t, tf, d, li.firstChild);
      return li;
    });
    for (const li of sobra.values()) li.remove();
    const atual = [...tf.chips.children];
    if (lis.length !== atual.length || lis.some((li, i) => li !== atual[i])) tf.chips.replaceChildren(...lis); // só se a ordem mudou
    tf.rodape.hidden = !lis.length;
    if (focada && !tf.chips.contains(document.activeElement)) tf.chips.querySelector(`.ct-chip[data-chave="${CSS.escape(focada)}"]`)?.focus();
  }

  /** Estado da aba mudou (Claude saiu, voltou): o "rodando" pode virar "parado" na tela. */
  function aoAtualizar(t) {
    const tf = estado(t);
    if (!tf || tf.vivo === vivo(t)) return;
    tf.vivo = vivo(t);
    pintarChips(t);
    if (tf.aberta) atualizarVista(t, new Set([tf.aberta.chave]));
  }

  function andarChips(ev, chips) {
    if (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft" && ev.key !== "Home" && ev.key !== "End") return;
    const bs = [...chips.querySelectorAll(".ct-chip")];
    const i = bs.indexOf(document.activeElement);
    if (i < 0) return;
    ev.preventDefault();
    const j = ev.key === "Home" ? 0 : ev.key === "End" ? bs.length - 1 : Math.max(0, Math.min(bs.length - 1, i + (ev.key === "ArrowRight" ? 1 : -1)));
    bs[j].focus();
  }

  function abrirChip(t, k) {
    const tf = estado(t);
    const d = tf?.itens.get(k);
    if (!d) return;
    if (d.tipo === "wf") abrirWorkflow(t, d.id);
    else abrirAgente(t, { id: d.id, wf: null });
  }

  // ---- vista (substitui a lista enquanto aberta) ----------------------------------------------------
  function mostrarVista(t, conteudo, aberta) {
    const ch = t.chat, tf = ch.tarefas;
    tf.aberta = aberta;
    ch.lista.hidden = true;
    tf.vista.hidden = false;
    tf.vista.replaceChildren(...conteudo);
    tf.vista.setAttribute("aria-label", aberta.rotulo);
    pintarChips(t);
  }

  function voltar(t, { focar = true } = {}) {
    const ch = t.chat, tf = ch?.tarefas;
    if (!tf?.aberta) return;
    const k = tf.aberta.chave;
    tf.aberta = null;
    tf.vista.hidden = true;
    tf.vista.replaceChildren();
    ch.lista.hidden = false;
    if (ch.noFim !== false) ch.lista.scrollTop = ch.lista.scrollHeight;
    pintarChips(t);
    if (focar) {
      const chip = tf.chips.querySelector(`.ct-chip[data-chave="${CSS.escape(k)}"]`);
      if (chip) chip.focus(); else ch.lista.focus();
    }
  }

  /** Esc: da conversa de um agente de workflow volta ao workflow; do resto, à conversa principal. */
  function subir(t) {
    const a = estado(t)?.aberta;
    if (a?.modo === "agente" && a.wf) abrirWorkflow(t, a.wf);
    else voltar(t);
  }

  function teclasVista(t, ev) {
    if (ev.target.closest?.("input, textarea, [contenteditable]")) return;
    if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); subir(t); }
    else if (ev.key === "[" || ev.key === "]") {
      const a = estado(t)?.aberta;
      if (a?.modo !== "agente") return;
      ev.preventDefault();
      vizinho(t, ev.key === "]" ? 1 : -1);
    }
  }

  function botaoVoltar(t) {
    const b = el("button", { class: "cmp-btn ct-voltar", type: "button", "aria-keyshortcuts": "Escape" },
      icone("arrow-right", "ic ct-seta-esq"), el("span", {}, tx("ctVoltar")));
    b.addEventListener("click", () => voltar(t));
    return b;
  }

  function seloEstado(e) {
    return el("span", { class: "ct-selo", "data-estado": e }, marcaEstado(e), el("span", {}, rotuloEstado(e)));
  }

  // ---- workflow: fases e agentes --------------------------------------------------------------------
  function abrirWorkflow(t, run) {
    const tf = estado(t);
    const d = tf?.itens.get(`wf:${run}`);
    if (!d) return;
    const corpo = el("div", { class: "ct-vista-corpo ct-wf" });
    const cab = el("header", { class: "ct-vista-cab" });
    mostrarVista(t, [cab, corpo], { modo: "wf", chave: `wf:${run}`, run, rotulo: tx("ctVistaWf", { nome: d.nome }) });
    pintarWorkflow(t, d, cab, corpo);
    requestAnimationFrame(() => (corpo.querySelector(".ct-ag") || tf.vista).focus());
  }

  function pintarWorkflow(t, d, cab, corpo) {
    const e = ef(t, d.estado);
    const sigCab = JSON.stringify([d.nome, e, detalheWf(d, e)]);
    if (cab.dataset.sig !== sigCab) {
      cab.dataset.sig = sigCab;
      cab.replaceChildren(
        el("div", { class: "ct-vista-nav" }, botaoVoltar(t)),
        el("div", { class: "ct-vista-tit" }, icone("branch", "ic ct-tipo"),
          el("h2", {}, d.nome), seloEstado(e),
          el("span", { class: "ct-vista-det" }, detalheWf(d, e))));
    }
    const fases = d.fases?.length ? d.fases : [{ titulo: "", estado: "atual" }];
    const nomes = new Set(fases.map((f) => f.titulo));
    const grupos = fases.map((f) => [f, (d.agentes || []).filter((a) => (a.fase || "") === f.titulo || (!f.titulo && !nomes.has(a.fase || "")))]);
    // mesma estrutura (fases e agentes): só atualiza os botões no lugar — um clique no meio de uma atualização não se perde
    const estrutura = JSON.stringify(grupos.map(([f, ags]) => [f.titulo, f.estado, ags.map((a) => a.id)]));
    if (corpo.dataset.estrutura === estrutura) {
      for (const [, ags] of grupos) for (const a of ags) {
        const b = corpo.querySelector(`.ct-ag[data-agente="${CSS.escape(a.id)}"]`);
        if (b) pintarAgente(t, a, b);
      }
      return;
    }
    corpo.dataset.estrutura = estrutura;
    const focado = document.activeElement?.closest?.(".ct-ag")?.dataset.agente;
    corpo.replaceChildren(...grupos.map(([f, ags]) => el("section", { class: "ct-fase", "data-estado": f.estado },
      el("h3", { class: "ct-fase-tit" },
        el("span", { class: "ct-fase-marca", "aria-hidden": "true" }),
        el("span", {}, f.titulo || tx("ctSemFase")),
        el("span", { class: "ct-fase-est" }, tx(ROTULO_FASE[f.estado] || "ctFaseFutura"))),
      ags.length
        ? el("ul", { class: "ct-ags", role: "list" }, ...ags.map((a) => el("li", {}, botaoAgente(t, d, a))))
        : el("p", { class: "ct-vazio" }, tx("ctSemAgentes")))));
    if (focado) corpo.querySelector(`.ct-ag[data-agente="${CSS.escape(focado)}"]`)?.focus();
  }

  function pintarAgente(t, a, b) {
    const e = ef(t, a.estado);
    const det = [a.ultima, a.acoes ? tx("chatSubAcoes", { n: a.acoes }) : null].filter(Boolean).join(" · ");
    b.dataset.estado = e;
    b.title = det || a.rotulo;
    b.setAttribute("aria-label", tx("ctAbrirAgente", { nome: a.rotulo, estado: rotuloEstado(e) }));
    const sig = JSON.stringify([e, a.rotulo, det]);
    if (b.dataset.sig === sig) return;
    b.dataset.sig = sig;
    b.replaceChildren(marcaEstado(e), el("span", { class: "ct-nome" }, a.rotulo), det ? el("span", { class: "ct-det", title: det }, det) : "",
      icone("chevron", "ic ct-ag-ir"));
  }

  function botaoAgente(t, d, a) {
    const b = el("button", { class: "ct-ag", type: "button", "data-agente": a.id });
    pintarAgente(t, a, b);
    b.addEventListener("click", () => abrirAgente(t, { id: a.id, wf: d.id }));
    return b;
  }

  // ---- conversa de um agente (só leitura) -----------------------------------------------------------
  /** Os agentes "irmãos" para anterior/próximo: os do workflow, ou os subagentes do rodapé. */
  function sequencia(t, wf) {
    const tf = estado(t);
    if (wf) {
      const d = tf.itens.get(`wf:${wf}`);
      return (d?.agentes || []).map((a) => ({ id: a.id, wf, nome: a.rotulo, estado: ef(t, a.estado), acoes: a.acoes, ultima: a.ultima, tam: a.tam }));
    }
    return ordenados(tf).filter((d) => d.tipo === "sub").map((d) => ({ id: d.id, wf: null, nome: d.nome, estado: ef(t, d.estado), acoes: d.acoes, ultima: d.ultima, tam: d.tam }));
  }

  function vizinho(t, passo) {
    const a = estado(t)?.aberta;
    if (a?.modo !== "agente") return;
    const seq = sequencia(t, a.wf);
    const i = seq.findIndex((x) => x.id === a.id);
    const alvo = seq[i + passo];
    if (alvo) abrirAgente(t, { id: alvo.id, wf: alvo.wf });
  }

  function novoEstadoVista(lista) {
    return { lista, nos: new Map(), subs: new Map(), subsPorUso: new Map(), seq: 0, seqUser: 0, ultimoTipo: null,
      carregandoAntes: false, pedidos: [], noFim: true };
  }

  function abrirAgente(t, { id, wf }) {
    const tf = estado(t);
    if (!tf) return;
    const seq = sequencia(t, wf);
    const i = seq.findIndex((x) => x.id === id);
    const info = seq[i] || { id, wf, nome: id, estado: "rodando" };
    const lista = el("div", { class: "cmp-chat-lista ct-ag-lista", tabindex: "-1", "aria-label": tx("ctConversaDe", { nome: info.nome }) });
    lista.addEventListener("contextmenu", (ev) => Chat.menuCopiar(ev, lista)); // Copiar / Copiar mensagem, como na conversa principal
    const antes = el("div", { class: "cmp-chat-antes", hidden: true });
    const btAntes = el("button", { class: "cmp-btn", type: "button" }, icone("chevron-up"), el("span", {}, tx("chatAnteriores")));
    antes.append(btAntes);
    lista.append(antes, el("p", { class: "cmp-chat-vazio ct-carregando" }, tx("ctCarregando")));
    const tv = Object.create(t);
    tv.chat = novoEstadoVista(lista);
    const aberta = {
      modo: "agente", chave: wf ? `wf:${wf}` : `sub:${id}`, id, wf, tv, lista, fim: 0, inicio: 0,
      buscando: false, denovo: false, ultimo: JSON.stringify([info.estado, info.acoes, info.ultima, info.tam]),
      rotulo: tx("ctConversaDe", { nome: info.nome }),
    };
    const ant = el("button", { class: "btn-icone ct-nav-btn", type: "button", "aria-keyshortcuts": "[", title: tx("ctAnterior") + " ([)", "aria-label": tx("ctAnterior"), disabled: i <= 0 }, icone("chevron", "ic ct-seta-esq"));
    const prox = el("button", { class: "btn-icone ct-nav-btn", type: "button", "aria-keyshortcuts": "]", title: tx("ctProximo") + " (])", "aria-label": tx("ctProximo"), disabled: i < 0 || i >= seq.length - 1 }, icone("chevron"));
    ant.addEventListener("click", () => vizinho(t, -1));
    prox.addEventListener("click", () => vizinho(t, 1));
    const nav = el("div", { class: "ct-vista-nav" }, botaoVoltar(t));
    if (wf) {
      const d = tf.itens.get(`wf:${wf}`);
      const bWf = el("button", { class: "cmp-btn", type: "button" }, icone("branch"), el("span", {}, d?.nome || tx("ctWorkflow")));
      bWf.title = tx("ctVoltarWf");
      bWf.addEventListener("click", () => abrirWorkflow(t, wf));
      nav.append(el("span", { class: "ct-migalha", "aria-hidden": "true" }, "/"), bWf);
    }
    nav.append(el("span", { class: "cmp-esp" }),
      seq.length > 1 && i >= 0 ? el("span", { class: "ct-pos" }, tx("ctPosicao", { i: i + 1, n: seq.length })) : null, ant, prox);
    const selo = el("span", { class: "ct-selo-slot" }, seloEstado(info.estado));
    const cab = el("header", { class: "ct-vista-cab" }, nav,
      el("div", { class: "ct-vista-tit" }, icone(wf ? "branch" : "tunel", "ic ct-tipo"), el("h2", {}, info.nome), selo,
        el("span", { class: "ct-vista-det ct-so-leitura" }, tx("ctSoLeitura"))));
    aberta.selo = selo;
    btAntes.addEventListener("click", () => carregarAntes(t, aberta, btAntes, antes));
    mostrarVista(t, [cab, lista], aberta);
    requestAnimationFrame(() => (estado(t)?.aberta === aberta) && lista.focus());
    carregar(t, aberta, antes);
  }

  function urlAgente(t, a, extra = "") {
    const q = a.wf ? `?wf=${encodeURIComponent(a.wf)}` : "?";
    return `/api/terminais/${encodeURIComponent(t.info.tid)}/chat/agente/${encodeURIComponent(a.id)}${q}${extra ? (a.wf ? "&" : "") + extra : ""}`;
  }

  function rotularPedidos(nos) {
    // a 1ª mensagem "de usuário" de um subagente é o pedido de quem o lançou, não você
    for (const n of nos) n.querySelector?.(".papel.user")?.replaceChildren(tx("ctPedido"));
  }

  /** Desenha os itens em `destino` (a própria lista, ao vivo, para emendar no bloco de passos aberto) ou num fragmento. */
  function montarTodos(a, itens, destino = document.createDocumentFragment()) {
    const nos = [];
    for (const it of itens || []) { const n = Chat.montarItem(a.tv, it); if (n) nos.push(n); }
    rotularPedidos(nos);
    Chat.anexar(a.tv, destino, nos); // junta as ferramentas em passos, como na conversa principal
    return destino === a.lista ? nos : [...destino.children];
  }

  function encerrarSeParado(t, a) {
    const info = sequencia(t, a.wf).find((x) => x.id === a.id);
    if (info && info.estado !== "rodando") Chat.pararSemResultado(a.tv);
  }

  async function carregar(t, a, antes) {
    let r;
    try { r = await api("GET", urlAgente(t, a)); }
    catch {
      if (estado(t)?.aberta !== a) return;
      a.lista.querySelector(".ct-carregando")?.replaceChildren(tx("ctErro"));
      return;
    }
    if (estado(t)?.aberta !== a) return;
    a.lista.querySelector(".ct-carregando")?.remove();
    const nos = montarTodos(a, r.itens);
    a.lista.append(...nos);
    if (!nos.length) a.lista.append(el("p", { class: "cmp-chat-vazio" }, tx("ctSemConversa")));
    a.fim = r.fim || 0;
    a.inicio = r.inicio || 0;
    antes.hidden = !(a.inicio > 0);
    encerrarSeParado(t, a);
    a.lista.scrollTop = a.lista.scrollHeight;
    if (a.denovo) { a.denovo = false; buscarNovas(t, a); }
  }

  async function carregarAntes(t, a, bt, barra) {
    if (a.tv.chat.carregandoAntes || !(a.inicio > 0)) return;
    a.tv.chat.carregandoAntes = true;
    bt.disabled = true;
    try {
      const r = await api("GET", urlAgente(t, a, `antes_de=${a.inicio}`));
      if (estado(t)?.aberta !== a) return;
      const altura = a.lista.scrollHeight;
      const tipoDepois = a.tv.chat.ultimoTipo;
      a.tv.chat.ultimoTipo = null;
      const nos = montarTodos(a, r.itens);
      a.tv.chat.ultimoTipo = tipoDepois;
      barra.after(...nos);
      a.inicio = r.inicio || 0;
      barra.hidden = !(a.inicio > 0);
      a.lista.scrollTop += a.lista.scrollHeight - altura;
    } catch {
      toast(tx("chatAnterioresErro"), "erro");
    } finally {
      a.tv.chat.carregandoAntes = false;
      bt.disabled = false;
    }
  }

  /** O agente mudou no WebSocket: só as linhas novas (uma busca por vez; outra mudança no meio pede mais uma). */
  async function buscarNovas(t, a) {
    if (a.buscando || !a.fim) { a.denovo = true; return; }
    a.buscando = true;
    try {
      const r = await api("GET", urlAgente(t, a, `desde=${a.fim}`));
      if (estado(t)?.aberta !== a) return;
      if (r.reinicio) { abrirAgente(t, { id: a.id, wf: a.wf }); return; }
      const perto = a.lista.scrollHeight - a.lista.scrollTop - a.lista.clientHeight < 80;
      const nos = montarTodos(a, r.itens, a.lista);
      if (nos.length) a.lista.querySelector(":scope > .cmp-chat-vazio")?.remove();
      a.fim = r.fim || a.fim;
      encerrarSeParado(t, a);
      if (perto) a.lista.scrollTop = a.lista.scrollHeight;
    } catch { /* a próxima mudança tenta de novo */ }
    finally {
      a.buscando = false;
      if (a.denovo && estado(t)?.aberta === a) { a.denovo = false; buscarNovas(t, a); }
    }
  }

  function atualizarVista(t, mudou) {
    const tf = estado(t), a = tf.aberta;
    if (!mudou.has(a.chave)) {
      if (!tf.itens.has(a.chave) && a.modo === "wf") voltar(t); // saiu do quadro (sessão trocou)
      return;
    }
    if (a.modo === "wf") {
      const d = tf.itens.get(a.chave);
      const cab = tf.vista.querySelector(".ct-vista-cab"), corpo = tf.vista.querySelector(".ct-wf");
      if (d && cab && corpo) pintarWorkflow(t, d, cab, corpo);
      return;
    }
    const info = sequencia(t, a.wf).find((x) => x.id === a.id);
    if (!info) return;
    const sig = JSON.stringify([info.estado, info.acoes, info.ultima, info.tam]);
    if (sig === a.ultimo) return;
    a.ultimo = sig;
    a.selo.replaceChildren(seloEstado(info.estado));
    buscarNovas(t, a);
  }

  return { montar, aoInicio, receber, voltar, aoAtualizar };
})();
