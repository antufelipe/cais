/*
 * Compositor — a caixa de mensagem embaixo do terminal.
 *
 * O CLI continua sendo o de verdade: o compositor só escreve no PTY (bracketed paste do texto + Enter),
 * igual a quem digita. O que ele acrescenta:
 *   - textarea de várias linhas (Enter envia, Shift+Enter quebra; ou Ctrl+Enter envia, configurável)
 *   - histórico (↑/↓ nas bordas do texto), rascunho por aba
 *   - snippets com variáveis ({{projeto}}, {{pasta}}, {{data}}, {{hora}}, {{selecao}}, {{area}}, {{cursor}},
 *     e campos livres {{qualquer}} que o Tab percorre)
 *   - @arquivo com autocompletar pela pasta da aba
 *   - anexos (botão, colar imagem/arquivo, soltar arquivo): o caminho entra no texto
 *   - destino: esta aba, todas as abas do grupo, ou uma lista escolhida
 *   - fila: com o agente trabalhando (ou esperando permissão), a mensagem espera o turno acabar
 * Preferências (visível, envio, fila, altura, snippets, histórico) ficam no servidor
 * (/api/preferencias/compositor): a janela nativa roda em modo privado.
 *
 * Depende das globais do app.js (classic script): tx, el, icone, $, $$, api, toast, estado, grupoDaAba,
 * membrosVivos, capsDaAba, claudeSaiu, estadoDaAba, observarDigitacao, anexarArquivosSoltos, nomeAgente.
 */
"use strict";

const Compositor = (() => {
  const prefs = { visivel: false, envio: "enter", fila: true, altura: 0, snippets: [], historico: [], chat_padrao: false, chat_sessoes: {} };
  let carregado = false;
  let timerSalvar = 0;
  const OCUPADO = new Set(["trabalhando", "aguardando_permissao"]);
  const RE_ARROBA = /(^|[\s(])@([^\s@]*)$/;
  const RE_CAMPO = /\{\{([^{}\n]{1,40})\}\}/;

  // ---- preferências -------------------------------------------------------------------------------
  async function carregar() {
    try {
      Object.assign(prefs, await api("GET", "/api/preferencias/compositor"));
    } catch { /* backend antigo: fica o padrão */ }
    carregado = true;
    for (const t of estado.terminais.values()) { montar(t); aplicarVisivel(t); Chat.auto(t); }
  }
  function salvar(campos) {
    Object.assign(prefs, campos);
    salvar.pend = { ...(salvar.pend || {}), ...campos };
    clearTimeout(timerSalvar);
    timerSalvar = setTimeout(() => {
      const valores = salvar.pend;
      salvar.pend = null;
      api("PUT", "/api/preferencias/compositor", { valores }).catch(() => {});
    }, 500);
  }

  // ---- montagem por aba ---------------------------------------------------------------------------
  function montar(t) {
    if (!t || t.cmp) return t?.cmp;
    const texto = el("textarea", {
      class: "cmp-texto", rows: "1", spellcheck: "false", autocomplete: "off",
      "aria-label": tx("cmpRotulo"),
    });
    const pop = el("div", { class: "cmp-pop", role: "listbox", hidden: true });
    const fila = el("div", { class: "cmp-fila", hidden: true, "aria-live": "polite" });
    const dica = el("span", { class: "cmp-dica" });
    const destino = el("button", { class: "cmp-btn cmp-destino", type: "button", title: tx("cmpDestinoTitulo") });
    const bAnexo = el("button", { class: "cmp-btn", type: "button", title: tx("cmpAnexar"), "aria-label": tx("cmpAnexar") }, icone("files"));
    const bSnip = el("button", { class: "cmp-btn", type: "button", "data-pop": "snippets", title: tx("cmpSnippetsTitulo"), "aria-label": tx("cmpSnippets") }, icone("code"), el("span", {}, tx("cmpSnippets")));
    const bConf = el("button", { class: "cmp-btn", type: "button", "data-pop": "opcoes", title: tx("cmpOpcoes"), "aria-label": tx("cmpOpcoes") }, icone("sliders"));
    const bChat = el("button", { class: "cmp-btn cmp-chat-btn", type: "button", title: tx("cmpChatTitulo"), hidden: true, "aria-pressed": "false" },
      icone("text-search"), el("span", {}, tx("cmpChat")));
    const bEnviar = el("button", { class: "cmp-enviar", type: "button", title: tx("cmpEnviar") }, icone("send"));
    const arquivo = el("input", { type: "file", multiple: true, hidden: true });
    const alca = el("div", { class: "cmp-alca", title: tx("cmpAlca"), "aria-hidden": "true" });
    const raiz = el("div", { class: "compositor", hidden: true },
      alca, fila,
      el("div", { class: "cmp-caixa" }, texto, bEnviar, pop),
      el("div", { class: "cmp-barra" }, bAnexo, bSnip, destino, el("span", { class: "cmp-esp" }), dica, bChat, bConf),
      arquivo,
    );
    t.host.append(raiz);
    t.cmp = { raiz, texto, pop, fila, dica, destino, bEnviar, arquivo, bChat, itens: [], sel: -1, popTipo: null,
      hist: -1, rascunho: "", filaItens: [], destinoModo: "aba", destinoTids: [], enviando: 0, timerArq: 0, buscaArq: 0 };

    texto.addEventListener("input", () => { autoAltura(t); t.cmp.hist = -1; detectarArroba(t); });
    texto.addEventListener("keydown", (ev) => teclas(t, ev));
    texto.addEventListener("paste", (ev) => colar(t, ev));
    texto.addEventListener("blur", () => setTimeout(() => { if (!t.cmp.raiz.contains(document.activeElement)) fecharPop(t); }, 150));
    bEnviar.addEventListener("click", () => enviar(t, { agora: false }));
    bAnexo.addEventListener("click", () => arquivo.click());
    arquivo.addEventListener("change", () => {
      const lista = Array.from(arquivo.files || []);
      arquivo.value = "";
      if (lista.length) anexarArquivosSoltos(t, lista);
    });
    // os botões da barra alternam: o segundo clique fecha o que o primeiro abriu
    const alternarPop = (tipo, abrir) => () => { if (t.cmp.popTipo === tipo && !t.cmp.pop.hidden) { fecharPop(t); t.cmp.texto.focus(); } else abrir(t); };
    bSnip.addEventListener("click", alternarPop("snippets", abrirSnippets));
    bConf.addEventListener("click", alternarPop("opcoes", abrirOpcoes));
    destino.addEventListener("click", alternarPop("destino", abrirDestino));
    bSnip.setAttribute("aria-expanded", "false");
    bConf.setAttribute("aria-expanded", "false");
    destino.setAttribute("aria-expanded", "false");
    bChat.addEventListener("click", () => Chat.alternar(t));
    ligarAlca(t, alca);
    pintarDestino(t);
    pintarDica(t);
    return t.cmp;
  }

  function visivel(t) { return !!(t?.cmp && !t.cmp.raiz.hidden); }

  function aplicarVisivel(t) {
    if (!t?.cmp) return;
    const ver = prefs.visivel || Chat.ligado(t); // o chat escreve pela caixa: com ele ligado, ela fica à vista
    if (t.cmp.raiz.hidden === !ver) return;
    t.cmp.raiz.hidden = !ver;
    t.host.classList.toggle("com-compositor", ver);
    if (ver) autoAltura(t);
  }

  function alternar(forcar) {
    const ver = typeof forcar === "boolean" ? forcar : !prefs.visivel;
    salvar({ visivel: ver });
    for (const t of estado.terminais.values()) { montar(t); aplicarVisivel(t); }
    const t = estado.terminais.get(estado.abaAtiva);
    if (t) requestAnimationFrame(() => (ver ? t.cmp.texto.focus() : t.term.focus()));
    toast(ver ? tx("cmpLigado") : tx("cmpDesligado"), "info", { duracao: 1800 });
  }

  function focar(t) {
    if (!visivel(t)) return false;
    if (dialogoAberto(t)) return false; // permissão ou menu à vista: o "1"/Enter do usuário vai para o terminal
    requestAnimationFrame(() => t.cmp.texto.focus());
    return true;
  }

  /** Altura: cresce com o texto entre a mínima (a alça define, 0 = uma linha) e um teto. */
  function autoAltura(t) {
    const ta = t.cmp.texto;
    const min = Math.max(22, prefs.altura || 0);
    const max = Math.max(260, min);
    ta.style.height = "auto";
    ta.style.height = `${Math.min(Math.max(ta.scrollHeight, min), max)}px`;
    ta.style.overflowY = ta.scrollHeight > max ? "auto" : "hidden";
  }

  /** Alça de cima: arrastar define a altura mínima da caixa (vale para todas as abas; duplo clique zera). */
  function ligarAlca(t, alca) {
    alca.addEventListener("dblclick", () => { salvar({ altura: 0 }); for (const o of estado.terminais.values()) if (o.cmp) autoAltura(o); });
    alca.addEventListener("pointerdown", (ev) => {
      ev.preventDefault();
      const y0 = ev.clientY;
      const h0 = t.cmp.texto.offsetHeight;
      alca.setPointerCapture(ev.pointerId);
      const mover = (e) => {
        const h = Math.round(Math.max(22, Math.min(480, h0 + (y0 - e.clientY))));
        prefs.altura = h <= 30 ? 0 : h;
        autoAltura(t);
      };
      const soltar = () => {
        alca.removeEventListener("pointermove", mover);
        salvar({ altura: prefs.altura });
        for (const o of estado.terminais.values()) if (o.cmp && o !== t) autoAltura(o);
      };
      alca.addEventListener("pointermove", mover);
      alca.addEventListener("pointerup", soltar, { once: true });
    });
  }


  // ---- modo Chat (static/chat.js) -----------------------------------------------------------------
  function tecla(t, d) {
    if (t.ws?.readyState === 1) t.ws.send(JSON.stringify({ t: "i", d }));
  }

  // ---- dica e estado ------------------------------------------------------------------------------
  function ocupado(t) {
    if (!t.info.vivo || claudeSaiu(t) || t.info.modo === "shell") return false;
    if (capsDaAba(t).hooks !== "completo") return false; // sem hooks não há como saber quando o turno acaba
    return OCUPADO.has(estadoDaAba(t));
  }

  function pintarDica(t) {
    const c = t.cmp;
    if (!c) return;
    c.bChat.hidden = !Chat.pode(t) && !Chat.ligado(t);
    c.bChat.setAttribute("aria-pressed", Chat.ligado(t) ? "true" : "false");
    const e = estadoDaAba(t);
    const agente = t.info.modo === "shell" ? tx("cmpTerminal") : nomeAgente(t);
    c.texto.placeholder = tx(prefs.envio === "enter" ? "cmpPlaceholderEnter" : "cmpPlaceholderCtrl", { agente });
    let msg = "";
    if (e === "aguardando_permissao") msg = tx("cmpDicaPermissao");
    else if (ocupado(t)) msg = prefs.fila ? tx("cmpDicaFila") : tx("cmpDicaTrabalhando");
    else if (!t.info.vivo) msg = tx("cmpDicaEncerrado");
    c.dica.textContent = msg;
    c.raiz.dataset.estado = e || "";
  }

  /** Chamado pelo app a cada atualização da aba (sincronização, hook, otimista). */
  function aoAtualizar(t) {
    if (!t?.cmp) return;
    pintarDica(t);
    Chat.aoAtualizar(t);
    const c = t.cmp;
    if (!c.filaItens.length) return;
    if (c.enviando && Date.now() - c.enviando < 2500) return; // o otimista ainda não virou "trabalhando"
    if (!t.info.vivo || claudeSaiu(t)) return;
    if (ocupado(t) || dialogoAberto(t)) return;
    const prox = c.filaItens.shift();
    pintarFila(t);
    escreverNoPty(t, prox);
  }

  // ---- envio --------------------------------------------------------------------------------------
  function escreverNoPty(t, texto) {
    if (t.ws?.readyState !== 1) { toast(tx("cmpSemConexao"), "erro"); return false; }
    t.cmp && (t.cmp.enviando = Date.now());
    const corpo = texto.replace(/\r\n?/g, "\n");
    if (corpo) t.term.paste(corpo); // bracketed paste quando o programa pediu (Claude, Codex…): quebras não enviam
    // o Enter vai num pacote separado: junto do colado, alguns TUIs o tratam como parte da colagem
    setTimeout(() => {
      if (t.ws?.readyState !== 1) return;
      t.ws.send(JSON.stringify({ t: "i", d: "\r" }));
      observarDigitacao(t, "\r");
    }, corpo.includes("\n") || corpo.length > 200 ? 120 : 40);
    return true;
  }

  // Diálogos do TUI em que colar + Enter vira resposta (o de confiança na pasta vem com "No, exit" marcado:
  // Enter encerra o agente). Só as linhas de baixo da tela contam, e é preciso a forma de menu: uma opção
  // marcada com ❯ E o rodapé de confirmação. Prosa do agente ("Do you want to proceed?") não trava a caixa.
  const RE_OPCAO = /^\s*[│|]?\s*❯\s*(\d+\.\s+\S|Yes\b|No\b)/m;
  const RE_RODAPE = /Enter to confirm|Esc to cancel|Yes, I trust this folder/;
  const LINHAS_MENU = 14;

  function dialogoAberto(t) {
    if (t.info.modo === "shell") return false;
    if (estadoDaAba(t) === "aguardando_permissao") return true;
    const b = t.term.buffer.active;
    const fundo = b.baseY + t.term.rows - 1;
    let s = "";
    for (let y = Math.max(0, fundo - LINHAS_MENU); y <= Math.min(b.length - 1, fundo); y++) {
      const l = b.getLine(y);
      if (l) s += l.translateToString(true) + "\n";
    }
    return RE_OPCAO.test(s) && RE_RODAPE.test(s);
  }

  function enviarPara(t, texto, { agora }) {
    montar(t);
    if (!t.info.vivo) { toast(tx("cmpAbaEncerrada", { aba: t.info.titulo_sessao || t.info.titulo }), "aviso"); return; }
    if (!agora && prefs.fila && ocupado(t)) { t.cmp.filaItens.push(texto); pintarFila(t); return "fila"; }
    if (dialogoAberto(t)) {
      toast(tx("cmpDialogoAberto", { aba: t.info.titulo_sessao || t.info.titulo }), "aviso", {
        acoes: [
          { rotulo: tx("cmpIrTerminal"), icone: "terminal", fn: () => focarTerminalDe(t) },
          { rotulo: tx("cmpEnviarMesmoAssim"), icone: "send", fn: () => escreverNoPty(t, texto) },
        ],
      });
      return null;
    }
    if (!agora && prefs.fila && (ocupado(t) || t.cmp.filaItens.length)) {
      t.cmp.filaItens.push(texto);
      pintarFila(t);
      return "fila";
    }
    return escreverNoPty(t, texto) ? "ok" : null;
  }

  function alvos(t) {
    if (t.cmp.destinoModo === "grupo") {
      const g = grupoDaAba(t.info.tid);
      if (g) return membrosVivos(g).map((m) => estado.terminais.get(m.tid)).filter(Boolean);
    }
    if (t.cmp.destinoModo === "lista") {
      const lista = t.cmp.destinoTids.map((id) => estado.terminais.get(id)).filter(Boolean);
      if (lista.length) return lista;
    }
    return [t];
  }

  async function enviar(t, { agora }) {
    const c = t.cmp;
    let texto = c.texto.value;
    if (!texto.trim()) { t.term.focus(); return; }
    texto = texto.replace(/\{\{cursor\}\}/g, "");
    const destino = alvos(t);
    let n = 0, naFila = 0;
    for (const d of destino) {
      const r = enviarPara(d, texto, { agora });
      if (r) n++;
      if (r === "fila") naFila++;
    }
    if (!n) return;
    guardarHistorico(texto);
    c.texto.value = "";
    c.hist = -1;
    c.rascunho = "";
    autoAltura(t);
    fecharPop(t);
    if (destino.length > 1) toast(tx("cmpEnviadoVarias", { n }), "ok", { duracao: 2200 });
    else if (naFila) toast(tx("cmpNaFila"), "info", { duracao: 2200 });
  }

  function pintarFila(t) {
    const c = t.cmp;
    c.fila.replaceChildren();
    c.fila.hidden = !c.filaItens.length;
    c.filaItens.forEach((txt, i) => {
      const rm = el("button", { class: "cmp-fila-x", type: "button", "aria-label": tx("cmpTirarDaFila") }, icone("x"));
      rm.addEventListener("click", () => { c.filaItens.splice(i, 1); pintarFila(t); });
      const editar = el("button", { class: "cmp-fila-txt", type: "button", title: tx("cmpEditarDaFila") }, txt.replace(/\s+/g, " ").slice(0, 90));
      editar.addEventListener("click", () => {
        c.filaItens.splice(i, 1);
        pintarFila(t);
        c.texto.value = txt;
        autoAltura(t);
        c.texto.focus();
      });
      c.fila.append(el("div", { class: "cmp-fila-item" }, el("span", { class: "cmp-fila-n" }, String(i + 1)), editar, rm));
    });
    if (c.filaItens.length) {
      const ja = el("button", { class: "cmp-fila-ja", type: "button" }, tx("cmpEnviarFilaJa"));
      ja.addEventListener("click", () => { const p = c.filaItens.shift(); pintarFila(t); escreverNoPty(t, p); });
      c.fila.prepend(el("div", { class: "cmp-fila-cab" }, el("span", {}, tx("cmpFilaCab", { n: c.filaItens.length })), ja));
    }
    requestAnimationFrame(() => autoAltura(t));
  }

  // ---- histórico ----------------------------------------------------------------------------------
  function guardarHistorico(texto) {
    const h = prefs.historico.filter((x) => x !== texto);
    h.push(texto);
    salvar({ historico: h.slice(-200) });
  }

  function navegarHistorico(t, passo) {
    const c = t.cmp;
    const h = prefs.historico;
    if (!h.length) return false;
    if (c.hist === -1) { if (passo > 0) return false; c.rascunho = c.texto.value; c.hist = h.length; }
    const i = c.hist + passo;
    if (i < 0) return true;
    if (i >= h.length) { c.hist = -1; c.texto.value = c.rascunho; }
    else { c.hist = i; c.texto.value = h[i]; }
    autoAltura(t);
    const fim = c.texto.value.length;
    c.texto.setSelectionRange(fim, fim);
    return true;
  }

  // ---- teclado ------------------------------------------------------------------------------------
  function teclas(t, ev) {
    const c = t.cmp;
    const ta = c.texto;
    if (!c.pop.hidden && c.itens.length) {
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        ev.preventDefault();
        moverSel(t, ev.key === "ArrowDown" ? 1 : -1);
        return;
      }
      if ((ev.key === "Enter" || ev.key === "Tab") && !ev.shiftKey && c.sel >= 0) {
        ev.preventDefault();
        c.itens[c.sel].escolher();
        return;
      }
    }
    if (ev.key === "Escape") {
      if (!c.pop.hidden) { ev.preventDefault(); fecharPop(t); return; }
      ev.preventDefault();
      t.term.focus(); // Esc devolve o foco ao terminal (menus de permissão, atalhos do CLI)
      return;
    }
    // Tab: próximo campo {{...}} de um snippet
    if (ev.key === "Tab" && !ev.shiftKey && !ev.ctrlKey && selecionarCampo(t, ta.selectionEnd)) { ev.preventDefault(); return; }
    if (ev.key === " " && ev.ctrlKey) { ev.preventDefault(); abrirSnippets(t); return; }
    const enviarTecla = prefs.envio === "enter"
      ? ev.key === "Enter" && !ev.shiftKey && !ev.ctrlKey && !ev.altKey
      : ev.key === "Enter" && ev.ctrlKey;
    if (ev.key === "Enter" && ev.altKey) { ev.preventDefault(); enviar(t, { agora: true }); return; } // fura a fila
    if (enviarTecla && !ev.isComposing) { ev.preventDefault(); enviar(t, { agora: false }); return; }
    if (ev.key === "ArrowUp" && !ev.shiftKey && !ev.altKey && ta.selectionStart === ta.selectionEnd
        && !ta.value.slice(0, ta.selectionStart).includes("\n")) {
      if (navegarHistorico(t, -1)) ev.preventDefault();
      return;
    }
    if (ev.key === "ArrowDown" && !ev.shiftKey && !ev.altKey && c.hist !== -1 && ta.selectionStart === ta.selectionEnd
        && !ta.value.slice(ta.selectionEnd).includes("\n")) {
      if (navegarHistorico(t, 1)) ev.preventDefault();
      return;
    }
    // Ctrl+C sem seleção no compositor vazio: interrompe o agente, como no terminal
    if (ev.ctrlKey && !ev.shiftKey && (ev.key === "c" || ev.key === "C") && ta.selectionStart === ta.selectionEnd && !ta.value) {
      ev.preventDefault();
      if (t.ws?.readyState === 1) t.ws.send(JSON.stringify({ t: "i", d: "\x03" }));
    }
  }

  function colar(t, ev) {
    const arquivos = Array.from(ev.clipboardData?.files || []);
    if (!arquivos.length) return; // texto: o colar nativo do textarea resolve
    ev.preventDefault();
    anexarArquivosSoltos(t, arquivos.map((f, i) => (f.name && f.name !== "image.png") ? f
      : new File([f], `colado-${new Date().toISOString().replace(/[:.]/g, "-")}-${i}.${(f.type.split("/")[1] || "png").replace("jpeg", "jpg")}`, { type: f.type })));
  }

  /** Anexos (botão, colar, soltar na aba): com o compositor à vista o caminho vai para o texto. */
  function receberAnexo(t, texto) {
    if (!visivel(t) || !texto) return false;
    inserir(t, texto.trim() + " ");
    return true;
  }

  function inserir(t, trecho, { substituir = null } = {}) {
    const ta = t.cmp.texto;
    const [a, b] = substituir || [ta.selectionStart, ta.selectionEnd];
    const antes = ta.value.slice(0, a);
    const sep = antes && !/\s$/.test(antes) && !substituir ? " " : "";
    ta.value = antes + sep + trecho + ta.value.slice(b);
    const pos = a + sep.length + trecho.length;
    ta.setSelectionRange(pos, pos);
    ta.focus();
    autoAltura(t);
    return a + sep.length;
  }

  // ---- popover (arquivos, snippets, destino, opções) ----------------------------------------------
  function abrirPop(t, tipo, itens, { cab = null, rodape = null } = {}) {
    const c = t.cmp;
    c.popTipo = tipo;
    c.itens = itens.filter((x) => x.escolher);
    c.sel = c.itens.length ? 0 : -1;
    c.pop.replaceChildren();
    c.pop.dataset.tipo = tipo;
    if (cab) c.pop.append(cab);
    const lista = el("div", { class: "cmp-pop-lista" });
    for (const it of itens) lista.append(it.no);
    c.pop.append(lista);
    if (rodape) c.pop.append(rodape);
    c.pop.hidden = false;
    pintarSel(t);
    marcarAbertos(t);
  }
  /** aria-expanded e o estado "pressionado" dos botões da barra seguem o popover aberto. */
  function marcarAbertos(t) {
    const c = t.cmp;
    const raiz = c.raiz;
    const pares = [[".cmp-destino", "destino"], ["[data-pop=snippets]", "snippets"], ["[data-pop=opcoes]", "opcoes"]];
    for (const [sel, tipo] of pares) {
      const b = raiz.querySelector(sel);
      if (b) b.setAttribute("aria-expanded", !c.pop.hidden && c.popTipo === tipo ? "true" : "false");
    }
  }
  function fecharPop(t) {
    const c = t.cmp;
    if (!c) return;
    c.pop.hidden = true;
    c.popTipo = null;
    c.itens = [];
    c.sel = -1;
    marcarAbertos(t);
  }
  function moverSel(t, passo) {
    const c = t.cmp;
    if (!c.itens.length) return;
    c.sel = (c.sel + passo + c.itens.length) % c.itens.length;
    pintarSel(t);
  }
  function pintarSel(t) {
    const c = t.cmp;
    c.itens.forEach((it, i) => {
      it.no.classList.toggle("sel", i === c.sel);
      it.no.setAttribute("aria-selected", i === c.sel ? "true" : "false");
      if (i === c.sel) it.no.scrollIntoView({ block: "nearest" });
    });
  }
  function item(rotulo, sub, escolher, extra = null) {
    const no = el("div", { class: "cmp-item", role: "option" },
      el("span", { class: "cmp-item-rot" }, rotulo), sub ? el("span", { class: "cmp-item-sub" }, sub) : null, extra);
    const it = { no, escolher };
    if (escolher) no.addEventListener("mousedown", (ev) => { if (ev.target.closest(".cmp-item-acao")) return; ev.preventDefault(); escolher(); });
    return it;
  }

  // @arquivo
  function detectarArroba(t) {
    const c = t.cmp;
    const ta = c.texto;
    const antes = ta.value.slice(0, ta.selectionStart);
    const m = antes.match(RE_ARROBA);
    if (!m) { if (c.popTipo === "arquivos") fecharPop(t); return; }
    const q = m[2];
    const ini = ta.selectionStart - q.length - 1;
    clearTimeout(c.timerArq);
    c.timerArq = setTimeout(async () => {
      const n = ++c.buscaArq;
      let r;
      try { r = await api("GET", `/api/terminais/${encodeURIComponent(t.info.tid)}/arquivos?q=${encodeURIComponent(q)}&limite=30`); }
      catch { return; }
      if (n !== c.buscaArq) return;
      const lista = r.arquivos || [];
      if (!lista.length) { abrirPop(t, "arquivos", [item(tx("cmpSemArquivos"), q ? `@${q}` : "", null)]); return; }
      abrirPop(t, "arquivos", lista.map((p) => {
        const corte = p.lastIndexOf("/");
        return item(p.slice(corte + 1), corte > 0 ? p.slice(0, corte) : "", () => {
          const fim = c.texto.selectionStart;
          const ref = /\s/.test(p) ? `@"${p}"` : `@${p}`;
          inserir(t, ref + " ", { substituir: [ini, fim] });
          fecharPop(t);
        });
      }), { cab: el("div", { class: "cmp-pop-cab" }, icone("files"), tx("cmpArquivosCab")) });
    }, 110);
  }

  // snippets
  function variaveis(t) {
    const agora = new Date();
    const hub = estado.hubs?.find((h) => h.id === t.info.hub_id);
    return {
      projeto: hub?.nome || "",
      pasta: t.info.cwd || t.info.pasta || hub?.pasta || "",
      data: agora.toLocaleDateString(),
      hora: agora.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      selecao: t.term.hasSelection() ? t.term.getSelection() : "",
    };
  }

  async function expandir(t, texto) {
    const v = variaveis(t);
    let area = null;
    if (texto.includes("{{area}}")) {
      try { area = (await api("GET", "/api/area-de-transferencia")).texto || ""; } catch { area = ""; }
    }
    return texto.replace(/\{\{(projeto|pasta|data|hora|selecao|area)\}\}/g, (_m, k) => (k === "area" ? area : v[k]) ?? "");
  }

  async function usarSnippet(t, s) {
    fecharPop(t);
    const texto = await expandir(t, s.texto);
    const ini = inserir(t, texto);
    const ta = t.cmp.texto;
    const cur = ta.value.indexOf("{{cursor}}", ini);
    if (cur >= 0) {
      ta.value = ta.value.slice(0, cur) + ta.value.slice(cur + 10);
      ta.setSelectionRange(cur, cur);
    }
    selecionarCampo(t, ini);
  }

  function selecionarCampo(t, desde) {
    const ta = t.cmp.texto;
    const resto = ta.value.slice(desde);
    let m = resto.match(RE_CAMPO);
    let base = desde;
    if (!m) { m = ta.value.match(RE_CAMPO); base = 0; }
    if (!m) return false;
    const a = base + (base === desde ? resto.indexOf(m[0]) : ta.value.indexOf(m[0]));
    ta.focus();
    ta.setSelectionRange(a, a + m[0].length);
    return true;
  }

  function abrirSnippets(t, filtro = "") {
    const busca = el("input", { class: "cmp-pop-busca", type: "search", placeholder: tx("cmpSnippetsBuscar"), value: filtro });
    const salvarNome = el("input", { class: "cmp-pop-busca", type: "text", placeholder: tx("cmpSnippetNome"), maxlength: "80" });
    const bSalvar = el("button", { class: "cmp-btn", type: "button" }, icone("plus"), tx("cmpSnippetSalvar"));
    const montarLista = () => {
      const f = busca.value.trim().toLowerCase();
      const lista = prefs.snippets
        .map((s, i) => ({ s, i }))
        .filter(({ s }) => !f || s.nome.toLowerCase().includes(f) || s.texto.toLowerCase().includes(f));
      const itens = lista.map(({ s, i }) => {
        const rm = el("button", { class: "cmp-item-acao", type: "button", title: tx("cmpSnippetApagar"), "aria-label": tx("cmpSnippetApagar") }, icone("trash"));
        rm.addEventListener("mousedown", (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          salvar({ snippets: prefs.snippets.filter((_x, j) => j !== i) });
          abrirSnippets(t, busca.value);
        });
        return item(s.nome, s.texto.replace(/\s+/g, " ").slice(0, 70), () => usarSnippet(t, s), rm);
      });
      if (!itens.length) itens.push(item(prefs.snippets.length ? tx("cmpSnippetsNada") : tx("cmpSnippetsVazio"), null, null));
      return itens;
    };
    const cab = el("div", { class: "cmp-pop-cab" }, icone("code"), busca);
    const rodape = el("div", { class: "cmp-pop-rodape" }, salvarNome, bSalvar,
      el("div", { class: "cmp-pop-ajuda" }, tx("cmpSnippetsAjuda")));
    const salvarAtual = () => {
      const nome = salvarNome.value.trim();
      const texto = t.cmp.texto.value;
      if (!texto.trim()) { toast(tx("cmpSnippetSemTexto"), "aviso"); return; }
      if (!nome) { salvarNome.focus(); return; }
      salvar({ snippets: [...prefs.snippets.filter((s) => s.nome !== nome), { nome, texto }] });
      toast(tx("cmpSnippetSalvo", { nome }), "ok", { duracao: 2000 });
      abrirSnippets(t);
    };
    bSalvar.addEventListener("click", salvarAtual);
    salvarNome.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); salvarAtual(); }
      if (ev.key === "Escape") { ev.preventDefault(); fecharPop(t); t.cmp.texto.focus(); }
    });
    busca.addEventListener("input", () => {
      const c = t.cmp;
      c.itens = montarLista().filter((x) => x.escolher);
      const listaEl = $(".cmp-pop-lista", c.pop);
      listaEl.replaceChildren(...(c.itens.length ? c.itens.map((x) => x.no) : montarLista().map((x) => x.no)));
      c.sel = c.itens.length ? 0 : -1;
      pintarSel(t);
    });
    busca.addEventListener("keydown", (ev) => {
      const c = t.cmp;
      if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); moverSel(t, ev.key === "ArrowDown" ? 1 : -1); }
      else if (ev.key === "Enter") { ev.preventDefault(); if (c.sel >= 0) c.itens[c.sel].escolher(); }
      else if (ev.key === "Escape") { ev.preventDefault(); fecharPop(t); c.texto.focus(); }
    });
    abrirPop(t, "snippets", montarLista(), { cab, rodape });
    requestAnimationFrame(() => busca.focus());
  }

  // destino
  function pintarDestino(t) {
    const c = t.cmp;
    let rot;
    if (c.destinoModo === "grupo") {
      const g = grupoDaAba(t.info.tid);
      rot = tx("cmpDestinoGrupo", { n: g ? membrosVivos(g).length : 1 });
    } else if (c.destinoModo === "lista") rot = tx("cmpDestinoLista", { n: c.destinoTids.length });
    else rot = tx("cmpDestinoAba");
    c.destino.replaceChildren(icone("tunel"), el("span", {}, rot));
    c.destino.classList.toggle("multi", c.destinoModo !== "aba");
  }

  function abrirDestino(t) {
    const c = t.cmp;
    const g = grupoDaAba(t.info.tid);
    const nGrupo = g ? membrosVivos(g).length : 1;
    const escolher = (modo, tids = []) => { c.destinoModo = modo; c.destinoTids = tids; pintarDestino(t); fecharPop(t); c.texto.focus(); };
    const itens = [
      item(tx("cmpDestinoAba"), tx("cmpDestinoAbaSub"), () => escolher("aba")),
      nGrupo > 1 ? item(tx("cmpDestinoGrupo", { n: nGrupo }), g?.nome || "", () => escolher("grupo")) : null,
    ].filter(Boolean);
    const marcadas = new Set(c.destinoModo === "lista" ? c.destinoTids : [t.info.tid]);
    const caixas = [];
    for (const o of estado.terminais.values()) {
      if (!o.info.vivo) continue;
      const cb = el("input", { type: "checkbox", value: o.info.tid });
      cb.checked = marcadas.has(o.info.tid);
      caixas.push(cb);
      itens.push({ no: el("label", { class: "cmp-item cmp-item-cb" }, cb,
        el("span", { class: "cmp-item-rot" }, o.info.titulo_sessao || o.info.titulo),
        el("span", { class: "cmp-item-sub" }, o.info.modo === "shell" ? tx("cmpTerminal") : nomeAgente(o))), escolher: null });
    }
    const ok = el("button", { class: "cmp-btn", type: "button" }, icone("check"), tx("cmpDestinoUsarLista"));
    ok.addEventListener("click", () => {
      const tids = caixas.filter((x) => x.checked).map((x) => x.value);
      if (tids.length <= 1 && (!tids.length || tids[0] === t.info.tid)) escolher("aba");
      else escolher("lista", tids);
    });
    abrirPop(t, "destino", itens, {
      cab: el("div", { class: "cmp-pop-cab" }, icone("tunel"), tx("cmpDestinoCab")),
      rodape: el("div", { class: "cmp-pop-rodape" }, ok),
    });
  }

  // opções
  function abrirOpcoes(t) {
    const linha = (rotulo, ativo, fn) => {
      const it = item(rotulo, null, () => { fn(); abrirOpcoes(t); }, ativo ? icone("check", "ic cmp-check") : null);
      return it;
    };
    abrirPop(t, "opcoes", [
      linha(tx("cmpOpEnter"), prefs.envio === "enter", () => { salvar({ envio: "enter" }); repintarTodos(); }),
      linha(tx("cmpOpCtrlEnter"), prefs.envio === "ctrl_enter", () => { salvar({ envio: "ctrl_enter" }); repintarTodos(); }),
      linha(tx("cmpOpFila"), prefs.fila, () => { salvar({ fila: !prefs.fila }); repintarTodos(); }),
      linha(tx("chatOpPadrao"), prefs.chat_padrao, () => { salvar({ chat_padrao: !prefs.chat_padrao }); }),
      linha(tx("cmpOpLimparHistorico", { n: prefs.historico.length }), false, () => { salvar({ historico: [] }); toast(tx("cmpHistoricoLimpo"), "ok", { duracao: 1800 }); }),
      linha(tx("cmpOpEsconder"), false, () => { fecharPop(t); alternar(false); }),
    ], {
      cab: el("div", { class: "cmp-pop-cab" }, icone("sliders"), tx("cmpOpcoes")),
      rodape: el("div", { class: "cmp-pop-ajuda" }, tx("cmpAtalhos")),
    });
  }

  function repintarTodos() {
    for (const t of estado.terminais.values()) if (t.cmp) pintarDica(t);
  }

  function aoFechar(t) {
    Chat.aoFechar(t);
    if (t?.cmp) { clearTimeout(t.cmp.timerArq); t.cmp = null; }
  }

  return { carregar, montar, aplicarVisivel, alternar, focar, visivel, aoAtualizar, receberAnexo, aoFechar, salvar, tecla,
    dialogoAberto, pintar: pintarDica, alternarChat: (t, forcar) => Chat.alternar(t, forcar),
    get prefs() { return prefs; }, get carregado() { return carregado; } };
})();

Compositor.carregar();
