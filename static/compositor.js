/*
 * Compositor — a caixa de mensagem do modo Chat (static/chat.js). No terminal ela não aparece.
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
 *   - fila: com o agente ocupado, em limite de uso ou com um menu aberto, a mensagem espera no servidor (co/fila.py),
 *     que a entrega e confirma pelo hook; aqui só se desenha t.info.fila e o motivo da espera
 *   - controles do Claude (só em aba do Claude): modo de permissão, modelo e esforço; são as teclas e os comandos
 *     do próprio CLI (Shift+Tab, /model, /effort), e o modo mostrado é o que o rodapé do terminal diz
 * Preferências (envio, fila, altura, snippets, histórico) ficam no servidor
 * (/api/preferencias/compositor): a janela nativa roda em modo privado.
 *
 * Depende das globais do app.js (classic script): tx, el, icone, $, $$, api, toast, estado, grupoDaAba,
 * membrosVivos, capsDaAba, claudeSaiu, estadoDaAba, observarDigitacao, anexarArquivosSoltos, nomeAgente.
 */
"use strict";

const Compositor = (() => {
  const prefs = { envio: "enter", fila: true, altura: 0, snippets: [], historico: [], chat_padrao: false, chat_sessoes: {}, chat_letra: "normal", chat_passos: false };
  let carregado = false;
  let timerSalvar = 0;
  const OCUPADO = new Set(["trabalhando", "aguardando_permissao", "limite"]);
  const RE_ARROBA = /(^|[\s(])@([^\s@]*)$/;
  const RE_CAMPO = /\{\{([^{}\n]{1,40})\}\}/;

  // ---- preferências -------------------------------------------------------------------------------
  async function carregar() {
    try {
      Object.assign(prefs, await api("GET", "/api/preferencias/compositor"));
    } catch { /* backend antigo: fica o padrão */ }
    carregado = true;
    for (const t of estado.terminais.values()) { montar(t); aplicarVisivel(t); Chat.auto(t); }
    Chat.aplicarPrefs();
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
    const pop = el("div", { class: "cmp-pop", role: "listbox", tabindex: "-1", hidden: true });
    const fila = el("div", { class: "cmp-fila", hidden: true, "aria-live": "polite" });
    const dica = el("span", { class: "cmp-dica" });
    const destino = el("button", { class: "cmp-btn cmp-destino", type: "button", title: tx("cmpDestinoTitulo") });
    const bAnexo = el("button", { class: "cmp-btn", type: "button", title: tx("cmpAnexar"), "aria-label": tx("cmpAnexar") }, icone("files"));
    const bSnip = el("button", { class: "cmp-btn", type: "button", "data-pop": "snippets", title: tx("cmpSnippetsTitulo"), "aria-label": tx("cmpSnippets") }, icone("code"), el("span", {}, tx("cmpSnippets")));
    const bConf = el("button", { class: "cmp-btn", type: "button", "data-pop": "opcoes", title: tx("cmpOpcoes"), "aria-label": tx("cmpOpcoes") }, icone("sliders"));
    const bModo = el("button", { class: "cmp-btn cmp-modo", type: "button", hidden: true });
    const bModelo = el("button", { class: "cmp-btn cmp-modelo", type: "button", hidden: true, title: tx("cmpModeloTitulo") });
    const bEnviar = el("button", { class: "cmp-enviar", type: "button", title: tx("cmpEnviar") }, icone("send"));
    const arquivo = el("input", { type: "file", multiple: true, hidden: true });
    const alca = el("div", { class: "cmp-alca", title: tx("cmpAlca"), "aria-hidden": "true" });
    const raiz = el("div", { class: "compositor", hidden: true },
      alca, fila,
      el("div", { class: "cmp-caixa" }, texto,
        el("div", { class: "cmp-barra" }, bAnexo, bSnip, destino, dica, el("span", { class: "cmp-esp" }), bModo, bModelo, bConf, bEnviar), pop),
      arquivo,
    );
    t.host.append(raiz);
    t.cmp = { raiz, texto, pop, fila, dica, destino, bEnviar, arquivo, bModo, bModelo, itens: [], sel: -1, popTipo: null,
      hist: -1, rascunho: "", sigFila: "", enviandoAgora: false, destinoModo: "aba", destinoTids: [], envio: null, timerArq: 0, buscaArq: 0 };

    let trocaTudo = false; // tudo selecionado e reescrito: é outra mensagem, não a correção da que faltava enviar
    texto.addEventListener("beforeinput", () => { trocaTudo = texto.selectionStart === 0 && texto.selectionEnd === texto.value.length; });
    texto.addEventListener("input", () => { if (!texto.value || trocaTudo) largarParcial(t); trocaTudo = false; autoAltura(t); t.cmp.hist = -1; detectarArroba(t); pintarEnviar(t); });
    texto.addEventListener("keydown", (ev) => teclas(t, ev));
    texto.addEventListener("paste", (ev) => colar(t, ev));
    texto.addEventListener("blur", () => setTimeout(() => { if (!t.cmp.raiz.contains(document.activeElement)) fecharPop(t); }, 150));
    texto.addEventListener("focus", () => { if (t.cmp.popTipo === "destino") fecharPop(t); });
    raiz.addEventListener("focusout", () => setTimeout(() => { if (t.cmp.popTipo === "destino" && document.hasFocus() && !raiz.contains(document.activeElement)) fecharPop(t); }, 150));
    raiz.addEventListener("keydown", (ev) => {
      if (t.cmp.popTipo === "destino" && pop.contains(ev.target)) teclasDoDestino(t, ev);
      if (ev.key !== "Escape" || ev.defaultPrevented || pop.hidden || ev.target === texto) return;
      ev.preventDefault();
      ev.stopPropagation();
      const b = raiz.querySelector('.cmp-barra [aria-expanded="true"]') || texto;
      fecharPop(t);
      b.focus();
    });
    bEnviar.addEventListener("click", () => { if (podeParar(t)) Chat.esc(t); else enviar(t, { agora: false }); });
    bModo.addEventListener("click", () => { if (!dialogoAberto(t)) tecla(t, "\x1b[Z"); });
    ligarBotaoMenu(bModelo, () => ({ titulo: tx("cmpModeloTitulo"), itens: itensModelo(t) }));
    // clicar em qualquer canto da caixa escreve nela
    raiz.querySelector(".cmp-caixa").addEventListener("mousedown", (ev) => {
      if (ev.target.closest("button, textarea, input, .cmp-pop")) return;
      ev.preventDefault();
      texto.focus();
    });
    // o rodapé do Claude muda sem evento nenhum: relê (com folga) quando o terminal escreve
    t.term.onWriteParsed(() => {
      if (t.cmp?.timerModo || !t.cmp || !Chat.ligado(t)) return;
      t.cmp.timerModo = setTimeout(() => { if (t.cmp) { t.cmp.timerModo = 0; pintarControles(t); } }, 300);
    });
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
    ligarAlca(t, alca);
    pintarDestino(t);
    pintarDica(t);
    pintarFila(t);
    return t.cmp;
  }

  /** A caixa só existe no modo Chat: no terminal, o campo de escrever é o do próprio CLI (dois campos à vista confundem). */
  function visivel(t) { return !!t?.cmp && !t.cmp.raiz.hidden && !t.cmp.raiz.classList.contains("so-fila"); }

  function aplicarVisivel(t) {
    if (!t?.cmp) return;
    const chat = Chat.ligado(t);
    // mensagem retida precisa de você (não confirmada, ou de uma conversa reaberta): no terminal aparece só a lista dela
    const ver = chat || (t.info.fila || []).some((m) => m.situacao === "retida");
    t.cmp.raiz.classList.toggle("so-fila", !chat);
    if (!chat) fecharPop(t);
    if (t.cmp.raiz.hidden === ver) t.cmp.raiz.hidden = !ver;
    if (chat) autoAltura(t);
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

  // ---- controles do Claude ------------------------------------------------------------------------
  // o que o rodapé do Claude Code escreve em cada modo; o clique só manda Shift+Tab, quem decide o próximo é o CLI
  const MODOS = [
    ["bypass", /bypass permissions on/i], ["auto", /auto mode on/i], ["editar", /accept edits on/i],
    ["plano", /plan mode on/i], ["naoperguntar", /don['’]t ask on/i], ["manual", /manual mode on|\? for shortcuts/i],
  ];
  const MODELOS = ["default", "opus", "sonnet", "haiku"];
  const ESFORCOS = ["auto", "low", "medium", "high", "xhigh", "max"];

  function linhasDeBaixo(t, n) {
    const b = t.term.buffer.active;
    let fundo = b.baseY + t.term.rows - 1;
    while (fundo > b.baseY && !b.getLine(fundo)?.translateToString(true).trim()) fundo--; // conversa nova: a tela só está cheia em cima
    let s = "";
    for (let y = Math.max(0, fundo - n); y <= Math.min(b.length - 1, fundo); y++) {
      const l = b.getLine(y);
      if (l) s += l.translateToString(true) + "\n";
    }
    return s;
  }

  function modoAtual(t) {
    // de baixo para cima: o rodapé é a última coisa da tela, e a conversa pode citar estas mesmas palavras
    for (const l of linhasDeBaixo(t, 6).trimEnd().split("\n").slice(-4).reverse()) {
      const m = MODOS.find(([, re]) => re.test(l));
      if (m) return m[0];
    }
    return null;
  }

  function nomeModelo(t) {
    const bruto = (t.ctx?.session_id === t.info.session_id && t.ctx?.contexto?.modelo) || "";
    const m = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?!\d)/.exec(bruto);
    if (m) return `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}${m[3] ? `.${m[3]}` : ""}`;
    return bruto.replace(/^claude-/, "") || null;
  }

  function pintarControles(t) {
    const c = t.cmp;
    const claude = Chat.ligado(t) && Chat.ehClaude(t) && t.info.vivo && !claudeSaiu(t);
    c.bModo.hidden = c.bModelo.hidden = !claude;
    if (!claude) return;
    const modo = modoAtual(t) || c.ultimoModo || null; // com um diálogo na tela o rodapé some: vale o último lido
    c.ultimoModo = modo;
    const modelo = nomeModelo(t);
    const sig = JSON.stringify([modo, modelo, idiomaAtual()]);
    if (sig === c.sigControles) return;
    c.sigControles = sig;
    const rot = tx(modo ? `cmpModo_${modo}` : "cmpModo");
    c.bModo.dataset.modo = modo || "";
    c.bModo.replaceChildren(icone(modo === "plano" ? "eye" : modo === "editar" ? "edit" : modo === "auto" || modo === "naoperguntar" ? "play" : modo === "bypass" ? "alert" : "check-circle"), el("span", {}, rot));
    c.bModo.title = modo ? tx("cmpModoTitulo", { modo: rot }) : tx("cmpModoTituloSem"); // ainda não se leu qual: o rótulo já é "Modo de permissão"
    c.bModo.setAttribute("aria-label", c.bModo.title);
    c.bModelo.replaceChildren(icone("cpu"), el("span", {}, modelo || tx("cmpModelo")));
    c.bModelo.setAttribute("aria-label", `${tx("cmpModeloTitulo")}: ${modelo || "?"}`);
  }

  /** A caixa do CLI está livre para um comando dele: /model e afins não passam pela fila (não abrem turno). */
  function livre(t) {
    return t.info.vivo && !claudeSaiu(t) && t.ws?.readyState === 1 && estadoDaAba(t) !== "trabalhando" && !dialogoAberto(t);
  }
  function comando(t, texto) {
    if (!livre(t)) { toast(tx("chatComandoOcupado"), "aviso"); return false; }
    return escreverNoPty(t, texto);
  }

  function itensModelo(t) {
    const ok = livre(t);
    const dica = ok ? undefined : tx("chatComandoOcupado");
    const atual = (nomeModelo(t) || "").split(" ")[0].toLowerCase();
    return [
      ...MODELOS.map((m) => ({ rotulo: m === "default" ? tx("cmpModeloPadrao") : m[0].toUpperCase() + m.slice(1), marcado: m === atual,
        desabilitado: !ok, dica: dica || tx("cmpModeloDica"), acao: () => comando(t, `/model ${m}`) })),
      { rotulo: tx("cmpModeloTerminal"), icone: "terminal", desabilitado: !ok, dica: dica || tx("cmpModeloTerminalDica"),
        acao: () => { if (comando(t, "/model")) Chat.alternar(t, false); } },
      { separador: true },
      { rotulo: tx("cmpEsforco"), icone: "sliders", desabilitado: !ok, dica, filhos: ESFORCOS.map((e) => ({
        rotulo: tx(`cmpEsforco_${e}`), acao: () => comando(t, `/effort ${e}`) })) },
    ];
  }

  /** Trabalhando e com a caixa vazia, o botão de enviar vira o de parar. */
  function podeParar(t) { return !t.cmp.texto.value.trim() && estadoDaAba(t) === "trabalhando" && t.info.vivo; }
  function pintarEnviar(t) {
    const b = t.cmp.bEnviar, parar = podeParar(t);
    b.disabled = !parar && !t.cmp.texto.value.trim();
    if (b.dataset.parar === String(parar)) return;
    b.dataset.parar = String(parar);
    b.replaceChildren(icone(parar ? "square" : "arrow-up"));
    b.title = tx(parar ? "chatInterromperTitulo" : "cmpEnviar");
    b.setAttribute("aria-label", tx(parar ? "chatInterromper" : "cmpEnviar"));
  }

  /** Texto sugerido na caixa, sem enviar. */
  function preencher(t, texto) {
    if (!visivel(t)) return;
    t.cmp.texto.value = texto;
    conferirParcial(t);
    autoAltura(t);
    pintarEnviar(t);
    t.cmp.texto.focus();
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
    pintarControles(t);
    pintarEnviar(t);
    const e = estadoDaAba(t);
    const agente = t.info.modo === "shell" ? tx("cmpTerminal") : nomeAgente(t);
    c.texto.placeholder = tx(prefs.envio === "enter" ? "cmpPlaceholderEnter" : "cmpPlaceholderCtrl", { agente });
    let msg = "";
    if (e === "aguardando_permissao") msg = tx("cmpDicaPermissao");
    else if (e === "limite") msg = tx(prefs.fila ? "cmpDicaLimiteFila" : "cmpDicaLimite", { hora: horaDaVolta(t.info.limite_volta_em) });
    else if (ocupado(t)) msg = prefs.fila ? tx("cmpDicaFila") : tx("cmpDicaTrabalhando");
    else if (!t.info.vivo) msg = tx("cmpDicaEncerrado");
    c.dica.textContent = msg;
    c.dica.title = msg;
    c.raiz.dataset.estado = e || "";
  }

  /** Chamado pelo app a cada atualização da aba (sincronização, hook, otimista). */
  function aoAtualizar(t) {
    if (!t?.cmp) return;
    pintarDica(t);
    Chat.aoAtualizar(t);
    pintarFila(t);
    pintarPopFila(t);
  }

  // ---- envio --------------------------------------------------------------------------------------
  function escreverNoPty(t, texto) {
    if (t.ws?.readyState !== 1) { toast(tx("cmpSemConexao"), "erro"); return false; }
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
    const s = linhasDeBaixo(t, LINHAS_MENU);
    return RE_OPCAO.test(s) && RE_RODAPE.test(s);
  }

  /** A fila só existe para agente com hooks completos: sem eles não há como saber que o turno acabou. */
  function temFila(t) {
    return prefs.fila && t.info.vivo && !claudeSaiu(t) && t.info.modo !== "shell" && capsDaAba(t).hooks === "completo";
  }

  async function porNaFila(t, texto, chave) {
    const r = await api("POST", `/api/terminais/${encodeURIComponent(t.info.tid)}/fila`, { texto, chave });
    if (r.repetida) { sincronizarTerminais().catch(() => {}); return "fila"; } // a primeira tentativa tinha chegado
    // já aparece aqui: a próxima mensagem, mandada antes da sincronização, precisa ver que há fila
    t.info.fila = [...(t.info.fila || []), { id: r.id, texto: texto.slice(0, 400), situacao: "espera", motivo: null }];
    pintarFila(t);
    return "fila";
  }

  /** "ok" | "fila" = recebido; null = não saiu. `chave`: repetir com ela não põe outra mensagem na fila do servidor.
   *  `aoForcar`: a pessoa mandou "mesmo assim" pelo aviso, depois de o envio já ter terminado; `jaRecebeu`: uma repetição
   *  chegou antes desse clique. */
  async function enviarPara(t, texto, { agora, chave, aoForcar, jaRecebeu }) {
    montar(t);
    if (!t.info.vivo) { toast(tx("cmpAbaEncerrada", { aba: t.info.titulo_sessao || t.info.titulo }), "aviso"); return null; }
    if (!agora && temFila(t) && (ocupado(t) || (t.info.fila || []).length || dialogoAberto(t))) return porNaFila(t, texto, chave);
    if (dialogoAberto(t)) {
      toast(tx("cmpDialogoAberto", { aba: t.info.titulo_sessao || t.info.titulo }), "aviso", {
        acoes: [
          { rotulo: tx("cmpIrTerminal"), icone: "terminal", fn: () => { if (Chat.ligado(t)) Chat.alternar(t, false); focarTerminalDe(t); } },
          { rotulo: tx("cmpEnviarMesmoAssim"), icone: "send", fn: () => { if (!jaRecebeu?.() && escreverNoPty(t, texto)) aoForcar?.(); } },
        ],
      });
      return null;
    }
    return escreverNoPty(t, texto) ? "ok" : null;
  }

  function alvos(t) {
    if (t.cmp.destinoModo === "grupo") {
      const g = grupoDaAba(t.info.tid);
      if (g) return membrosVivos(g).map((m) => estado.terminais.get(m.tid)).filter(Boolean);
    }
    if (t.cmp.destinoModo === "lista") {
      return t.cmp.destinoTids.map((id) => estado.terminais.get(id)).filter(Boolean); // vazia se todas fecharam: esta aba não entra no lugar delas
    }
    return [t];
  }

  /** O envio em curso de um texto: quem já recebeu e a chave de cada aba. Vale enquanto o texto não muda. */
  function envioDe(c, texto) {
    if (c.envio?.texto !== texto) c.envio = { texto, recebidas: new Set(), chaves: new Map(), antes: c.envio?.antes || { modo: c.destinoModo, tids: c.destinoTids } };
    return c.envio;
  }

  const semCursor = (texto) => texto.replace(/\{\{cursor\}\}/g, "");

  /** A caixa foi esvaziada ou reescrita com um envio pela metade: as abas que faltavam não ficam armadas para a próxima
   *  mensagem. Com o servidor ainda respondendo, quem resolve é concluirEnvio, que já sabe quem faltou. */
  function largarParcial(t) {
    const c = t.cmp;
    if (!c?.envio || c.enviandoAgora) return;
    c.envio = null;
    c.destinoModo = "aba";
    c.destinoTids = [];
    pintarDestino(t);
  }

  /** O texto da caixa foi trocado pelo app (histórico, texto sugerido). */
  function conferirParcial(t) {
    if (t.cmp.envio && semCursor(t.cmp.texto.value) !== t.cmp.envio.texto) largarParcial(t);
  }

  async function enviar(t, { agora }) {
    const c = t.cmp;
    if (!c.texto.value.trim()) return;
    const texto = semCursor(c.texto.value);
    if (c.enviandoAgora) return; // Enter repetido enquanto o servidor responde: não duplica
    const todos = alvos(t);
    if (!todos.length) { // só restavam abas que já fecharam
      c.destinoModo = "aba";
      c.destinoTids = [];
      pintarDestino(t);
      toast(tx("cmpDestinoFechou"), "aviso");
      return;
    }
    await mandarPara(t, c, envioDe(c, texto), todos, agora);
  }

  async function mandarPara(t, c, envio, todos, agora) {
    if (c.enviandoAgora) return;
    c.enviandoAgora = true;
    let naFila = 0;
    try {
      for (const d of todos) {
        const tid = d.info.tid;
        if (envio.recebidas.has(tid)) continue; // repetir vai só para quem ainda não recebeu
        if (!envio.chaves.has(tid)) envio.chaves.set(tid, novaChave());
        let r = null;
        try {
          r = await enviarPara(d, envio.texto, { agora, chave: envio.chaves.get(tid), jaRecebeu: () => envio.recebidas.has(tid),
            aoForcar: () => { envio.recebidas.add(tid); concluirEnvio(t, c, envio); } });
        }
        catch (e) { toast(e.message, "erro"); }
        if (r) envio.recebidas.add(tid);
        if (r === "fila") naFila++;
      }
    } finally { c.enviandoAgora = false; }
    envio.todos = todos.map((d) => d.info.tid);
    concluirEnvio(t, c, envio, { naFila });
  }

  const nomesDasAbas = (tids) => tids.map((tid) => { const o = estado.terminais.get(tid); return o ? o.info.titulo_sessao || o.info.titulo : "?"; }).join(", ");

  // getRandomValues, e não randomUUID: o WebKit do Mac só dá o segundo a páginas https
  const novaChave = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");

  /** Depois de um envio: se todos receberam, a caixa esvazia; se falta alguém, o texto fica e o destino passa a ser só quem falta.
   *  A caixa só é mexida se ainda tem o texto enviado: o que a pessoa escreveu enquanto o servidor respondia fica, e não herda
   *  as abas que faltavam. Nesse caso o texto que faltou entregar se repete pelo aviso. */
  function concluirEnvio(t, c, envio, { naFila = 0 } = {}) {
    if (t.cmp !== c || c.enviandoAgora) return;
    const daCaixa = c.envio === envio, outroTexto = !daCaixa || semCursor(c.texto.value) !== envio.texto;
    if (!envio.recebidas.size) { if (outroTexto) guardarHistorico(envio.texto); return; } // nada saiu: fica tudo como estava
    const faltam = envio.todos.filter((tid) => !envio.recebidas.has(tid));
    guardarHistorico(envio.texto);
    if (faltam.length && outroTexto) {
      if (daCaixa) largarParcial(t);
      toast(txp("cmpEnviadoFalta", faltam.length, { abas: nomesDasAbas(faltam) }), "aviso", { duracao: 15000, inteiro: true, sub: tx("cmpEnviadoFaltaOutroSub"), acao: {
        rotulo: tx("cmpRepetirFaltam"), fn: () => {
          const vivas = faltam.map((tid) => estado.terminais.get(tid)).filter(Boolean);
          if (vivas.length) mandarPara(t, c, envio, vivas, false);
          else toast(tx("cmpFaltamFecharam"), "aviso");
        } } });
      return;
    }
    if (faltam.length) {
      c.destinoModo = "lista";
      c.destinoTids = faltam;
      pintarDestino(t);
      pintarEnviar(t);
      toast(txp("cmpEnviadoFalta", faltam.length, { abas: nomesDasAbas(faltam) }), "aviso", { duracao: 8000, inteiro: true, sub: tx("cmpEnviadoFaltaSub") });
      return;
    }
    const n = envio.recebidas.size, antes = envio.antes;
    if (!daCaixa) { // repetido pelo aviso: a caixa e o destino já são de outra mensagem
      toast(txp("cmpEnviadoVarias", n), "ok", { duracao: 3000 });
      return;
    }
    c.envio = null;
    if (!outroTexto) {
      c.texto.value = "";
      c.hist = -1;
      c.rascunho = "";
      autoAltura(t);
      fecharPop(t);
    }
    pintarEnviar(t);
    if (n > 1) {
      // o destino múltiplo vale para um envio: armado, a próxima resposta ("sim, pode apagar") iria a todas
      c.destinoModo = "aba";
      c.destinoTids = [];
      pintarDestino(t);
      toast(txp("cmpEnviadoVarias", n), "ok", { duracao: 5000, inteiro: true, sub: tx("cmpDestinoVoltou"), acao: { rotulo: tx("cmpDestinoManter"), fn: () => {
        if (t.cmp !== c) return;
        c.destinoModo = antes.modo;
        c.destinoTids = antes.tids;
        pintarDestino(t);
        c.texto.focus();
      } } });
    }
    else if (naFila) toast(tx("cmpNaFila"), "info", { duracao: 2200 });
  }

  /** Por que a fila espera, em palavras: o servidor manda o motivo de cada mensagem. */
  function motivoDaFila(t, m) {
    if (m.situacao === "enviando") return tx("filaEnviando");
    if (m.motivo === "limite") return tx("filaMotivo_limite", { hora: horaDaVolta(t.info.limite_volta_em) });
    return tx(m.motivo ? `filaMotivo_${m.motivo}` : "distVaiJa"); // sem motivo, nada a segura
  }

  async function acaoDaFila(t, metodo, sufixo, corpo) {
    try { return await api(metodo, `/api/terminais/${encodeURIComponent(t.info.tid)}/fila${sufixo}`, corpo); }
    catch (e) { toast(e.message, e.status === 409 ? "aviso" : "erro"); return null; }
    finally { sincronizarTerminais().catch(() => {}); }
  }

  /** O resumo da aba só traz o começo do texto. null: já não está na fila. */
  const textoInteiro = async (t, m) => ((await acaoDaFila(t, "GET", "")) || []).find((y) => y.id === m.id)?.texto ?? null;

  /** "Tirar" da fila: sai de vez, com um aviso que desfaz. Desfeita, volta a mesma mensagem, no lugar em que estava. */
  const DESFAZER_MS = 60000; // depois disto Ctrl+Z não traz de volta uma mensagem que sairia sozinha para o agente
  let desfazerUltima = null; // Ctrl+Z no painel da fila
  async function tirarDaFila(t, m, ev) {
    const teclado = ev.detail === 0, torre = ev.currentTarget.closest("#torre-sala, #torre-vista");
    // Só pelo teclado o foco vai para o Desfazer. Até ele aparecer, o painel que fecha não leva o foco ao terminal: se está noutro
    // lugar, é porque a pessoa foi para lá
    const painel = teclado && popFila?.no.contains(ev.currentTarget) ? popFila : null;
    if (painel) painel.tirando++;
    try { await tirar(t, m, teclado, torre, painel); } finally { if (painel) painel.tirando--; }
  }
  async function tirar(t, m, teclado, torre, painel) {
    if (!await acaoDaFila(t, "DELETE", `/${m.id}`)) {
      if (painel && !popFila && document.activeElement === document.body) { semTeclaQueSobrou(); t.term.focus(); }
      return;
    }
    const noAviso = () => document.activeElement === document.body || !!document.activeElement?.closest("#toasts");
    const focoDeVolta = () => {
      if (popFila) popFila.no.focus({ preventScroll: true });
      else if (torre?.offsetWidth) (torre.matches("[tabindex]") ? torre : torre.querySelector(".cmp-fila-ac, button"))?.focus({ preventScroll: true });
      else if (Chat.ligado(t)) t.cmp?.texto.focus();
      else { semTeclaQueSobrou(); (t.passe.querySelector(".ps-fila") || t.term).focus(); }
    };
    const voltar = async () => {
      await api("POST", `/api/terminais/${encodeURIComponent(t.info.tid)}/fila/${m.id}/voltar`);
      await sincronizarTerminais().catch(() => {});
      if (noAviso()) focoDeVolta();
    };
    const p = t.info.hub_id == null ? null : pilhaDoHub(t.info.hub_id);
    const entrada = p && registrarDesfazer(t.info.hub_id, { rotulo: tx("filaDesfazerRotulo"), desfazer: voltar });
    desfazerUltima = () => (entrada ? desfazerAcao(entrada) : voltar().catch((e) => toast(e.message, "erro")));
    const texto = m.texto.replace(/\s+/g, " ").trim();
    const aviso = toast(tx("filaTirada"), "info", { duracao: 10000, inteiro: true, previa: true, sub: texto.length > 200 ? `${texto.slice(0, 200)}…` : texto,
      acao: entrada ? acaoDesfazer(entrada) : { rotulo: tx("desfazer"), icone: "undo", fn: voltar } });
    if (entrada) setTimeout(() => {
      const i = p.desfazer.indexOf(entrada), dentro = aviso.contains(document.activeElement);
      if (i >= 0) p.desfazer.splice(i, 1);
      dispensarToastsDe(entrada);
      if (dentro) focoDeVolta();
    }, DESFAZER_MS);
    if (!teclado) return;
    // tirou pelo teclado e a lista se foi: o foco vai para o Desfazer, e Esc volta a quem escreve. Com o painel da fila ainda
    // aberto ele fica lá, onde Ctrl+Z desfaz
    await sincronizarTerminais().catch(() => {});
    const b = aviso.querySelector(".toast-acao");
    if (popFila || !noAviso()) return;
    b.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); aviso._sair(); focoDeVolta(); } });
    semTeclaQueSobrou();
    b.focus({ preventScroll: true });
  }

  // Quem repete ou segura o Enter num botão do painel continua apertando depois que o painel some, e a tecla cairia onde o foco
  // foi parar: no terminal, no Desfazer, na caixa do Chat. Chame ao mudar o foco. O Enter e o Espaço voltam a valer com a tecla
  // solta e meio segundo sem nenhum dos dois, ou assim que a pessoa fizer outra coisa (outra tecla, um clique).
  const SOBRA_MS = 500;
  let sobraAte = 0;
  const semTeclaQueSobrou = () => { sobraAte = performance.now() + SOBRA_MS; };
  for (const tipo of ["keydown", "keyup"]) window.addEventListener(tipo, (ev) => {
    if (!sobraAte || ["Shift", "Control", "Alt", "Meta"].includes(ev.key)) return;
    const solta = tipo === "keyup";
    if ((ev.key === "Enter" || ev.key === " ") && (solta || ev.repeat || performance.now() < sobraAte)) {
      if (!solta) semTeclaQueSobrou();
      ev.preventDefault();
      ev.stopImmediatePropagation();
    } else if (!solta) sobraAte = 0;
  }, true);
  window.addEventListener("pointerdown", () => { sobraAte = 0; }, true);

  /** No painel, repetir a tecla no mesmo botão não pede de novo: nem antes da resposta, nem até a lista se refazer com ela. */
  const umaVez = (fn) => {
    let indo = false;
    return async (ev) => {
      if (!popFila?.no.contains(ev.currentTarget)) return fn(ev);
      if (indo) return;
      indo = true;
      try { await fn(ev); await sincronizarTerminais().catch(() => {}); } finally { indo = false; }
    };
  };

  /** A fila da aba (compositor, cabeçalho e Modo Torre usam a mesma lista). `editar(texto)`: para onde vai o texto ao editar.
   *  `itens`: só estas, quando o resto já está à vista noutro cartão. `doCartao(m)`: num cartão da Torre, o campo dele para
   *  onde vai o texto desta, tanto em Editar como em Tirar (null = não é dali). */
  function linhasDaFila(t, editar, itens = t.info.fila || [], doCartao = null) {
    if (!itens.length) return [];
    const retidas = itens.some((m) => m.situacao === "retida");
    const linhas = itens.map((m, i) => {
      const enviando = m.situacao === "enviando";
      const botao = (rot, fn, classe = "", dica) => el("button", { class: `cmp-fila-ac ${classe}`.trim(), type: "button", disabled: enviando, title: dica, onclick: umaVez(fn) }, rot);
      const para = m.de ? null : doCartao ? doCartao(m) : editar;
      const levar = async () => {
        const fica = ondeEstou();
        const texto = await textoInteiro(t, m); // antes de tirar: depois não há mais de onde ler
        if (texto != null && await acaoDaFila(t, "DELETE", `/${m.id}`)) para(texto, fica);
      };
      return el("div", { class: "cmp-fila-item", "data-situacao": m.situacao },
        el("span", { class: "cmp-fila-n" }, String(i + 1)),
        m.de ? el("span", { class: "cmp-fila-de", title: tx("filaDeBot") }, icone("plug")) : null,
        el("span", { class: "cmp-fila-txt", title: m.texto }, m.texto.replace(/\s+/g, " ") + (m.cortada ? "…" : "")),
        i === 0 || m.situacao !== "espera" ? el("span", { class: "cmp-fila-mot" }, motivoDaFila(t, m)) : null,
        botao(tx("filaEnviarJa"), () => acaoDaFila(t, "POST", `/${m.id}/agora`), "", tx("filaEnviarJaDica")),
        para ? botao(tx("filaEditar"), levar) : null,
        para && doCartao ? botao(tx("filaTirar"), levar, "", tx("twTirarDica")) : botao(tx("filaTirar"), (ev) => tirarDaFila(t, m, ev), "perigo"));
    });
    return [
      el("div", { class: "cmp-fila-cab" }, el("span", {}, tx("cmpFilaCab", { n: itens.length })),
        retidas ? el("button", { class: "cmp-fila-ja", type: "button", onclick: () => acaoDaFila(t, "POST", "/soltar") }, tx("filaSoltar")) : null),
      ...linhas,
    ];
  }

  function pintarFila(t) {
    const c = t.cmp;
    if (!c) return;
    const sig = JSON.stringify([t.info.fila || [], t.info.limite_volta_em, idiomaAtual()]);
    if (sig === c.sigFila) return;
    c.sigFila = sig;
    c.fila.replaceChildren(...linhasDaFila(t, editarNaCaixa(t)));
    c.fila.hidden = !(t.info.fila || []).length;
    aplicarVisivel(t);
    requestAnimationFrame(() => { if (t.cmp === c) autoAltura(t); });
  }

  /** Para onde vai o texto de "Editar": a caixa, que mora no Chat. null = esta aba não tem Chat. */
  function editarNaCaixa(t) {
    if (!Chat.pode(t) && !Chat.ligado(t)) return null;
    return (texto, fica) => {
      const c = t.cmp, foco = fica() || document.activeElement === t.term.textarea; // abrir o Chat cobre o terminal
      if (!Chat.ligado(t)) Chat.alternar(t, true, { foco });
      c.texto.value = c.texto.value.trim() ? `${texto}\n${c.texto.value}` : texto;
      autoAltura(t);
      pintarEnviar(t);
      if (foco) c.texto.focus();
      return foco;
    };
  }

  // ---- a fila com a aba no terminal: "1 na fila" no cabeçalho, e a lista num painel por cima ----------
  // Por cima, e não embaixo do terminal: abrir espaço mudaria a altura dele a cada mensagem que entra e sai.
  let popFila = null; // { no, tid, sig, textos: id → o texto inteiro das longas, tirando: quantos "Tirar" do teclado esperam o servidor }

  function botaoDaFila(t) {
    const n = (t.info.fila || []).length;
    if (!n || Chat.ligado(t)) return null; // no Chat a lista já está em cima da caixa
    const rot = txp("filaN", n);
    return el("button", { class: "btn btn-sm ps-fila", type: "button", title: tx("filaVerDica"), "aria-haspopup": "dialog", "aria-expanded": popFila?.tid === t.info.tid ? "true" : "false", "aria-label": `${rot}. ${tx("filaVerDica")}`,
      onclick: () => { if (popFila?.tid === t.info.tid) fecharPopFila(); else abrirPopFila(t); } }, icone("inbox"), el("span", { class: "ps-fila-n" }, String(n)), el("span", { class: "ps-fila-rot" }, tx("filaNaFila")));
  }

  function abrirPopFila(t) {
    fecharMenuContexto(false);
    fecharPopTunel(false);
    fecharPopFila(false);
    const no = el("div", { class: "tun-pop fila-pop", role: "dialog", "aria-modal": "false", "aria-labelledby": "fila-pop-titulo", tabindex: "-1" });
    no.addEventListener("keydown", (ev) => {
      if ((ev.ctrlKey || ev.metaKey) && !ev.shiftKey && !ev.altKey && ev.key.toLowerCase() === "z" && desfazerUltima) { ev.preventDefault(); ev.stopPropagation(); desfazerUltima(); }
      else teclasDoPop(ev, fecharPopFila);
    });
    document.body.append(no);
    popFila = { no, tid: t.info.tid, sig: "", textos: new Map(), tirando: 0 };
    t.passe.querySelector(".ps-fila")?.setAttribute("aria-expanded", "true");
    obsPopFila.observe(no);
    pintarPopFila(t);
    no.focus({ preventScroll: true });
  }

  function pintarPopFila(t) {
    if (popFila?.tid !== t.info.tid) return;
    const itens = t.info.fila || [];
    // esvaziou sozinha: o foco só volta ao terminal se estava aqui (ou em lugar nenhum), nunca de onde a pessoa escreve
    if (!itens.length || Chat.ligado(t)) { const a = document.activeElement; fecharPopFila(a === document.body || popFila.no.contains(a)); return; }
    const sig = JSON.stringify([itens, t.info.limite_volta_em, idiomaAtual()]), no = popFila.no;
    if (sig === popFila.sig) return;
    popFila.sig = sig;
    const dentro = no.contains(document.activeElement);
    const editar = editarNaCaixa(t);
    const [cab, ...linhas] = linhasDaFila(t, editar && ((texto, fica) => { fecharPopFila(false); if (editar(texto, fica)) semTeclaQueSobrou(); }));
    cab.firstChild.replaceWith(el("h2", { id: "fila-pop-titulo" }, tx("filaPopTitulo"), el("span", { class: "contador" }, String(itens.length))));
    cab.append(el("button", { class: "btn-icone btn-icone-sm", type: "button", "aria-label": tx("fechar2"), title: tx("fechar2"), onclick: () => fecharPopFila() }, icone("x")));
    no.replaceChildren(cab, el("div", { class: "fila-pop-lista" }, ...linhas));
    porInteiro(itens);
    encaixarFila();
    buscarInteiros(t, itens);
    if (dentro && !no.contains(document.activeElement)) no.focus({ preventScroll: true });
  }

  /** No painel o texto é inteiro, com as quebras de linha. O das longas vem à parte: o resumo da aba só traz o começo. */
  function porInteiro(itens) {
    const nos = popFila.no.querySelectorAll(".cmp-fila-txt");
    itens.forEach((m, i) => {
      const inteiro = m.cortada ? popFila.textos.get(m.id) : m.texto;
      nos[i].title = "";
      if (inteiro != null) nos[i].textContent = inteiro;
    });
  }
  async function buscarInteiros(t, itens) {
    const p = popFila;
    if (!itens.some((m) => m.cortada && !p.textos.get(m.id)?.startsWith(m.texto))) return;
    const todas = await acaoSemAviso(t);
    if (popFila !== p || !todas) return;
    for (const m of todas) p.textos.set(m.id, m.texto);
    const agora = t.info.fila || [];
    if (p.no.querySelectorAll(".cmp-fila-txt").length === agora.length) porInteiro(agora);
    encaixarFila();
  }
  const acaoSemAviso = (t) => api("GET", `/api/terminais/${encodeURIComponent(t.info.tid)}/fila`).catch(() => null);

  function fecharPopFila(foco = true) {
    const p = popFila;
    if (!p) return;
    popFila = null;
    obsPopFila.unobserve(p.no);
    p.no.remove();
    const t = estado.terminais.get(p.tid);
    t?.passe.querySelector(".ps-fila")?.setAttribute("aria-expanded", "false");
    if (!foco || !t) return;
    const b = (t.info.fila || []).length && !Chat.ligado(t) && t.passe.querySelector(".ps-fila");
    if (b) b.focus({ preventScroll: true });
    else if (!Chat.ligado(t) && !p.tirando) { semTeclaQueSobrou(); focarTerminalDe(t); } // saiu a última: o botão vai sumir com ela
  }
  document.addEventListener("pointerdown", (ev) => { if (popFila && !ev.target.closest?.(".fila-pop, .ps-fila, .menu, dialog")) fecharPopFila(false); }, true);
  /** O painel fica junto do botão. `passe`: só se for deste cabeçalho, que acabou de mudar de largura. */
  function encaixarFila(passe) {
    const t = popFila && estado.terminais.get(popFila.tid);
    if (t && (!passe || passe === t.passe)) encaixarPop(popFila.no, t.passe.querySelector(".ps-fila") || t.passe);
  }
  const obsPopFila = new ResizeObserver(() => encaixarFila()); // a largura dele acompanha a da janela, um passo depois do "resize"
  window.addEventListener("resize", () => encaixarFila());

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
    conferirParcial(t);
    autoAltura(t);
    pintarEnviar(t);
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
      if (ev.isComposing) return; // Esc cancela o acento ou o ideograma que está sendo composto
      if (!c.pop.hidden) { ev.preventDefault(); fecharPop(t); return; }
      ev.preventDefault();
      Chat.esc(t); // o terminal está coberto: o foco não pode ir para lá
      return;
    }
    // Tab: próximo campo {{...}} de um snippet
    if (ev.key === "Tab" && !ev.shiftKey && !ev.ctrlKey && selecionarCampo(t, ta.selectionEnd)) { ev.preventDefault(); return; }
    if (ev.key === " " && ev.ctrlKey) { ev.preventDefault(); abrirSnippets(t); return; }
    const enviarTecla = prefs.envio === "enter"
      ? ev.key === "Enter" && !ev.shiftKey && !ev.ctrlKey && !ev.altKey
      : ev.key === "Enter" && CO_MAC.comando(ev);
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
    pintarEnviar(t);
    return a + sep.length;
  }

  // ---- popover (arquivos, snippets, destino, opções) ----------------------------------------------
  function abrirPop(t, tipo, itens, { cab = null, rodape = null } = {}) {
    const c = t.cmp;
    c.popTipo = tipo;
    c.pop.setAttribute("role", tipo === "destino" ? "dialog" : "listbox");
    if (tipo === "destino") c.pop.setAttribute("aria-label", tx("cmpDestinoTitulo")); else c.pop.removeAttribute("aria-label");
    c.itens = tipo === "destino" ? [] : itens.filter((x) => x.escolher); // no destino o foco entra na lista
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
      rot = tx("cmpDestinoOGrupo", { n: g ? membrosVivos(g).length : 1 });
    } else if (c.destinoModo === "lista") rot = txp("cmpDestinoLista", c.destinoTids.length);
    else rot = tx("cmpDestinoEstaAba");
    const quantas = c.destinoModo === "aba" ? null : alvos(t).length; // no estreito o texto sai e fica o número
    c.destino.replaceChildren(icone("tunel"), el("span", {}, tx("cmpDestinoPara", { destino: rot })), ...(quantas ? [el("b", { class: "cmp-destino-n", "aria-hidden": "true" }, String(quantas))] : []), icone("chevron-down", "ic cmp-seta"));
    c.destino.classList.toggle("multi", c.destinoModo !== "aba");
    c.destino.title = `${tx("cmpDestinoTitulo")}\n${tx("cmpDestinoPara", { destino: rot })}`;
    c.destino.setAttribute("aria-label", c.destino.title.replace("\n", ". "));
  }

  /** Setas andam por tudo (Home e End, às pontas), Espaço e Enter marcam, Tab vai da lista ao botão de usar e volta. */
  function teclasDoDestino(t, ev) {
    const lista = [...t.cmp.pop.querySelectorAll(".cmp-pop-lista [role=button], .cmp-pop-lista input")], usar = t.cmp.pop.querySelector(".cmp-pop-rodape button");
    const todos = [...lista, usar], i = todos.indexOf(document.activeElement);
    const ir = { ArrowDown: todos[(i + 1) % todos.length], ArrowUp: todos.at(i > 0 ? i - 1 : -1), Home: lista[0], End: lista.at(-1),
      Tab: document.activeElement === usar ? lista.find((x) => x.checked) || lista[0] : usar }[ev.key];
    if (ir) { ev.preventDefault(); ir.focus(); } else if (ev.key === "Enter" && ev.target.type === "checkbox") { ev.preventDefault(); ev.target.click(); }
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
    for (const { no, escolher: usar } of itens) {
      no.setAttribute("role", "button");
      no.tabIndex = 0;
      no.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); usar(); } });
    }
    const marcadas = new Set(c.destinoModo === "lista" ? c.destinoTids : [t.info.tid]);
    const caixas = [];
    // as do mesmo Projeto primeiro, e o Projeto escrito em todas: o título sozinho não diz de onde a aba é
    const abas = [...estado.terminais.values()].filter((o) => o.info.vivo);
    for (const o of [...abas.filter((o) => o.info.hub_id === t.info.hub_id), ...abas.filter((o) => o.info.hub_id !== t.info.hub_id)]) {
      const cb = el("input", { type: "checkbox", value: o.info.tid });
      cb.checked = marcadas.has(o.info.tid);
      caixas.push(cb);
      const nome = o.info.titulo_sessao || o.info.titulo, projeto = o.info.hub_nome || "", quem = o.info.modo === "shell" ? tx("cmpTerminal") : nomeAgente(o);
      const no = el("label", { class: "cmp-item cmp-item-cb cmp-item-aba", title: [nome, projeto, quem].filter(Boolean).join("\n") }, cb,
        el("span", { class: "cmp-item-rot" }, nome, o === t ? el("span", { class: "cmp-item-eu" }, tx("distEstaAba")) : null),
        el("span", { class: "cmp-item-proj" }, el("span", { class: "pt-cor", "aria-hidden": "true" }), el("span", { class: "cmp-item-hub" }, projeto)),
        el("span", { class: "cmp-item-sub" }, quem));
      pintarCorProjeto(no, corDaAba(o));
      itens.push({ no, escolher: null });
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
    (c.destinoModo === "lista" && caixas.find((x) => x.checked) || itens[c.destinoModo === "grupo" && nGrupo > 1 ? 1 : 0].no).focus();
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
    if (t?.cmp) { clearTimeout(t.cmp.timerArq); clearTimeout(t.cmp.timerModo); t.cmp = null; }
  }

  return { carregar, montar, aplicarVisivel, focar, visivel, aoAtualizar, receberAnexo, aoFechar, salvar, tecla, livre, comando, preencher,
    dialogoAberto, linhasDaFila, motivoDaFila, botaoDaFila, encaixarFila, textoInteiro, fecharFila: (fica) => { if (popFila && popFila.tid !== fica) fecharPopFila(false); }, novaChave, pintar: pintarDica, retraduzir: (t) => { if (t.cmp) { delete t.cmp.bEnviar.dataset.parar; pintarDestino(t); pintarDica(t); } }, alternarChat: (t, forcar) => Chat.alternar(t, forcar),
    get prefs() { return prefs; }, get carregado() { return carregado; } };
})();

Compositor.carregar();
