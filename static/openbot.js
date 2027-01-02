/*
 * Equipe OpenBot: a sala dos agentes do OpenBot (openbot.run) dentro do Cais.
 *
 * Cobre a área de trabalho (não é uma aba: o terminal continua montado por baixo). Ctrl+Shift+O, paleta,
 * botão na lateral e Preferências abrem; Esc, × ou o mesmo atalho fecham.
 *   - grade "Equipe": um cartão por agente, com o bot grande (static/openbot-avatar.js), estado ao vivo e
 *     pendências; o âmbar mora só em AGUARDA e no selo de pendências (One Lamp).
 *   - vista do bot: cabeçalho com o bot de 120 px, conversa (bot de 28 px em cada resposta), cartões de
 *     aprovação e pergunta com o rosto do bot, compositor próprio.
 * Dados: GET /api/openbot/* e o WebSocket /ws/openbot (frames {t:"inicio"|"equipe"|"estado"|"agui"}). Os
 * frames "agui" trazem eventos AG-UI 1.0; o redutor aplicarEvento() é genérico (um agente AG-UI de verdade
 * cairia nos mesmos cartões, inclusive RUN_FINISHED com outcome interrupt).
 * Texto vindo do bot é dado não confiável: só textContent / renderMarkdown (que monta DOM com el()).
 * Usa de app.js: el, icone, tx, txp, api, toast, confirmar, copiar, abrirMenuContexto, renderMarkdown,
 * celulaCodigo, elTempo, TOKEN, $ e armazenamento.
 */
(function () {
  "use strict";
  const AV = window.OpenBotAvatar;
  const LIMITE_BYTES = 30000;
  const ESTADO_COD = { aguardando: "aguarda", erro: "erro", respondeu: "pronto", trabalhando: "ativo", ocioso: "livre" };
  const ORDEM = { aguardando: 0, erro: 1, respondeu: 2, trabalhando: 3, ocioso: 4 };
  const HUMOR = { aguardando: "aguardando", erro: "erro", respondeu: "respondeu", trabalhando: "trabalhando", ocioso: "ocioso" };

  const ob = {
    aberta: false, ws: null, wsTentativas: 0, wsTimer: 0, relogio: 0,
    estado: null, agentes: new Map(), vista: "equipe", atual: null, conv: new Map(),
    total: 0, raiz: null, cartoes: new Map(), focoAntes: null, carregando: false,
  };

  const enc = new TextEncoder();
  const bytes = (s) => enc.encode(JSON.stringify({ text: s, clientMessageId: "cais-" + "0".repeat(32) })).length;
  const agente = (id) => ob.agentes.get(id) || { id, nome: id, estado: "ocioso", pendencias: 0, rotinas: [] };
  const nomeBot = (id) => agente(id).nome || id;

  function decorrido(iso) {
    const ms = Date.now() - Date.parse(iso || "");
    if (!isFinite(ms) || ms < 0) return "0:00";
    const s = Math.floor(ms / 1000), m = Math.floor(s / 60), h = Math.floor(m / 60);
    return h ? `${h}:${String(m % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}` : `${m}:${String(s % 60).padStart(2, "0")}`;
  }

  function bot(id, tamanho, humor, rotulo) {
    return AV.svg(id, { tamanho, humor, rotulo });
  }

  /** O bot fixo do Cais que representa a equipe (lateral, cabeçalho): colorido conectado, em tinta e sonolento fora. */
  function iconeEquipe(tamanho, conectado) {
    const g = bot("cais-openbot", tamanho, conectado ? "ocioso" : "dormindo");
    g.classList.toggle("ob-neutro", !conectado);
    return g;
  }

  function anunciar(texto) {
    if (!ob.anuncio || !texto) return;
    ob.anuncio.textContent = "";
    requestAnimationFrame(() => { ob.anuncio.textContent = texto; }); // texto igual ao anterior também é lido
  }

  // =====================================================================
  // montagem (sala, botão da lateral e diálogo vivem aqui, não no index.html)
  // =====================================================================
  function montar() {
    const area = document.querySelector(".area");
    if (!area || ob.raiz) return;
    ob.raiz = el("section", { class: "ob-sala", id: "openbot-sala", hidden: true, "aria-labelledby": "ob-titulo", tabindex: "-1" });
    // região viva própria (fora da sala, que é repintada): só "chegou resposta" e "pedido novo", nada de cronômetro
    ob.anuncio = el("p", { class: "sr-only", id: "ob-anuncio", "aria-live": "polite", "aria-atomic": "true" });
    area.append(ob.raiz, ob.anuncio);
    ob.raiz.addEventListener("keydown", teclaSala);
    const rodape = document.querySelector(".lateral-rodape");
    if (rodape) {
      const b = el("button", { class: "btn-icone ob-lateral", type: "button", id: "btn-openbot", onclick: () => alternar() });
      rodape.prepend(b);
      pintarBotaoLateral();
    }
    montarDialogo();
    // estado e equipe já na partida: o botão da lateral mostra o bot e a paleta oferece "Conversar com…"
    api("GET", "/api/openbot/estado").then(async (e) => {
      ob.estado = e;
      ob.total = e.pendencias || 0;
      if (e.ligado) { try { definirAgentes(await api("GET", "/api/openbot/agentes")); } catch {} }
      pintarBotaoLateral();
    }).catch(() => {});
    api("GET", "/api/preferencias/membros-kit").then((p) => { ob.kitPref = p; }).catch(() => {});
  }

  function pintarBotaoLateral() {
    const b = document.getElementById("btn-openbot");
    if (!b) return;
    const conectado = ob.estado?.conectado;
    const titulo = tx("obBotaoLateral");
    b.title = titulo;
    b.setAttribute("aria-label", ob.total ? `${titulo} · ${txp("obPendencias", ob.total)}` : titulo);
    b.setAttribute("aria-pressed", ob.aberta ? "true" : "false");
    // ícone estável da equipe: o bot do Cais (não o rosto de um agente qualquer, que mudaria com a ordem da API)
    const glifo = iconeEquipe(20, conectado);
    // rótulo visível: só o ícone deixava a entrada "cega" (quem não sabe o atalho não acha)
    b.replaceChildren(glifo, el("span", { class: "ob-lateral-rot" }, "OpenBot"),
      ob.total ? el("span", { class: "ob-lateral-n" }, String(ob.total)) : "");
  }

  // =====================================================================
  // abrir / fechar
  // =====================================================================
  function abrir(aid) {
    montar();
    if (!ob.raiz) return;
    const abriu = !ob.aberta;
    if (!ob.aberta) {
      ob.focoAntes = document.activeElement;
      ob.aberta = true;
      ob.raiz.hidden = false;
      document.documentElement.dataset.openbot = "1";
      conectarWs();
      clearInterval(ob.relogio);
      ob.relogio = setInterval(tiqueRelogio, 1000);
    }
    if (aid) abrirBot(aid);
    else if (ob.vista !== "bot") mostrarEquipe();
    render();
    if (abriu) for (const no of ob.raiz.children) chegar(no, { y: 8, de: .3 });
    pintarBotaoLateral();
    requestAnimationFrame(() => {
      const alvo = ob.vista === "bot" ? ob.raiz.querySelector(".ob-escrever textarea:not([disabled])") : ob.raiz.querySelector(".ob-cartao .ob-nome-btn");
      (alvo || ob.raiz).focus({ preventScroll: true });
    });
  }

  function fechar() {
    if (!ob.aberta) return;
    ob.aberta = false;
    ob.raiz.hidden = true;
    delete document.documentElement.dataset.openbot;
    clearInterval(ob.relogio);
    desconectarWs();
    pintarBotaoLateral();
    const f = ob.focoAntes;
    ob.focoAntes = null;
    if (f && document.contains(f)) f.focus?.({ preventScroll: true });
  }

  function alternar() { ob.aberta ? fechar() : abrir(); }

  function teclaSala(ev) {
    if (ev.key !== "Escape" || ev.defaultPrevented) return;
    const campo = ev.target.closest?.("textarea, input");
    if (campo && campo.value) return; // Esc num campo com texto: deixa o campo
    ev.preventDefault();
    if (ob.vista === "bot") mostrarEquipe();
    else fechar();
  }

  function mostrarEquipe() {
    const anterior = ob.atual;
    ob.vista = "equipe";
    ob.atual = null;
    focoWs(null);
    render();
    if (anterior) requestAnimationFrame(() => (focoCartao(ob.cartoes.get(anterior)) || ob.raiz).focus({ preventScroll: true }));
  }

  async function abrirBot(aid) {
    const fica = ondeEstou();
    ob.vista = "bot";
    ob.atual = aid;
    focoWs(aid);
    render();
    await carregarConversa(aid);
    if (ob.atual === aid) {
      renderBot(true);
      if (fica()) ob.raiz.querySelector(".ob-escrever textarea:not([disabled])")?.focus({ preventScroll: true });
    }
  }

  // =====================================================================
  // WebSocket /ws/openbot
  // =====================================================================
  function conectarWs() {
    if (ob.ws || !TOKEN) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    let ws;
    try { ws = new WebSocket(`${proto}://${location.host}/ws/openbot?token=${encodeURIComponent(TOKEN)}`); } catch { return; }
    ob.ws = ws;
    ws.onopen = () => { ob.wsTentativas = 0; if (ob.atual) focoWs(ob.atual); };
    ws.onmessage = (e) => {
      let m;
      try { m = JSON.parse(e.data); } catch { return; }
      aoFrame(m);
    };
    ws.onclose = () => {
      if (ob.ws !== ws) return;
      ob.ws = null;
      if (!ob.aberta) return;
      clearTimeout(ob.wsTimer);
      ob.wsTimer = setTimeout(conectarWs, Math.min(8000, 800 * 2 ** ob.wsTentativas++));
    };
  }
  function desconectarWs() {
    clearTimeout(ob.wsTimer);
    const ws = ob.ws;
    ob.ws = null;
    try { ws?.close(); } catch {}
  }
  function focoWs(aid) {
    try { if (ob.ws?.readyState === 1) ob.ws.send(JSON.stringify({ t: "foco", agente: aid || null })); } catch {}
  }

  function aoFrame(m) {
    if (m.t === "inicio") {
      ob.estado = m.estado;
      definirAgentes(m.agentes);
      if (ob.atual) carregarConversa(ob.atual).then(() => renderBot(false));
      render();
    } else if (m.t === "equipe") {
      definirAgentes(m.agentes);
      render();
    } else if (m.t === "estado") {
      ob.estado = m.estado;
      render();
    } else if (m.t === "agui" && m.agente && m.ev) {
      const novoPedido = m.ev.type === "ACTIVITY_SNAPSHOT" && m.ev.content?.estado === "aberto" && !convDe(m.agente).pedidos.has(m.ev.content?.requestId);
      aplicarEvento(m.agente, m.ev);
      if (ob.atual === m.agente && ob.vista === "bot") {
        renderBot(false);
        // só eventos ao vivo (nunca carregarConversa): o leitor de tela não relê o histórico
        if (m.ev.type === "TEXT_MESSAGE_END") anunciar(tx("obAnuncioResposta", { nome: nomeBot(m.agente) }));
        else if (novoPedido) anunciar(tx("obAnuncioPedido", { nome: nomeBot(m.agente) }));
      }
    }
    pintarBotaoLateral();
  }

  function definirAgentes(lista) {
    if (!Array.isArray(lista)) return;
    ob.agentes = new Map(lista.map((a) => [a.id, a]));
    ob.total = lista.reduce((s, a) => s + (a.pendencias || 0), 0);
  }

  // =====================================================================
  // redutor AG-UI → conversa (itens no esquema do modo Chat: k user|texto|sistema) e cartões de pedido
  // =====================================================================
  function convDe(aid) {
    if (!ob.conv.has(aid)) ob.conv.set(aid, { itens: new Map(), entregas: new Map(), pedidos: new Map(), carregada: false });
    return ob.conv.get(aid);
  }

  async function carregarConversa(aid) {
    let r;
    try { r = await api("GET", `/api/openbot/agentes/${encodeURIComponent(aid)}/conversa`); } catch (e) { toast(e.message, "erro"); return; }
    const c = convDe(aid);
    c.itens = new Map((r.itens || []).map((x) => [x.id, x]));
    c.entregas = new Map((r.entregas || []).map((x) => [x.id, x]));
    const pedidos = new Map();
    for (const [lista, tipo] of [[r.pendentes?.aprovacoes, "approval"], [r.pendentes?.perguntas, "prompt"], [r.pendentes?.navegador, "browser"]]) {
      for (const d of lista || []) pedidos.set(d.requestId, { tipo, dados: d, estado: "aberto" });
    }
    // pedidos resolvidos nesta sessão continuam como linha curta ("Aceito às 14:02")
    for (const [rid, p] of c.pedidos) if (p.estado !== "aberto" && !pedidos.has(rid)) pedidos.set(rid, p);
    c.pedidos = pedidos;
    c.carregada = true;
    if (r.agente) ob.agentes.set(aid, { ...agente(aid), ...r.agente });
  }

  const TIPO_ATIVIDADE = { "openbot.approval": "approval", "openbot.prompt": "prompt", "openbot.browser": "browser" };

  function aplicarEvento(aid, ev) {
    const c = convDe(aid);
    const agora = new Date().toISOString();
    switch (ev.type) {
      case "RUN_STARTED":
        if (!c.entregas.has(ev.runId)) c.entregas.set(ev.runId, { id: ev.runId, status: "queued", desde: agora });
        break;
      case "CUSTOM":
        if (ev.name === "openbot.delivery" && ev.value) {
          // runId diz de qual entrega é (duas mensagens seguidas: a segunda espera na fila)
          const alvo = ev.value.runId ? c.entregas.get(ev.value.runId) : [...c.entregas.values()].pop();
          if (alvo) Object.assign(alvo, { status: ev.value.status || alvo.status, posicao: ev.value.position ?? alvo.posicao, item: ev.value.item || alvo.item });
        }
        break;
      case "STEP_STARTED": {
        const alvo = ev.runId ? c.entregas.get(ev.runId) : [...c.entregas.values()].find((e) => e.status !== "running");
        if (alvo) alvo.status = "running";
        break;
      }
      case "TEXT_MESSAGE_START":
        if (!c.itens.has(ev.messageId)) c.itens.set(ev.messageId, { k: ev.role === "user" ? "user" : "texto", id: ev.messageId, texto: "", ts: agora });
        break;
      case "TEXT_MESSAGE_CONTENT": {
        const it = c.itens.get(ev.messageId);
        if (it && !it._completo) it.texto = (it.texto || "") + (ev.delta || "");
        break;
      }
      case "TEXT_MESSAGE_END": {
        const it = c.itens.get(ev.messageId);
        if (it) it._completo = true;
        break;
      }
      case "RUN_FINISHED":
        c.entregas.delete(ev.runId);
        if (ev.outcome?.type === "cancelled") c.itens.set(`ob-fim:${ev.runId}`, { k: "sistema", id: `ob-fim:${ev.runId}`, texto: "", ts: agora, status: "cancelled" });
        if (ev.outcome?.type === "interrupt") {
          for (const i of ev.outcome.interrupts || []) {
            c.pedidos.set(i.id, { tipo: "approval", interrupt: true, estado: "aberto",
              dados: { requestId: i.id, command: i.message || i.reason, reason: i.reason, kind: i.toolCallId ? "tool" : null } });
          }
        }
        break;
      case "RUN_ERROR": {
        const did = ev.metadata?.runId || [...c.entregas.keys()][0];
        if (did) c.entregas.delete(did);
        if (ev.code === "openbot.perdida") {
          // o Cais parou de acompanhar (prazo ou 404): tira o fantasma e deixa uma nota neutra, não "falhou"
          const id = `ob-perdida:${did || Date.now()}`;
          c.itens.set(id, { k: "sistema", id, texto: "", ts: agora, status: "perdida" });
          break;
        }
        const id = did ? `ob-err:${did}` : `ob-err:${Date.now()}`;
        c.itens.set(id, { k: "sistema", id, texto: ev.message || "", ts: agora, status: "failed" });
        break;
      }
      case "ACTIVITY_SNAPSHOT": {
        const tipo = TIPO_ATIVIDADE[ev.activityType];
        const d = ev.content || {};
        if (!tipo || !d.requestId) break;
        const antes = c.pedidos.get(d.requestId);
        if (antes && ev.replace === undefined && antes.estado !== "aberto") break; // já resolvido aqui: não reabre
        c.pedidos.set(d.requestId, { tipo, dados: d, estado: d.estado || "aberto", como: d.como, em: d.estado !== "aberto" ? agora : null });
        break;
      }
      default:
        break; // tipos que esta fonte não usa: ignorados (spec: não é erro)
    }
  }

  // =====================================================================
  // render
  // =====================================================================
  function tiqueRelogio() {
    if (!ob.aberta) return;
    for (const n of ob.raiz.querySelectorAll("[data-desde]")) {
      const pre = n.dataset.prefixo ? tx(n.dataset.prefixo, { t: decorrido(n.dataset.desde) }) : decorrido(n.dataset.desde);
      if (n.textContent !== pre) n.textContent = pre;
    }
  }

  function render() {
    if (!ob.raiz || !ob.aberta) return;
    let cab = ob.raiz.querySelector(".ob-cab");
    if (!cab) {
      ob.raiz.replaceChildren(el("header", { class: "ob-cab" }), el("div", { class: "ob-corpo" }));
      cab = ob.raiz.querySelector(".ob-cab");
    }
    pintarCabecalho(cab);
    const corpo = ob.raiz.querySelector(".ob-corpo");
    const vazio = estadoVazio();
    corpo.dataset.vista = vazio ? "vazio" : ob.vista;
    if (vazio) { ob.cartoes.clear(); corpo.replaceChildren(vazio); return; }
    if (ob.vista === "bot" && ob.atual) renderBot(false);
    else renderGrade(corpo);
  }

  function contagem() {
    const ags = [...ob.agentes.values()];
    return { n: ags.length, trabalhando: ags.filter((a) => estadoVisto(a) === "trabalhando").length, pend: ob.total };
  }

  function pintarCabecalho(cab) {
    const e = ob.estado || {};
    const k = contagem();
    const novos = [...ob.agentes.values()].filter(semKit);
    const sig = JSON.stringify([e.conectado, e.endereco, e.origem, e.motivo, k, ob.vista, novos.map((a) => a.id), idiomaSig()]);
    if (cab.dataset.sig === sig) return;
    cab.dataset.sig = sig;
    // chip em palavras simples; o endereço técnico fica no title (quem precisa passa o mouse)
    const tecnico = e.conectado ? `${e.endereco || "127.0.0.1"} · ${e.origem === "auto" ? tx("obAuto") : tx("obManual")}` : null;
    const chip = el("span", { class: "ob-chip" + (e.conectado ? " ok" : ""), title: tecnico },
      el("span", { class: "ob-chip-ponto", "aria-hidden": "true" }),
      el("span", {}, e.conectado ? tx("obConectado") : tx(motivoChave(e.motivo))));
    const conts = el("span", { class: "ob-contadores mono" },
      txp("obNBots", k.n), " · ", txp("obNTrabalhando", k.trabalhando), " · ",
      el("span", { class: k.pend ? "ob-pend-txt" : "" }, txp("obPendencias", k.pend)));
    cab.replaceChildren(...[
      el("span", { class: "ob-cab-bot" }, iconeEquipe(20, e.conectado)),
      el("h2", { class: "ob-titulo", id: "ob-titulo" }, tx("obTitulo")),
      chip,
      e.conectado ? conts : null,
      // aviso discreto e clicável: abre o Ferramental do primeiro bot sem o kit
      novos.length && window.Ferramental ? el("button", { class: "btn-fantasma btn-sm ob-kit-novos", type: "button",
        title: tx("obKitNovosDica"), onclick: () => darBoasVindas(novos[0]) }, icone("plug"), txp("obKitNovos", novos.length)) : null,
      el("span", { class: "ob-cab-folga" }),
      el("button", { class: "btn-icone btn-icone-sm", type: "button", title: tx("obAtualizar"), "aria-label": tx("obAtualizar"), onclick: atualizar }, icone("refresh")),
      el("button", { class: "btn btn-sm", type: "button", onclick: () => abrirDialogo() }, icone("plug"), tx("obConexao")),
      el("button", { class: "btn-icone btn-icone-sm", type: "button", title: tx("obFecharSala"), "aria-label": tx("obFecharSala"), onclick: fechar }, icone("x")),
    ].filter(Boolean)); // replaceChildren escreveria "null" como texto
  }
  const idiomaSig = () => (typeof idiomaAtual === "function" ? idiomaAtual() : "");

  function motivoChave(m) {
    return ({ desligado: "obMotivoDesligado", nao_configurado: "obMotivoNaoConfigurado", fechado: "obMotivoFechado", token: "obMotivoToken",
      proibido: "obMotivoProibido", nao_openbot: "obMotivoNaoOpenBot", sem_agentes: "obMotivoSemAgentes", conectando: "obMotivoConectando" })[m] || "obMotivoFechado";
  }

  async function atualizar() {
    try {
      const r = await api("POST", "/api/openbot/testar");
      if (!r.ok) toast(tx(motivoChave(r.motivo)), "aviso");
      ob.estado = await api("GET", "/api/openbot/estado");
      definirAgentes(await api("GET", "/api/openbot/agentes"));
      if (ob.atual) await carregarConversa(ob.atual);
      render();
      pintarBotaoLateral();
    } catch (e) { toast(e.message, "erro"); }
  }

  // ---- estados vazios (bot grande sonolento) ----
  function estadoVazio() {
    const e = ob.estado;
    if (!e) return null;
    const passo = (n, texto) => el("li", {}, el("span", { class: "ob-passo-n mono" }, String(n)), el("span", {}, texto));
    const caixa = (humor, titulo, texto, ...extra) => el("div", { class: "ob-vazio" },
      bot("cais-openbot", 120, humor), el("h3", {}, titulo), texto ? el("p", {}, texto) : null, ...extra);
    if (e.motivo === "desligado" || e.motivo === "nao_configurado") {
      return caixa("dormindo", tx("obVazioConecteTitulo"), null,
        el("ol", { class: "ob-passos" }, passo(1, tx("obPasso1")), passo(2, tx("obPasso2")), passo(3, tx("obPasso3"))),
        el("button", { class: "btn primario", type: "button", onclick: () => abrirDialogo(undefined, { ligar: true }) }, icone("plug"), tx("obConfigurarConexao")),
        el("p", { class: "ob-vazio-nota" }, tx("obNotaRostos")));
    }
    if (e.conectado && e.motivo === "sem_agentes") {
      return caixa("dormindo", tx("obVazioSemAgentes"), tx("obVazioSemAgentesDica"),
        el("button", { class: "btn", type: "button", onclick: atualizar }, icone("refresh"), tx("obTentarDeNovo")));
    }
    if (!e.conectado && e.motivo === "token") {
      return caixa("erro", tx("obVazioTokenTitulo"), tx("obVazioTokenDica"),
        el("div", { class: "ob-vazio-acoes" },
          el("button", { class: "btn primario", type: "button", onclick: () => abrirDialogo("auto") }, tx("obDetectar")),
          el("button", { class: "btn", type: "button", onclick: () => abrirDialogo("manual") }, tx("obColarToken"))));
    }
    if (!e.conectado && e.motivo === "nao_openbot") {
      return caixa("erro", tx("obVazioNaoOpenBotTitulo"), tx("obVazioNaoOpenBotDica"),
        el("div", { class: "ob-vazio-acoes" },
          el("button", { class: "btn primario", type: "button", onclick: () => abrirDialogo("auto") }, tx("obDetectar")),
          el("button", { class: "btn", type: "button", onclick: () => abrirDialogo("manual") }, tx("obConexao"))));
    }
    if (!e.conectado && (e.motivo === "fechado" || e.motivo === "proibido")) {
      return caixa("dormindo", tx("obVazioFechadoTitulo"), tx("obVazioFechadoDica"),
        el("div", { class: "ob-vazio-acoes" },
          el("button", { class: "btn", type: "button", onclick: atualizar }, icone("refresh"), tx("obTentarDeNovo")),
          el("button", { class: "btn-fantasma btn-sm", type: "button", onclick: () => abrirDialogo() }, tx("obConexao"))),
        e.tentar_em ? el("p", { class: "ob-vazio-nota mono" }, tx("obProximaTentativa", { s: e.tentar_em })) : null);
    }
    if (!e.conectado && !ob.agentes.size) {
      return el("div", { class: "ob-grade" }, ...[0, 1, 2].map(() => el("div", { class: "ob-cartao ob-esqueleto", "aria-hidden": "true" },
        el("div", { class: "ob-palco" }, el("span", { class: "ob-esq-bot" })), el("span", { class: "ob-esq-linha" }), el("span", { class: "ob-esq-linha curta" }))));
    }
    return null;
  }

  // ---- grade (cartões com identidade estável; a ordem vem de style.order) ----
  /** Usando o Cais agora (o OpenBot não conta isso; a presença na aba conta): vale mais que "livre". */
  function noCais(a) { return ["ocioso", "respondeu"].includes(a.estado) ? window.BotsAba?.onde(a.id) || null : null; }
  const estadoVisto = (a) => (noCais(a) ? "trabalhando" : a.estado);
  /** A prévia é uma linha de texto: sem as marcas do Markdown. */
  const semMarcas = (s) => String(s || "").replace(/```[^\n]*\n?/g, "").replace(/\*\*|__|`/g, "").replace(/^\s{0,3}(#{1,6}|[-*>]|\d+\.)\s+/gm, "").replace(/\[([^\]]+)\]\([^)]*\)/g, "$1").replace(/\s+/g, " ").trim();

  function textoEstado(a) {
    const aqui = noCais(a);
    if (aqui) return { t: tx("obNaAba", { titulo: tituloPartida(aqui.t) }) };
    if (a.estado === "trabalhando" && a.fila) {
      if (a.fila.status === "queued" && a.fila.posicao > 1) return { t: tx("obNaFilaPos", { n: a.fila.posicao }) };
      if (a.fila.status === "queued") return { t: tx("obNaFila") };
      return { t: tx("obTrabalhandoHa", { t: decorrido(a.fila.desde) }), desde: a.fila.desde, prefixo: "obTrabalhandoHa" };
    }
    if (a.estado === "aguardando") {
      const p = (a.pedidos || [])[0];
      return { t: p?.tipo === "approval" ? tx("obPrecisaAprovar") : p?.tipo === "prompt" ? tx("obPrecisaResponder") : tx("obPrecisaVoce") };
    }
    if (a.estado === "erro") return { t: tx("obUltimaFalhou") };
    if (a.estado === "respondeu") return { t: tx("obRespondeu") };
    return { t: tx("obOcioso") };
  }

  /** O detalhe técnico (o que conta como "trabalhando" ou pendência): title/aria-description, não uma nota na grade. */
  function dicaEstado(a) {
    return a.estado === "trabalhando" ? tx("obDicaTrabalhando") : a.estado === "aguardando" ? tx("obDicaPendencias") : null;
  }

  function linhaEstado(a, classe = "ob-estado") {
    const te = textoEstado(a);
    return el("span", { class: classe, title: dicaEstado(a) }, celulaCodigo(ESTADO_COD[estadoVisto(a)] || "livre"),
      el("span", { class: "ob-estado-txt", "data-desde": te.desde, "data-prefixo": te.prefixo }, te.t));
  }

  function seloPendencias(n) {
    return n ? el("span", { class: "ob-selo-pend mono" }, txp("obPendencias", n)) : null;
  }

  function renderGrade(corpo) {
    let grade = corpo.querySelector(":scope > .ob-grade:not(.ob-esq)");
    if (!grade || grade.querySelector(".ob-esqueleto")) {
      grade = el("div", { class: "ob-grade", role: "list", "aria-label": tx("obTitulo") });
      corpo.replaceChildren(grade); // os bots primeiro: nada de nota técnica em cima da grade
      ob.cartoes.clear();
    }
    const ags = [...ob.agentes.values()];
    const vistos = new Set();
    ags.sort((x, y) => (ORDEM[x.estado] ?? 9) - (ORDEM[y.estado] ?? 9) || String(x.nome).localeCompare(String(y.nome)));
    ags.forEach((a, i) => {
      vistos.add(a.id);
      let c = ob.cartoes.get(a.id);
      if (!c) {
        // o cartão é um item de lista; o controle de verdade é o botão do nome, que cobre o cartão (::after)
        c = el("article", { class: "ob-cartao", role: "listitem", "data-id": a.id });
        ob.cartoes.set(a.id, c);
        grade.append(c);
      }
      c.style.order = String(i);
      pintarCartao(c, a);
    });
    for (const [id, c] of ob.cartoes) if (!vistos.has(id)) { c.remove(); ob.cartoes.delete(id); }
    tiqueRelogio();
  }

  function pintarCartao(c, a) {
    const sig = JSON.stringify([textoEstado(a).t, a.nome, a.estado, a.pendencias, a.fila, a.ultima, a.rotinas?.length, a.modelo, a.pedidos, a.kit, idiomaSig()]);
    if (c.dataset.sig === sig) return;
    c.dataset.sig = sig;
    c.dataset.estado = a.estado;
    const te = textoEstado(a);
    const rotulo = `${tx("obConversarCom", { nome: a.nome })}, ${te.t}${a.pendencias ? ", " + txp("obPendencias", a.pendencias) : ""}`;
    const meta = [a.modelo, a.rotinas?.length ? txp("obNRotinas", a.rotinas.length) : null].filter(Boolean);
    const focado = c.contains(document.activeElement) ? document.activeElement.dataset.foco || "nome" : null;
    c.replaceChildren(
      el("div", { class: "ob-palco" }, bot(a.id, 96, HUMOR[estadoVisto(a)])),
      el("div", { class: "ob-cartao-info" },
        el("div", { class: "ob-cartao-topo" },
          // o botão cobre o cartão: a dica do estado mora nele (o title da linha de estado ficaria embaixo do ::after)
          el("h3", { class: "ob-nome" },
            el("button", { class: "ob-nome-btn", type: "button", "aria-label": rotulo, "aria-description": dicaEstado(a),
              title: dicaEstado(a) ? `${a.nome}\n${dicaEstado(a)}` : a.nome, onclick: () => abrirBot(a.id) }, a.nome)),
          seloPendencias(a.pendencias)),
        meta.length ? el("p", { class: "ob-meta mono" }, meta.join(" · ")) : null,
        linhaEstado(a),
        el("p", { class: "ob-previa" + (a.ultima ? "" : " vazia") }, semMarcas(a.ultima?.texto) || tx("obSemConversa")),
        acoesKit(a),
        el("span", { class: "btn btn-sm ob-conversar", "aria-hidden": "true" }, tx("obConversar"))),
    );
    if (focado) (c.querySelector(`[data-foco="${focado}"]`) || c.querySelector(".ob-nome-btn"))?.focus({ preventScroll: true }); // repintar não tira o foco do teclado
  }

  // ---- Ferramental do Cais (static/ferramental.js): selo do kit e botões rotulados no cartão ----
  function semKit(a) { return a.kit?.estado === "sem_kit"; }

  function acoesKit(a) {
    if (!window.Ferramental) return null;
    const k = a.kit || {};
    const selo = semKit(a) ? el("span", { class: "ob-kit-selo" }, tx("obKitSemKit"))
      : k.estado === "recebido" ? el("span", { class: "ob-kit-selo ok", title: k.par || "" }, tx("obKitNivel", { nivel: tx(`fmNivel${(k.nivel || "leitura")[0].toUpperCase()}${(k.nivel || "leitura").slice(1)}`) }))
        : k.estado === "revogado" ? el("span", { class: "ob-kit-selo" }, tx("obKitRevogado")) : null;
    return el("div", { class: "ob-kit-acoes" },
      selo,
      semKit(a) ? el("button", { class: "btn btn-sm", type: "button", "data-foco": "kit", onclick: () => darBoasVindas(a) }, icone("plug"), tx("obDarBoasVindas")) : null,
      el("button", { class: "btn btn-sm", type: "button", "data-foco": "ferramental", onclick: () => window.Ferramental.abrir(a.id, a.nome) }, icone("sliders"), tx("obFerramental")),
      k.aviso === "falta_projetos" ? el("span", { class: "ob-kit-aviso", title: tx("fmFaltaProjetos") }, icone("alert"), tx("obKitFaltaProjetos")) : null);
  }

  function darBoasVindas(a) {
    window.Ferramental.abrir(a.id, a.nome, { focar: "#fm-boas-vindas" });
  }

  async function atualizarEquipe() {
    try {
      definirAgentes(await api("GET", "/api/openbot/agentes"));
      render();
      pintarBotaoLateral();
    } catch {}
  }

  /** O controle focável de um cartão da grade (o botão do nome). */
  function focoCartao(c) {
    return c?.querySelector(".ob-nome-btn") || null;
  }

  // ---- vista do bot ----
  function renderBot(rolar) {
    if (!ob.aberta || ob.vista !== "bot" || !ob.atual) return;
    const corpo = ob.raiz.querySelector(".ob-corpo");
    if (!corpo || corpo.dataset.vista === "vazio") return;
    const aid = ob.atual;
    let vista = corpo.querySelector(":scope > .ob-bot");
    if (!vista || vista.dataset.id !== aid) {
      vista = el("div", { class: "ob-bot", "data-id": aid },
        el("nav", { class: "ob-lista", "aria-label": tx("obTitulo") }),
        el("div", { class: "ob-conv-col" },
          el("header", { class: "ob-bot-cab" }),
          el("div", { class: "ob-rolagem" },
            el("div", { class: "ob-conv" }, el("p", { class: "ob-aviso-topo" }, tx("obAvisoTopo")), el("ol", { class: "ob-msgs" }))), // sem aria-live: quem anuncia é #ob-anuncio
          escrever(aid)));
      corpo.replaceChildren(vista);
      ob.cartoes.clear();
      rolar = true;
    }
    pintarLista(vista.querySelector(".ob-lista"));
    pintarCabecalhoBot(vista.querySelector(".ob-bot-cab"), agente(aid));
    const rol = vista.querySelector(".ob-rolagem");
    const noFim = rol.scrollHeight - rol.scrollTop - rol.clientHeight < 60;
    pintarMensagens(vista.querySelector(".ob-msgs"), aid);
    pintarEscrever(vista.querySelector(".ob-escrever"));
    if (rolar || noFim) rol.scrollTop = rol.scrollHeight;
    tiqueRelogio();
  }

  function pintarLista(nav) {
    const ags = [...ob.agentes.values()].sort((x, y) => (ORDEM[x.estado] ?? 9) - (ORDEM[y.estado] ?? 9) || String(x.nome).localeCompare(String(y.nome)));
    const sig = JSON.stringify([ob.atual, ags.map((a) => [a.id, a.nome, a.estado, a.pendencias]), idiomaSig()]);
    if (nav.dataset.sig === sig) return;
    nav.dataset.sig = sig;
    nav.replaceChildren(
      el("button", { class: "btn-fantasma btn-sm ob-voltar", type: "button", onclick: mostrarEquipe }, icone("arrow-right", "ic ic-voltar"), tx("obEquipe")),
      el("ul", {}, ...ags.map((a) => el("li", {},
        el("button", { class: "ob-lista-item", type: "button", "aria-current": a.id === ob.atual ? "true" : null, onclick: () => abrirBot(a.id) },
          bot(a.id, 20), el("span", { class: "ob-lista-nome" }, a.nome),
          a.pendencias ? el("span", { class: "ob-lista-n mono" }, String(a.pendencias)) : null,
          el("span", { class: "ob-lista-cel" }, celulaCodigo(ESTADO_COD[a.estado] || "livre")))))));
  }

  function pintarCabecalhoBot(cab, a) {
    const te = textoEstado(a);
    const sig = JSON.stringify([a.id, a.nome, a.estado, a.pendencias, a.fila, a.rotinas?.length, te.t.replace(/\d/g, ""), a.kit?.estado, idiomaSig()]);
    if (cab.dataset.sig === sig) return;
    cab.dataset.sig = sig;
    const meta = [a.modelo, a.rotinas?.length ? txp("obNRotinas", a.rotinas.length) : null, a.id].filter(Boolean);
    cab.replaceChildren(
      el("button", { class: "btn-icone btn-icone-sm ob-voltar-curto", type: "button", title: tx("obEquipe"), "aria-label": tx("obEquipe"), onclick: mostrarEquipe }, icone("arrow-right", "ic ic-voltar")),
      el("div", { class: "ob-bot-retrato" }, bot(a.id, 120, HUMOR[a.estado], `${a.nome}, ${te.t}`)),
      el("div", { class: "ob-bot-id" },
        el("h2", { class: "ob-bot-nome" }, a.nome),
        linhaEstado(a),
        el("p", { class: "ob-meta mono" }, meta.join(" · ")),
        seloPendencias(a.pendencias)),
      el("div", { class: "ob-bot-acoes" },
        window.Ferramental ? el("button", { class: "btn btn-sm", type: "button", onclick: () => window.Ferramental.abrir(a.id, a.nome) },
          icone("sliders"), semKit(a) ? tx("obDarBoasVindas") : tx("obFerramental")) : null,
        el("button", { class: "btn btn-sm", type: "button", onclick: () => novaConversa(a.id) }, icone("refresh"), tx("obNovaConversa")),
        el("button", { class: "btn-icone btn-icone-sm", type: "button", title: tx("obMais"), "aria-label": tx("obMais"), "aria-haspopup": "menu",
          onclick: (ev) => { const r = ev.currentTarget.getBoundingClientRect(); abrirMenuContexto(r.left, r.bottom + 4, [
            { rotulo: tx("obCopiarId"), icone: "copy", acao: () => copiar(a.id) },
            { rotulo: tx("obConexao"), icone: "plug", acao: () => abrirDialogo() },
          ]); } }, icone("more"))),
    );
  }

  async function novaConversa(aid) {
    const ok = await confirmar({ titulo: tx("obNovaConversaTitulo", { nome: nomeBot(aid) }), mensagem: tx("obNovaConversaMsg"), ok: tx("obNovaConversa"), perigo: true });
    if (!ok) return;
    try {
      await api("POST", `/api/openbot/agentes/${encodeURIComponent(aid)}/nova-conversa`);
      await carregarConversa(aid);
      renderBot(true);
      toast(tx("obContextoLimpo"), "ok");
    } catch (e) { toast(e.message, "erro"); }
  }

  // ---- mensagens (render por chave: só cria o que mudou, nós estáveis no lugar) ----
  function entradasConversa(aid) {
    const c = convDe(aid);
    const itens = [...c.itens.values()];
    const ultimaResp = [...itens].reverse().find((x) => x.k === "texto");
    const out = itens.map((it) => ({ chave: `i:${it.id}`, sig: JSON.stringify([it.texto, it.status, it.erro, it === ultimaResp, idiomaSig()]), criar: () => noItem(aid, it, it === ultimaResp) }));
    const esperando = [...c.pedidos.values()].some((p) => p.estado === "aberto");
    for (const e of c.entregas.values()) {
      out.push({ chave: `e:${e.id}`, sig: JSON.stringify([e.status, e.posicao, e.desde, esperando, idiomaSig()]), criar: () => noFantasma(aid, e, esperando) });
    }
    for (const [rid, p] of c.pedidos) {
      out.push({ chave: `p:${rid}`, sig: JSON.stringify([p.estado, p.como, idiomaSig()]), criar: () => cartaoPedido(aid, p) });
    }
    return out;
  }

  function pintarMensagens(ol, aid) {
    const entradas = entradasConversa(aid);
    const atuais = new Map([...ol.children].map((n) => [n.dataset.chave, n]));
    const criar = (e) => { const n = e.criar(); n.dataset.chave = e.chave; n.dataset.sig = e.sig; return n; };
    let ref = ol.firstElementChild;
    for (const e of entradas) {
      let n = atuais.get(e.chave);
      atuais.delete(e.chave);
      if (n && n.dataset.sig !== e.sig) {
        // pergunta aberta com o foco dentro: não perde o que o usuário está escolhendo/digitando
        const segurar = e.chave.startsWith("p:") && n.dataset.estado === "aberto" && n.contains(document.activeElement) && !e.sig.includes("resolvido");
        if (segurar) n.dataset.sig = e.sig;
        else {
          const novo = criar(e);
          n.replaceWith(novo);
          if (ref === n) ref = novo;
          n = novo;
        }
      } else if (!n) {
        n = criar(e);
      }
      if (n === ref) ref = ref.nextElementSibling;
      else ol.insertBefore(n, ref);
    }
    for (const n of atuais.values()) n.remove();
  }

  function corpoTexto(texto) {
    return el("div", { class: "lt-texto md ob-md" }, renderMarkdown(texto || ""));
  }

  function noItem(aid, it, ultima) {
    if (it.k === "user") {
      const falhou = it.status === "falhou";
      return el("li", { class: "ob-linha ob-linha-user" },
        el("article", { class: "ob-msg ob-user" + (falhou ? " falhou" : "") },
          el("header", { class: "ob-msg-cab" }, el("span", { class: "ob-papel" }, tx("voce")), it.ts ? elTempo(it.ts) : null,
            it.status === "enviando" ? el("span", { class: "ob-msg-st mono" }, tx("obEnviando")) : null),
          el("div", { class: "ob-user-texto" }, it.texto || ""),
          falhou ? el("div", { class: "ob-falha" }, icone("alert"), el("span", {}, tx("obEnvioFalhou")),
            el("button", { class: "btn btn-sm", type: "button", onclick: () => enviar(aid, it.texto, it.id) }, tx("obTentarDeNovo"))) : null));
    }
    if (it.k === "texto") {
      return el("li", { class: "ob-linha ob-linha-bot" },
        el("span", { class: "ob-msg-bot" }, bot(aid, 28, ultima ? "respondeu" : "ocioso")),
        el("article", { class: "ob-msg ob-resp" },
          el("header", { class: "ob-msg-cab" }, el("span", { class: "ob-papel bot" }, nomeBot(aid)), it.ts ? elTempo(it.ts) : null,
            el("button", { class: "btn-icone btn-icone-xs ob-copiar", type: "button", title: tx("obCopiarResposta"), "aria-label": tx("obCopiarResposta"), onclick: () => copiar(it.texto || "") }, icone("copy"))),
          corpoTexto(it.texto)));
    }
    // sistema
    if (it.status === "failed") {
      return el("li", { class: "ob-linha ob-linha-bot" },
        el("span", { class: "ob-msg-bot" }, bot(aid, 28, "erro")),
        el("article", { class: "ob-msg ob-erro" },
          el("header", { class: "ob-msg-cab" }, icone("alert"), el("span", { class: "ob-papel" }, tx("obEntregaFalhou")), it.ts ? elTempo(it.ts) : null),
          el("p", { class: "ob-erro-txt" }, it.texto || "")));
    }
    if (it.status === "contexto_limpo") {
      return el("li", { class: "ob-divisor" }, el("span", {}, tx("obContextoLimpoDivisor")), it.ts ? elTempo(it.ts) : null);
    }
    if (it.status === "perdida") return el("li", { class: "ob-nota-linha" }, tx("obEntregaPerdida"));
    return el("li", { class: "ob-nota-linha" }, tx(it.status === "cancelled" ? "obEntregaCancelada" : "obEntregaInterrompida"));
  }

  function noFantasma(aid, e, esperando) {
    const fila = e.status === "queued";
    // com um pedido aberto do mesmo bot, a resposta está parada esperando você: nada de ATIVO + cronômetro
    if (esperando && !fila) {
      return el("li", { class: "ob-linha ob-linha-bot ob-fantasma" },
        el("span", { class: "ob-msg-bot" }, bot(aid, 28, "aguardando")),
        el("article", { class: "ob-msg ob-resp" },
          el("header", { class: "ob-msg-cab" }, el("span", { class: "ob-papel bot" }, nomeBot(aid))),
          el("p", { class: "ob-fantasma-txt" }, celulaCodigo("aguarda"), el("span", {}, tx("obEsperandoVoce")))));
    }
    const t = fila ? (e.posicao > 1 ? tx("obNaFilaPos", { n: e.posicao }) : tx("obNaFila")) : tx("obTrabalhandoHa", { t: decorrido(e.desde) });
    // o cronômetro é aria-hidden (mudaria a cada segundo); o leitor de tela fica com o texto estático
    return el("li", { class: "ob-linha ob-linha-bot ob-fantasma" },
      el("span", { class: "ob-msg-bot" }, bot(aid, 28, "trabalhando")),
      el("article", { class: "ob-msg ob-resp" },
        el("header", { class: "ob-msg-cab" }, el("span", { class: "ob-papel bot" }, nomeBot(aid))),
        el("p", { class: "ob-fantasma-txt" }, celulaCodigo("ativo"),
          fila ? el("span", {}, t)
            : el("span", {}, el("span", { "aria-hidden": "true", "data-desde": e.desde, "data-prefixo": "obTrabalhandoHa" }, t),
              el("span", { class: "sr-only" }, tx("obTrabalhando"))))));
  }

  // ---- cartões de pedido (aprovação, pergunta, navegador) com o rosto do bot ----
  function cartaoPedido(aid, p) {
    const d = p.dados || {};
    const nome = nomeBot(aid);
    if (p.estado !== "aberto") {
      const como = { aceito: "obPedidoAceito", recusado: "obPedidoRecusado", respondido: "obPedidoRespondido", expirado: "obPedidoExpirou", fora: "obPedidoNoOpenBot" }[p.como] || "obPedidoNoOpenBot";
      return el("li", { class: "ob-linha ob-pedido-feito", "data-estado": "resolvido" },
        bot(aid, 20, "ocioso"), icone(p.como === "expirado" ? "info" : "check"),
        el("span", {}, tx(como, { nome })), p.em ? elTempo(p.em) : null);
    }
    const topo = (titulo) => el("header", { class: "ob-pedido-topo" },
      el("span", { class: "ob-pedido-rosto" }, bot(aid, 40, "aguardando")),
      el("h3", { class: "ob-pedido-tit" }, titulo),
      celulaCodigo("aguarda"));
    const li = el("li", { class: "ob-linha ob-pedido", "data-estado": "aberto", tabindex: "-1" });
    const erro = el("p", { class: "alerta erro", role: "alert", hidden: true });
    const falhar = (e) => { erro.textContent = e.message; erro.hidden = false; };
    // resolvido: o <li> é trocado pela linha curta; se o foco estava nele, vai para o próximo pedido ou o compositor
    // (só de quem ficou nele: num pedido, as teclas respondem)
    const focoNoPedido = () => {
      const nele = () => li.contains(document.activeElement), tinha = nele(), fica = ondeEstou();
      return () => nele() || (tinha && fica());
    };
    const resolver = (tipoAtividade, como, tinhaFoco) => {
      const ir = tinhaFoco();
      aplicarEvento(aid, { type: "ACTIVITY_SNAPSHOT", activityType: tipoAtividade, replace: true, content: { ...d, estado: "resolvido", como } });
      renderBot(false);
      if (ir) requestAnimationFrame(() => {
        const alvo = ob.raiz.querySelector('.ob-msgs .ob-pedido[data-estado="aberto"]') || ob.raiz.querySelector(".ob-escrever textarea:not([disabled])");
        alvo?.focus({ preventScroll: false });
      });
    };
    // 409 = o pedido expirou (o servidor responde 503, não 409, quando a integração está desligada)

    if (p.tipo === "approval") {
      const decidir = async (decisao, botoes) => {
        const tinhaFoco = focoNoPedido();
        botoes.forEach((b) => (b.disabled = true));
        try {
          await api("POST", `/api/openbot/agentes/${encodeURIComponent(aid)}/aprovacoes/${encodeURIComponent(d.requestId)}`, { decisao });
          resolver("openbot.approval", decisao === "aceitar" ? "aceito" : "recusado", tinhaFoco);
        } catch (e) {
          botoes.forEach((b) => (b.disabled = false));
          if (e.status === 409) resolver("openbot.approval", "expirado", tinhaFoco);
          else falhar(e);
        }
      };
      const recusar = el("button", { class: "btn", type: "button" }, el("span", {}, tx("obRecusar")), el("kbd", {}, "R"));
      const aceitar = el("button", { class: "btn primario", type: "button" }, el("span", {}, tx("obAceitar")), el("kbd", {}, "A"));
      const botoes = [recusar, aceitar];
      recusar.onclick = () => decidir("recusar", botoes);
      aceitar.onclick = () => decidir("aceitar", botoes);
      li.addEventListener("keydown", (ev) => {
        if (ev.target.closest("textarea, input") || ev.ctrlKey || ev.altKey || ev.metaKey) return;
        if (ev.key === "a" || ev.key === "A") { ev.preventDefault(); aceitar.click(); }
        if (ev.key === "r" || ev.key === "R") { ev.preventDefault(); recusar.click(); }
      });
      const perms = Array.isArray(d.permissions) ? d.permissions : d.permissions && typeof d.permissions === "object" ? Object.keys(d.permissions) : [];
      li.append(el("article", { class: "ob-pedido-card" },
        topo(tx("obQuerExecutar", { nome })),
        d.command ? el("pre", { class: "ob-cmd" }, String(d.command)) : null,
        d.cwd ? el("p", { class: "ob-cwd mono" }, String(d.cwd)) : null,
        d.reason ? el("p", { class: "ob-motivo" }, String(d.reason)) : null,
        perms.length || d.grantRoot ? el("ul", { class: "ob-perms mono" }, ...perms.slice(0, 8).map((x) => el("li", {}, String(x))), d.grantRoot ? el("li", {}, `grantRoot: ${d.grantRoot}`) : null) : null,
        erro,
        el("div", { class: "ob-pedido-acoes" }, ...botoes)));
      return li;
    }

    if (p.tipo === "browser" || d.requiresOpenBot) {
      li.append(el("article", { class: "ob-pedido-card" },
        topo(p.tipo === "browser" ? tx("obQuerNavegador", { nome }) : tx("obTemPergunta", { nome })),
        el("p", { class: "ob-motivo" }, p.tipo === "browser" ? tx("obNavegadorNoOpenBot") : tx("obPerguntaSecreta"))));
      return li;
    }

    // pergunta: até 5 opções = escolha única; múltipla ou mais de 5 = caixas (id "choice"); sem opções = texto
    const campos = [];
    const blocos = (d.questions || []).map((q, qi) => {
      const ops = Array.isArray(q.options) ? q.options : null;
      const qid = q.id || "choice";
      const base = `ob-q-${String(d.requestId).replace(/[^\w-]/g, "_")}-${qi}`;
      const bloco = el("fieldset", { class: "ob-pergunta" }, q.header ? el("legend", { class: "ob-perg-cab", id: `${base}-cab` }, q.header) : null,
        q.question ? el("p", { class: "ob-perg-txt", id: `${base}-txt` }, q.question) : null);
      const nomeGrupo = [q.header ? `${base}-cab` : null, q.question ? `${base}-txt` : null].filter(Boolean).join(" ") || null;
      if (!ops || !ops.length) {
        const ta = el("textarea", { class: "ob-perg-campo", rows: "2", "aria-label": q.question || q.header || tx("obResposta") });
        campos.push(() => [qid, ta.value.trim() ? [ta.value.trim()] : []]);
        bloco.append(ta);
      } else if (!q.multiple && ops.length <= 5) {
        // rádio nativo (um Tab para o grupo, setas entre as opções), com o visual de .ob-opcao
        const grupo = el("div", { class: "ob-opcoes", role: "radiogroup", "aria-labelledby": nomeGrupo });
        const radios = ops.map((o, oi) => {
          const r = el("input", { type: "radio", name: base, value: String(oi), class: "ob-opcao-input" });
          grupo.append(el("label", { class: "ob-opcao" }, r,
            el("span", { class: "ob-opcao-rot" }, o.label), o.description ? el("span", { class: "ob-opcao-desc" }, o.description) : null));
          return r;
        });
        campos.push(() => { const i = radios.findIndex((r) => r.checked); return [qid, i >= 0 ? [ops[i].label] : []]; });
        bloco.append(grupo);
      } else {
        const marcados = new Set();
        const lista = el("div", { class: "ob-opcoes ob-caixas" });
        ops.forEach((o, oi) => {
          const cb = el("input", { type: "checkbox", id: `ob-q-${d.requestId}-${qi}-${oi}` });
          cb.onchange = () => (cb.checked ? marcados.add(o.label) : marcados.delete(o.label));
          lista.append(el("label", { class: "ob-caixa", for: cb.id }, cb, el("span", { class: "ob-opcao-rot" }, o.label), o.description ? el("span", { class: "ob-opcao-desc" }, o.description) : null));
        });
        campos.push(() => ["choice", [...marcados]]);
        bloco.append(lista);
      }
      return bloco;
    });
    const responder = el("button", { class: "btn primario", type: "button" }, tx("obResponder"));
    responder.onclick = async () => {
      const respostas = {};
      for (const f of campos) { const [k, v] = f(); if (v.length) respostas[k] = (respostas[k] || []).concat(v); }
      if (!Object.keys(respostas).length) { falhar(new Error(tx("obEscolhaResposta"))); return; }
      const tinhaFoco = focoNoPedido();
      responder.disabled = true;
      try {
        await api("POST", `/api/openbot/agentes/${encodeURIComponent(aid)}/perguntas/${encodeURIComponent(d.requestId)}`, { respostas });
        resolver("openbot.prompt", "respondido", tinhaFoco);
      } catch (e) {
        responder.disabled = false;
        if (e.status === 409) resolver("openbot.prompt", "expirado", tinhaFoco);
        else falhar(e);
      }
    };
    li.append(el("article", { class: "ob-pedido-card" }, topo(tx("obTemPergunta", { nome })), ...blocos, erro, el("div", { class: "ob-pedido-acoes" }, responder)));
    return li;
  }

  // ---- compositor próprio (textarea + Enviar; Enter envia, Shift+Enter quebra a linha) ----
  function escrever(aid) {
    // a limitação de anexos vai no title (dica), não no placeholder
    const ta = el("textarea", { rows: "1", placeholder: tx("obEscrevaPlaceholder", { nome: nomeBot(aid) }), title: tx("obSemAnexos"), "aria-label": tx("obMensagemPara", { nome: nomeBot(aid) }) });
    const btn = el("button", { class: "btn primario btn-sm", type: "submit" }, icone("send"), tx("obEnviar"));
    const nota = el("span", { class: "ob-escrever-nota mono" });
    const form = el("form", { class: "ob-escrever", novalidate: true }, ta,
      el("div", { class: "ob-escrever-rodape" }, nota,
        el("span", { class: "ob-dica" }, el("kbd", {}, "Enter"), " ", tx("obEnviaDica"), " ", el("kbd", {}, "Shift Enter"), " ", tx("obQuebraLinha")), btn));
    const crescer = () => {
      ta.style.height = "auto";
      ta.style.height = Math.min(ta.scrollHeight, 8 * 21 + 16) + "px";
      const b = bytes(ta.value);
      nota.textContent = b > LIMITE_BYTES * 0.8 ? tx("obTamanho", { kb: (b / 1000).toFixed(1), max: LIMITE_BYTES / 1000 }) : "";
      nota.classList.toggle("perto", b > LIMITE_BYTES);
    };
    ta.addEventListener("input", crescer);
    ta.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); form.requestSubmit(); }
    });
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const texto = ta.value.trim();
      if (!texto || ta.disabled) return;
      if (bytes(texto) > LIMITE_BYTES) { toast(tx("obMuitoGrande", { max: LIMITE_BYTES / 1000 }), "aviso"); return; }
      ta.value = "";
      crescer();
      const fica = ondeEstou();
      const ok = await enviar(aid, texto);
      if (!ok && !ta.value) { ta.value = texto; crescer(); }
      if (fica()) ta.focus();
    });
    return form;
  }

  function pintarEscrever(form) {
    if (!form) return;
    const conectado = !!ob.estado?.conectado;
    const ta = form.querySelector("textarea"), btn = form.querySelector("button[type=submit]");
    ta.disabled = !conectado;
    btn.disabled = !conectado;
    form.classList.toggle("desligado", !conectado);
    form.title = conectado ? "" : tx(motivoChave(ob.estado?.motivo));
    if (!conectado) form.querySelector(".ob-escrever-nota").textContent = tx(motivoChave(ob.estado?.motivo));
  }

  async function enviar(aid, texto, repetir) {
    const c = convDe(aid);
    try {
      const r = await api("POST", `/api/openbot/agentes/${encodeURIComponent(aid)}/mensagens`, { texto, repetir: repetir || null });
      if (r.item) c.itens.set(r.item.id, r.item);
      if (r.entrega && !c.entregas.has(r.entrega.id)) c.entregas.set(r.entrega.id, { id: r.entrega.id, status: r.entrega.status || "queued", posicao: r.entrega.posicao, desde: new Date().toISOString() });
      renderBot(true);
      return true;
    } catch (e) {
      toast(e.message, e.status === 429 ? "aviso" : "erro");
      await carregarConversa(aid);
      renderBot(true);
      return false;
    }
  }

  // =====================================================================
  // diálogo "Conexão com o OpenBot"
  // =====================================================================
  let dlg = null;
  function montarDialogo() {
    if (dlg) return;
    dlg = el("dialog", { class: "dlg-estreito ob-dlg", id: "dlg-openbot", "aria-labelledby": "obd-titulo" });
    document.body.append(dlg);
  }

  async function abrirDialogo(origemSugerida, opcoes = {}) {
    montar();
    let pref = { ligado: false, origem: "auto", porta: null, tem_token: false, avisar: true, salva: false };
    try { pref = await api("GET", "/api/preferencias/openbot"); } catch {}
    const origem = origemSugerida || pref.origem || "auto";
    const radio = (valor, rotulo) => el("label", { class: "seg-opcao" }, el("input", { type: "radio", name: "origem", value: valor, checked: origem === valor }), rotulo);
    const porta = el("input", { name: "porta", type: "number", min: "1", max: "65535", inputmode: "numeric", autocomplete: "off", value: pref.porta || "", placeholder: "51234" });
    const token = el("input", { name: "token", type: "password", autocomplete: "off", spellcheck: "false", placeholder: pref.tem_token ? tx("obTokenSalvo") : tx("obTokenPlaceholder") });
    const apagar = pref.tem_token ? el("button", { class: "btn-fantasma btn-sm", type: "button" }, icone("trash"), tx("obApagarToken")) : null;
    const manual = el("div", { class: "ob-dlg-manual" },
      el("label", { class: "campo" }, el("span", { class: "campo-rotulo" }, tx("obPorta")), porta),
      el("label", { class: "campo" }, el("span", { class: "campo-rotulo" }, tx("obToken")), token,
        el("span", { class: "campo-ajuda" }, tx("obTokenAjuda"))), apagar);
    // marcado só na primeira configuração (ou quando o botão "Configurar conexão" pede): quem desligou e abre só
    // para trocar o token não religa a integração sem perceber
    const ligado = el("input", { type: "checkbox", checked: !!(pref.ligado || !pref.salva || opcoes.ligar) });
    const avisar = el("input", { type: "checkbox", checked: pref.avisar !== false });
    const resultado = el("div", { class: "ob-dlg-teste", "aria-live": "polite" });
    const erro = el("p", { class: "alerta erro", role: "alert", hidden: true });
    const ajudaAuto = el("p", { class: "campo-ajuda ob-dlg-ajuda" }, tx("obOrigemAutoAjuda"));
    const sinc = () => {
      const m = dlg.querySelector("input[name=origem]:checked")?.value === "manual";
      manual.hidden = !m;
      ajudaAuto.hidden = m;
    };
    const valores = () => {
      const o = dlg.querySelector("input[name=origem]:checked")?.value || "auto";
      const v = { origem: o };
      if (o === "manual") {
        if (porta.value) v.porta = Number(porta.value);
        if (token.value.trim()) v.token = token.value.trim();
      }
      return v;
    };
    const testar = async () => {
      resultado.replaceChildren(bot("cais-openbot", 40, "conectando"), el("span", {}, tx("obTestando")));
      try {
        const r = await api("POST", "/api/openbot/testar", valores());
        if (r.ok) {
          const primeiro = r.agentes?.[0]?.id || "cais-openbot";
          resultado.replaceChildren(bot(primeiro, 40, "respondeu"),
            el("span", { class: "ob-dlg-teste-txt" }, txp("obTesteOk", r.agentes_n), r.endereco ? el("span", { class: "mono ob-dlg-end" }, r.endereco) : null));
        } else {
          resultado.replaceChildren(bot("cais-openbot", 40, "erro"), el("span", {}, tx(motivoChave(r.motivo))));
        }
      } catch (e) {
        resultado.replaceChildren(bot("cais-openbot", 40, "erro"), el("span", {}, e.message));
      }
    };
    const form = el("form", { method: "dialog", novalidate: true },
      el("header", { class: "dlg-cabecalho" },
        el("div", {}, el("h2", { id: "obd-titulo" }, tx("obDialogoTitulo")), el("p", { class: "dlg-sub" }, tx("obDialogoSub"))),
        el("button", { class: "btn-icone", type: "button", "aria-label": tx("fechar2"), onclick: () => dlg.close() }, icone("x"))),
      el("div", { class: "dlg-corpo" },
        el("div", { class: "campo" }, el("span", { class: "campo-rotulo" }, tx("obOrigem")),
          el("div", { class: "segmentado", role: "radiogroup" }, radio("auto", tx("obOrigemAuto")), radio("manual", tx("obOrigemManual")))),
        ajudaAuto,
        manual,
        el("label", { class: "interruptor ob-dlg-int" }, ligado, el("span", { class: "interruptor-trilho" }), tx("obLigarIntegracao")),
        el("label", { class: "interruptor ob-dlg-int" }, avisar, el("span", { class: "interruptor-trilho" }), tx("obAvisarPendencia")),
        resultado, erro,
        el("p", { class: "ob-dlg-nota" }, tx("obNotaRostos"))),
      el("footer", { class: "dlg-rodape" },
        el("button", { class: "btn", type: "button", onclick: testar }, tx("obTestarConexao")),
        el("span", { class: "ob-cab-folga" }),
        el("button", { class: "btn", type: "button", onclick: () => dlg.close() }, tx("cancelar")),
        el("button", { class: "btn primario", type: "submit" }, tx("obSalvar"))));
    form.addEventListener("change", sinc);
    apagar?.addEventListener("click", async () => {
      try { await api("PUT", "/api/preferencias/openbot", { apagar_token: true }); apagar.remove(); token.placeholder = tx("obTokenPlaceholder"); toast(tx("obTokenApagado"), "ok"); } catch (e) { toast(e.message, "erro"); }
    });
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      erro.hidden = true;
      try {
        await api("PUT", "/api/preferencias/openbot", { ...valores(), ligado: ligado.checked, avisar: avisar.checked });
        dlg.close();
        ob.estado = await api("GET", "/api/openbot/estado");
        pintarBotaoLateral();
        if (ligado.checked) abrir();
        else render();
      } catch (e) { erro.textContent = e.message; erro.hidden = false; }
    });
    dlg.replaceChildren(form);
    sinc();
    if (!dlg.open) dlg.showModal();
    (origem === "manual" ? (pref.porta ? token : porta) : dlg.querySelector("input[name=origem]:checked"))?.focus();
  }

  // =====================================================================
  // ganchos de app.js: paleta, Preferências, push principal
  // =====================================================================
  function acoesPaleta() {
    const busca = tx("obBusca");
    const itens = [
      { rotulo: ob.aberta ? tx("obPaletaFechar") : tx("obPaletaAbrir"), icone: "grid6", atalho: "Ctrl Shift O", busca, acao: () => alternar() },
      { rotulo: tx("obPaletaConexao"), icone: "plug", busca, acao: () => abrirDialogo() },
    ];
    for (const a of ob.agentes.values()) {
      itens.push({ rotulo: tx("obConversarCom", { nome: a.nome }), sub: textoEstado(a).t, lead: () => bot(a.id, 20), busca: `${busca} ${a.nome}`, acao: () => abrir(a.id) });
    }
    return itens;
  }

  function itensPreferencias() {
    const e = ob.estado || {};
    return [
      { separador: true },
      { titulo: "OpenBot" },
      { rotulo: tx("obLigarIntegracao"), icone: "plug", interruptor: true, local: true, marcado: !!e.ligado,
        dica: e.ligado ? tx(e.conectado ? "obConectadoA" : motivoChave(e.motivo), { end: e.endereco || "" }) : tx("obPrefDica"),
        acao: async () => {
          try { await api("PUT", "/api/preferencias/openbot", { ligado: !e.ligado }); ob.estado = await api("GET", "/api/openbot/estado"); pintarBotaoLateral(); if (ob.aberta) render(); }
          catch (err) { toast(err.message, "erro"); }
        } },
      { rotulo: tx("obConexaoReticencias"), icone: "sliders", acao: () => abrirDialogo() },
      { rotulo: tx("obPaletaAbrir"), icone: "grid6", atalho: "Ctrl Shift O", acao: () => abrir() },
      ...itensKitPreferencias(),
    ];
  }

  /** Ferramental do Cais: "Kit de boas-vindas para bots novos" (Perguntar/Automático) e o nível padrão. */
  function itensKitPreferencias() {
    if (!window.Ferramental) return [];
    const p = ob.kitPref || { modo: "perguntar", nivel_padrao: "leitura" };
    const definir = (campos) => window.Ferramental.definirKit(campos).then(() => toast(tx("fmPrefSalva"), "ok")).catch((e) => toast(e.message, "erro"));
    const nivel = (n) => tx(`fmNivel${n[0].toUpperCase()}${n.slice(1)}`);
    // dois itens com submenu (o menu de Preferências já é alto: nada de 7 linhas a mais)
    return [
      { rotulo: tx("fmKitModo"), icone: "plug", local: true, dica: tx("fmBotsNovosDica"),
        selo: { texto: p.modo === "automatico" ? tx("fmKitAutomatico") : tx("fmKitPerguntar") },
        filhos: [
          { rotulo: tx("fmKitPerguntar"), local: true, marcado: p.modo === "perguntar", acao: () => definir({ modo: "perguntar" }) },
          { rotulo: tx("fmKitAutomatico"), local: true, marcado: p.modo === "automatico", acao: () => definir({ modo: "automatico" }) },
        ] },
      { rotulo: tx("fmNivelPadrao"), icone: "sliders", local: true, dica: tx("fmNotaControleKit"), selo: { texto: nivel(p.nivel_padrao || "leitura") },
        filhos: ["leitura", "conversa", "controle"].map((n) => ({ rotulo: nivel(n), local: true, marcado: p.nivel_padrao === n,
          acao: () => definir({ nivel_padrao: n }) })) },
    ];
  }

  function definirKitPref(p) { ob.kitPref = p; }

  /** Push principal (/ws/eventos) {tipo:"openbot", agente, nome, pendencias, total, novo}: contador e aviso fora da sala. */
  function aoPush(m) {
    if (m.kit) {
      // kit automático aplicado (toast) ou mudou a contagem de bots novos: atualiza os cartões
      for (const x of m.kit.aplicados || []) {
        toast(x.aviso === "falta_projetos" ? tx("fmKitFaltaProjetos", { nome: x.nome }) : tx("fmKitAutomaticoAplicado", { nome: x.nome }), x.aviso ? "aviso" : "ok");
      }
      if (ob.estado?.ligado) atualizarEquipe();
      return;
    }
    if (typeof m.total === "number") ob.total = m.total;
    if (m.agente && ob.agentes.has(m.agente)) ob.agentes.set(m.agente, { ...ob.agentes.get(m.agente), pendencias: m.pendencias ?? 0 });
    pintarBotaoLateral();
    window.Torre?.aoSincronizar();
    if (m.novo && !ob.aberta && !window.Torre?.aberta()) {
      toast(tx("obPrecisaDeVoce", { nome: m.nome || "OpenBot" }), "precisa", { acao: { rotulo: tx("obAbrir"), fn: () => abrir(m.agente) } });
    }
  }

  // Esc com o foco fora da sala (ex.: no corpo da página depois de um clique) também volta/fecha
  document.addEventListener("keydown", (ev) => {
    if (!ob.aberta || ev.key !== "Escape" || ev.defaultPrevented || ob.raiz.contains(ev.target)) return;
    if (document.querySelector("dialog[open]") || document.querySelector('.menu[role="menu"]')) return;
    teclaSala(ev);
  });

  /** A presença nas abas mudou: a grade acompanha (o cartão só repinta se algo dele mudou). */
  function presencaMudou() { if (ob.raiz && !ob.raiz.hidden) render(); }

  window.OpenBot = { presencaMudou, abrir, fechar, alternar, acoesPaleta, itensPreferencias, aoPush, abrirDialogo, atualizarEquipe, definirKitPref,
    aberta: () => ob.aberta, esperando: () => (ob.estado?.ligado === false ? [] : [...ob.agentes.values()].filter((a) => a.pendencias)), _ob: ob };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", montar);
  else montar();
})();
