/*
 * Modo Chat — a conversa da aba como chat, por cima do terminal (que continua rodando por baixo, do mesmo tamanho).
 *
 * O PTY segue sendo a fonte da verdade: o chat só LÊ o transcript (WebSocket /ws/chat/{tid}, co/chat.py) e
 * ESCREVE pelo compositor (a caixa de mensagem) ou por teclas no PTY. O servidor manda:
 *   inicio  — os últimos turnos (abriu, a sessão mudou: fork, /clear, arquivo reescrito); "Carregar anteriores"
 *             busca GET /api/terminais/{tid}/chat?antes_de=<inicio>
 *   itens   — novos itens e remendos: o resultado de uma ferramenta remenda a linha dela (mesmo id), o
 *             subagente atualiza a contagem de ações na linha do Agent/Task
 *   pedidos — permissões e perguntas abertas (hook PermissionRequest). Pedido "segurando": Permitir/Negar vão
 *             pelo hook (POST /api/terminais/{tid}/permissao). Senão, por tecla (1 / 2 / Esc), como no terminal.
 *   hook    — UserPromptSubmit/Stop: o indicador de trabalho acompanha
 * Escolha por sessão e padrão global ficam nas preferências do compositor (chat_sessoes, chat_padrao).
 *
 * Depende das globais do app.js (classic script): tx, el, icone, $, api, toast, estadoDaAba, capsDaAba,
 * claudeSaiu, nomeAgente, renderMarkdown, mdLinhas, elTempo, abrirLeitor, copiar, TOKEN; e do Compositor.
 */
"use strict";

const Chat = (() => {
  const LINHAS_DIFF = 300;
  const LINHAS_WRITE = 120;

  function pode(t) {
    return !!t && t.info.modo !== "shell" && !!capsDaAba(t).ler_conversa && !!t.info.session_id;
  }
  function ligado(t) { return !!t?.chat; }

  // ---- ligar / desligar ---------------------------------------------------------------------------
  function alternar(t, forcar, { manual = true } = {}) {
    const ligar = typeof forcar === "boolean" ? forcar : !t.chat;
    if (ligar === !!t.chat) return;
    if (ligar && !pode(t)) return;
    if (ligar) abrir(t); else fechar(t);
    if (manual) lembrar(t, ligar);
    Compositor.aplicarVisivel(t);
    Compositor.pintar(t);
    if (typeof pintarPasse === "function") pintarPasse(t); // o botão Chat do cartão da aba
    if (ligar) Compositor.focar(t) || requestAnimationFrame(() => t.chat?.lista.focus());
    else requestAnimationFrame(() => t.term.focus());
  }

  function lembrar(t, ligar) {
    const sid = t.info.session_id;
    if (!sid) return;
    const atual = { ...(Compositor.prefs.chat_sessoes || {}) };
    delete atual[sid]; // a mais recente vai para o fim (o servidor guarda as últimas 300)
    atual[sid] = ligar;
    Compositor.salvar({ chat_sessoes: atual });
  }

  /** Aba nova ou sessão que acabou de aparecer: aplica a escolha guardada da sessão, senão o padrão global. */
  function auto(t) {
    if (!t || !Compositor.carregado || !pode(t)) return;
    const sid = t.info.session_id;
    if (t.chatAuto === sid) return;
    const antes = t.chatAuto;
    t.chatAuto = sid;
    if (t.chat) { if (antes) lembrar(t, true); return; } // fork, /clear: a sessão nova herda o chat ligado
    const salvo = (Compositor.prefs.chat_sessoes || {})[sid];
    const ligar = typeof salvo === "boolean" ? salvo : !!Compositor.prefs.chat_padrao;
    if (ligar) alternar(t, true, { manual: false });
  }

  function abrir(t) {
    const lista = el("div", { class: "cmp-chat-lista", tabindex: "-1", "aria-live": "polite", "aria-label": tx("chatLista") });
    const status = el("div", { class: "cmp-chat-status", hidden: true });
    const verTerm = botao(tx("cmpChatVerTerminal"), "terminal", () => alternar(t, false), "cmp-chat-ver");
    const leitor = botao(tx("chatLeitor"), "eye", () => abrirLeitor(t.info.session_id, t.info.hub_id), "", tx("chatLeitorTitulo"));
    const no = el("div", { class: "cmp-chat", role: "region", "aria-label": tx("cmpChat") },
      el("div", { class: "cmp-chat-cab" },
        el("span", { class: "cmp-chat-selo" }, icone("text-search"), tx("chatSelo")),
        el("span", { class: "cmp-esp" }), leitor, verTerm),
      lista, status);
    $(".terminal-area", t.host).append(no);
    t.host.classList.add("com-chat");
    t.chat = {
      no, lista, status, ws: null, fechado: false, religar: 0, tentativas: 0,
      nos: new Map(),      // id → { item, no, res }  (ferramentas e mensagens)
      subs: new Map(),     // agentId → item subagente
      subsPorUso: new Map(), // tool_use_id do Agent/Task → item subagente (meta.json: já durante a execução)
      seq: 0, seqUser: 0,  // ordem dos itens: a ferramenta "rodando" é só a do turno atual
      pedidos: [], inicio: 0, carregandoAntes: false, sid: null, vazio: false, rolou: false,
      ultimoTipo: null,    // para juntar mensagens seguidas do agente sob um cabeçalho
      repintar: 0,
    };
    lista.addEventListener("scroll", () => { if (t.chat) t.chat.noFim = perto(lista); }, { passive: true });
    lista.addEventListener("contextmenu", (ev) => menuCopiar(ev, lista));
    if (typeof ChatTarefas !== "undefined") ChatTarefas.montar(t); // rodapé de workflows/subagentes (chat-tarefas.js)
    conectar(t);
    pintarStatus(t);
  }

  function fechar(t) {
    const ch = t.chat;
    if (!ch) return;
    ch.fechado = true;
    clearTimeout(ch.religar);
    clearTimeout(ch.repintar);
    try { ch.ws?.close(); } catch {}
    ch.no.remove();
    t.chat = null;
    t.host.classList.remove("com-chat");
  }

  function aoFechar(t) { if (t?.chat) fechar(t); }

  // ---- WebSocket ----------------------------------------------------------------------------------
  function conectar(t) {
    const ch = t.chat;
    if (!ch || ch.fechado) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    let ws;
    try { ws = new WebSocket(`${proto}://${location.host}/ws/chat/${encodeURIComponent(t.info.tid)}?token=${encodeURIComponent(TOKEN)}`); }
    catch { return; }
    ch.ws = ws;
    ws.onmessage = (ev) => {
      if (t.chat !== ch) return;
      let m;
      try { m = JSON.parse(ev.data); } catch { return; }
      ch.tentativas = 0;
      if (m.t === "inicio") { receberInicio(t, m); if (typeof ChatTarefas !== "undefined") ChatTarefas.aoInicio(t); }
      else if (m.t === "tarefas") { if (typeof ChatTarefas !== "undefined") ChatTarefas.receber(t, m); }
      else if (m.t === "itens") receberItens(t, m.itens || []);
      else if (m.t === "pedidos") { ch.pedidos = m.itens || []; pintarStatus(t); }
      else if (m.t === "hook") { ch.hookEm = Date.now(); ch.hookEvento = m.evento; pintarStatus(t); }
    };
    ws.onclose = (ev) => {
      if (t.chat !== ch || ch.fechado || ch.ws !== ws) return;
      ch.ws = null;
      if (ev.code === 4404 || ev.code === 4401) return; // aba fechada / token recusado: nada a religar
      ch.tentativas++;
      ch.religar = setTimeout(() => conectar(t), Math.min(15000, 1000 * 2 ** Math.min(ch.tentativas - 1, 4)));
    };
  }

  // ---- itens --------------------------------------------------------------------------------------
  function perto(lista) { return lista.scrollHeight - lista.scrollTop - lista.clientHeight < 80; }

  function receberInicio(t, m) {
    const ch = t.chat;
    ch.nos.clear();
    ch.subs.clear();
    ch.subsPorUso.clear();
    ch.ultimoTipo = null;
    ch.sid = m.session_id || null;
    ch.inicio = m.inicio || 0;
    ch.vazio = !!m.vazio;
    const frag = document.createDocumentFragment();
    for (const it of m.itens || []) { const n = montarItem(t, it); if (n) frag.append(n); }
    ch.lista.replaceChildren();
    ch.lista.append(barraAntes(t), frag);
    if (!ch.lista.querySelector(".lt-msg, .chat-ferr, .chat-sis")) ch.lista.append(vazio(t));
    ch.lista.scrollTop = ch.lista.scrollHeight;
    ch.noFim = true;
    pintarStatus(t);
  }

  function vazio(t) {
    return el("p", { class: "cmp-chat-vazio" }, t.chat.vazio ? tx("cmpChatSemConversa") : tx("cmpChatVazio"));
  }

  function barraAntes(t) {
    const ch = t.chat;
    const b = el("button", { class: "cmp-btn", type: "button" }, icone("chevron-up"), el("span", {}, tx("chatAnteriores")));
    b.addEventListener("click", () => carregarAntes(t, b));
    return el("div", { class: "cmp-chat-antes", hidden: !(ch.inicio > 0) }, b);
  }

  async function carregarAntes(t, botaoAntes) {
    const ch = t.chat;
    if (!ch || ch.carregandoAntes || !(ch.inicio > 0)) return;
    ch.carregandoAntes = true;
    botaoAntes.disabled = true;
    try {
      const r = await api("GET", `/api/terminais/${encodeURIComponent(t.info.tid)}/chat?antes_de=${ch.inicio}`);
      if (t.chat !== ch || (r.session_id && r.session_id !== ch.sid)) return;
      const barra = ch.lista.querySelector(".cmp-chat-antes");
      const altura = ch.lista.scrollHeight;
      const tipoDepois = ch.ultimoTipo;
      ch.ultimoTipo = null;
      const frag = document.createDocumentFragment();
      for (const it of r.itens || []) { const n = montarItem(t, it); if (n) frag.append(n); }
      ch.ultimoTipo = tipoDepois;
      barra.after(frag);
      ch.lista.querySelector(":scope > .cmp-chat-vazio")?.remove();
      ch.inicio = r.inicio || 0;
      barra.hidden = !(ch.inicio > 0);
      ch.lista.scrollTop += ch.lista.scrollHeight - altura; // mantém o que estava à vista
    } catch {
      toast(tx("chatAnterioresErro"), "erro");
    } finally {
      ch.carregandoAntes = false;
      botaoAntes.disabled = false;
    }
  }

  function receberItens(t, itens) {
    const ch = t.chat;
    const noFim = ch.noFim !== false && perto(ch.lista);
    let mudou = false;
    const novos = [];
    for (const it of itens) {
      const n = montarItem(t, it);
      if (n) { ch.lista.append(n); novos.push(n); mudou = true; }
    }
    if (noFim) for (const n of novos.slice(-3)) chegar(n, { y: 8 }); // só o que chega ao vivo, à vista; o histórico já está lá
    if (mudou) ch.lista.querySelector(":scope > .cmp-chat-vazio")?.remove();
    if (noFim) ch.lista.scrollTop = ch.lista.scrollHeight;
    pintarStatus(t);
  }

  /** Um item → nó novo (ou null quando remenda um nó existente). */
  function montarItem(t, it) {
    const ch = t.chat;
    switch (it.k) {
      case "user": {
        ch.ultimoTipo = "user";
        ch.seqUser = ++ch.seq;
        pararSemResultado(t); // prompt novo: o turno anterior acabou
        return msgUsuario(it);
      }
      case "texto": {
        const cont = ch.ultimoTipo === "agente";
        ch.ultimoTipo = "agente";
        return msgAgente(t, it, cont);
      }
      case "ferramenta": {
        ch.ultimoTipo = "agente";
        const reg = { item: it, res: null, no: null, seq: ++ch.seq, parado: ch.carregandoAntes };
        reg.no = linhaFerramenta(t, reg);
        ch.nos.set(it.id, reg);
        return reg.no;
      }
      case "resultado": {
        const reg = ch.nos.get(it.id);
        if (reg) { reg.res = it; atualizarFerramenta(t, reg); }
        return null;
      }
      case "subagente": {
        ch.subs.set(it.id, it);
        if (it.uso) ch.subsPorUso.set(it.uso, it);
        for (const reg of ch.nos.values()) if (reg.item.id === it.uso || reg.res?.agente === it.id) atualizarFerramenta(t, reg);
        return null;
      }
      case "sistema": ch.ultimoTipo = "sistema"; return linhaSistema(it);
      default: return null;
    }
  }

  function msgUsuario(it) {
    const corpo = el("div", { class: "lt-texto md lt-texto-user" }, ...mdLinhas(String(it.texto || "").split("\n")));
    const art = el("article", { class: "lt-msg lt-user cmp-chat-user" },
      el("header", { class: "lt-msg-cab" }, el("span", { class: "papel user" }, tx("voce")), it.ts ? elTempo(it.ts) : null),
      it.texto ? corpo : null,
      it.imagens ? el("div", { class: "chat-anexo" }, icone("files"), tx("chatImagens", { n: it.imagens })) : null);
    return comCopiar(art, it.texto);
  }

  /** Botão "Copiar mensagem" (aparece no hover, como no leitor); o texto fica no nó para o menu do botão direito. */
  function comCopiar(art, texto) {
    const txt = String(texto || "");
    if (!txt.trim()) return art;
    art.chatTexto = txt;
    art.append(el("button", {
      class: "btn-icone btn-icone-xs lt-copiar", type: "button", "aria-label": tx("copiarMensagem"), title: tx("copiarMensagem"),
      onclick: () => copiar(txt, tx("mensagemCopiada")),
    }, icone("copy")));
    return art;
  }

  /** Botão direito no chat: a janela nativa não tem o menu do WebView2, então o Cais oferece o Copiar. */
  function menuCopiar(ev, lista) {
    const sel = String(window.getSelection?.() || "");
    const art = ev.target.closest?.(".lt-msg");
    const itens = [
      sel.trim() ? { rotulo: tx("copiar"), icone: "copy", acao: () => copiar(sel, tx("copiado")) } : null,
      art?.chatTexto ? { rotulo: tx("copiarMensagem"), icone: "copy", acao: () => copiar(art.chatTexto, tx("mensagemCopiada")) } : null,
    ].filter(Boolean);
    if (!itens.length) return;
    ev.preventDefault();
    ev.stopPropagation();
    abrirMenuContexto(ev.clientX, ev.clientY, itens, { gatilho: lista });
  }

  function msgAgente(t, it, cont) {
    const corpo = el("div", { class: "lt-texto md" + (it.erro ? " chat-erro" : "") });
    corpo.append(renderMarkdown(it.texto || ""));
    return comCopiar(el("article", { class: `lt-msg lt-assistant${cont ? " continuacao" : ""}` },
      cont ? null : el("header", { class: "lt-msg-cab" }, el("span", { class: "papel assistant" }, nomeAgente(t)), it.ts ? elTempo(it.ts) : null),
      corpo), it.texto);
  }

  function linhaSistema(it) {
    const txt = String(it.texto || "");
    if (it.sub === "resumo") {
      return el("details", { class: "chat-sis chat-sis-det" },
        el("summary", {}, icone("info"), tx("chatResumoCompactacao")),
        el("div", { class: "lt-texto md" }, renderMarkdown(txt)));
    }
    if (it.sub === "saida") return el("div", { class: "chat-sis" }, el("pre", { class: "chat-pre" }, txt));
    const rot = {
      compact: tx("chatCompactada"),
      interrompido: tx("chatInterrompido"),
      comando: null,
      notificacao: tx("chatNotificacao", { texto: txt }),
      aviso: txt,
    }[it.sub];
    return el("div", { class: "chat-sis" }, icone(it.sub === "comando" ? "terminal" : "info"),
      it.sub === "comando" ? el("code", {}, txt) : el("span", {}, rot ?? txt));
  }

  // ---- ferramentas --------------------------------------------------------------------------------
  function estadoFerramenta(reg) {
    if (!reg.res) return reg.parado ? "parado" : "rodando";
    return reg.res.erro ? "erro" : "ok";
  }

  function subDe(t, reg) {
    const ch = t.chat;
    if (!ch) return null;
    return ch.subsPorUso.get(reg.item.id) || (reg.res?.agente ? ch.subs.get(reg.res.agente) : null);
  }

  /** Linhas sem resultado de um turno que acabou (server_tool_use, Esc no meio): o girador para. */
  function pararSemResultado(t) {
    for (const reg of t.chat.nos.values()) {
      if (!reg.res && !reg.parado) { reg.parado = true; if (reg.no) pintarCab(t, reg); }
    }
  }

  function linhaFerramenta(t, reg) {
    const det = el("details", { class: "chat-ferr", "data-ferramenta": reg.item.nome });
    det.addEventListener("toggle", () => { if (det.open && !det.dataset.corpo) pintarCorpo(t, reg); });
    if (reg.item.nome === "TodoWrite") det.open = true;
    pintarCab(t, reg, det);
    if (det.open) pintarCorpo(t, reg, det);
    return det;
  }

  function pintarCab(t, reg, det = reg.no) {
    const it = reg.item;
    const est = estadoFerramenta(reg);
    const marca = est === "rodando" ? el("span", { class: "girador chat-ferr-gir", "aria-label": tx("chatRodando") })
      : icone(est === "erro" ? "x" : est === "parado" ? "square" : "check", `ic chat-ferr-est ${est}`);
    const resumo = String(it.resumo || it.nome || "?");
    const nome = it.nome;
    const det2 = resumo.startsWith(nome + ": ") ? resumo.slice(nome.length + 2) : (resumo === nome ? "" : resumo);
    const extra = [];
    const sub = subDe(t, reg);
    if (sub) extra.push(el("span", { class: "chat-ferr-sub" }, tx("chatSubAcoes", { n: sub.acoes })));
    if (reg.res?.fundo) extra.push(el("span", { class: "chat-ferr-sub" }, tx("chatSegundoPlano")));
    const contagem = contarDiff(reg);
    if (contagem) extra.push(el("span", { class: "chat-ferr-diff" }, el("span", { class: "mais" }, `+${contagem[0]}`), el("span", { class: "menos" }, `−${contagem[1]}`)));
    const sum = el("summary", {}, marca, el("span", { class: "chat-ferr-nome" }, nome),
      det2 ? el("span", { class: "chat-ferr-det", title: det2 }, det2) : null, ...extra);
    const velho = det.querySelector(":scope > summary");
    if (velho) velho.replaceWith(sum); else det.prepend(sum);
    det.dataset.estado = est;
  }

  function atualizarFerramenta(t, reg) {
    if (!reg.no) return;
    pintarCab(t, reg);
    if (reg.no.dataset.corpo) pintarCorpo(t, reg);
  }

  function contarDiff(reg) {
    const hunks = reg.res?.patch;
    if (Array.isArray(hunks) && hunks.length) {
      let mais = 0, menos = 0;
      for (const h of hunks) for (const l of h.lines || []) { if (l[0] === "+") mais++; else if (l[0] === "-") menos++; }
      return [mais, menos];
    }
    if (reg.item.nome === "Write" && reg.res && !reg.res.erro && reg.item.entrada?.linhas) return [reg.item.entrada.linhas, 0];
    return null;
  }

  function pintarCorpo(t, reg, det = reg.no) {
    det.dataset.corpo = "1";
    const corpo = el("div", { class: "chat-ferr-corpo" }, ...corpoFerramenta(t, reg.item, reg.res));
    const velho = det.querySelector(":scope > .chat-ferr-corpo");
    if (velho) velho.replaceWith(corpo); else det.append(corpo);
  }

  /** Corpo de uma ferramenta pelo tipo: diff, comando + saída, checklist, perguntas, ou entrada/saída cruas. */
  function corpoFerramenta(t, it, res) {
    const e = it.entrada || {};
    const out = [];
    const nome = it.nome;
    if (nome === "Bash" || nome === "PowerShell") {
      out.push(blocoPre(e.command || "", "chat-cmd", e.description || null));
    } else if (nome === "Edit" || nome === "MultiEdit" || nome === "Write" || nome === "NotebookEdit") {
      if (e.file_path || e.notebook_path) out.push(el("div", { class: "chat-arq" }, icone("files"), el("code", {}, e.file_path || e.notebook_path)));
      if (res?.patch?.length) out.push(diffDeHunks(res.patch, res.patch_cortado));
      else out.push(diffDaEntrada(nome, e));
    } else if (nome === "TodoWrite") {
      out.push(checklist(res?.todos?.length ? res.todos : e.todos));
    } else if (nome === "AskUserQuestion") {
      for (const q of e.questions || []) {
        const resp = res?.respostas?.[q.question];
        out.push(el("div", { class: "chat-q" }, el("div", { class: "chat-q-tit" }, q.question),
          el("ul", {}, ...(q.options || []).map((o) => el("li", { class: resp === o.label ? "escolhida" : "" }, o.label)))));
      }
    } else if (nome === "ExitPlanMode") {
      out.push(el("div", { class: "lt-texto md chat-plano" }, renderMarkdown(e.plan || "")));
    } else if (nome === "Agent" || nome === "Task") {
      if (e.subagent_type) out.push(el("div", { class: "chat-arq" }, icone("tunel"), el("code", {}, e.subagent_type)));
      if (e.prompt) out.push(blocoPre(e.prompt, "chat-pre"));
      const sub = t.chat?.subsPorUso.get(it.id) || (res?.agente ? t.chat?.subs.get(res.agente) : null);
      if (sub) out.push(el("div", { class: "chat-sub" }, tx("chatSubResumo", { n: sub.acoes, ultima: sub.ultima || "—" })));
    } else if (e.json) {
      out.push(blocoPre(e.json, "chat-pre"));
    } else if (Object.keys(e).length) {
      out.push(el("dl", { class: "chat-campos" }, ...Object.entries(e).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, String(v))])));
    }
    if (res) {
      if (res.imagens) out.push(el("div", { class: "chat-anexo" }, icone("files"), tx("chatImagens", { n: res.imagens })));
      const mostrarSaida = res.saida && !(nome === "Edit" || nome === "MultiEdit" || nome === "Write" || nome === "TodoWrite") || (res.erro && res.saida);
      if (mostrarSaida) {
        out.push(blocoPre(res.saida, "chat-saida" + (res.erro ? " erro" : ""),
          res.saida_cortada ? tx("chatSaidaCortada", { n: res.saida_cortada }) : null));
      }
      if (res.interrompido) out.push(el("div", { class: "chat-sub" }, tx("chatInterrompido")));
    }
    return out;
  }

  function blocoPre(texto, cls, rotulo = null) {
    const copiarBtn = el("button", { class: "btn-icone btn-icone-xs md-copiar", type: "button", title: tx("copiarCodigo"), "aria-label": tx("copiarCodigo") }, icone("copy"));
    copiarBtn.addEventListener("click", (ev) => { ev.preventDefault(); copiar(texto, tx("codigoCopiado")); });
    return el("div", { class: "chat-bloco" },
      rotulo ? el("div", { class: "chat-bloco-rot" }, rotulo) : null,
      el("pre", { class: cls }, texto), copiarBtn);
  }

  function checklist(todos) {
    return el("ul", { class: "chat-todos" }, ...(todos || []).map((x) => el("li", { class: `chat-todo ${x.status}` },
      icone(x.status === "completed" ? "check" : x.status === "in_progress" ? "play" : "square", "ic"),
      el("span", {}, x.content))));
  }

  function linhaDiff(cls, n1, n2, texto) {
    return el("div", { class: `chat-diff-l ${cls}` },
      el("span", { class: "chat-diff-n" }, n1 ?? ""), el("span", { class: "chat-diff-n" }, n2 ?? ""),
      el("span", { class: "chat-diff-t" }, texto));
  }

  function diffDeHunks(hunks, cortado) {
    const caixa = el("div", { class: "chat-diff", role: "group", "aria-label": tx("chatDiff") });
    let total = 0;
    for (const h of hunks) {
      let a = h.oldStart || 1, b = h.newStart || 1;
      caixa.append(el("div", { class: "chat-diff-h" }, `@@ −${a} +${b} @@`));
      for (const l of h.lines || []) {
        if (++total > LINHAS_DIFF) { cortado = true; break; }
        const c = l[0], txt = l.slice(1);
        if (c === "+") caixa.append(linhaDiff("mais", null, b++, txt));
        else if (c === "-") caixa.append(linhaDiff("menos", a++, null, txt));
        else if (c === "\\") caixa.append(linhaDiff("meta", null, null, l));
        else caixa.append(linhaDiff("", a++, b++, txt));
      }
      if (total > LINHAS_DIFF) break;
    }
    if (cortado) caixa.append(el("div", { class: "chat-diff-h" }, tx("chatDiffCortado")));
    return caixa;
  }

  /** Sem patch (pedido de permissão, ferramenta ainda rodando): troca simples − antigo / + novo. */
  function diffDaEntrada(nome, e) {
    const caixa = el("div", { class: "chat-diff", role: "group", "aria-label": tx("chatDiff") });
    const add = (txt, cls) => {
      const linhas = String(txt ?? "").split("\n");
      for (const l of linhas.slice(0, nome === "Write" ? LINHAS_WRITE : LINHAS_DIFF)) caixa.append(linhaDiff(cls, null, null, l));
      const limite = nome === "Write" ? LINHAS_WRITE : LINHAS_DIFF;
      if (linhas.length > limite) caixa.append(el("div", { class: "chat-diff-h" }, tx("chatDiffMais", { n: linhas.length - limite })));
    };
    if (nome === "Write") {
      add(e.content, "mais");
      if (e.linhas && e.linhas > LINHAS_WRITE) caixa.append(el("div", { class: "chat-diff-h" }, tx("chatLinhasArquivo", { n: e.linhas })));
    } else if (nome === "MultiEdit") {
      for (const x of e.edits || []) { caixa.append(el("div", { class: "chat-diff-h" }, "…")); add(x.old_string, "menos"); add(x.new_string, "mais"); }
      if (e.n_edits > (e.edits || []).length) caixa.append(el("div", { class: "chat-diff-h" }, tx("chatDiffMais", { n: e.n_edits - e.edits.length })));
    } else if (nome === "NotebookEdit") {
      add(e.new_source, "mais");
    } else {
      add(e.old_string, "menos");
      add(e.new_string, "mais");
    }
    return caixa;
  }

  // ---- estado, permissões, perguntas --------------------------------------------------------------
  function ferramentaRodando(t) {
    const ch = t.chat;
    let ultima = null;
    for (const reg of ch.nos.values()) if (!reg.res && !reg.parado && reg.seq > ch.seqUser) ultima = reg;
    return ultima;
  }

  function botao(rot, ic, fn, cls = "", titulo = null) {
    const b = el("button", { class: `cmp-btn ${cls}`.trim(), type: "button", title: titulo || rot }, ic ? icone(ic) : null, el("span", {}, rot));
    b.addEventListener("click", fn);
    return b;
  }

  function botaoCartao(rot, tecla, cls, fn) {
    const b = el("button", { class: `cmp-perm-btn ${cls}`.trim(), type: "button" },
      tecla ? el("kbd", {}, tecla === "\x1b" ? "Esc" : tecla) : null, rot);
    b.addEventListener("click", () => fn(b));
    return b;
  }

  let verFora = null; // fora do chat (Modo Torre): o que "ver" faz ali
  function verTerminalBtn(t) {
    const fora = verFora;
    return fora ? botaoCartao(fora.rotulo, null, "", () => fora.fn(t)) : botaoCartao(tx("cmpChatVerTerminal"), null, "", () => alternar(t, false));
  }

  /** O cartão de um pedido (ou o genérico, sem pedido) para outra tela, com o botão "ver" dela. */
  function cartaoDe(t, p, ver) {
    verFora = ver;
    try {
      if (!p) return cartaoGenerico(t);
      return p.tipo === "pergunta" ? cartaoPergunta(t, p) : p.tipo === "plano" ? cartaoPlano(t, p) : cartaoPermissao(t, p);
    } finally { verFora = null; }
  }

  function enviarTecla(t, d, cartao) {
    Compositor.tecla(t, d);
    for (const b of cartao.querySelectorAll("button")) b.disabled = true;
  }

  async function decidir(t, p, decisao, cartao, orientacao = null) {
    for (const b of cartao.querySelectorAll("button")) b.disabled = true;
    let ok = false;
    try { ok = (await api("POST", `/api/terminais/${encodeURIComponent(t.info.tid)}/permissao`, { id: p.id, decisao, orientacao })).ok; }
    catch { ok = false; }
    if (!ok) {
      // já não está segurado (prazo, tecla no terminal): o cartão volta em modo tecla — nada é mandado sozinho
      toast(tx("chatDecisaoTarde"), "aviso");
      for (const b of cartao.querySelectorAll("button")) b.disabled = false;
    }
    window.Torre?.atualizar(); // o cartão respondido sai já da sala e do painel, sem esperar o ciclo
    window.TorrePainel?.atualizar();
  }

  /** "Negar e dizer o que fazer": nega com a sua frase; o agente segue por ela, sem esperar outro pedido seu. */
  function abrirOrientacao(t, p, cartao, b) {
    const aberto = cartao.querySelector(".cmp-orientar");
    if (aberto) { aberto.remove(); b.setAttribute("aria-expanded", "false"); return; }
    b.setAttribute("aria-expanded", "true");
    const ta = el("textarea", { rows: "2", maxlength: "2000", placeholder: tx("negarOrientarDica"), "aria-label": tx("negarOrientarDica") });
    const mandar = () => { if (ta.value.trim()) decidir(t, p, "deny", cartao, ta.value.trim()); else ta.focus(); };
    ta.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); mandar(); }
      if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); abrirOrientacao(t, p, cartao, b); b.focus(); }
    });
    cartao.querySelector(".cmp-perm-acoes").after(el("div", { class: "cmp-orientar" }, ta, botaoCartao(tx("negarOrientarEnviar"), null, "perigo", mandar)));
    ta.focus();
  }

  function cartaoPermissao(t, p) {
    const cartao = el("div", { class: "cmp-perm", role: "group", "aria-label": tx("cmpChatPermissao") });
    const e = p.entrada || {};
    let previa = null;
    if (p.ferramenta === "Bash" || p.ferramenta === "PowerShell") previa = blocoPre(e.command || "", "chat-cmd", e.description || null);
    else if (["Edit", "MultiEdit", "Write", "NotebookEdit"].includes(p.ferramenta)) {
      previa = el("div", {}, e.file_path ? el("div", { class: "chat-arq" }, icone("files"), el("code", {}, e.file_path)) : null, diffDaEntrada(p.ferramenta, e));
    } else if (e.json) previa = blocoPre(e.json, "chat-pre");
    else if (Object.keys(e).length) previa = el("dl", { class: "chat-campos" }, ...Object.entries(e).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, String(v))]));
    const acoes = el("div", { class: "cmp-perm-acoes" });
    if (p.segurando) {
      acoes.append(
        botaoCartao(tx("cmpChatPermitir"), null, "ok", (b) => decidir(t, p, "allow", cartao)),
        botaoCartao(tx("cmpChatNegar"), null, "perigo", (b) => decidir(t, p, "deny", cartao)),
        botaoCartao(tx("negarOrientar"), null, "", (b) => abrirOrientacao(t, p, cartao, b)));
    } else {
      acoes.append(botaoCartao(tx("cmpChatPermitir"), "1", "ok", () => enviarTecla(t, "1", cartao)));
    }
    // "não perguntar de novo" só quando o Claude ofereceu (permission_suggestions): sem sugestão, a opção 2 pode ser "No"
    if (p.sugestoes > 0) acoes.append(botaoCartao(tx("cmpChatPermitirSempre"), "2", "", () => enviarTecla(t, "2", cartao)));
    if (!p.segurando) acoes.append(botaoCartao(tx("cmpChatNegar"), "\x1b", "perigo", () => enviarTecla(t, "\x1b", cartao)));
    acoes.append(verTerminalBtn(t));
    cartao.append(
      el("div", { class: "cmp-perm-tit" }, icone("alert"), el("span", {}, tx("chatPermissaoDe", { agente: nomeAgente(t), resumo: p.resumo || p.ferramenta }))),
      previa, acoes,
      el("div", { class: "cmp-perm-nota" }, p.segurando ? tx("chatPermNotaHook") : tx("chatPermNotaTecla")));
    return cartao;
  }

  function cartaoPergunta(t, p) {
    const cartao = el("div", { class: "cmp-perm cmp-perg", role: "group", "aria-label": tx("chatPergunta") });
    const qs = (p.entrada || {}).questions || [];
    // uma pergunta de escolha única: o número da opção responde (testado). Várias perguntas ou multiSelect: terminal.
    const simples = qs.length === 1 && !qs[0].multiSelect;
    cartao.append(el("div", { class: "cmp-perm-tit" }, icone("info"), el("span", {}, tx("chatPerguntaDe", { agente: nomeAgente(t) }))));
    qs.forEach((q) => {
      const opcoes = el("div", { class: "chat-opcoes" });
      (q.options || []).forEach((o, i) => {
        const conteudo = [el("strong", {}, o.label), o.description ? el("span", { class: "chat-opcao-desc" }, o.description) : null];
        if (simples) {
          const b = el("button", { class: "chat-opcao", type: "button" }, el("kbd", {}, String(i + 1)), el("span", { class: "chat-opcao-txt" }, ...conteudo));
          b.addEventListener("click", () => enviarTecla(t, String(i + 1), cartao));
          opcoes.append(b);
        } else {
          opcoes.append(el("div", { class: "chat-opcao so-leitura" }, el("kbd", {}, String(i + 1)), el("span", { class: "chat-opcao-txt" }, ...conteudo)));
        }
      });
      cartao.append(el("div", { class: "chat-q-tit" }, q.header ? el("span", { class: "chat-q-cab" }, q.header) : null, q.question), opcoes);
    });
    cartao.append(el("div", { class: "cmp-perm-acoes" }, verTerminalBtn(t)),
      el("div", { class: "cmp-perm-nota" }, simples ? tx("chatPerguntaNota") : tx("chatPerguntaTerminal")));
    return cartao;
  }

  function cartaoPlano(t, p) {
    return el("div", { class: "cmp-perm", role: "group", "aria-label": tx("chatPlano") },
      el("div", { class: "cmp-perm-tit" }, icone("info"), el("span", {}, tx("chatPlanoDe", { agente: nomeAgente(t) }))),
      el("div", { class: "lt-texto md chat-plano" }, renderMarkdown((p.entrada || {}).plan || "")),
      el("div", { class: "cmp-perm-acoes" }, verTerminalBtn(t)),
      el("div", { class: "cmp-perm-nota" }, tx("chatPlanoNota")));
  }

  /** Cartão genérico quando não veio pedido pelo hook (hook exec, CLI antigo): as teclas do menu. */
  function cartaoGenerico(t) {
    const cartao = el("div", { class: "cmp-perm" });
    if (perguntaAoAbrir(t)) { // confiança na pasta ou menu de abertura: a escolha é no terminal, sem tecla nossa
      cartao.append(el("div", { class: "cmp-perm-tit" }, icone("alert"), detalheDe(t.info)), el("div", { class: "cmp-perm-acoes" }, verTerminalBtn(t)));
      return cartao;
    }
    cartao.append(
      el("div", { class: "cmp-perm-tit" }, icone("alert"), tx("cmpChatPermissao")),
      t.info.detalhe ? el("div", { class: "cmp-perm-det" }, String(t.info.detalhe)) : null,
      el("div", { class: "cmp-perm-acoes" },
        botaoCartao(tx("cmpChatPermitir"), "1", "ok", () => enviarTecla(t, "1", cartao)),
        botaoCartao(tx("cmpChatNegar"), "\x1b", "perigo", () => enviarTecla(t, "\x1b", cartao)),
        verTerminalBtn(t)));
    return cartao;
  }

  function pintarStatus(t) {
    const ch = t.chat;
    if (!ch) return;
    const e = estadoDaAba(t);
    if (e !== "trabalhando" && e !== "aguardando_permissao" && !ch.pedidos.length) pararSemResultado(t);
    const nos = [];
    for (const p of ch.pedidos) {
      if (p.tipo === "pergunta") nos.push(cartaoPergunta(t, p));
      else if (p.tipo === "plano") nos.push(cartaoPlano(t, p));
      else nos.push(cartaoPermissao(t, p));
    }
    if (!ch.pedidos.length) {
      if (e === "aguardando_permissao") nos.push(cartaoGenerico(t));
      else if (Compositor.dialogoAberto(t)) {
        nos.push(el("div", { class: "cmp-perm" }, el("div", { class: "cmp-perm-tit" }, icone("info"), tx("cmpChatDialogo")),
          el("div", { class: "cmp-perm-acoes" }, verTerminalBtn(t))));
      }
    }
    if (e === "trabalhando" && !ch.pedidos.length) {
      const rodando = ferramentaRodando(t);
      const interromper = botao(tx("chatInterromper"), null, () => Compositor.tecla(t, "\x1b"), "chat-parar", tx("chatInterromperTitulo"));
      nos.push(el("div", { class: "cmp-chat-trab", role: "status" }, el("span", { class: "girador" }),
        el("span", {}, tx("chatTrabalhando", { agente: nomeAgente(t) })),
        rodando ? el("span", { class: "chat-trab-ferr", title: rodando.item.resumo || rodando.item.nome }, rodando.item.resumo || rodando.item.nome) : null,
        el("span", { class: "cmp-esp" }), interromper));
    } else if (!t.info.vivo || claudeSaiu(t)) {
      nos.push(el("div", { class: "cmp-chat-trab fim" }, tx("cmpDicaEncerrado")));
    }
    // não repinta um cartão igual (o clique em curso não pode sumir no meio)
    const sig = JSON.stringify([e, ch.pedidos.map((p) => [p.id, p.segurando]), ferramentaRodando(t)?.item.id, !t.info.vivo, claudeSaiu(t)]);
    if (sig === ch.sigStatus) return;
    ch.sigStatus = sig;
    ch.status.replaceChildren(...nos);
    ch.status.hidden = !nos.length;
  }

  /** Chamado pelo compositor a cada atualização da aba (estado do hook, sincronização). */
  function aoAtualizar(t) {
    auto(t);
    if (t.chat) {
      if (!pode(t) && t.info.modo === "shell") { alternar(t, false, { manual: false }); return; }
      pintarStatus(t);
      if (typeof ChatTarefas !== "undefined") ChatTarefas.aoAtualizar(t); // Claude saiu: "rodando" vira "parado" no rodapé
    }
  }

  // montarItem/pararSemResultado/menuCopiar: o chat-tarefas.js desenha a conversa de um subagente (só leitura) com o
  // mesmo visual, passando um Object.create(t) com o próprio `chat` (nós, subs, seq) — o estado da conversa principal fica intacto
  return { pode, ligado, alternar, auto, aoAtualizar, aoFechar, montarItem, pararSemResultado, menuCopiar, cartaoDe };
})();
