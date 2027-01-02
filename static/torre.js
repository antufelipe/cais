/*
 * Modo Torre — todas as abas numa tela só, e responder dali mesmo.
 *
 *   Esperando você   permissões, perguntas dos agentes, erros e cartões com pergunta: cada um com os botões da resposta
 *   Linha do tempo   uma faixa por aba com o que ela fez nas últimas horas; a linha abre o último pedido, a última
 *                    resposta, a fila e uma caixa para mandar mensagem sem trocar de aba
 *   Assuntos         os cartões que os agentes mantêm (ferramenta `assunto` do MCP cais, ou o plugin torre)
 *   O que aconteceu  terminou, pediu você, falhou, bateu no limite: do mais novo ao mais velho
 *
 * O estado das abas é o mesmo das Partidas (estado.terminais, tabela ESTADOS do app.js); GET /api/torre traz o resto.
 * Com a Torre aberta o servidor segura os pedidos de permissão para o clique daqui (co/server.py, a_vista).
 *
 * Âmbar só em quem espera AGORA (One Lamp): esperas que já passaram ficam em tinta na linha do tempo.
 * Texto de agente é dado: só entra na página por textContent (el/append).
 *
 * Depende das globais do app.js, de Chat.cartaoDe (chat.js) e de Compositor.linhasDaFila (compositor.js).
 */
"use strict";

(() => {
  const CICLO_MS = 5000;
  const JANELAS = [1, 3, 6, 24];
  const CHAVE_HORAS = "co-torre-horas", CHAVE_VISITA = "co-torre-visita";
  const tw = {
    raiz: null, aberta: false, dados: null, horas: 6, hub: null, timer: 0, debounce: 0, buscando: false, denovo: false,
    focoAntes: null, linhas: new Map(), acoes: new Map(), prontas: new Map(), rascunhos: new Map(), tiradas: new Set(), abertas: new Set(), visita: 0, perguntas: null, partes: null,
  };

  // =====================================================================
  // utilitários
  // =====================================================================
  const enc = encodeURIComponent;
  const hhmm = (s) => new Date(s * 1000).toLocaleTimeString(idiomaAtual(), { hour: "2-digit", minute: "2-digit" });
  const visivel = (t) => t.info.modo !== "shell" && (tw.hub == null || t.info.hub_id === tw.hub);
  const projetoDe = (t) => t.info.hub_nome || "";
  function dur(s) {
    s = Math.max(0, Math.round(s));
    if (s < 60) return `${s} s`;
    const m = Math.floor(s / 60);
    if (m >= 48 * 60) return `${Math.floor(m / 1440)} d`; // como na lateral
    return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")}`;
  }
  const botao = (rot, fn, { classe = "", ic = null, titulo = null } = {}) =>
    el("button", { class: `btn btn-sm ${classe}`.trim(), type: "button", title: titulo || undefined, onclick: fn }, ic ? icone(ic) : null, rot);
  async function chamar(metodo, rota, corpo, ok = null) {
    try { const r = await api(metodo, rota, corpo); if (ok) toast(ok, "ok", { duracao: 2200 }); return r ?? {}; }
    catch (e) { toast(e.message, e.status === 409 ? "aviso" : "erro"); return null; }
    finally { buscar(); window.TorrePainel?.atualizar(); }
  }
  // Os mesmos cartões servem a Torre do painel direito (torre-painel.js). Lá a aba já está à vista: o título e o
  // "Ver a aba" seriam repetição.
  let noPainel = false;
  function paraPainel(fn) {
    const antes = noPainel;
    noPainel = true;
    try { return fn(); } finally { noPainel = antes; }
  }
  const botaoVer = (tid, op = { classe: "btn-fantasma", ic: "arrow-right" }) => (noPainel ? null : botao(tx("twVerAba"), () => verAba(tid), op));
  function verAba(tid) {
    fechar({ foco: false });
    ativarAba(tid);
  }
  /** Troca os filhos só quando mudou (`sig`) e sem roubar o foco de quem está escrevendo ou clicando ali dentro. */
  function pintar(no, sig, montarFilhos) {
    sig = JSON.stringify([sig, idiomaAtual()]);
    if (no.dataset.sig === sig) return;
    no.dataset.sig = sig;
    no.replaceChildren(...montarFilhos().filter(Boolean));
  }

  // =====================================================================
  // montagem
  // =====================================================================
  function montar() {
    const area = document.querySelector(".area");
    if (!area || tw.raiz || MODO_JANELA) return;
    const h = Number(armazenamento.ler(CHAVE_HORAS));
    if (JANELAS.includes(h)) tw.horas = h;
    tw.visita = Number(armazenamento.ler(CHAVE_VISITA)) || 0;
    tw.raiz = el("section", { class: "tw-sala", id: "torre-sala", hidden: true, tabindex: "-1", "aria-labelledby": "tw-titulo" });
    tw.raiz.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape" || ev.defaultPrevented) return;
      const campo = ev.target.closest?.("textarea, input");
      if (campo && campo.value) return;
      ev.preventDefault();
      fechar();
    });
    area.append(tw.raiz);
    document.getElementById("btn-torre")?.addEventListener("click", alternar);
    contarPerguntas(true);
  }

  function montarSala() {
    const p = (classe, extra = {}) => el("div", { class: classe, ...extra });
    const x = tw.partes = {
      cab: el("header", { class: "tw-cab" }), limite: p("tw-limite", { hidden: true, role: "status" }),
      voceTit: el("h3"), voce: p("tw-voce"), terminouSec: null, terminouTit: el("h3"), terminou: p("tw-voce"), linhaTit: p("tw-sec-cab"), eixo: p("tw-eixo", { "aria-hidden": "true" }),
      linhas: el("ul", { class: "tw-linhas" }), assuntosTit: p("tw-sec-cab"), assuntos: p("tw-assuntos"),
      feedTit: el("h3"), feed: el("ol", { class: "tw-feed" }),
    };
    tw.raiz.replaceChildren(x.cab, x.limite, el("div", { class: "tw-corpo" },
      el("div", { class: "tw-principal" },
        el("section", { class: "tw-sec" }, el("div", { class: "tw-sec-cab" }, x.voceTit), x.voce),
        x.terminouSec = el("section", { class: "tw-sec", hidden: true }, el("div", { class: "tw-sec-cab" }, x.terminouTit, el("p", { class: "tw-sub" }, tx("twTerminouSub"))), x.terminou),
        el("section", { class: "tw-sec" }, x.linhaTit, x.eixo, x.linhas),
        el("section", { class: "tw-sec" }, x.assuntosTit, x.assuntos)),
      el("aside", { class: "tw-lado" }, el("div", { class: "tw-sec-cab" }, x.feedTit), x.feed)));
  }

  // =====================================================================
  // abrir, fechar, buscar
  // =====================================================================
  function abrir() {
    montar();
    if (!tw.raiz || tw.aberta) return;
    window.OpenBot?.fechar();
    tw.focoAntes = document.activeElement;
    tw.aberta = true;
    tw.calma = false; // até a primeira carga chegar só a entrada da sala se move; depois, só o que mudar
    if (!tw.partes) montarSala();
    tw.raiz.hidden = false;
    document.getElementById("btn-torre")?.setAttribute("aria-pressed", "true");
    render();
    for (const no of tw.raiz.children) chegar(no, { y: 8, de: .3 }); // só o conteúdo: o fundo cobre a tela já, sem misturar textos
    buscar();
    clearInterval(tw.timer);
    tw.timer = setInterval(buscar, CICLO_MS);
    requestAnimationFrame(() => tw.raiz.focus({ preventScroll: true }));
  }

  function fechar({ foco = true } = {}) {
    if (!tw.aberta) return;
    tw.aberta = false;
    tw.raiz.hidden = true;
    clearInterval(tw.timer);
    tw.visita = Date.now() / 1000;
    armazenamento.gravar(CHAVE_VISITA, String(tw.visita));
    document.getElementById("btn-torre")?.setAttribute("aria-pressed", "false");
    api("DELETE", "/api/torre/vista").catch(() => {}); // as permissões voltam ao terminal já, sem esperar o prazo
    const f = tw.focoAntes;
    tw.focoAntes = null;
    if (foco && f && document.contains(f)) f.focus?.({ preventScroll: true });
  }
  const alternar = () => (tw.aberta ? fechar() : abrir());

  async function buscar() {
    if (!tw.aberta) return;
    if (tw.buscando) { tw.denovo = true; return; }
    tw.buscando = true;
    try {
      // sem servidor: o banner de conexão já diz. Só a chamada fica muda: erro de desenho tem de aparecer no console.
      const d = await api("GET", `/api/torre?horas=${tw.horas}&vista=1`).catch(() => null);
      if (!d) return;
      tw.dados = d;
      guardarPerguntas(d.assuntos);
      if (tw.aberta) { render(); tw.calma = true; }
      else api("DELETE", "/api/torre/vista").catch(() => {}); // fechou no meio: a resposta religou a vista
    } finally {
      tw.buscando = false;
      if (tw.denovo) { tw.denovo = false; buscar(); }
    }
  }

  /** Push do servidor: aberta, busca de novo; fechada, só interessa pergunta nova num cartão. */
  function aoPush(m) {
    if (!tw.raiz || !m) return;
    if (tw.aberta) {
      clearTimeout(tw.debounce);
      tw.debounce = setTimeout(buscar, 250);
    } else if (m.tipo === "assunto") contarPerguntas(false);
  }
  function aoSincronizar() { if (tw.aberta) render(); }

  // ---- perguntas em cartões: selo do botão e aviso com a Torre fechada ----
  function guardarPerguntas(lista) {
    const abertas = (lista || []).filter((a) => a.coluna === "voce");
    tw.perguntas = new Map(abertas.map((a) => [`${a.id}|${a.pergunta}`, a]));
    const n = document.getElementById("btn-torre-n");
    if (n) { n.hidden = !abertas.length; n.textContent = String(abertas.length); n.title = txp("twPerguntasN", abertas.length); }
    return tw.perguntas;
  }
  async function contarPerguntas(inicial) {
    const antes = tw.perguntas || new Map();
    let d;
    try { d = await api("GET", "/api/torre?horas=1"); } catch { return; }
    for (const [chave, a] of guardarPerguntas(d.assuntos)) {
      if (inicial || antes.has(chave)) continue;
      toast(tx("twPerguntaNova", { titulo: a.titulo }), "precisa", { sub: a.pergunta, acao: { rotulo: tx("twAbrir"), fn: abrir } });
    }
  }

  // =====================================================================
  // desenho
  // =====================================================================
  function render() {
    if (!tw.aberta || !tw.partes) return;
    const lista = partidasOrdenadas().filter(({ t }) => visivel(t));
    renderCab(lista);
    renderLimite(lista);
    renderVoce(lista);
    renderTerminou(lista);
    renderLinhas(lista);
    renderAssuntos();
    renderFeed();
  }

  function renderCab(lista) {
    const n = contarEstados(lista.map(({ t }) => t));
    const trabalho = lista.reduce((s, { t }) => s + (tw.dados?.abas[t.info.tid]?.trabalhou_s || 0), 0);
    const projetos = [...new Map([...estado.terminais.values()].filter((t) => t.info.modo !== "shell").map((t) => [t.info.hub_id, projetoDe(t)]))];
    if (tw.hub != null && !projetos.some(([id]) => id === tw.hub)) tw.hub = null;
    pintar(tw.partes.cab, [n, Math.round(trabalho / 60), projetos, tw.hub, tw.horas], () => {
      const sel = projetos.length > 1 ? el("select", { class: "tw-projeto", "aria-label": tx("twProjeto"), onchange: (ev) => { tw.hub = ev.target.value ? Number(ev.target.value) : null; render(); } },
        el("option", { value: "" }, tx("twTodosProjetos")),
        ...projetos.map(([id, nome]) => el("option", { value: String(id), selected: id === tw.hub }, nome || "—"))) : null;
      const partes = [
        n.ativo + n.subag ? el("span", { class: "tw-n-ativo" }, txp("ativas", n.ativo + n.subag)) : null,
        n.pronto ? el("span", { class: "tw-n-pronto" }, txp("prontas", n.pronto)) : null,
        trabalho >= 60 ? el("span", { title: tx("twTrabalhoDica") }, tx("twTrabalho", { t: dur(trabalho), h: tw.horas })) : null,
      ].filter(Boolean);
      return [
        icone("torre"), el("h2", { id: "tw-titulo" }, tx("twTorre")),
        el("p", { class: "tw-resumo" }, ...partes.flatMap((x, i) => (i ? [" · ", x] : [x]))),
        el("span", { class: "tw-folga" }), sel,
        el("div", { class: "segmentado tw-janela", role: "radiogroup", "aria-label": tx("twJanela") }, ...JANELAS.map((h) =>
          el("button", { type: "button", role: "radio", "aria-checked": h === tw.horas ? "true" : "false", onclick: () => { tw.horas = h; armazenamento.gravar(CHAVE_HORAS, String(h)); buscar(); render(); } }, `${h} h`))),
        botao(tx("twFechar"), () => fechar(), { classe: "btn-fantasma", ic: "x", titulo: `${tx("twFechar")} (Esc)` }),
      ];
    });
  }

  function renderLimite(lista) {
    const paradas = lista.filter(({ k }) => k === "limite");
    const no = tw.partes.limite;
    no.hidden = !paradas.length;
    if (!paradas.length) return;
    const volta = limiteAtual();
    const falta = Math.max(0, (Date.parse(volta || "") - Date.now()) / 1000) || 0;
    const naFila = paradas.reduce((s, { t }) => s + (t.info.fila || []).length, 0);
    pintar(no, [paradas.length, volta, Math.ceil(falta / 60), naFila], () => [icone("pause"),
      el("strong", {}, txp("twLimite", paradas.length, { hora: horaDaVolta(volta) })),
      el("span", {}, `${falta >= 60 ? tx("twLimiteFalta", { t: dur(falta) }) : tx("twLimiteJa")}${naFila ? ` ${txp("twLimiteFila", naFila)}` : ""}`)]);
  }

  // ---- esperando você -------------------------------------------------------------------------------
  function cabecalhoDe(t, k) {
    if (noPainel) return el("div", { class: "tw-acao-cab" }, celulaCodigo(k), el("strong", {}, rotuloEstado(t, k)));
    return el("div", { class: "tw-acao-cab" }, celulaCodigo(k), el("strong", {}, tituloPartida(t)), el("span", { class: "tw-sub" }, projetoDe(t)));
  }

  /** A mensagem vai pela fila da aba. Só se dá por enviada depois de a tela saber disso: o cartão passa direto da pergunta
   *  para "Enviado", sem voltar por um instante ao que era. Falhou: null, e o texto continua no campo. */
  async function mandarParaAba(t, texto) {
    const r = await chamar("POST", `/api/terminais/${enc(t.info.tid)}/fila`, { texto });
    if (!r) return null;
    saiu(`t${t.info.tid}`, texto);
    await sincronizarTerminais();
    return r;
  }
  const camposDe = (chave) => [...document.querySelectorAll(`textarea[data-chave="${chave}"]`)];
  /** O mesmo cartão pode ter campo na sala e no painel por baixo dela: todos mostram o rascunho de agora. `menos`: o de quem
   *  digita. O que está enviando (`disabled`) fica como está até a resposta. Sem evento de input: ele é de quem escreve, e faria
   *  o texto de um campo valer pelos outros. */
  const espelhar = (chave, menos = null) => { for (const c of camposDe(chave)) if (c !== menos && !c.disabled) c._pegar(); };
  const indo = new Set(); // chave|texto em envio: o Enter no outro campo do cartão, com o mesmo texto, não manda de novo
  /** Mandou: o texto sai do campo na resposta do servidor, e só ele. Depois disso, o que houver ali é outra coisa: o que a
   *  pessoa escreveu e não mandou, ou o que o Tirar acabou de devolver. */
  function saiu(chave, texto) {
    const mesmo = (x) => x.trim() === texto.trim();
    indo.delete(`${chave}|${texto.trim()}`);
    if (mesmo(tw.rascunhos.get(chave) || "")) tw.rascunhos.delete(chave);
    for (const c of camposDe(chave)) if (!c.disabled || mesmo(c.value)) c._pegar();
  }
  /** O texto de volta ao campo daquela pergunta, na frente do que já estiver escrito nele. `fica`: o `ondeEstou` do clique. O foco só
   *  vai junto se a pessoa não foi para outro campo. `voltar`: refaz o cartão. O campo pode só existir depois de a tela saber que a
   *  mensagem saiu da fila: o foco espera por ele. */
  async function devolver(chave, texto, fica, voltar = null) {
    const ja = tw.rascunhos.get(chave) || "";
    const junto = ja.trim() && ja.trim() !== texto.trim() ? `${texto}\n${ja}` : texto;
    tw.rascunhos.set(chave, junto);
    espelhar(chave);
    voltar?.();
    await sincronizarTerminais();
    if (tw.aberta) render();
    window.TorrePainel?.render();
    for (let i = 0; i < 20; i++) { // uma leitura que saiu antes do Tirar pode chegar agora e esconder o campo até a próxima
      if (!fica()) return;
      const vistos = camposDe(chave).filter((c) => c.offsetWidth);
      if (vistos.length) { (vistos.find((c) => fica.area?.contains(c)) || vistos[0]).focus({ preventScroll: true }); return; }
      await new Promise((r) => setTimeout(r, 50));
    }
  }

  /** Respondida ou mandada daqui, e ainda a caminho do agente: o que foi, por que espera, e Tirar (o texto volta ao campo
   *  `chave`). */
  function aviso(t, m, chave, rotulo, voltar) {
    const tirar = async () => {
      const fica = ondeEstou();
      const texto = m.cortada ? await Compositor.textoInteiro(t, m) : m.texto; // antes de tirar: depois não há mais de onde ler
      if (texto == null || !await chamar("DELETE", `/api/terminais/${enc(t.info.tid)}/fila/${m.id}`)) return;
      tw.tiradas.add(m.id);
      await devolver(chave, texto, fica, voltar);
    };
    return [el("p", { class: "tw-enviada-txt" }, icone("send"), el("span", {}, el("strong", {}, rotulo), " ", m.texto + (m.cortada ? "…" : ""))),
      el("div", { class: "tw-botoes tw-rodape" }, el("span", { class: "tw-sub tw-enviada-mot", role: "status" }, Compositor.motivoDaFila(t, m)),
        m.situacao === "espera" ? botao(tx("filaTirar"), tirar, { classe: "btn-fantasma", titulo: tx("twTirarDica") }) : null, botaoVer(t.info.tid))];
  }
  const cartaoEnviada = (t, m, sobre) => el("div", { class: "tw-acao tw-enviada" }, cabecalhoDe(t, codigoPartida(t)), el("p", { class: "tw-acao-txt" }, sobre),
    ...aviso(t, m, `t${t.info.tid}`, t.info.respondendo ? tx("twRespostaEnviada") : tx("twMensagemEnviada")));
  const chaveEnviada = (t, m) => `m${t.info.tid}|${m.id}|${m.situacao}|${m.motivo}`;

  /** A resposta de um cartão de assunto enquanto está na fila: a situação dela é a da fila da aba, que chega antes. */
  const respostaDoCartao = (a) => {
    const t = a.resposta && estado.terminais.get(a.tid), m = t && (t.info.fila || []).find((x) => x.id === a.resposta.id);
    return m ? { t, m: { ...m, texto: a.resposta.texto, cortada: false } } : null;
  };
  const avisoDoAssunto = (a) => { const r = a.coluna === "andando" && respostaDoCartao(a); return r ? aviso(r.t, r.m, `a${a.id}`, tx("twRespostaEnviada"), () => refazer(a, { coluna: "voce", resposta: null })) : []; };
  /** O cartão já no estado novo, sem esperar a próxima leitura da Torre. Vale o de agora, na sala e no painel: `a` é o da
   *  leitura em que o cartão foi desenhado, e pode ter vindo outra depois. */
  function refazer(a, campos) {
    for (const x of [a, ...(tw.dados?.assuntos || []), ...(window.TorrePainel?._pn.dados?.assuntos || [])]) if (x.id === a.id) Object.assign(x, campos);
    if (tw.aberta) render();
    window.TorrePainel?.render();
  }

  /** Respondidas que ainda não chegaram ao agente: ficam no lugar da pergunta, sem contar como algo que espera você. */
  function enviadas(lista, lista2 = []) {
    const abas = lista.filter(({ t, k }) => t.info.respondendo && (["pronto", "livre"].includes(k) ? aCaminho(t) : aCaminho(t)?.situacao === "enviando"))
      .map(({ t }) => [chaveEnviada(t, aCaminho(t)), () => cartaoEnviada(t, aCaminho(t), t.info.respondendo.texto), t]);
    const cartoes = lista2.map((a) => [a, a.coluna === "andando" && respostaDoCartao(a)]).filter(([, r]) => r).map(([a, { t, m }]) => [`${chaveEnviada(t, m)}|a${a.id}`,
      () => el("div", { class: "tw-acao tw-enviada" }, cabecalhoDoAssunto(a), el("p", { class: "tw-acao-txt" }, a.pergunta), ...avisoDoAssunto(a)), a]);
    return [...abas, ...cartoes];
  }

  /** O que não chegou ao agente (sem confirmação, conversa trocada, app reiniciado) e o que ficou preso atrás: o texto fica no
   *  cartão, com o que fazer. */
  const retidas = (t) => { const m = (t.info.fila || []).filter((x) => !x.de); return m.some((x) => x.situacao === "retida") ? m : []; };
  const retidasDoCartao = (a) => { const r = a.coluna === "voce" && respostaDoCartao(a); return r ? retidas(r.t) : []; };
  function naoChegou(t, chave, temCampo = true) {
    const itens = retidas(t);
    if (!itens.length || (noPainel && Chat.ligado(t))) return null; // no Chat a lista já está em cima da caixa
    const doAssunto = chave[0] === "a"; // ali só a resposta dele volta ao campo; o que está junto na fila é outra conversa
    return el("div", { class: "tl-fila tw-retida" }, ...Compositor.linhasDaFila(t, null, itens, (m) => (!temCampo || (doAssunto && `a${m.assunto}` !== chave) ? null
      : (texto, fica) => devolver(chave, doAssunto ? texto.replace(/^\[.*?\] /, "") : texto, fica))));
  }

  /** Terminou e você ainda não olhou: a última resposta, uma caixa para seguir dali e "Visto". */
  function cartaoTerminou(t, resposta) {
    const tid = t.info.tid;
    const pode = t.info.vivo && !claudeSaiu(t) && !abaBasica(t);
    return el("div", { class: "tw-acao tw-terminou" }, cabecalhoDe(t, "pronto"),
      el("p", { class: "tw-acao-resp" }, resposta || rotuloEstado(t, "pronto")), naoChegou(t, `t${tid}`, pode),
      pode ? campo(`t${tid}`, tx("twMandarDica"), (texto) => mandarParaAba(t, texto), tx("twMandar")) : null,
      el("div", { class: "tw-botoes tw-rodape" },
        botao(tx("twVisto"), () => { marcarVisto(t); render(); }, { ic: "check", titulo: tx("twVistoDica") }),
        botao(tx("twVerAba"), () => verAba(tid), { classe: "btn-fantasma", ic: "arrow-right" })));
  }

  /** "Continue de onde parou", na frente do que estiver retido na fila. */
  async function pedirContinuar(t) {
    const r = await chamar("POST", `/api/terminais/${enc(t.info.tid)}/fila`, { texto: tx("twContinuarTexto") });
    if (r) await chamar("POST", `/api/terminais/${enc(t.info.tid)}/fila/${r.id}/agora`, {}, tx("twEnviada"));
  }

  function cartaoErro(t) {
    const continuar = () => pedirContinuar(t);
    return el("div", { class: "tw-acao" }, cabecalhoDe(t, "erro"), el("p", { class: "tw-acao-txt" }, detalheDe(t.info) || rotuloEstado(t, "erro")),
      el("div", { class: "tw-botoes" }, claudeSaiu(t) ? null : botao(tx("twContinuar"), continuar, { ic: "play", titulo: tx("twContinuarDica") }),
        botao(tx("dispensar"), () => dispensarErro(t), { titulo: tx("dispensarErroDica") }), botaoVer(t.info.tid, { ic: "arrow-right" })));
  }

  /** A aba voltou, mas o último pedido tinha sido cortado: sem isto ela parece livre e o trabalho fica pela metade. */
  function cartaoCortado(t) {
    const tid = t.info.tid;
    const visto = () => chamar("POST", `/api/terminais/${enc(tid)}/dispensado`, { estado_desde: t.info.estado_desde });
    const continuar = () => pedirContinuar(t);
    return el("div", { class: "tw-acao" }, cabecalhoDe(t, codigoPartida(t)), el("p", { class: "tw-acao-txt" }, tx("detalheCortado")),
      t.info.cortado.prompt ? el("p", { class: "tw-acao-resp" }, t.info.cortado.prompt) : null,
      el("div", { class: "tw-botoes" }, botao(tx("twContinuar"), continuar, { ic: "play", titulo: tx("twContinuarDica") }),
        botao(tx("dispensar"), visto, { titulo: tx("twCortadoDispensarDica") }), botaoVer(tid)));
  }

  /** A resposta acabou numa pergunta: sem isto a aba parece livre e a pergunta fica esperando em silêncio. */
  function cartaoResposta(t) {
    const tid = t.info.tid;
    const pode = t.info.vivo && !abaBasica(t);
    const dispensar = () => chamar("POST", `/api/terminais/${enc(tid)}/dispensado`, { estado_desde: t.info.estado_desde });
    return el("div", { class: "tw-acao" }, cabecalhoDe(t, codigoPartida(t)), el("p", { class: "tw-acao-txt" }, t.info.pergunta.texto), naoChegou(t, `t${tid}`, pode),
      pode ? campo(`t${tid}`, tx("twResponderDica"), (texto) => mandarParaAba(t, texto), tx("twResponder")) : null,
      el("div", { class: "tw-botoes tw-rodape" },
        botao(tx("dispensar"), dispensar, { classe: "btn-fantasma", titulo: tx("twRespostaDispensarDica") }), botaoVer(tid)));
  }

  function responder(a, texto) {
    if (!texto.trim()) return null;
    return chamar("POST", `/api/assuntos/${a.id}/responder`, { texto }, tx("twRespondida")).then(async (r) => {
      if (!r) return r;
      saiu(`a${a.id}`, texto);
      if (r.id) { // já na fila: o cartão diz "enviada" agora, sem esperar a próxima leitura
        await sincronizarTerminais();
        if (!tw.tiradas.has(r.id)) refazer(a, { coluna: "andando", resposta: { id: r.id, texto: texto.trim() } });
      }
      return r;
    });
  }
  // O campo nasce fora da tela, onde não há altura para medir: ele se ajusta ao aparecer com um rascunho dentro, e de novo se a
  // largura mudar. Escondido, a largura é 0: ao voltar ele pega o rascunho de agora, que pode ter mudado na outra Torre (sala ou
  // painel), e a altura dele. Só a largura conta: a altura muda a cada linha digitada, e dela quem cuida é o oninput.
  const obsCampo = new ResizeObserver((vistos) => {
    for (const { target: ta, contentRect: { width } } of vistos) if (width !== ta._largura) { ta._largura = width; if (width) ta._aparecer(); }
  });
  function campo(chave, dica, enviar, rotulo) {
    const ta = el("textarea", { class: "tw-campo", rows: "1", "data-chave": chave, placeholder: dica, "aria-label": dica, oninput: () => { tw.rascunhos.set(chave, ta.value); altura(); espelhar(chave, ta); } });
    const altura = () => { ta.style.height = "auto"; ta.style.height = `${Math.min(160, Math.max(30, ta.scrollHeight + 2))}px`; };
    const mandar = async () => {
      const texto = ta.value, este = `${chave}|${texto.trim()}`;
      if (!texto.trim() || ta.disabled || indo.has(este)) return;
      const fica = ondeEstou();
      ta.disabled = true;
      indo.add(este);
      await enviar(texto); // quem manda tira o texto do campo (`saiu`)
      indo.delete(este);
      ta.disabled = false;
      ta._pegar(); // o que se escreveu no outro campo enquanto este enviava
      if (!fica()) return;
      if (ta.isConnected) ta.focus({ preventScroll: true });
      else if (tw.aberta && document.activeElement === document.body) tw.raiz.focus({ preventScroll: true }); // o cartão já é outro: Esc e as setas seguem na sala
    };
    let quadro = 0;
    ta._pegar = () => { // a altura fica para o quadro seguinte: quem digita no outro campo não espera por ela
      const r = tw.rascunhos.get(chave) || "";
      if (ta.value === r) return;
      ta.value = r;
      quadro ||= requestAnimationFrame(() => { quadro = 0; if (ta.offsetWidth) altura(); });
    };
    ta._aparecer = () => { if (!ta.disabled) ta._pegar(); altura(); };
    ta._aparecer();
    obsCampo.observe(ta);
    ta.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); mandar(); } });
    return el("div", { class: "tw-escrever" }, ta, botao(rotulo, mandar, { ic: "send" }));
  }

  const verBot = (a) => botao(tx("botConversa"), () => { fechar({ foco: false }); window.OpenBot?.abrir(a.bot.agente_id); }, { classe: "btn-fantasma", ic: "arrow-right" });

  const cabecalhoDoAssunto = (a, codigo = null) => el("div", { class: "tw-acao-cab" }, codigo, a.bot ? BotsAba.rosto(a.bot.agente_id, 20) : null, el("strong", {}, a.titulo),
    el("span", { class: "tw-sub" }, [a.bot?.nome, a.projeto].filter(Boolean).join(" · ")));
  /** Por que olhar a aba antes de responder. */
  /** Já respondida, com a resposta presa na fila: sem campo nem opções, que poriam uma cópia dela. Muda-se pela linha da fila. */
  const respostaPresa = (a) => a.coluna === "voce" && !!respostaDoCartao(a);
  const notaDaPresa = () => el("p", { class: "tw-nota" }, tx("twRespostaNaFila"));
  const notaDoCartao = (a) => (a.talvez_respondida || a.resposta_incerta ? el("p", { class: "tw-nota" }, tx(a.talvez_respondida ? "twTalvezRespondida" : "twRespostaIncerta")) : null);
  function cartaoPerguntaAssunto(a) {
    const retomar = () => { fechar({ foco: false }); abrirTerminal("resume", a.session_id, a.hub_id); };
    const vivo = a.tid || a.bot; // o cartão de um bot responde pelo OpenBot, sem aba
    const nao = retidasDoCartao(a), presa = respostaPresa(a);
    return el("div", { class: "tw-acao" }, cabecalhoDoAssunto(a, celulaCodigo("aguarda")),
      el("p", { class: "tw-acao-txt" }, a.pergunta), nao.length ? naoChegou(estado.terminais.get(a.tid), `a${a.id}`) : null,
      notaDoCartao(a),
      vivo && !presa ? el("div", { class: "tw-botoes" }, ...a.opcoes.map((o) => botao(o, () => responder(a, o)))) : null,
      presa ? notaDaPresa() : vivo ? campo(`a${a.id}`, tx("twResponderDica"), (texto) => responder(a, texto), tx("twResponder")) : el("p", { class: "tw-nota" }, tx("twConversaFechada")),
      el("div", { class: "tw-botoes tw-rodape" },
        botao(tx("twJaRespondi"), () => chamar("PATCH", `/api/assuntos/${a.id}`, { respondida: true }), { classe: "btn-fantasma", titulo: tx("twJaRespondiDica") }),
        a.bot ? verBot(a) : a.tid ? botao(tx("twVerAba"), () => verAba(a.tid), { classe: "btn-fantasma", ic: "arrow-right" }) : botao(tx("retomar"), retomar, { ic: "resume" })));
  }

  function cartaoPedidoBot(b) {
    return el("div", { class: "tw-acao" },
      el("div", { class: "tw-acao-cab" }, celulaCodigo("aguarda"), BotsAba.rosto(b.id, 20), el("strong", {}, b.nome), el("span", { class: "tw-sub" }, "OpenBot")),
      el("p", { class: "tw-acao-txt" }, txp("twBotPediu", b.pendencias)),
      el("div", { class: "tw-botoes" }, botao(tx("twBotVer"), () => { fechar({ foco: false }); window.OpenBot.abrir(b.id); }, { ic: "arrow-right" })));
  }

  /** Tudo que espera você, na ordem da tela. O Início usa a mesma lista: os dois dizem o mesmo número. */
  function itensVoce(lista, dados, hub = null) {
    const itens = [];
    for (const { t, k } of lista) {
      const pedidos = dados?.pedidos[t.info.tid] || [];
      for (const p of pedidos) itens.push({ tipo: "pedido", t, k, p });
      if (k === "aguarda" && !pedidos.length) itens.push({ tipo: "espera", t, k });
      if (turnoCortado(t) && !(t.info.fila || []).some((m) => m.situacao === "enviando")) itens.push({ tipo: "cortado", t, k });
      if (k === "erro") itens.push({ tipo: "erro", t, k });
      if (faltaResposta(t) && ["pronto", "livre"].includes(k)) itens.push({ tipo: "resposta", t, k });
    }
    for (const a of dados?.assuntos || []) if (a.coluna === "voce" && (hub == null || a.hub_id === hub)) itens.push({ tipo: "pergunta", a });
    // pedido de aprovação ou pergunta feita dentro do OpenBot: a resposta é lá, aqui fica o caminho
    if (hub == null) for (const b of window.OpenBot?.esperando() || []) itens.push({ tipo: "bot", b });
    return itens;
  }

  const ligada = (t) => t.ws?.readyState === 1; // sem o terminal ligado, tecla não chega: só o caminho até ele
  function cartaoPermissao(t, p) {
    const ver = noPainel ? { rotulo: tx("bordoIrTerminal"), fn: focarTerminalDe } : { rotulo: tx("twVerAba"), fn: (x) => verAba(x.info.tid) };
    return el("div", { class: "tw-acao tw-pedido" }, cabecalhoDe(t, "aguarda"),
      p?.segurando || ligada(t) ? Chat.cartaoDe(t, p, ver) : botao(ver.rotulo, () => ver.fn(t)));
  }
  const CARTAO = {
    pedido: ({ t, p }) => [`p${p.id}|${p.segurando}|${ligada(t)}`, () => cartaoPermissao(t, p)],
    espera: ({ t }) => [`g${t.info.tid}|${t.info.estado_desde}|${ligada(t)}`, () => cartaoPermissao(t, null)],
    cortado: ({ t }) => [`c${t.info.tid}|${t.info.estado_desde}`, () => cartaoCortado(t)],
    resposta: ({ t }) => [`r${t.info.tid}|${t.info.pergunta.em}|${JSON.stringify(retidas(t))}`, () => cartaoResposta(t)],
    erro: ({ t }) => [`e${t.info.tid}|${chaveAvisoN1(t)}|${detalheDe(t.info)}`, () => cartaoErro(t)],
    pergunta: ({ a }) => [`a${a.id}|${a.atualizado_em}|${a.tid}|${a.talvez_respondida}|${a.resposta_incerta}|${respostaPresa(a)}|${JSON.stringify(retidasDoCartao(a))}`, () => cartaoPerguntaAssunto(a)],
    bot: ({ b }) => [`b${b.id}|${b.pendencias}`, () => cartaoPedidoBot(b)],
  };

  function renderVoce(lista) {
    const itens = itensVoce(lista, tw.dados, tw.hub);
    const x = tw.partes;
    // a respondida fica onde a pergunta estava: a ordem é a das abas, e depois a dos cartões
    const lugar = (y) => { const i = lista.findIndex(({ t }) => t === y), j = (tw.dados?.assuntos || []).indexOf(y); return i >= 0 ? i : j >= 0 ? lista.length + j : Infinity; };
    const todos = [...itens.map((y) => [...CARTAO[y.tipo](y), lugar(y.t || y.a)]), ...enviadas(lista, assuntosVisiveis()).map(([c, criar, y]) => [c, criar, lugar(y)])]
      .sort((y, z) => (y[2] === z[2] ? 0 : y[2] - z[2]));
    x.voceTit.textContent = itens.length ? `${tx("twEsperandoVoce")} (${itens.length})` : tx("twEsperandoVoce");
    porCartoes(x.voce, todos, tw.acoes, () => {
      tw.vazioVoce ||= el("p", { class: "tw-vazio" });
      tw.vazioVoce.textContent = tx("twNadaEspera");
      return tw.vazioVoce;
    });
  }

  function renderTerminou(lista) {
    // a resposta de um cartão aparece com a pergunta dele. Quem diz é a própria fila: ela chega antes da leitura da Torre
    const respondendo = new Set((tw.dados?.assuntos || []).filter((a) => a.pergunta).map((a) => a.id));
    const itens = lista.filter(({ t, k }) => k === "pronto" && !faltaResposta(t) && !t.info.respondendo && !respondendo.has(aCaminho(t)?.assunto)).map(({ t }) => {
      const resposta = tw.dados?.abas[t.info.tid]?.ultima_resposta || "";
      const m = aCaminho(t);
      if (m) return [chaveEnviada(t, m), () => cartaoEnviada(t, m, resposta)];
      return [`${t.info.tid}|${t.info.estado_desde}|${JSON.stringify(retidas(t))}|${resposta.length}|${tituloPartida(t)}`, () => cartaoTerminou(t, resposta)];
    });
    const x = tw.partes;
    x.terminouSec.hidden = !itens.length;
    x.terminouTit.textContent = `${tx("twTerminou")} (${itens.length})`;
    porCartoes(x.terminou, itens, tw.prontas, null);
  }

  /** Cartões [chave, criar] num contêiner, reaproveitando os nós. */
  function porCartoes(caixa, itens, cache, vazio, calma = tw.calma) {
    // nós reaproveitados pela chave: um cartão novo ao lado não apaga o que você está escrevendo neste
    const nos = itens.map(([chave, criar]) => {
      const c = `${chave}|${idiomaAtual()}`;
      if (!cache.has(c)) cache.set(c, criar());
      return [c, cache.get(c)];
    });
    const vivas = new Set(nos.map(([c]) => c));
    for (const c of [...cache.keys()]) if (!vivas.has(c)) cache.delete(c);
    const alvo = nos.length ? nos.map(([, no]) => no) : vazio ? [vazio()] : [];
    if (alvo.length !== caixa.children.length || alvo.some((no, i) => caixa.children[i] !== no)) {
      const foco = document.activeElement;
      const antes = new Set(caixa.children);
      caixa.replaceChildren(...alvo);
      if (calma) for (const no of alvo) if (!antes.has(no)) chegar(no, { y: 6 }); // cartão que chegou com a Torre aberta
      if (foco && caixa.contains(foco) && foco !== document.activeElement) foco.focus({ preventScroll: true });
    }
  }

  // ---- linha do tempo -------------------------------------------------------------------------------
  const ROTULO_SEG = { ativo: "twSegAtivo", subag: "twSegSubag", aguarda: "twSegAguarda", limite: "twSegLimite", erro: "twSegErro", livre: "twSegLivre", fim: "twSegFim" };

  function renderEixo(ini, fim) {
    const passo = tw.horas <= 1 ? 600 : tw.horas <= 3 ? 1800 : tw.horas <= 6 ? 3600 : 4 * 3600;
    const d = new Date(ini * 1000);
    d.setMinutes(0, 0, 0);
    if (passo > 3600) d.setHours(d.getHours() - (d.getHours() % 4));
    const marcas = [];
    for (let s = d.getTime() / 1000; s < fim; s += passo) if (s > ini) marcas.push(s);
    pintar(tw.partes.eixo, [marcas, Math.round(ini / 30)], () => [el("div", { class: "tw-escala" }, ...marcas.map((s) => {
      const pct = (100 * (s - ini)) / (fim - ini);
      const m = el("span", { class: "tw-hora" }, pct < 87 ? hhmm(s) : "");
      m.style.left = `${pct}%`;
      return m;
    }), el("span", { class: "tw-hora tw-agora" }, tx("twAgora")))]);
  }

  function faixa(aba, ini, fim, kAgora) {
    const larg = fim - ini;
    const nos = [];
    const segs = aba?.segmentos || [];
    segs.forEach((s, i) => {
      const de = Math.max(s.de, ini), ate = Math.min(s.ate, fim);
      if (ate <= de || s.k === "livre" || s.k === "fim") return; // parado é o próprio trilho vazio
      const viva = i === segs.length - 1 && s.k === kAgora;
      const n = el("span", { class: "tw-seg" + (viva ? " viva" : ""), "data-s": s.k,
        title: `${tx(ROTULO_SEG[s.k])} · ${hhmm(s.de)}–${viva ? tx("twAgora") : hhmm(s.ate)} (${s.incerto ? tx("twAte", { t: dur(s.ate - s.de) }) : dur(s.ate - s.de)})` });
      n.style.left = `${(100 * (de - ini)) / larg}%`;
      n.style.width = `max(2px, ${(100 * (ate - de)) / larg}%)`;
      nos.push(n);
    });
    for (const p of aba?.pedidos_em || []) {
      if (p < ini) continue;
      const n = el("span", { class: "tw-pedido-em", title: `${tx("twPedidoSeu")} · ${hhmm(p)}` });
      n.style.left = `${(100 * (p - ini)) / larg}%`;
      nos.push(n);
    }
    return nos;
  }

  /** Uma frase do que importa nesta aba agora. */
  function fraseDe(t, k, aba) {
    const bots = BotsAba.fraseTodos(t);
    if (bots && k !== "aguarda" && k !== "erro") return bots;
    if (k === "ativo") return aba?.ultima_acao?.descricao || aba?.ultima_acao?.resumo || aba?.ultimo_prompt || rotuloEstado(t, k);
    if (k === "aguarda" || k === "erro" || k === "limite") return detalheDe(t.info) || rotuloEstado(t, k);
    if (k === "subag") return rotuloEstado(t, k);
    if (k === "pronto" || k === "livre") return aba?.ultima_resposta || rotuloEstado(t, k);
    return rotuloEstado(t, k);
  }

  function criarLinha(tid) {
    const x = { li: el("li", { class: "tw-linha", "data-tid": tid }), topo: el("div", { class: "tw-linha-topo" }), det: el("div", { class: "tw-det", hidden: true }) };
    const abrirDet = () => { tw.abertas.has(tid) ? tw.abertas.delete(tid) : tw.abertas.add(tid); render(); };
    x.cod = el("span", { class: "tw-cod" });
    x.nome = el("button", { class: "tw-nome", type: "button", onclick: abrirDet });
    x.trilho = el("div", { class: "tw-trilho" });
    x.frase = el("p", { class: "tw-frase" });
    x.tempo = el("span", { class: "tw-tempo" });
    x.ver = botao("", () => verAba(tid), { classe: "btn-fantasma" });
    x.topo.append(x.cod, x.nome, el("div", { class: "tw-meio" }, x.trilho, x.frase), x.tempo, x.ver);
    x.info = el("div", { class: "tw-det-info" });
    x.fila = el("div", { class: "tw-det-fila" });
    x.pe = el("div", { class: "tw-det-pe" });
    x.det.append(x.info, x.fila, x.pe);
    x.li.append(x.topo, x.det);
    return x;
  }

  function renderLinhas(lista) {
    const d = tw.dados;
    pintar(tw.partes.linhaTit, [lista.length], () => [el("h3", {}, tx("twLinhaDoTempo")),
      el("ul", { class: "tw-legenda" }, ...["ativo", "subag", "aguarda", "limite", "erro"].map((k) => el("li", {}, el("i", { "data-s": k, "aria-hidden": "true" }), tx(ROTULO_SEG[k]))),
        el("li", {}, el("i", { class: "tw-leg-pedido", "aria-hidden": "true" }), tx("twPedidoSeu")))]);
    const fim = d?.agora || Date.now() / 1000, ini = fim - tw.horas * 3600;
    renderEixo(ini, fim);
    const nos = [], mudaram = [];
    for (const { t, k } of lista) {
      const tid = t.info.tid, aba = d?.abas[tid];
      if (!tw.linhas.has(tid)) tw.linhas.set(tid, criarLinha(tid));
      const x = tw.linhas.get(tid);
      const aberta = tw.abertas.has(tid);
      if (x.li.dataset.k && x.li.dataset.k !== k) mudaram.push(x);
      x.li.dataset.k = k;
      pintar(x.cod, [k], () => [celulaCodigo(k)]);
      pintar(x.nome, [tituloPartida(t), projetoDe(t), aberta, BotsAba.sig(t), t.info.choques || 0], () => [icone("chevron"), el("span", { class: "tw-nome-l" }, el("span", { class: "tw-nome-t" }, tituloPartida(t)), BotsAba.rostos(t, 18), seloChoque(t)), el("span", { class: "tw-sub" }, projetoDe(t))]);
      x.nome.setAttribute("aria-expanded", aberta ? "true" : "false");
      x.nome.title = `${tituloPartida(t)} · ${rotuloEstado(t, k)}`;
      pintar(x.trilho, [aba?.segmentos, aba?.pedidos_em, Math.round(ini / 15), k], () => faixa(aba, ini, fim, k));
      const frase = fraseDe(t, k, aba).replace(/\s+/g, " ");
      if (x.frase.textContent !== frase) { x.frase.textContent = frase; x.frase.title = frase; }
      const desde = Date.parse(desdeDaAba(t) || "") / 1000;
      x.tempo.textContent = desde ? dur(Date.now() / 1000 - desde) : "";
      x.tempo.title = rotuloEstado(t, k);
      if (x.ver.textContent !== tx("twVerAba")) x.ver.textContent = tx("twVerAba");
      x.det.hidden = !aberta;
      if (aberta) renderDetalhe(t, k, aba, x);
      nos.push(x.li);
    }
    for (const tid of [...tw.linhas.keys()]) if (!estado.terminais.has(tid)) { tw.linhas.delete(tid); tw.abertas.delete(tid); }
    if (tw.calma) for (const x of mudaram) realcarMudanca(x.li, x.cod);
    const ul = tw.partes.linhas;
    if (!nos.length) nos.push(tw.vazioLinhas ||= el("li", { class: "tw-vazio" }));
    if (tw.vazioLinhas) tw.vazioLinhas.textContent = tx("twSemAbas");
    if (nos.length === ul.children.length && nos.every((no, i) => ul.children[i] === no)) return;
    // reordenar tira e põe o nó: quem escreve na caixa de uma linha não pode perder o foco; espera a próxima rodada
    const foco = document.activeElement;
    if (foco && ul.contains(foco) && foco.matches("textarea") && nos.length === ul.children.length) return;
    const por = () => ul.replaceChildren(...nos);
    if (tw.calma) deslizar(ul, ":scope > li", (n) => n.dataset.tid, por);
    else por();
    if (foco && ul.contains(foco)) foco.focus({ preventScroll: true });
  }

  function renderDetalhe(t, k, aba, x) {
    const servicos = aba?.servicos || [];
    pintar(x.info, [aba?.ultimo_prompt, aba?.ultima_resposta, servicos, aba?.trabalhou_s], () => {
      const bloco = (rot, texto) => (texto ? [el("dt", {}, rot), el("dd", {}, texto)] : []);
      return [el("dl", {}, ...bloco(tx("twUltimoPedido"), aba?.ultimo_prompt), ...bloco(tx("twUltimaResposta"), aba?.ultima_resposta),
        ...bloco(tx("twVigias"), servicos.map((s) => `${s.nome} (${s.estado})${s.ultima ? `: ${s.ultima}` : ""}`).join("\n")),
        ...(aba?.trabalhou_s ? bloco(tx("twTrabalhou"), dur(aba.trabalhou_s)) : []))];
    });
    pintar(x.fila, [t.info.fila || [], t.info.limite_volta_em], () => (typeof Compositor === "undefined" ? [] : Compositor.linhasDaFila(t, null)));
    const pode = t.info.vivo && !claudeSaiu(t) && !abaBasica(t);
    pintar(x.pe, [pode], () => (pode ? [
      campo(`t${t.info.tid}`, tx("twMandarDica"), (texto) => mandarParaAba(t, texto), tx("twMandar")),
      el("div", { class: "tw-botoes" }, botao(tx("twPedirCartao"), () => chamar("POST", `/api/terminais/${enc(t.info.tid)}/fila`, { texto: tx("twPedirCartaoTexto") }, tx("twEnviada")),
        { classe: "btn-fantasma", titulo: tx("twPedirCartaoDica") })),
    ] : [el("p", { class: "tw-nota" }, tx("twSemEnvio"))]));
  }

  // ---- assuntos -------------------------------------------------------------------------------------
  const assuntosVisiveis = () => (tw.dados?.assuntos || []).filter((a) => tw.hub == null || a.hub_id === tw.hub);

  function cartaoAssunto(a) {
    const linha = (rot, texto) => (texto ? el("p", { class: "tw-as-linha" }, el("span", { class: "tw-as-rot" }, rot), " ", texto) : null);
    const mudar = (campos) => () => chamar("PATCH", `/api/assuntos/${a.id}`, campos);
    return el("article", { class: "tw-assunto" },
      el("div", { class: "tw-as-cab" }, a.bot ? BotsAba.rosto(a.bot.agente_id, 20) : null, el("strong", {}, a.titulo),
        el("span", { class: "tw-sub" }, [a.bot?.nome, a.projeto].filter(Boolean).join(" · "))),
      linha(tx("twEspera"), a.espera), a.fechado ? null : linha(tx("twProximo"), a.proximo), linha(a.fechado ? tx("twResultado") : tx("twContexto"), a.resumo),
      a.achados.length ? el("details", {}, el("summary", {}, txp("twAchados", a.achados.length)), el("ul", {}, ...a.achados.map((x) => el("li", {}, x)))) : null,
      el("div", { class: "tw-botoes" },
        a.bot ? verBot(a) : null,
        a.tid ? botao(tx("twVerAba"), () => verAba(a.tid), { classe: "btn-fantasma" }) : a.bot ? null
          : botao(tx("retomar"), () => { fechar({ foco: false }); abrirTerminal("resume", a.session_id, a.hub_id); }, { classe: "btn-fantasma" }),
        a.fechado ? botao(tx("twReabrir"), mudar({ fechado: false }), { classe: "btn-fantasma" }) : botao(tx("twEncerrar"), mudar({ fechado: true }), { classe: "btn-fantasma" }),
        a.fechado ? botao(tx("twApagar"), () => chamar("DELETE", `/api/assuntos/${a.id}`), { classe: "btn-fantasma" }) : null,
        el("span", { class: "tw-as-quando" }, quando(a.atualizado_em))));
  }

  function renderAssuntos() {
    const lista = assuntosVisiveis();
    const x = tw.partes;
    pintar(x.assuntosTit, [], () => [el("h3", {}, tx("twAssuntos")), el("p", { class: "tw-sub" }, tx("twAssuntosSub"))]);
    pintar(x.assuntos, [!!tw.dados, lista, lista.map((a) => quando(a.atualizado_em))], () => {
      if (!lista.length) return tw.dados ? [el("p", { class: "tw-vazio" }, tx("twSemAssuntos"))] : []; // antes da primeira carga não se sabe
      return ["andando", "voce", "terceiros", "encerrado"].map((c) => {
        const itens = lista.filter((a) => a.coluna === c);
        return el("section", { class: "tw-coluna", "data-c": c }, el("h4", {}, `${tx(`twCol_${c}`)} (${itens.length})`), ...itens.map(cartaoAssunto));
      });
    });
  }

  // ---- o que aconteceu --------------------------------------------------------------------------------
  function renderFeed() {
    const lista = (tw.dados?.feed || []).filter((f) => { const t = estado.terminais.get(f.tid); return t && visivel(t); }).slice(0, 60);
    const x = tw.partes;
    x.feedTit.textContent = tx("twAconteceu");
    const novas = lista.filter((f) => f.ts > tw.visita).length;
    pintar(x.feed, [!!tw.dados, lista, novas, lista.map((f) => tituloPartida(estado.terminais.get(f.tid)))], () => {
      if (!lista.length) return tw.dados ? [el("li", { class: "tw-vazio" }, tx("twNadaAconteceu"))] : [];
      const nos = lista.map((f) => {
        const t = estado.terminais.get(f.tid);
        const texto = f.k === "limite" ? tx("detalheLimite", { hora: horaDaVolta(f.volta) }) : f.texto;
        return el("li", {}, el("button", { type: "button", class: "tw-fato", onclick: () => verAba(f.tid) },
          el("span", { class: "tw-fato-h" }, hhmm(f.ts)), el("span", { class: "tw-fato-g", "data-f": f.k, role: "img", "aria-label": tx(`twFato_${f.k}`), title: tx(`twFato_${f.k}`) }),
          el("span", { class: "tw-fato-t" }, el("strong", {}, tituloPartida(t)), texto ? el("span", {}, texto) : null)));
      });
      // a linha entre o que chegou depois da última vez que você olhou e o que já tinha visto
      if (tw.visita && novas && novas < lista.length) nos.splice(novas, 0, el("li", { class: "tw-corte" }, tx("twDesdeVisita")));
      return nos;
    });
  }

  // =====================================================================
  function acoesPaleta() {
    if (MODO_JANELA) return [];
    return [{ rotulo: tw.aberta ? tx("twPaletaFechar") : tx("twPaletaAbrir"), icone: "torre", atalho: "Ctrl Shift L", busca: tx("twPaletaBusca"), acao: alternar }];
  }

  // Esc com o foco no corpo da página (depois de um clique fora de um campo)
  document.addEventListener("keydown", (ev) => {
    if (!tw.aberta || ev.key !== "Escape" || ev.defaultPrevented || tw.raiz.contains(ev.target)) return;
    if (document.querySelector("dialog[open]") || document.querySelector('.menu[role="menu"]')) return;
    ev.preventDefault();
    fechar();
  });

  const pecas = { paraPainel, enviadas, avisoDoAssunto, notaDoCartao, retidasDoCartao, respostaPresa, notaDaPresa, retidas, naoChegou, CARTAO, porCartoes, pintar, botao, campo, chamar, responder, saiu, faixa, fraseDe, hhmm, assuntosEsperando: () => [...(tw.perguntas?.values() || [])] };
  window.Torre = { pecas, atualizar: buscar, itensVoce, guardarPerguntas, abrir, fechar, alternar, aoPush, aoSincronizar, acoesPaleta, aberta: () => tw.aberta, _tw: tw };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", montar);
  else montar();
})();
