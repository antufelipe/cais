"use strict";

// =========================================================================
// token (vem na URL de abertura ou, no navegador, na página que o código de uso único abre; guardado só nesta janela)
// =========================================================================
/**
 * Janela destacada (snap-out): a mesma página aberta com ?janela=<id>&grupo=<gid> (ou &aba=<tid>) mostra
 * só a grade daquele grupo (ou só aquela aba), sem a lateral. Lido antes do token, que reescreve a URL.
 */
const MODO_JANELA = (() => {
  const p = new URL(location.href).searchParams;
  const id = p.get("janela");
  if (!id) return null;
  const g = Number(p.get("grupo"));
  return { id, grupo: Number.isInteger(g) && g > 0 ? g : null, aba: p.get("aba") || null };
})();
if (MODO_JANELA) {
  document.documentElement.dataset.janela = "1";
  // o mesmo nome do window.open da principal: uma principal recarregada (modo navegador) reencontra esta janela
  // com window.open("", nome) em vez de abrir outra para o mesmo grupo
  try { window.name = `cais-${MODO_JANELA.id}`; } catch {}
}

const TOKEN = (() => {
  const url = new URL(location.href);
  const meta = document.querySelector('meta[name="co-chave"]');
  const t = url.searchParams.get("token") || meta?.content;
  meta?.remove();
  try {
    if (t) {
      sessionStorage.setItem("co-token", t);
      url.searchParams.delete("token");
      url.searchParams.delete("entrada");
      // só o token sai da barra de endereço: ?janela=…&grupo=… continuam na URL. Um F5 na janela destacada
      // dispara o pagehide (beacon "fechada"), mas o servidor espera uma carência e a página recarregada se
      // apresenta (POST /api/janelas/<id>/presente): ela volta com o mesmo grupo (o token fica no sessionStorage).
      history.replaceState(null, "", url.pathname + url.search);
      return t;
    }
    return sessionStorage.getItem("co-token") || "";
  } catch {
    return t || "";
  }
})();

const NOME_PRODUTO = "Cais";

// =========================================================================
// idioma (static/i18n/: index.js + um arquivo por idioma; pt-BR é a fonte de verdade)
//   tx/txp e não "t": "t" já é nome de variável local em muitas funções deste arquivo.
// =========================================================================
const I18N = window.CO_I18N;
const tx = (chave, vars) => I18N.t(chave, vars);
const txp = (chave, n, vars) => I18N.tp(chave, n, vars);
const idiomaAtual = () => I18N.idioma;
/** Cabeçalhos de toda chamada à API: token + idioma (o servidor devolve mensagens no idioma pedido). */
const cabecalhosApi = (extra = {}) => ({ "X-CO-Token": TOKEN, "X-CO-Lang": idiomaAtual(), ...extra });

// =========================================================================
// utilitários
// =========================================================================
const $ = (sel, raiz = document) => raiz.querySelector(sel);
const $$ = (sel, raiz = document) => Array.from(raiz.querySelectorAll(sel));

const CONTROLE = 'a[href], button, input, select, textarea, summary, [contenteditable], [tabindex="0"]';
/** Para devolver o foco depois de uma resposta do servidor: chame no clique, antes de esperar. A função devolvida diz se a pessoa
 *  continua ali: no mesmo controle, em lugar nenhum ou numa área sem controle. Foi para outro campo: o foco é dela. */
function ondeEstou() {
  const de = document.activeElement, area = de?.closest("#torre-sala, #torre-vista");
  const fica = () => {
    const no = document.activeElement;
    return !no || no === document.body || no === de || (!no.matches(CONTROLE) && (!area || area.contains(no)));
  };
  return Object.assign(fica, { area });
}
const el = (tag, attrs = {}, ...filhos) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on") && typeof v === "function") n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const f of filhos.flat()) if (f !== null && f !== undefined && f !== false) n.append(f);
  return n;
};

const SVG = "http://www.w3.org/2000/svg";
function icone(nome, classe = "ic") {
  const s = document.createElementNS(SVG, "svg");
  s.setAttribute("class", classe);
  s.setAttribute("aria-hidden", "true");
  const u = document.createElementNS(SVG, "use");
  u.setAttribute("href", `#i-${nome}`);
  s.append(u);
  return s;
}

// A janela nativa roda em modo privado e muda de porta a cada início: o localStorage some ao reabrir o app.
// Estas chaves da janela principal (Projeto selecionado, Bordo) têm um espelho no servidor
// (PUT /api/preferencias/estado-ui), que a partida devolve ao localStorage (semearEstadoUi).
const CHAVES_ESPELHO_UI = new Set(["co-hub", "co-bordo", "co-bordo-vista", "co-bordo-largura", "co-bordo-recolhidas", "co-bordo-arquivos"]);
const armazenamento = {
  ler(chave) { try { return localStorage.getItem(chave); } catch { return null; } },
  gravar(chave, valor) {
    try { localStorage.setItem(chave, valor); } catch {}
    if (CHAVES_ESPELHO_UI.has(chave)) espelhoUi.anotar(chave, String(valor));
  },
  apagar(chave) {
    try { localStorage.removeItem(chave); } catch {}
    if (CHAVES_ESPELHO_UI.has(chave)) espelhoUi.anotar(chave, null);
  },
};
/** Espelho do estado da interface no servidor: gravado na hora (coalescido), não ao sair — crash também volta. */
const espelhoUi = {
  pend: {},
  timer: 0,
  anotar(chave, valor) {
    this.pend[chave] = valor;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.enviar(), 400);
  },
  enviar() {
    const valores = this.pend;
    this.pend = {};
    if (Object.keys(valores).length) api("PUT", "/api/preferencias/estado-ui", { valores }).catch(() => {});
  },
};

// "Saiu no meio do turno" (tid -> saida.em): no localStorage, que a janela principal e as destacadas dividem
// (mesma origem) e que sobrevive ao reload. Sem storage: só esta janela. ("Dispensar" e "visto" moram no
// servidor: POST /api/terminais/{tid}/dispensado|visto; a chave antiga do localStorage é apagada na partida.)
const CHAVE_DISPENSADOS_ANTIGA = "cais-dispensados";
const CHAVE_SAIU_NO_TURNO = "cais-saiu-no-turno";
/** O mapa gravado; storage bloqueado ou conteúdo inválido devolve `atual` (o que esta janela já sabe). */
function lerMapaLocal(chave, atual = new Map()) {
  let bruto;
  try { bruto = localStorage.getItem(chave); } catch { return atual; }
  try {
    const o = JSON.parse(bruto || "{}");
    if (!o || typeof o !== "object" || Array.isArray(o)) return atual;
    return new Map(Object.entries(o).filter(([, v]) => typeof v === "string"));
  } catch { return atual; }
}
function gravarMapaLocal(chave, mapa) {
  if (mapa.size) armazenamento.gravar(chave, JSON.stringify(Object.fromEntries(mapa)));
  else armazenamento.apagar(chave);
}

/** Mensagem legível de um corpo de erro do FastAPI (texto, objeto {detail,…} ou lista de validação 422). */
function mensagemErro(dado, status) {
  const d = dado?.detail;
  if (typeof d === "string" && d) return d;
  if (d && typeof d === "object" && !Array.isArray(d) && typeof d.detail === "string") return d.detail;
  if (Array.isArray(d) && d.length) {
    return d.map((x) => {
      const campo = Array.isArray(x?.loc) ? x.loc.filter((p) => p !== "body").join(".") : "";
      return (campo ? `${campo}: ` : "") + (x?.msg || tx("valorInvalido"));
    }).join("; ");
  }
  return tx("erro", { status });
}

async function api(metodo, caminho, corpo) {
  // servidor fora: escrita nem sai (o botão já vem desabilitado; aqui é a rede de segurança do teclado)
  if (conexao.fora && metodo !== "GET") {
    conexao.verificar();
    const e = new Error(tx("appPerdeuConexaoInternaAcao"));
    e.status = 0;
    e.desconectado = true;
    throw e;
  }
  let r;
  try {
    r = await fetch(caminho, {
      method: metodo,
      headers: cabecalhosApi({ "Content-Type": "application/json" }),
      body: corpo ? JSON.stringify(corpo) : undefined,
    });
  } catch (falha) {
    // fetch só rejeita em falha de rede (servidor fora do ar): 4xx/5xx chegam como resposta
    conexao.caiu();
    const e = new Error(tx("appPerdeuConexaoInternaReconectando"));
    e.status = 0;
    e.desconectado = true;
    throw e;
  }
  conexao.respondeu();
  const dado = await r.json().catch(() => ({}));
  if (!r.ok) {
    const e = new Error(mensagemErro(dado, r.status));
    e.status = r.status;
    // corpo inteiro (ex.: 409 com hub_existente), no formato plano ou dentro de detail
    e.dados = dado?.detail && typeof dado.detail === "object" && !Array.isArray(dado.detail) ? { ...dado, ...dado.detail } : dado;
    e.rotaAusente = r.status === 405 || (r.status === 404 && dado?.detail === "Not Found");
    throw e;
  }
  return dado;
}

// =========================================================================
// conexão com o servidor: banner "desconectado" + recuperação automática via /api/saude
//   Enquanto está fora, as ações de escrita ficam desabilitadas (com dica). Ao voltar, confere em
//   /api/terminais o que sobreviveu: se o servidor reiniciou, os terminais morreram — e o aviso diz isso.
// =========================================================================
const conexao = {
  fora: false,
  inicio: null,        // saude.inicio: se mudar, o servidor reiniciou (abas morreram; "anteriores" volta a valer)
  timer: null,
  tentativa: 0,
  verificando: false,
  proximaEm: 0,

  caiu() {
    if (this.fora) return;
    this.fora = true;
    this.tentativa = 0;
    $("#banner-conexao").hidden = false;
    fecharMenuContexto(false);
    pintarOffline();
    this.agendar();
  },
  respondeu() {
    if (this.fora) this.voltou();
  },
  agendar() {
    clearTimeout(this.timer);
    const espera = Math.min(10000, 1000 * 2 ** this.tentativa);
    this.tentativa++;
    this.proximaEm = Date.now() + espera;
    this.pintar();
    this.timer = setTimeout(() => this.verificar(), espera);
  },
  pintar() {
    if (!this.fora) return;
    const s = Math.max(0, Math.ceil((this.proximaEm - Date.now()) / 1000));
    // honesto: não dá para saber daqui se os terminais sobreviveram — isso só se confere ao voltar
    const texto = this.verificando
      ? tx("verificandoServidor")
      : tx("novaTentativaSAcoesDependem", { s });
    const sub = $("#conexao-sub");
    sub.textContent = texto;
    sub.title = tx("seServidorTiverReiniciadoTerminais", { texto });
    clearTimeout(this.timerPintar);
    if (!this.verificando && s > 0) this.timerPintar = setTimeout(() => this.pintar(), 1000);
  },
  /** Qualquer resposta HTTP (até 404 de um backend sem /api/saude) conta como "no ar". */
  async verificar() {
    if (this.verificando) return;
    this.verificando = true;
    this.pintar();
    let r = null;
    try {
      r = await fetch("/api/saude", { headers: cabecalhosApi(), cache: "no-store" });
    } catch {}
    this.verificando = false;
    if (!r) { if (this.fora) this.agendar(); else this.caiu(); return; }
    const d = r.ok ? await r.json().catch(() => ({})) : {};
    if (this.fora) this.voltou(d.inicio || null);
    else if (d.inicio) this.inicio = this.inicio || d.inicio;
  },
  voltou(inicio) {
    if (!this.fora) return;
    this.fora = false;
    this.tentativa = 0;
    clearTimeout(this.timer);
    clearTimeout(this.timerPintar);
    $("#banner-conexao").hidden = true;
    pintarOffline();
    // o aviso só sai depois de conferir o que sobreviveu (terminais) — nada de prometer antes
    const vivosAntes = [...estado.terminais.values()].filter((t) => t.info.vivo).map((t) => t.info.tid);
    recuperarConexao(inicio, vivosAntes).catch(() => toast(tx("conexaoServidorRestabelecida"), "ok", { duracao: 2600 }));
  },
};

async function recuperarConexao(inicio, vivosAntes = []) {
  if (!inicio) {
    const s = await api("GET", "/api/saude").catch(() => null);
    inicio = s?.inicio || null;
  }
  const reiniciou = !!(inicio && conexao.inicio && inicio !== conexao.inicio);
  if (inicio) conexao.inicio = inicio;
  await carregarHubs().catch(() => {});
  await sincronizarTerminais(); // abas que o servidor não conhece mais ficam "encerradas"
  for (const t of estado.terminais.values()) if (t.info.vivo) { t.tentativas = 0; conectar(t); }
  const mortos = vivosAntes.filter((tid) => !estado.terminais.get(tid)?.info.vivo);
  if (mortos.length) {
    toast(tx("conexaoServidorRestabelecidaMas", { plural: txp("terminaisAbertosForamEncerrados", mortos.length) })
      + tx("conversasContinuamHistoricoRetomar", { v: reiniciou ? tx("servidorReiniciou") : "" }), "aviso", { duracao: 10000 });
  } else {
    toast(tx("conexaoServidorRestabelecida2", { v: vivosAntes.length ? tx("terminaisContinuamAbertos") : "" }), "ok", { duracao: 3000 });
  }
  if (estado.hubAtual && estado.abaAtiva === "painel") carregarSessoes();
  carregarClis().catch(() => {});
  if (reiniciou) retomarOuOferecer({ reiniciou: true });
}

/** Ações de escrita (botões marcados) desabilitadas com dica enquanto o servidor está fora. */
const SELETOR_ESCRITA = [
  "[data-acao]", ".escrita", "#btn-novo-hub", "#btn-primeiro-hub", "#btn-vazio-novo-hub", "#btn-novo-grupo",
  "#btn-salvar-hub", "#btn-salvar-grupo", "#btn-continuar", "#reabrir-ok", "#sel-mover", "#sel-novo-grupo", "#sel-arquivar",
  "#lt-retomar", "#lt-bifurcar", "#btn-escolher-pasta",
].join(", ");
const dicaOffline = () => tx("semConexaoInternaDisponivelQuando");

function pintarOffline(raiz = document) {
  const fora = conexao.fora;
  document.documentElement.toggleAttribute("data-offline", fora);
  for (const b of $$(SELETOR_ESCRITA, raiz)) {
    if (fora) {
      // o render pode ter trocado o title no meio da queda: guarda o novo e repõe a dica
      if (!b.dataset.offline || b.getAttribute("title") !== dicaOffline()) b.dataset.tituloOnline = b.getAttribute("title") ?? "";
      b.dataset.offline = "1";
      b.setAttribute("title", dicaOffline());
      b.setAttribute("aria-disabled", "true");
    } else if (b.dataset.offline) {
      delete b.dataset.offline;
      if (b.dataset.tituloOnline) b.setAttribute("title", b.dataset.tituloOnline); else b.removeAttribute("title");
      delete b.dataset.tituloOnline;
      b.removeAttribute("aria-disabled");
    }
  }
}

// clique num botão de escrita com o servidor fora: não faz nada além de explicar (e reverificar já)
document.addEventListener("click", (ev) => {
  if (!conexao.fora) return;
  const b = ev.target.closest?.("[data-offline]");
  if (!b) return;
  ev.preventDefault();
  ev.stopImmediatePropagation();
  toast(tx("semConexaoInternaEssaAcao"), "aviso", { duracao: 2600 });
  conexao.verificar();
}, true);

const normalizar = (s) => (s || "").normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();

// =========================================================================
// tempo
// =========================================================================
/** Formatador Intl preso ao idioma ativo: recria sozinho quando o idioma muda. */
function formatadorIntl(fabrica) {
  let idioma = null, f = null;
  return { format(x) { if (idioma !== idiomaAtual()) { idioma = idiomaAtual(); f = fabrica(idioma); } return f.format(x); } };
}
const fmtAbsoluto = formatadorIntl((l) => new Intl.DateTimeFormat(l, { dateStyle: "full", timeStyle: "medium" }));
const fmtHora = formatadorIntl((l) => new Intl.DateTimeFormat(l, { hour: "2-digit", minute: "2-digit" }));
const fmtData = formatadorIntl((l) => new Intl.DateTimeFormat(l, { day: "2-digit", month: "short", year: "numeric" }));

function dataAbsoluta(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? String(iso) : fmtAbsoluto.format(d);
}

function quando(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(d)) return "—";
  const seg = (Date.now() - d.getTime()) / 1000;
  if (seg < 45) return tx("agora");
  if (seg < 3600) return tx("haMin", { n: Math.max(1, Math.round(seg / 60)) });
  if (seg < 86400) return tx("haH", { n: Math.floor(seg / 3600) });
  const ontem = new Date(); ontem.setDate(ontem.getDate() - 1);
  if (d.toDateString() === ontem.toDateString()) return tx("ontem", { hora: fmtHora.format(d) });
  if (seg < 7 * 86400) return tx("haDias", { n: Math.ceil(seg / 86400) });
  const ano = d.getFullYear() !== new Date().getFullYear() ? ` ${d.getFullYear()}` : "";
  return tx("dataCurta", { dia: d.getDate(), mes: tx("mesesCurtos").split(" ")[d.getMonth()], ano });
}

function elTempo(iso) {
  if (!iso) return el("span", {}, "—");
  return el("time", { datetime: iso, title: dataAbsoluta(iso) }, quando(iso));
}

const fmtDecimal1 = formatadorIntl((l) => new Intl.NumberFormat(l, { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
const fmtInteiro = formatadorIntl((l) => new Intl.NumberFormat(l));

function tamanho(b) {
  if (b == null) return "—";
  if (b < 1024) return `${fmtInteiro.format(b)} B`;
  if (b < 1 << 20) return `${fmtDecimal1.format(b / 1024)} KB`;
  return `${fmtDecimal1.format(b / (1 << 20))} MB`;
}

// =========================================================================
// toasts (empilháveis, com deduplicação)
// =========================================================================
const TOAST_MAX = 4;

function toast(msg, tipo = "info", opcoes = {}) {
  if (tipo === true) tipo = "erro";
  if (tipo === false) tipo = "info";
  const pilha = $("#toasts");
  // { rotulo, fn } — ou várias em opcoes.acoes (ex.: "Abrir" + "Mostrar na pasta"); a primeira é a principal
  const acoes = (opcoes.acoes || (opcoes.acao ? [opcoes.acao] : [])).filter(Boolean);
  const acao = acoes[0] || null;
  const embaixo = acoes.length > 1 || (opcoes.inteiro && acoes.length > 0); // inteiro: a explicação sem corte e o botão embaixo dela
  const duracao = opcoes.duracao ?? (acao ? 8000 : tipo === "erro" ? 7000 : 3200);

  // com ação cada toast carrega o seu próprio "desfazer": não deduplica
  const existente = !acao && $$(".toast", pilha).find((t) => t.dataset.msg === msg && t.dataset.tipo === tipo && !t._acao && !t.classList.contains("saindo"));
  if (existente) {
    const n = Number(existente.dataset.n || 1) + 1;
    existente.dataset.n = String(n);
    $(".toast-n", existente).textContent = `×${n}`;
    existente._agendar();
    return existente;
  }

  // aviso = neutro (triângulo em tinta); precisa = âmbar ("precisa de você", a única lâmpada)
  const icones = { info: "info", ok: "check", erro: "alert", aviso: "alert", precisa: "alert" };
  const botoes = acoes.map((a) => el("button", {
    class: "btn btn-sm toast-acao", type: "button", title: a.atalho ? `${a.rotulo} (${a.atalho})` : a.dica || a.rotulo,
    onclick: () => executar(a),
  }, a.icone ? icone(a.icone) : null, a.rotulo));
  // fixo: não some por tempo e não conta no limite da pilha (toast de N1); semAnuncio: quem anuncia é a região
  // #anuncio-estado (aria-live="off" aqui evita o anúncio duplo pela pilha, que também é polite)
  const t = el("div", {
    class: `toast ${tipo}` + (opcoes.linha ? " linha" : "") + (opcoes.fixo ? " fixo" : "") + (acoes.length > 1 ? " varias-acoes" : "") + (opcoes.inteiro ? " inteiro" : ""),
    role: opcoes.semAnuncio ? undefined : tipo === "erro" ? "alert" : "status", "aria-live": opcoes.semAnuncio ? "off" : undefined,
    "data-msg": msg, "data-tipo": tipo,
  },
    el("span", { class: "toast-ic" }, icone(icones[tipo] || "info")),
    el("div", { class: "toast-msg" }, opcoes.fixo ? el("span", { class: "toast-txt" }, msg) : msg, el("span", { class: "toast-n" }),
      opcoes.sub ? el("span", { class: "toast-sub" }, opcoes.sub) : null,
      embaixo ? el("div", { class: "toast-acoes" }, ...botoes) : null),
    embaixo ? null : botoes[0],
    el("button", { class: "btn-icone", type: "button", "aria-label": tx("dispensar"), onclick: () => { sair(); opcoes.aoDispensar?.(); } }, icone("x")),
  );
  let timer;
  const sair = () => {
    clearTimeout(timer);
    if (t.classList.contains("saindo")) return;
    t.classList.add("saindo");
    t.addEventListener("animationend", () => t.remove(), { once: true });
    setTimeout(() => t.remove(), 400);
  };
  let feito = false;
  const executar = (a = acao) => {
    // ação que não encerra o aviso (ex.: "Mostrar na pasta" depois de "Abrir"): pode repetir
    if (a.manter) {
      try { const r = a.fn(); if (r && typeof r.catch === "function") r.catch((e) => toast(e.message, "erro")); } catch (e) { toast(e.message, "erro"); }
      return;
    }
    if (feito) return;
    feito = true;
    sair();
    try {
      const r = a.fn();
      if (r && typeof r.catch === "function") r.catch((e) => toast(e.message, "erro"));
    } catch (e) {
      toast(e.message, "erro");
    }
  };
  if (acao) t._acao = executar;
  // toast de uma entrada da pilha de desfazer: some quando ela é desfeita por Ctrl+Z
  if (acao?.entrada) t._entrada = acao.entrada;
  t._sair = sair;
  t._agendar = () => { clearTimeout(timer); if (!opcoes.fixo) timer = setTimeout(sair, duracao); };
  t.addEventListener("mouseenter", () => clearTimeout(timer));
  t.addEventListener("mouseleave", () => t._agendar());
  t.addEventListener("focusin", () => clearTimeout(timer)); // quem chegou pelo teclado também tem tempo de ler
  t.addEventListener("focusout", () => t._agendar());
  pilha.append(t);
  const vivos = $$(".toast:not(.saindo):not(.fixo)", pilha);
  if (vivos.length > TOAST_MAX) {
    for (const v of vivos.slice(0, vivos.length - TOAST_MAX)) v.remove();
  }
  t._agendar();
  return t;
}

// a área rolável ganha folga embaixo do tamanho da pilha de toasts: a última linha nunca fica coberta
let toastsH = 0;
let rolagemSemFecharMenuAte = 0; // folga dos toasts encolhendo / relayout da tabela: a rolagem que isso causa não fecha menu
new ResizeObserver(() => {
  const pilha = $("#toasts");
  const h = pilha.querySelector(".toast") ? Math.ceil(pilha.getBoundingClientRect().height) + 12 : 0;
  if (h < toastsH) rolagemSemFecharMenuAte = Date.now() + 400;
  toastsH = h;
  document.documentElement.style.setProperty("--toasts-h", `${h}px`);
}).observe($("#toasts"));

async function copiar(texto, rotulo = tx("copiado"), sub = null) {
  try {
    await navigator.clipboard.writeText(texto);
  } catch {
    const ta = el("textarea", { style: "position:fixed;opacity:0" });
    ta.value = texto;
    document.body.append(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch {}
    ta.remove();
    if (!ok) return toast(texto, "info", { duracao: 8000 });
  }
  toast(rotulo, "ok", { duracao: sub ? 3000 : 1800, sub });
}

/** Toast do ID: "ID da conversa copiado", com o ID curto em mono na segunda linha. */
const copiarId = (sid) => copiar(sid, tx("idConversaCopiado"), String(sid).slice(0, 8) + "…");

// =========================================================================
// tema (escuro padrão; claro; respeita o sistema até o usuário escolher)
// =========================================================================
const TEMAS_TERM = {
  escuro: {
    background: "#0a0c10", foreground: "#e2e7ee", cursor: "#6aa8ff", cursorAccent: "#0a0c10",
    selectionBackground: "#2c3d57", selectionInactiveBackground: "#232c3a",
    black: "#3a434e", red: "#f07171", green: "#4fc58c", yellow: "#e8b64f", blue: "#6ea8fe",
    magenta: "#c792ea", cyan: "#56c2d6", white: "#d0d7de",
    brightBlack: "#5f6b78", brightRed: "#ff8f8f", brightGreen: "#7ee2a8", brightYellow: "#ffd580",
    brightBlue: "#9cc4ff", brightMagenta: "#dcb1ff", brightCyan: "#8be3f0", brightWhite: "#f5f7fa",
  },
  claro: {
    background: "#ffffff", foreground: "#12161c", cursor: "#2058c9", cursorAccent: "#ffffff",
    selectionBackground: "#c9d8f5", selectionInactiveBackground: "#dde5f2",
    black: "#24292f", red: "#cf222e", green: "#116329", yellow: "#7d4e00", blue: "#0969da",
    magenta: "#8250df", cyan: "#1b7c83", white: "#6e7781",
    brightBlack: "#57606a", brightRed: "#a40e26", brightGreen: "#1a7f37", brightYellow: "#633c01",
    brightBlue: "#218bff", brightMagenta: "#a475f9", brightCyan: "#3192aa", brightWhite: "#8c959f",
  },
};

const temaAtual = () => (document.documentElement.dataset.tema === "claro" ? "claro" : "escuro");
/**
 * O Claude desenha pensando em fundo escuro (marcador "●" branco, faixas pretas nos prompts):
 * por padrão o terminal fica escuro em qualquer tema; "Terminal acompanha o tema" é opcional.
 */
const terminalAcompanhaTema = () => armazenamento.ler("co-term-tema") === "acompanha";
const temaTerminalNome = () => (terminalAcompanhaTema() ? temaAtual() : "escuro");
const temaTerminal = () => TEMAS_TERM[temaTerminalNome()];

function aplicarTemaTerminal() {
  const tt = temaTerminal();
  // host e viewport do xterm seguem o tema DO TERMINAL, não o do app
  document.documentElement.style.setProperty("--term-bg", tt.background);
  document.documentElement.dataset.temaTerminal = temaTerminalNome();
  for (const t of estado.terminais.values()) t.term.options.theme = tt;
}

function definirTerminalAcompanha(sim) {
  armazenamento.gravar("co-term-tema", sim ? "acompanha" : "escuro");
  aplicarTemaTerminal();
  toast(sim ? tx("temaClaroTerminalTambemFica") : tx("terminalFicaEscuroQualquerTema"), "ok", { duracao: 2200 });
}

function aplicarTema(tema, salvar) {
  document.documentElement.dataset.tema = tema;
  if (salvar) armazenamento.gravar("co-tema", salvar === "sistema" ? "sistema" : tema);
  aplicarTemaTerminal();
}

function iniciarTema() {
  aplicarTema(temaAtual(), false);
  const mq = window.matchMedia?.("(prefers-color-scheme: light)");
  mq?.addEventListener?.("change", (e) => {
    const salvo = armazenamento.ler("co-tema");
    if (salvo === "sistema") aplicarTema(e.matches ? "claro" : "escuro", false);
  });
}

function itensPreferencias() {
  const salvo = armazenamento.ler("co-tema");
  const sistema = salvo === "sistema";
  const acompanha = terminalAcompanhaTema();
  const doSistema = () => (window.matchMedia?.("(prefers-color-scheme: light)").matches ? "claro" : "escuro");
  return [
    { titulo: tx("aparencia") },
    { rotulo: tx("escuro"), icone: "moon", local: true, marcado: !sistema && salvo !== "claro", acao: () => aplicarTema("escuro", true) },
    { rotulo: tx("claro"), icone: "sun", local: true, marcado: !sistema && salvo === "claro", acao: () => aplicarTema("claro", true) },
    { rotulo: tx("seguirSistema"), icone: "monitor", local: true, marcado: sistema, acao: () => aplicarTema(doSistema(), "sistema") },
    { separador: true },
    { titulo: tx("terminal") },
    {
      rotulo: tx("terminalClaroTemaClaro"), icone: "terminal", interruptor: true, local: true, marcado: acompanha,
      dica: tx("padraoTerminalFicaEscuroQualquer"),
      acao: () => definirTerminalAcompanha(!acompanha),
    },
    {
      rotulo: tx("aceleracaoGpu"), icone: "cpu", interruptor: true, local: true, marcado: webglLigado(),
      dica: tx("aceleracaoGpuDica"), acao: () => definirWebgl(!webglLigado()),
    },
    {
      rotulo: tx("retomarAoAbrir"), icone: "resume", interruptor: true, local: true, marcado: retomada.ligada,
      dica: tx("retomarAoAbrirDica"), acao: () => definirRetomar(!retomada.ligada),
    },
    {
      rotulo: tx("tituloAuto"), icone: "edit", interruptor: true, local: true, marcado: retomada.titulo,
      dica: tx("tituloAutoDica"), acao: () => definirTituloAuto(!retomada.titulo),
    },
    {
      rotulo: tx("copiaConversas"), icone: "copy", interruptor: true, local: true, marcado: retomada.copia,
      dica: tx("copiaConversasDica"), acao: () => definirCopia(!retomada.copia),
    },
    { separador: true },
    { titulo: tx("idiomaTitulo") },
    ...idiomas.disponiveis.map((x) => ({
      rotulo: x.nome, local: true, marcado: x.codigo === idiomaAtual(), lang: x.codigo,
      acao: () => definirIdioma(x.codigo),
    })),
    ...itensSomPreferencias(),
    ...itensVozPreferencias(),
    ...itensTunelPreferencias(),
    ...(window.OpenBot ? window.OpenBot.itensPreferencias() : []),
    ...(conexao.versao ? [{ separador: true }, {
      rotulo: tx("versaoDoCais", { versao: conexao.versao }), icone: "copy", dica: tx("versaoDoCaisDica"),
      acao: () => copiar(`Cais ${conexao.versao}`),
    }] : []),
  ];
}

// =========================================================================
// idioma: preferência no servidor (GET/PUT /api/preferencias/idioma), troca ao vivo sem recarregar
// =========================================================================
const idiomas = { disponiveis: I18N.disponiveisLocais(), iniciado: false };

/** Idioma salvo no servidor manda; sem preferência (ou backend antigo), fica o local/navegador. */
async function sincronizarIdiomaServidor() {
  let r = null;
  try { r = await api("GET", "/api/preferencias/idioma"); } catch { return; }
  if (Array.isArray(r?.disponiveis) && r.disponiveis.length) {
    idiomas.disponiveis = r.disponiveis.filter((x) => x && x.codigo).map((x) => ({ codigo: x.codigo, nome: x.nome || I18N.nome(x.codigo) }));
  }
  // servidor que diz explicitamente não ter preferência salva: vale a escolha local/navegador
  if (r?.salvo === false) return;
  const alvo = I18N.normalizar(r?.idioma, idiomas.disponiveis.map((x) => x.codigo));
  if (alvo && alvo !== idiomaAtual()) await I18N.definir(alvo);
}

async function definirIdioma(codigo) {
  const efetivo = await I18N.definir(codigo);
  if (efetivo !== codigo) toast(tx("idiomaIndisponivel", { idioma: I18N.nome(codigo) }), "aviso");
  try {
    await api("PUT", "/api/preferencias/idioma", { idioma: efetivo });
  } catch (e) {
    if (!e.rotaAusente) toast(tx("idiomaNaoSalvo", { erro: e.message }), "aviso");
  }
}

/** Repinta o que já está na tela no idioma novo (terminais e conexões ficam como estão). */
function aplicarIdioma() {
  if (!idiomas.iniciado) return;
  fecharMenuContexto(false);
  for (const n of $$("[data-sig]")) delete n.dataset.sig;
  gaveta.sig = "";
  estado.assinaturaHistorico = null;
  estado.assinaturaPartidas = null;
  estado.assinaturaHubs = null;
  for (const b of $$("[data-offline]")) b.setAttribute("title", dicaOffline());
  pintarOffline();
  pintarBotaoNovaConversa();
  renderHubs();
  renderPainel();
  renderPartidas();
  renderResumoVivo();
  if (estado.hubAtual) renderSessoes({ forcar: true });
  aplicarSelecao();
  for (const t of estado.terminais.values()) {
    t.passe?.setAttribute("aria-label", tx("cartaoAba"));
    const x = t.aba && $(".fechar", t.aba);
    if (x) x.title = tx("fecharCtrlWCliqueMeio");
    Compositor.retraduzir(t);
    atualizarAba(t);
  }
  atualizarSufixosAbas();
  atualizarAbasOcultas();
  aplicarGrade();
  renderGaveta();
  tunelAoMudarIdioma();
  if ($("#dlg-hub").open) aplicarTipoForm(); // a ajuda do tipo e as linhas das pastas são montadas pelo código
  atualizarTituloJanela();
  if (!$("#banner-reabrir").hidden && reabrir.itens?.length) renderBannerReabrir();
  if (leitor.aberto && leitor.sid) {
    const { sid, hubId, ate } = leitor;
    leitor.sid = null;
    abrirLeitor(sid, hubId, { ateTurno: ate }).catch(() => {});
  }
  if (conexao.fora) conexao.pintar();
  // títulos montados pelo servidor (aba "Retomar: …", "↳ … (turno N)", "Continuação: …") vêm no idioma do
  // X-CO-Lang: busca de novo, já no idioma novo (o que o usuário digitou volta igual). Só depois da primeira
  // sincronização do boot: a troca de idioma da partida (preferência do servidor) vem antes dos agentes carregarem
  if (!estado.primeiraSinc) {
    sincronizarTerminais()?.catch?.(() => {});
    if (estado.hubAtual) carregarSessoes().catch(() => {});
  }
}
I18N.aoMudar(() => aplicarIdioma());

/** Textos que moram no CSS (content:) vêm de variáveis definidas aqui, no idioma ativo. */
function pintarTextosCss() {
  document.documentElement.style.setProperty("--txt-soltar-anexo", JSON.stringify(tx("solteAnexarArquivoVai")));
}
pintarTextosCss();
I18N.aoMudar(() => pintarTextosCss());

// =========================================================================
// estado
// =========================================================================
const estado = {
  hubs: [],
  hubAtual: null,
  vista: "geral", // o que a aba Início mostra: "geral" (todos os Projetos, inicio.js) ou "projeto" (a página do hubAtual)
  sessoes: [],
  sessoesCarregadas: false,
  reqSessoes: 0,
  terminais: new Map(), // tid -> {info, term, fit, ws, host, aba}
  vistos: new Map(),    // tid -> estado_desde que o usuário já viu nesta janela (otimista até o servidor confirmar)
  vistosEnviados: new Set(), // "tid|estado_desde" cujo POST /visto esta janela já mandou (não repete)
  digitado: new Map(),  // tid -> estado_desde em que o usuário digitou por último (fila: "sua vez" some ao digitar)
  assinaturaFila: "",
  cacheSessoes: new Map(), // session_id -> última linha do histórico vista (barra de estado de abas de outros Projetos)
  primeiraSinc: true,
  abaAtiva: "painel",
  assinaturaHubs: "",
  pendente: { sessoes: false, hubs: false },
  // onda 2 — grupos
  grupos: [],                 // [{id, nome, cor, ordem, recolhido, n_sessoes}] na ordem do hub
  selecao: new Set(),         // session_ids selecionados
  ancora: null,               // âncora do Shift+clique
  arrastando: null,           // {tipo: "sessoes"|"grupo", ids|gid}
  alvoDrop: null,
  editando: null,             // editor inline aberto
  mutando: 0,                 // chamadas otimistas em voo: o polling espera
  // onda 3
  encerrando: new Map(),      // session_id -> ms em que a aba foi fechada (até o SessionEnd chegar)
  tituloLocal: new Map(),     // session_id -> {titulo, ate}: renomeado aqui, ainda não refletido no /api/terminais
  bifurcarEmIndisponivel: null, // detalhe do 501 de bifurcar-em (esconde "Bifurcar daqui")
  // V2 — agentes (perfis de CLI de GET /api/clis)
  clis: [],                   // [{id, nome, comando, disponivel, personalizado, modos, caps}]
  // Cais — Partidas
  // (não há mais "acesas": aceso = nível 1 da tabela ESTADOS, derivado do estado, enquanto ele durar)
  dispensados: new Map(),     // tid -> chaveErro(t) dispensado nesta janela até o servidor confirmar (info.dispensado)
  saiuNoTurno: new Map(),     // tid -> saida.em de uma saída no meio do turno (ERRO, não FIM); espelho de CHAVE_SAIU_NO_TURNO
  avisoN1: new Map(),         // tid -> chave da entrada em N1 que ainda não foi visitada (toast único de "precisa de você")
  assinaturaPartidas: "",
  // grupos de abas (GET /api/grupos-abas; não confundir com `grupos`, que são os Tópicos)
  gruposAbas: new Map(),      // id -> {id, nome, layout, ordem, destacado, janela_id, membros:[{tid, posicao}], topo}
  versaoGrupos: 0,            // mutações locais: uma leitura que começou antes delas não sobrescreve
  janelaNativa: null,         // GET /api/janelas: true = janela pywebview; false = navegador (window.open)
  coresProjeto: null,         // GET /api/cores-projeto (paleta do servidor)
};

/** Túnel entre abas (seção "túnel entre abas" mais abaixo). */
const tunel = {
  canais: new Map(),          // id -> CanalDTO de GET /api/tunel/canais (com membros)
  sigCanais: "",
  semBackend: false,
  aguardando: new Map(),      // tid -> nº da fila quando o usuário escolheu "Aguardar consulta" (contador quieto)
  registros: {},              // cursor|gemini -> GET /api/tunel/{cli}
  gaveta: { aberta: false, canal: null, tid: null, msgs: [], sig: "", erro: null, carregando: false },
  arraste: null,              // gesto "ligar com linha" em curso
  hover: null,                // linhas de um canal desenhadas (selo sob o mouse/foco)
  pop: null,                  // popover da fila aberto
};

/** Menu, diálogo, arraste ou edição inline em curso: re-render do polling espera. */
function interacaoAberta() {
  // arraste sem nenhum dragover há 30 s: o dragend se perdeu (ex.: soltou fora da janela)
  if (estado.arrastando && Date.now() - estado.arrastando.visto > 30000) terminarArraste();
  return menuAberto() || !!document.querySelector("dialog[open]") || !!estado.arrastando || !!estado.editando;
}

function aplicarPendentes() {
  if (interacaoAberta()) return;
  if (estado.pendente.hubs) renderHubs();
  if (estado.pendente.sessoes) renderSessoes();
}

// =========================================================================
// agentes (perfis de CLI de IA): GET /api/clis
//   [{id, nome, comando, disponivel, personalizado, modos, caps}]
//   caps: {id_controlavel, retomar, bifurcar, hooks: "completo"|"turno"|"basico", ler_conversa,
//          bifurcar_em_turno, busca, titulo_remoto}. As abas trazem cli, cli_nome e caps prontos.
// =========================================================================
const CLI_PADRAO = "claude";
const CAPS_COMPLETO = Object.freeze({ id_controlavel: true, retomar: true, bifurcar: true, hooks: "completo", ler_conversa: true, bifurcar_em_turno: true, busca: true, titulo_remoto: true });
const CAPS_BASICO = Object.freeze({ id_controlavel: false, retomar: false, bifurcar: false, hooks: "basico", ler_conversa: false, bifurcar_em_turno: false, busca: false, titulo_remoto: false });
const CHAVE_ULTIMO_CLI = "co-ultimo-cli";
const dicaBasico = () => tx("estadoBasicoEsteAgenteNao");
// cor do selo por token de tema (--ag-*); o resto (personalizados) usa --ag-outro
const AG_TOKEN = { claude: "claude", codex: "codex", gemini: "gemini", "cursor-agent": "cursor" };
const AG_MONOGRAMA = { claude: "Cl", codex: "Cx", gemini: "Gm", "cursor-agent": "Cu" };

async function carregarClis() {
  const lista = await api("GET", "/api/clis");
  if (Array.isArray(lista)) estado.clis = lista;
  pintarBotaoNovaConversa();
  return estado.clis;
}

const cliPorId = (id) => estado.clis.find((c) => c.id === id) || null;

/** Capacidades de um agente pelo id; sem a lista (ou id antigo), claude = completo e o resto = básico. */
function capsDoCli(id) {
  const c = cliPorId(id || CLI_PADRAO);
  if (c?.caps) return c.caps;
  return !id || id === CLI_PADRAO ? CAPS_COMPLETO : CAPS_BASICO;
}
const capsDaAba = (t) => t?.info?.caps || capsDoCli(t?.info?.cli);
const capsDaSessao = (s) => capsDoCli(s?.cli);
/** Aba de agente sem estado de turno: não há "trabalhando"/"precisa de você", só aberto/encerrado.
 *  "turno" (Codex: título e notificações do TUI lidos do PTY pelo servidor) tem ATIVO/AGUARDA/PRONTO. */
const temEstadoDeTurno = (caps) => caps.hooks === "completo" || caps.hooks === "turno";
const abaBasica = (t) => t.info.modo !== "shell" && !temEstadoDeTurno(capsDaAba(t));

function nomeAgente(t) {
  return t?.info?.cli_nome || cliPorId(t?.info?.cli)?.nome || tx("oAgente");
}

function monograma(nome) {
  const l = String(nome || "").replace(/[^\p{L}\p{N}]/gu, "");
  return l ? l[0].toUpperCase() + (l[1] || "").toLowerCase() : "?";
}

/** Selo do agente: monograma num quadrado com a cor do token do agente. */
function glifoAgente({ cli, nome } = {}, classe = "") {
  const id = cli || CLI_PADRAO;
  const n = nome || cliPorId(id)?.nome || id;
  return el("span", { class: "ag-glifo" + (classe ? ` ${classe}` : ""), "data-ag": AG_TOKEN[id] || "outro", "aria-hidden": "true", title: n },
    AG_MONOGRAMA[id] || monograma(n));
}

/** Selo discreto "estado básico" (agente sem estado de turno). */
const seloBasico = () => el("span", { class: "ag-basico", title: dicaBasico() }, tx("estadoBasico"));

const cliUtilizavel = (id) => { const c = id && cliPorId(id); return !!c && c.disponivel !== false; };

/** Agente do Ctrl+T e do "Nova conversa": o padrão do Projeto, senão o último usado, senão o Claude Code. */
function cliPreferido(hubId) {
  const h = estado.hubs.find((x) => x.id === hubId);
  for (const id of [h?.cli_padrao, armazenamento.ler(CHAVE_ULTIMO_CLI)]) {
    if (id && (estado.clis.length ? cliUtilizavel(id) : true)) return id;
  }
  return CLI_PADRAO;
}

/** Projeto das ações "nova conversa": o da aba em foco; no Início, o selecionado. */
function hubAlvo() {
  const t = estado.terminais.get(estado.abaAtiva);
  const id = t?.info.hub_id ?? estado.hubAtual?.id;
  return estado.hubs.find((h) => h.id === id) || estado.hubAtual || null;
}

function pintarBotaoNovaConversa() {
  const alvo = $("#nova-conversa-glifo");
  if (!alvo) return;
  const h = hubAlvo();
  const id = cliPreferido(h?.id);
  const nome = cliPorId(id)?.nome || (id === CLI_PADRAO ? "Claude Code" : id);
  const sig = `${id}|${nome}|${h?.id ?? ""}|${h?.nome ?? ""}`;
  if (alvo.dataset.sig === sig) return;
  alvo.dataset.sig = sig;
  alvo.replaceChildren(glifoAgente({ cli: id, nome }));
  $("#nova-conversa-projeto").textContent = h ? h.nome : "";
  const b = $("#btn-nova-conversa");
  const titulo = h ? tx("novaConversaCtrlT", { nome, nome2: h.nome }) : tx("adicioneProjetoAbrirConversas");
  if (b.dataset.offline) b.dataset.tituloOnline = titulo; else b.title = titulo;
}

/** Itens "abrir conversa com…": um por agente (não instalado fica desabilitado), Terminal e personalizado. */
function itensMenuAgentes(hubId, { atalho = false, destino = null, preferidoPrimeiro = false, pasta = null } = {}) {
  const pref = cliPreferido(hubId);
  const base = estado.clis.length ? estado.clis : [{ id: CLI_PADRAO, nome: "Claude Code", comando: "claude", disponivel: true, caps: CAPS_COMPLETO }];
  // Ctrl+Shift+T: o agente de sempre fica no topo (Enter repete o Ctrl+T de antes)
  const lista = preferidoPrimeiro ? [...base].sort((a, b) => (b.id === pref) - (a.id === pref)) : base;
  const extra = destino ? { destino } : {};
  if (pasta) extra.pasta_principal = pasta; // workspace: a pasta (alias) que vira o cwd desta conversa
  const itens = lista.map((c) => {
    const fora = c.disponivel === false;
    const basico = c.caps?.hooks === "basico";
    const exe = String(c.comando || "").trim().split(/\s+/)[0] || c.nome;
    return {
      rotulo: c.nome, agente: { cli: c.id, nome: c.nome }, desabilitado: fora, busca: c.comando,
      dica: fora ? tx("naoEncontradoPath", { exe }) : `${c.comando}${basico ? `\n${dicaBasico()}` : ""}`,
      selo: fora ? { texto: tx("naoEncontrado"), dica: tx("naoEncontradoPath2") } : basico ? { texto: tx("basico"), dica: dicaBasico() } : null,
      atalho: atalho && c.id === pref && hubId === hubAlvo()?.id ? "Ctrl T" : null,
      acao: () => abrirTerminal("novo", null, hubId, { cli: c.id, ...extra }), restaurarFoco: false,
    };
  });
  itens.push({ separador: true });
  itens.push({ rotulo: tx("terminal"), icone: "terminal", dica: tx("linhaComandoPastaProjeto"), acao: () => abrirTerminal("shell", null, hubId, extra), restaurarFoco: false });
  if (!pasta) itens.push({ rotulo: tx("comandoPersonalizado"), icone: "plus", dica: tx("qualquerCliTerminalComoAgente"), acao: () => abrirDialogoCli(hubId), restaurarFoco: false });
  // workspace: escolher em que pasta a conversa abre (o padrão, acima, é a principal); Projeto do tipo pasta não muda
  const hub = estado.hubs.find((h) => h.id === hubId);
  if (!pasta && ehWorkspace(hub) && (hub.pastas || []).length > 1) {
    itens.push({ separador: true }, { titulo: tx("wsAbrirEmPasta") });
    for (const p of hub.pastas) {
      itens.push({
        rotulo: p.alias, corPasta: corDaPasta(p), dica: p.existe === false ? `${p.pasta}\n${tx("wsNaoEncontradaDica")}` : p.pasta,
        desabilitado: p.existe === false, selo: p.principal ? { texto: tx("wsPrincipal") } : null,
        filhos: itensMenuAgentes(hubId, { destino, pasta: p.alias }),
      });
    }
  }
  return itens;
}

// ---- diálogo "Comando personalizado" (CRUD de /api/clis/personalizados) --------------------------
const dialogoCli = { hubId: null, editando: null };
/** "personalizado-7" → 7 (id da linha no CRUD). */
const idLinhaCli = (perfilId) => { const m = /^personalizado-(\d+)$/.exec(perfilId || ""); return m ? Number(m[1]) : null; };

function abrirDialogoCli(hubId = null) {
  dialogoCli.hubId = hubId ?? estado.hubAtual?.id ?? null;
  prepararFormCli(null);
  fecharMenuContexto(false);
  $("#dlg-cli").showModal();
  $("#form-cli").nome.focus();
  carregarClis().then(pintarListaClis).catch(() => pintarListaClis());
}

function prepararFormCli(c) {
  const f = $("#form-cli");
  dialogoCli.editando = c ? idLinhaCli(c.id) : null;
  f.nome.value = c?.nome || "";
  f.comando.value = c?.comando || "";
  for (const campo of [f.nome, f.comando]) campo.removeAttribute("aria-invalid");
  $("#dlg-cli-erro").hidden = true;
  $("#cli-titulo").textContent = c ? tx("editar", { nome: c.nome }) : tx("comandoPersonalizado2");
  $("#btn-salvar-cli").textContent = c ? tx("salvarAlteracoes") : dialogoCli.hubId != null ? tx("salvarAbrir") : tx("salvar");
  pintarListaClis();
}

function erroCli(msg, campo) {
  const p = $("#dlg-cli-erro");
  p.textContent = msg;
  p.hidden = false;
  if (campo) { campo.setAttribute("aria-invalid", "true"); campo.focus(); }
}

function pintarListaClis() {
  const salvos = estado.clis.filter((c) => c.personalizado);
  $("#cli-salvos").hidden = !salvos.length;
  $("#cli-lista").replaceChildren(...salvos.map((c) => el("li", { class: "cli-item" + (idLinhaCli(c.id) === dialogoCli.editando ? " editando" : "") },
    glifoAgente({ cli: c.id, nome: c.nome }),
    el("span", { class: "cli-textos" }, el("span", { class: "cli-nome" }, c.nome), el("code", { class: "cli-comando", title: c.comando }, c.comando)),
    c.disponivel === false ? el("span", { class: "ag-basico", title: tx("naoEncontradoPath2") }, tx("naoEncontrado")) : null,
    dialogoCli.hubId != null ? el("button", {
      class: "btn btn-sm escrita", type: "button", disabled: c.disponivel === false, title: tx("novaConversa", { nome: c.nome }),
      onclick: () => { $("#dlg-cli").close("ok"); abrirTerminal("novo", null, dialogoCli.hubId, { cli: c.id }); },
    }, tx("abrir")) : null,
    el("button", { class: "btn-icone btn-icone-sm escrita", type: "button", "aria-label": tx("editar2", { nome: c.nome }), title: tx("editar3"), onclick: () => { prepararFormCli(c); $("#form-cli").nome.focus(); } }, icone("edit")),
    el("button", { class: "btn-icone btn-icone-sm escrita", type: "button", "aria-label": tx("remover", { nome: c.nome }), title: tx("remover2"), onclick: () => removerCliPersonalizado(c) }, icone("trash")),
  )));
  if (conexao.fora) pintarOffline($("#dlg-cli"));
}

async function removerCliPersonalizado(c) {
  const id = idLinhaCli(c.id);
  if (id == null) return;
  try {
    await api("DELETE", `/api/clis/personalizados/${id}`);
  } catch (e) {
    return erroCli(e.message);
  }
  if (dialogoCli.editando === id) prepararFormCli(null);
  if (armazenamento.ler(CHAVE_ULTIMO_CLI) === c.id) armazenamento.apagar(CHAVE_ULTIMO_CLI);
  await carregarClis().catch(() => {});
  pintarListaClis();
  toast(tx("removidoAbasAbertasEleContinuam", { nome: c.nome }), "ok", { duracao: 3000 });
}

$("#form-cli").addEventListener("input", (ev) => { ev.target.removeAttribute?.("aria-invalid"); $("#dlg-cli-erro").hidden = true; });
$("#form-cli").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  const corpo = { nome: f.nome.value.trim(), comando: f.comando.value.trim() };
  if (!corpo.nome) return erroCli(tx("nomeAoAgente"), f.nome);
  if (!corpo.comando) return erroCli(tx("informeComandoAbreAgente"), f.comando);
  const editando = dialogoCli.editando;
  const btn = $("#btn-salvar-cli");
  btn.disabled = true;
  let r;
  try {
    r = editando != null
      ? await api("PUT", `/api/clis/personalizados/${editando}`, corpo)
      : await api("POST", "/api/clis/personalizados", corpo);
  } catch (e) {
    return erroCli(e.message, /comando/i.test(e.message) ? f.comando : /nome/i.test(e.message) ? f.nome : null);
  } finally {
    btn.disabled = false;
  }
  await carregarClis().catch(() => {});
  if (editando != null) {
    toast(tx("atualizado", { nome: corpo.nome }), "ok", { duracao: 2400 });
    prepararFormCli(null);
    return;
  }
  $("#dlg-cli").close("ok");
  const pid = r?.perfil_id;
  if (pid && dialogoCli.hubId != null) {
    if (cliPorId(pid)?.disponivel === false) return toast(tx("salvoMasNaoFoiEncontrado", { nome: corpo.nome, v: corpo.comando.split(/\s+/)[0] }), "aviso", { duracao: 6000 });
    abrirTerminal("novo", null, dialogoCli.hubId, { cli: pid });
  } else toast(tx("salvoApareceMenuNovaConversa", { nome: corpo.nome }), "ok");
});

// =========================================================================
// menu de contexto genérico
//   item: { rotulo, icone, atalho, perigo, desabilitado, acao, filhos, separador, titulo }
// =========================================================================
const menuCtx = { niveis: [], gatilho: null, aoFechar: null, timerSub: null, ignorarClique: null };

const menuAberto = () => menuCtx.niveis.length > 0;

function abrirMenuContexto(x, y, itens, opcoes = {}) {
  fecharMenuContexto(false);
  menuCtx.gatilho = opcoes.gatilho || document.activeElement;
  menuCtx.aoFechar = opcoes.aoFechar || null;
  const menu = criarNivelMenu(itens, 0, { x, y }, opcoes.titulo, null, opcoes.busca);
  const campo = $(".menu-busca input", menu);
  if (campo) campo.focus({ preventScroll: true });
  else focarItemMenu(menu, 0);
  return menu;
}

/** Busca do menu (opções.busca): esconde os itens que não casam; títulos de seção sem item somem junto. */
function filtrarMenu(menu, termo) {
  const t = normalizar(termo.trim());
  let visiveis = 0;
  for (const b of $$(".menu-item", menu)) {
    const item = b._item;
    if (item?.fixo) continue; // ações (ex.: "Gerenciar…") não entram no filtro
    const alvo = normalizar(`${item?.rotulo || ""} ${item?.busca || ""}`);
    b.hidden = !!t && !t.split(/\s+/).every((p) => alvo.includes(p));
    if (!b.hidden) visiveis++;
  }
  for (const s of $$(".menu-titulo[data-secao]", menu)) {
    let n = s.nextElementSibling, algum = false;
    while (n && !n.matches(".menu-titulo, .menu-sep")) { if (n.matches(".menu-item") && !n.hidden) algum = true; n = n.nextElementSibling; }
    s.hidden = !algum;
  }
  const vazio = $(".menu-busca-vazio", menu);
  if (vazio) vazio.hidden = !t || visiveis > 0;
}

function fecharMenuContexto(restaurarFoco = true) {
  if (!menuAberto()) return;
  clearTimeout(menuCtx.timerSub);
  for (const n of menuCtx.niveis) n.menu.remove();
  menuCtx.niveis = [];
  const gatilho = menuCtx.gatilho;
  const aoFechar = menuCtx.aoFechar;
  menuCtx.gatilho = null;
  menuCtx.aoFechar = null;
  if (restaurarFoco && gatilho?.isConnected) gatilho.focus({ preventScroll: true });
  aoFechar?.();
  setTimeout(aplicarPendentes, 0);
}

function fecharNiveisAPartirDe(nivel) {
  while (menuCtx.niveis.length > nivel) {
    const n = menuCtx.niveis.pop();
    n.menu.remove();
    n.pai?.setAttribute("aria-expanded", "false");
  }
}

function itensHabilitados(menu) {
  return $$(".menu-item", menu).filter((b) => b.getAttribute("aria-disabled") !== "true" && !b.hidden);
}

function focarItemMenu(menu, indice) {
  const itens = itensHabilitados(menu);
  if (!itens.length) return menu.focus();
  const i = ((indice % itens.length) + itens.length) % itens.length;
  itens[i].focus({ preventScroll: true });
}

function criarNivelMenu(itens, nivel, pos, titulo, pai, busca) {
  fecharNiveisAPartirDe(nivel);
  const menu = el("div", { class: "menu" + (busca ? " com-busca" : ""), role: "menu", tabindex: "-1", "aria-label": titulo || undefined, "data-nivel": String(nivel) });
  if (titulo) menu.append(el("div", { class: "menu-titulo", "aria-hidden": "true", title: titulo }, titulo));
  if (busca) {
    // campo de busca no topo (menus longos, ex.: repositórios); ↓ vai à lista, Enter escolhe o primeiro
    const campo = el("input", { type: "search", placeholder: busca, "aria-label": busca, autocomplete: "off", spellcheck: "false" });
    campo.addEventListener("input", () => filtrarMenu(menu, campo.value));
    menu.append(el("div", { class: "menu-busca", role: "presentation" }, icone("search"), campo),
      el("p", { class: "menu-busca-vazio", hidden: true, role: "status" }, tx("nadaEsseNome")));
  }

  for (const item of itens) {
    if (!item) continue;
    if (item.separador) { menu.append(el("div", { class: "menu-sep", role: "separator" })); continue; }
    if (item.titulo) { menu.append(el("div", { class: "menu-titulo", role: "presentation", "data-secao": item.secao ? "1" : undefined }, item.titulo)); continue; }
    const temFilhos = Array.isArray(item.filhos) && item.filhos.length > 0;
    // servidor fora: só o que é local (copiar, tema, ir para aba) continua habilitado
    const offline = conexao.fora && !item.local;
    const desabilitado = item.desabilitado || offline;
    const radio = item.marcado !== undefined && !item.interruptor && !item.caixa;
    let visual;
    if (item.cor !== undefined) {
      const bol = el("span", { class: "bolinha" });
      pintarCor(bol, item.cor);
      visual = el("span", { class: "menu-cor", "aria-hidden": "true" }, bol);
    } else if (item.corPasta) visual = el("span", { class: "menu-cor", "aria-hidden": "true" }, marcaPasta(item.corPasta));
    else if (item.agente) visual = glifoAgente(item.agente);
    else if (item.estadoGlifo) visual = el("span", { class: "menu-cor", "aria-hidden": "true" }, glifoEstado(item.estadoGlifo, ""));
    else visual = item.icone ? icone(item.icone) : el("span", { class: "ic" });
    const b = el("button", {
      class: "menu-item" + (item.perigo ? " perigo" : "") + (item.caixa ? " menu-caixa" : ""),
      type: "button", role: item.interruptor || item.caixa ? "menuitemcheckbox" : radio ? "menuitemradio" : "menuitem", tabindex: "-1",
      "aria-checked": radio || item.interruptor || item.caixa ? (item.marcado ? "true" : "false") : undefined,
      "aria-disabled": desabilitado ? "true" : undefined,
      "aria-haspopup": temFilhos ? "menu" : undefined,
      "aria-expanded": temFilhos ? "false" : undefined,
      title: offline ? dicaOffline() : item.dica || undefined,
    },
      visual,
      el("span", { class: "menu-rotulo" }, item.rotulo),
      // selo à direita (ex.: nº de intenções abertas; tom "erro" para repositório sem acesso)
      item.selo ? el("span", { class: "menu-selo" + (item.selo.tom ? ` tom-${item.selo.tom}` : ""), title: item.selo.dica || undefined },
        item.selo.icone ? icone(item.selo.icone) : null, item.selo.texto ?? "") : null,
      item.atalho ? el("kbd", {}, CO_MAC.tecla(item.atalho)) : null,
      item.interruptor
        ? el("span", { class: "menu-interruptor", "aria-hidden": "true" }, el("span", { class: "interruptor-trilho" }), el("span", { class: "menu-estado" }, item.marcado ? tx("ligado") : tx("desligado")))
        : item.caixa ? icone("check", "ic menu-marca")
          : item.marcado ? icone("check", "ic menu-marca") : null,
      temFilhos ? icone("chevron", "ic menu-seta") : null,
    );
    b._item = item;
    b.addEventListener("click", (ev) => { ev.stopPropagation(); ativarItemMenu(b, nivel); });
    b.addEventListener("pointerenter", () => {
      if (desabilitado) return;
      b.focus({ preventScroll: true });
      clearTimeout(menuCtx.timerSub);
      if (temFilhos) menuCtx.timerSub = setTimeout(() => abrirSubmenu(b, nivel, false), 140);
      else menuCtx.timerSub = setTimeout(() => fecharNiveisAPartirDe(nivel + 1), 140);
    });
    menu.append(b);
  }

  menu.addEventListener("keydown", (ev) => teclaMenu(ev, menu, nivel));
  menu.addEventListener("contextmenu", (ev) => ev.preventDefault());
  document.body.append(menu);
  menuCtx.niveis.push({ menu, pai });

  // mais alto que a janela (Preferências numa tela de notebook): duas colunas, para nada ficar escondido
  if (!pai && menu.scrollHeight > menu.clientHeight + 2) menu.classList.add("duas");
  // posicionamento com limite na janela
  const r = menu.getBoundingClientRect();
  const m = 6;
  let x, y;
  if (pai) {
    const rp = pai.getBoundingClientRect();
    x = rp.right + 2;
    if (x + r.width > innerWidth - m) x = rp.left - r.width - 2;
    y = rp.top - 5;
  } else {
    x = pos.x; y = pos.y;
    if (x + r.width > innerWidth - m) x = Math.max(m, innerWidth - r.width - m);
    if (y + r.height > innerHeight - m) y = Math.max(m, pos.y - r.height);
  }
  x = Math.max(m, Math.min(x, innerWidth - r.width - m));
  y = Math.max(m, Math.min(y, innerHeight - r.height - m));
  menu.style.left = `${Math.round(x)}px`;
  if (!pai && y < pos.y) { // abriu para cima: preso por baixo, porque itens que chegam depois (OpenBot, kit) aumentam a altura
    const pe = Math.round(y + r.height);
    menu.style.bottom = `${innerHeight - pe}px`;
    menu.style.maxHeight = `${pe - m}px`;
  } else menu.style.top = `${Math.round(y)}px`;
  return menu;
}

function abrirSubmenu(botao, nivel, focar) {
  const item = botao._item;
  if (!item?.filhos?.length || botao.getAttribute("aria-disabled") === "true" || !botao.isConnected) return;
  const jaAberto = menuCtx.niveis[nivel + 1]?.pai === botao;
  if (!jaAberto) {
    botao.setAttribute("aria-expanded", "true");
    criarNivelMenu(item.filhos, nivel + 1, null, null, botao);
  }
  if (focar) focarItemMenu(menuCtx.niveis[nivel + 1].menu, 0);
}

function ativarItemMenu(botao, nivel) {
  const item = botao._item;
  if (!item || botao.getAttribute("aria-disabled") === "true") return;
  if (item.filhos?.length) return abrirSubmenu(botao, nivel, true);
  // caixa de marcar (filtro multi): alterna sem fechar o menu
  if (item.caixa) {
    item.marcado = !item.marcado;
    botao.setAttribute("aria-checked", item.marcado ? "true" : "false");
    try { item.acao?.(item.marcado); } catch (e) { toast(e.message, "erro"); }
    return;
  }
  const restaurar = item.restaurarFoco !== false;
  fecharMenuContexto(restaurar);
  try {
    const r = item.acao?.();
    if (r && typeof r.catch === "function") r.catch((e) => toast(e.message, "erro"));
  } catch (e) {
    toast(e.message, "erro");
  }
}

function teclaMenu(ev, menu, nivel) {
  const itens = itensHabilitados(menu);
  const atual = itens.indexOf(document.activeElement);
  const parar = () => { ev.preventDefault(); ev.stopPropagation(); };
  const campo = $(".menu-busca input", menu);
  if (campo && ev.target === campo) {
    // no campo de busca: o texto é do campo; ↓/↑ entram na lista, Enter escolhe o primeiro, Esc limpa e depois fecha
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { parar(); focarItemMenu(menu, ev.key === "ArrowDown" ? 0 : -1); }
    else if (ev.key === "Enter") { parar(); if (itens[0]) ativarItemMenu(itens[0], nivel); }
    else if (ev.key === "Escape") { parar(); if (campo.value) { campo.value = ""; filtrarMenu(menu, ""); } else fecharMenuContexto(true); }
    else if (ev.key === "Tab") { parar(); fecharMenuContexto(true); }
    else ev.stopPropagation(); // as letras não disparam o "pular para o item" nem atalhos globais
    return;
  }
  if (campo && ev.key.length === 1 && !ev.ctrlKey && !ev.altKey && !CO_MAC.comando(ev) && ev.key !== " ") {
    // digitar com o foco num item continua a busca (a letra cai no campo)
    ev.stopPropagation();
    campo.focus({ preventScroll: true });
    return;
  }
  if (campo && ev.key === "ArrowUp" && atual === 0) { parar(); campo.focus({ preventScroll: true }); return; }
  switch (ev.key) {
    case "ArrowDown": parar(); focarItemMenu(menu, atual + 1); break;
    case "ArrowUp": parar(); focarItemMenu(menu, atual < 0 ? -1 : atual - 1); break;
    case "Home": parar(); focarItemMenu(menu, 0); break;
    case "End": parar(); focarItemMenu(menu, -1); break;
    case "ArrowRight":
      parar();
      if (document.activeElement?._item?.filhos) abrirSubmenu(document.activeElement, nivel, true);
      break;
    case "ArrowLeft":
      parar();
      if (nivel > 0) {
        const pai = menuCtx.niveis[nivel].pai;
        fecharNiveisAPartirDe(nivel);
        pai?.focus();
      }
      break;
    case "Escape":
      parar();
      if (nivel > 0) {
        const pai = menuCtx.niveis[nivel].pai;
        fecharNiveisAPartirDe(nivel);
        pai?.focus();
      } else fecharMenuContexto(true);
      break;
    case "Tab": parar(); fecharMenuContexto(true); break;
    case "Enter":
    case " ":
      parar();
      if (document.activeElement?.classList.contains("menu-item")) ativarItemMenu(document.activeElement, nivel);
      break;
    default:
      if (ev.key.length === 1 && !ev.ctrlKey && !ev.altKey && !CO_MAC.comando(ev)) {
        const letra = normalizar(ev.key);
        const ordem = itens.slice(atual + 1).concat(itens.slice(0, atual + 1));
        const alvo = ordem.find((b) => normalizar($(".menu-rotulo", b).textContent).startsWith(letra));
        if (alvo) { parar(); alvo.focus(); }
      }
  }
}

/** Liga um botão (ex.: "⋯") a um menu: alterna, aria-expanded, abre com ↓/Enter/Espaço. */
function ligarBotaoMenu(botao, construir) {
  botao.setAttribute("aria-haspopup", "menu");
  botao.setAttribute("aria-expanded", "false");
  const abrir = () => {
    const r = botao.getBoundingClientRect();
    const cfg = construir();
    if (!cfg) return;
    botao.setAttribute("aria-expanded", "true");
    const menu = abrirMenuContexto(r.left, r.bottom + 4, cfg.itens, {
      gatilho: botao,
      titulo: cfg.titulo,
      busca: cfg.busca,
      aoFechar: () => { botao.setAttribute("aria-expanded", "false"); cfg.aoFechar?.(); },
    });
    // alinha pela direita quando o botão está à direita da tela
    const rm = menu.getBoundingClientRect();
    if (r.right > innerWidth / 2) menu.style.left = `${Math.max(6, Math.round(r.right - rm.width))}px`;
  };
  botao.addEventListener("click", (ev) => {
    ev.stopPropagation();
    if (menuCtx.ignorarClique === botao) { menuCtx.ignorarClique = null; return; }
    abrir();
  });
  botao.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown") { ev.preventDefault(); abrir(); }
  });
}

document.addEventListener("pointerdown", (ev) => {
  if (!menuAberto()) return;
  if (ev.target.closest?.(".menu")) return;
  // clique no mesmo gatilho só fecha (não reabre no click seguinte)
  const gatilho = menuCtx.gatilho;
  if (gatilho && gatilho.getAttribute?.("aria-haspopup") === "menu" && gatilho.contains(ev.target)) menuCtx.ignorarClique = gatilho;
  fecharMenuContexto(false);
}, true);
window.addEventListener("blur", () => fecharMenuContexto(false));
window.addEventListener("resize", () => fecharMenuContexto(false));
document.addEventListener("scroll", (ev) => {
  // o viewport do xterm rola sozinho ao seguir a saída: não fecha o menu por isso
  if (menuAberto() && Date.now() > rolagemSemFecharMenuAte && !ev.target.closest?.(".menu, .terminal-host")) fecharMenuContexto(false);
}, true);

/** Posição de um evento de contexto; via teclado (Shift+F10) usa o elemento. */
function posicaoContexto(ev, alvo) {
  if (ev.clientX || ev.clientY) return { x: ev.clientX, y: ev.clientY };
  const r = alvo.getBoundingClientRect();
  return { x: r.left + 24, y: r.top + Math.min(r.height, 32) };
}

document.addEventListener("contextmenu", (ev) => {
  const alvo = ev.target;
  if (!(alvo instanceof Element)) return;
  if (alvo.closest(".terminal-host") && !alvo.closest(".passe")) return; // terminal: menu nativo (o cartão tem o da aba)
  if (alvo.closest("input, textarea, [contenteditable]")) return;
  const marcado = String(window.getSelection?.() || "");
  if (marcado.trim()) { // texto selecionado: nativo (copiar); a janela nativa não tem esse menu, então o Cais oferece o dele
    if (!window.pywebview) return;
    ev.preventDefault();
    const p = posicaoContexto(ev, alvo);
    abrirMenuContexto(p.x, p.y, [{ rotulo: tx("copiar"), icone: "copy", local: true, acao: () => copiar(marcado) }], { gatilho: alvo });
    return;
  }
  ev.preventDefault();

  const linha = alvo.closest("tr.linha[data-sid]");
  if (linha) {
    const s = acharSessao(linha.dataset.sid);
    if (s) {
      const p = posicaoContexto(ev, linha);
      const multipla = estado.selecao.size > 1 && estado.selecao.has(s.session_id);
      // clique direito fora da seleção: a seleção passa a ser só esta linha (como no Explorer)
      if (!multipla && estado.selecao.size && !estado.selecao.has(s.session_id)) limparSelecao();
      const alvos = multipla ? linhasSelecionadas() : [linha];
      alvos.forEach((tr) => tr.classList.add("menu-aberto"));
      const cfg = multipla ? menuSelecao() : { itens: itensMenuSessao(s), titulo: s.titulo || s.session_id.slice(0, 8) };
      abrirMenuContexto(p.x, p.y, cfg.itens, {
        gatilho: linha, titulo: cfg.titulo,
        aoFechar: () => alvos.forEach((tr) => tr.classList.remove("menu-aberto")),
      });
    }
    return;
  }
  const cab = alvo.closest("tr.grupo-cab");
  if (cab) {
    const p = posicaoContexto(ev, cab);
    abrirMenuDoCabecalho(cab, p.x, p.y);
    return;
  }
  const li = alvo.closest("li[data-hub-id]");
  if (li) {
    const h = estado.hubs.find((x) => x.id === Number(li.dataset.hubId));
    if (h) {
      const p = posicaoContexto(ev, li);
      abrirMenuContexto(p.x, p.y, itensMenuHub(h), { gatilho: $(".hub-item", li), titulo: h.nome });
    }
    return;
  }
  const partida = alvo.closest(".partida[data-tid]");
  if (partida) {
    const t = estado.terminais.get(partida.dataset.tid);
    if (t) {
      const p = posicaoContexto(ev, partida);
      abrirMenuContexto(p.x, p.y, itensMenuAba(t), { gatilho: partida, titulo: rotuloAba(t) });
    }
    return;
  }
  const selo = alvo.closest(".tun-selo[data-canal]");
  if (selo) {
    abrirMenuCanal(selo, posicaoContexto(ev, selo));
    return;
  }
  const passe = alvo.closest(".terminal-host[data-conteudo] .passe");
  if (passe) {
    const t = estado.terminais.get(passe.closest(".terminal-host").dataset.conteudo);
    if (t) {
      const p = posicaoContexto(ev, passe);
      abrirMenuContexto(p.x, p.y, itensMenuAba(t), { gatilho: passe, titulo: rotuloAba(t) });
    }
    return;
  }
  const chip = alvo.closest(".grupo-chip[data-grupo]");
  if (chip) {
    const g = estado.gruposAbas.get(Number(chip.dataset.grupo));
    if (g) {
      const p = posicaoContexto(ev, chip);
      abrirMenuContexto(p.x, p.y, itensMenuGrupoAba(g), { gatilho: chip, titulo: g.nome });
    }
    return;
  }
  const aba = alvo.closest(".aba[data-aba]");
  if (aba && aba.dataset.aba !== "painel") {
    const t = estado.terminais.get(aba.dataset.aba);
    if (t) {
      const p = posicaoContexto(ev, aba);
      abrirMenuContexto(p.x, p.y, itensMenuAba(t), { gatilho: aba, titulo: rotuloAba(t) });
    }
  }
});

// =========================================================================
// confirmação (substitui confirm() nativo)
// =========================================================================
let confirmacaoPendente = null;
function confirmar({ titulo, mensagem, ok = tx("confirmar"), cancelar = tx("cancelar"), perigo = false }) {
  const dlg = $("#dlg-confirmar");
  if (confirmacaoPendente) { confirmacaoPendente(false); confirmacaoPendente = null; }
  if (dlg.open) dlg.close("nao");
  fecharMenuContexto(false);
  $("#cf-titulo").textContent = titulo;
  $("#cf-msg").textContent = mensagem || "";
  $("#cf-ok").textContent = ok;
  $("#cf-ok").className = "btn " + (perigo ? "perigo" : "primario");
  $("#cf-cancelar").textContent = cancelar;
  const ic = $("#cf-icone");
  ic.classList.toggle("perigo", perigo);
  $("use", ic).setAttribute("href", perigo ? "#i-alert" : "#i-info");
  dlg.returnValue = "";
  return new Promise((resolve) => {
    confirmacaoPendente = resolve;
    const aoFechar = () => {
      if (confirmacaoPendente === resolve) { confirmacaoPendente = null; resolve(dlg.returnValue === "sim"); }
    };
    dlg.addEventListener("close", aoFechar, { once: true });
    dlg.showModal();
    $("#cf-ok").focus();
  });
}
$("#cf-cancelar").addEventListener("click", () => $("#dlg-confirmar").close("nao"));

// fecha qualquer diálogo por [data-fechar]; ao fechar, re-render pendente
const foraDaCaixa = (dlg, ev) => {
  const r = dlg.getBoundingClientRect();
  return ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom;
};
for (const dlg of $$("dialog")) {
  let comecouFora = false;
  dlg.addEventListener("pointerdown", (ev) => { comecouFora = ev.target === dlg && foraDaCaixa(dlg, ev); });
  dlg.addEventListener("click", (ev) => {
    if (ev.target.closest("[data-fechar]")) dlg.close("cancel");
    else if (ev.target === dlg && comecouFora && foraDaCaixa(dlg, ev)) dlg.close("cancel"); // clique no véu
    comecouFora = false;
  });
  dlg.addEventListener("close", () => setTimeout(aplicarPendentes, 0));
}

// =========================================================================
// hubs (Projetos na interface)
// =========================================================================
async function carregarHubs() {
  estado.hubs = await api("GET", "/api/hubs");
  if (estado.hubAtual) {
    const atualizado = estado.hubs.find((h) => h.id === estado.hubAtual.id) || null;
    estado.hubAtual = atualizado;
    renderPainel();
  }
  renderHubs();
}

// ---- estado vivo: a TABELA ÚNICA de estados do front ------------------------------------------------
//   Todas as superfícies (Partidas, cartão, aba, chip de grupo, menu "▾ N", paleta, histórico, título,
//   resumo e avisos) leem daqui: k → código, rótulo, nível de atenção e ordem do painel.
//   Níveis: 1 = precisa de você (âmbar, aceso enquanto durar), 2 = novidade (verde, até a visita),
//   3 = em andamento (azul), 4 = repouso (tinta). ATIVO e SUBAG têm a MESMA ordem: a linha não pula
//   quando a aba alterna entre os dois (task-notification).
const ESTADOS = {
  aguarda: { ordem: 0, nivel: 1, get codigo() { return tx("codAguarda"); }, get rotulo() { return tx("rotEstAguarda"); } },
  erro: { ordem: 1, nivel: 1, get codigo() { return tx("codErro"); }, get rotulo() { return tx("rotEstErro"); } },
  pronto: { ordem: 2, nivel: 2, get codigo() { return tx("codPronto"); }, get rotulo() { return tx("rotEstPronto"); } },
  ativo: { ordem: 3, nivel: 3, get codigo() { return tx("codAtivo"); }, get rotulo() { return tx("rotEstAtivo"); } },
  subag: { ordem: 3, nivel: 3, get codigo() { return tx("codSubag"); }, get rotulo() { return tx("rotEstSubag"); } },
  limite: { ordem: 3.5, nivel: 4, get codigo() { return tx("codLimite"); }, get rotulo() { return tx("rotEstLimite"); } }, // volta sozinha: não pede você
  livre: { ordem: 4, nivel: 4, get codigo() { return tx("codLivre"); }, get rotulo() { return tx("rotEstLivre"); } },
  aberta: { ordem: 5, nivel: 4, get codigo() { return tx("codAberta"); }, get rotulo() { return tx("rotEstAberta"); } },
  parada: { ordem: 5.5, nivel: 4, get codigo() { return tx("codParada"); }, get rotulo() { return tx("rotEstParada"); } }, // voltou sem abrir o agente
  fim: { ordem: 6, nivel: 4, get codigo() { return tx("codFim"); }, get rotulo() { return tx("rotEstFim"); } },
};
const ORDEM_ESTADOS = Object.keys(ESTADOS); // aguarda, erro, pronto, ativo, subag, limite, livre, aberta, parada, fim
const nivelDe = (k) => ESTADOS[k]?.nivel ?? 4;
const ehN1 = (k) => nivelDe(k) === 1;
const ehN3 = (k) => nivelDe(k) === 3;
const CARENCIA_PRONTO_MS = 3000; // → PRONTO segura o código anterior por 3 s (task-notification, entrega do túnel)

/** Glifo de estado (12px): a marca de forma das Partidas. O rótulo vai no aria-label e na dica. */
function glifoEstado(k, rotulo = null) {
  const r = rotulo ?? ESTADOS[k]?.rotulo ?? k;
  return el("span", { class: "ge", "data-k": ESTADOS[k] ? k : "aberta", role: r ? "img" : undefined, "aria-label": r || undefined, title: r || undefined },
    el("span", { class: "pt-marca", "aria-hidden": "true" }));
}

/** Célula de letreiro: Partidas, cartão, paleta e histórico. N1 (AGUARDA, ERRO) acende sozinha: amarrada ao estado. */
function celulaCodigo(k, extra = {}) {
  return el(extra.tag || "span", { class: "cod-cel" + (ehN1(k) ? " acesa" : ""), "data-k": k, ...(extra.attrs || {}) },
    el("span", { class: "pt-marca", "aria-hidden": "true" }), ESTADOS[k].codigo);
}

/**
 * Saída inesperada do agente (vira ERRO, não FIM): o processo caiu com código ≠ 0, ou saiu no meio de um
 * turno (o front viu a transição trabalhando/subagentes → saiu). /exit, /clear e logout são saídas normais.
 */
function saidaInesperada(t) {
  const s = t.info.saida;
  if (!s) return false;
  if (s.motivo === "processo_encerrado" && s.codigo != null && s.codigo !== 0) return true;
  const noTurno = t.saiuNoTurno || estado.saiuNoTurno.get(t.info.tid);
  return !!noTurno && noTurno === (s.em || "?") && !["prompt_input_exit", "clear", "logout"].includes(s.motivo);
}

/**
 * Detalhe do estado para exibir: o backend manda `detalhe_codigo` quando o detalhe não é texto do agente
 * (task_notification sem <summary>, interrompido pelo Esc, subagentes sem atividade) — traduzido aqui.
 */
const DETALHE_CODIGO = { task_notification: "retomandoAposTarefa", interrompido: "detalheInterrompido", subagentes_sem_atividade: "subagentesSemAtividade", limite_voltou: "detalheLimiteVoltou", turno_cortado: "detalheCortado", confianca_pasta: "detalheConfianca", menu_abertura: "detalheMenuAbertura" };
/** Pergunta que o agente fez ao abrir: só se responde no terminal (nenhum botão nosso manda tecla para ela). */
const perguntaAoAbrir = (t) => ["confianca_pasta", "menu_abertura"].includes(t.info.detalhe_codigo);
/** Hora em que o limite de uso volta: "14:50"; outro dia ganha o dia ("sáb., 22:00"). */
function horaDaVolta(iso) {
  const d = new Date(iso || "");
  if (isNaN(d)) return "?";
  const op = { hour: "2-digit", minute: "2-digit" };
  if (d.toDateString() !== new Date().toDateString()) op.weekday = "short";
  return d.toLocaleString(idiomaAtual(), op);
}
function detalheDe(i) {
  const c = i?.detalhe_codigo;
  if (c && DETALHE_CODIGO[c]) return tx(DETALHE_CODIGO[c]);
  if (i?.estado === "limite") return tx("detalheLimite", { hora: horaDaVolta(i.limite_volta_em) });
  return i?.detalhe || "";
}

/** Chave do erro atual (para "Dispensar"): muda quando chega outro erro, e o dispensado deixa de valer. */
function chaveErro(t) {
  const i = t.info;
  return claudeSaiu(t) ? `saida|${i.saida?.em || ""}` : `erro|${i.estado_desde || ""}`;
}
/** Servidor (info.dispensado: vale para todas as janelas) ou o otimista desta janela, até a próxima sincronização. */
const erroDispensado = (t) => !!t.info.dispensado || estado.dispensados.get(t.info.tid) === chaveErro(t);

/** Código sem a carência: a classificação pura do estado da aba. */
function codigoBruto(t) {
  const i = t.info;
  if (i.parada) return "parada";
  if (!i.vivo || i.estado === "encerrado") return "fim";
  if (claudeSaiu(t)) return saidaInesperada(t) && !erroDispensado(t) ? "erro" : "fim";
  if (i.modo === "shell" || abaBasica(t)) return "aberta";
  if (i.estado === "erro") return erroDispensado(t) ? "livre" : "erro";
  if (i.precisa_de_voce || i.estado === "aguardando_permissao") return "aguarda";
  if (i.estado === "limite") return "limite";
  if (i.estado === "trabalhando") return "ativo";
  if (i.estado === "aguardando_subagentes") return "subag";
  if (i.estado === "concluido") return abaNaoVista(t) ? "pronto" : "livre";
  return "livre"; // ocioso (ou Claude recém-aberto sem evento): pode mandar
}

/**
 * classificar(aba) → {k, nivel, vista, atributos}. A carência: ao virar PRONTO vindo de ATIVO/SUBAG, a célula
 * segura o código anterior por 3 s (t.carencia, armada na sincronização pelo relógio local).
 */
function classificar(t) {
  let k = codigoBruto(t);
  const c = t.carencia;
  if (c && k === "pronto" && Date.now() < c.ate) k = c.k;
  const sp = t.info.segundo_plano || null;
  return { k, nivel: nivelDe(k), vista: k !== "pronto", atributos: { shells: sp?.shells || 0, subagentes: sp?.subagentes || 0, itens: sp?.itens || [] } };
}

/** Rótulo da tabela única, com o detalhe que só o estado sabe (pluralizado para SUBAG, permissão para AGUARDA). */
/** Reabriu, mas o último pedido tinha sido cortado no meio (co/server.py, `cortado`). "Dispensar" na Torre tira o aviso. */
/** A última resposta acabou numa pergunta e você ainda não respondeu nem dispensou. */
const faltaResposta = (t) => !!t.info.pergunta && !t.info.dispensado && !claudeSaiu(t);
/** Quem fez o pedido: você, um bot do OpenBot ou outra aba (pelo túnel). O servidor marca o começo do texto. */
function pedidoDe(texto) {
  const s = String(texto || "");
  const bot = /^\[OpenBot · ([^\]]+)\]\s*/.exec(s);
  if (bot) return { rot: `${bot[1]}:`, texto: s.slice(bot[0].length), seu: false };
  // o formato de antes do 2.1 era "[Túnel] Mensagem de a1b2c3 (Título): …"
  const tunel = /^\[(?:Cais · )?(?:túnel|tunnel)\] (?:Mensagem de|Message from) (.+?)(?: (?:para você|to you)(?: \([^)]*\))?:|\):)\s*/i.exec(s);
  if (tunel) return { rot: `${tunel[1].replace(/^[0-9a-f]{6} \(| \([0-9a-f]{6}\)$/g, "")}:`, texto: s.slice(tunel[0].length), seu: false };
  const plugin = /^The (\S+) plugin sent a message:\s*(?:\[\1\]\s*)?/.exec(s);
  if (plugin) return { rot: `${plugin[1]}:`, texto: s.slice(plugin[0].length), seu: false };
  return { rot: tx("bordoVoce"), texto: s, seu: true };
}
/** Uma mensagem sua que ainda vai chegar ao agente desta aba. A retida não vai sozinha, nem o que espera atrás dela; a de um
 *  bot não é sua. */
const aCaminho = (t) => {
  const minhas = (t.info.fila || []).filter((m) => !m.de);
  return minhas.find((m) => m.situacao === "enviando") || (minhas.some((m) => m.situacao === "retida") ? null : minhas[0]) || null;
};
const turnoCortado = (t) => !!t.info.cortado && !t.info.dispensado && !claudeSaiu(t);

function rotuloEstado(t, k = codigoPartida(t)) {
  const i = t.info;
  if (k === "subag") {
    const n = i.segundo_plano?.subagentes || subagentesDaAba(t).length;
    return n ? txp("aguardandoSubagentesN", n) : ESTADOS.subag.rotulo;
  }
  if (k === "aguarda" && perguntaAoAbrir(t)) return ESTADOS.aguarda.rotulo;
  if (k === "aguarda" && i.estado === "aguardando_permissao") return `${ESTADOS.aguarda.rotulo}${tx("permissao")}`;
  if (k === "erro" && claudeSaiu(t)) return tx("rotEstSaidaInesperada", { nomeAgente: nomeAgente(t) });
  if (k === "limite") return `${ESTADOS.limite.rotulo} · ${detalheDe(i)}`;
  if (turnoCortado(t) && k !== "fim") return tx("rotEstCortado");
  return ESTADOS[k].rotulo;
}

/** "⧉ n" — comandos (shell) em segundo plano do último Stop: atributo, nunca estado. Texto da dica. */
function textoSegundoPlano(t) {
  const sp = t.info.segundo_plano;
  if (!sp?.shells) return "";
  const cmds = (sp.itens || []).filter((x) => x && x.type !== "subagent").map((x) => x.command || x.description).filter(Boolean);
  return txp("emSegundoPlanoN", sp.shells) + (cmds.length ? `: ${cmds.join(", ")}` : "");
}
function seloSegundoPlano(t, classe) {
  const n = t.info.segundo_plano?.shells || 0;
  if (!n) return null;
  const dica = textoSegundoPlano(t);
  return el("span", { class: `seg-plano ${classe || ""}`.trim(), title: dica, "aria-label": dica }, el("span", { "aria-hidden": "true" }, "⧉"), ` ${n}`);
}

// ---- Partidas: o painel de portões da lateral --------------------------------------------------------
//   Uma linha por aba de TODOS os Projetos, ranqueada por urgência (nível N1 > N2 > N3 > N4). Quando o
//   código de uma linha muda ela se move no lugar (FLIP, mesma identidade de nó). Âmbar só para N1
//   ("precisa de você"), aceso enquanto o estado durar; PRONTO em verde até a aba ser vista.
const reduzMovimento = window.matchMedia("(prefers-reduced-motion: reduce)");
// grade de agentes: a vista do grupo de abas ativo (1, 2, 3, 2×2 ou 2×3 painéis); paineis[i] = tid
// (null = vazio); gid = grupo mostrado (null = aba solta). Ver "grupos de abas" e "grade de agentes".
const grade = { modo: 1, layout: "1", paineis: [], foco: 0, gid: null };
// layouts do backend (GET /api/grupos-abas → layouts): n painéis em cols × rows; "3" e "2×3" para monitor grande
const LAYOUTS = {
  "1": { n: 1, cols: 1, rows: 1, icone: "square", get rotulo() { return tx("layout1"); } },
  "2": { n: 2, cols: 2, rows: 1, icone: "columns", get rotulo() { return tx("layout2"); } },
  "3": { n: 3, cols: 3, rows: 1, icone: "columns3", get rotulo() { return tx("layout3"); } },
  "2x2": { n: 4, cols: 2, rows: 2, icone: "grid", get rotulo() { return tx("layout2x2"); } },
  "2x3": { n: 6, cols: 3, rows: 2, icone: "grid6", get rotulo() { return tx("layout2x3"); } },
};
const capacidade = (layout) => LAYOUTS[layout]?.n || 1;
const emGrade = () => grade.modo > 1;
const painelDe = (tid) => (emGrade() ? grade.paineis.indexOf(tid) : -1);
const FLIP_MS = 220;
const FLIP_CURVA = "cubic-bezier(.16, 1, .3, 1)";

// ---- movimento: mostra o que mudou e para (DESIGN.md, "Motion"). Só posição, escala, opacidade e um realce de fundo ----
const MOV_MS = 240, MOV_CURVA = "cubic-bezier(.22, 1, .36, 1)"; // --lento e --curva-suave
const podeMover = () => !reduzMovimento.matches && document.visibilityState === "visible";
const mover = (no, quadros, ms = MOV_MS) => (no && podeMover() ? no.animate(quadros, { duration: ms, easing: MOV_CURVA }) : null);
/** Entra vindo de (x, y) px, com fade. `de`: opacidade inicial; acima de 0 quando a área inteira troca (de 0, pisca vazia). */
const chegar = (no, { x = 0, y = 0, de = 0, ms = MOV_MS } = {}) => mover(no, [{ opacity: de, transform: `translate(${x}px, ${y}px)` }, { opacity: 1, transform: "none" }], ms);
/** O estado mudou: a célula troca num sopro e a linha tem UM realce, em tinta neutra (âmbar é só de quem espera você).
 *  Várias linhas mudando juntas não acendem em coro: cada uma fica opaca só enquanto desliza. */
const realces = new Map(); // lista → linhas que mudaram nesta passada
function realcarMudanca(linha, celula) {
  if (!podeMover()) return;
  mover(celula, [{ opacity: .3, transform: "scale(.94)" }, { opacity: 1, transform: "none" }], 180);
  const lista = linha.closest("#inicio-geral, ul, ol") || linha;
  if (realces.has(lista)) { realces.get(lista).push(linha); return; }
  realces.set(lista, [linha]);
  queueMicrotask(() => {
    const linhas = realces.get(lista);
    realces.delete(lista);
    // por cima das vizinhas; sem quadro final, volta ao fundo que a linha tem agora (âmbar, se ela passou a esperar você)
    const topo = { backgroundColor: "var(--sup-4)", position: "relative", zIndex: 1 };
    const so = linhas.length === 1;
    for (const l of linhas) l.animate([{ ...topo, offset: 0 }, { ...topo, offset: so ? .3 : .6, easing: "ease-out" }], { duration: so ? 900 : 300 });
  });
}
/** Redesenha e faz cada nó (achado por `chave`) deslizar de onde estava; o que é novo entra com fade. */
function deslizar(raiz, seletor, chave, desenhar) {
  if (!podeMover() || raiz.offsetParent === null) return desenhar();
  // offsetTop é o lugar no layout: um deslize ainda em curso não muda a medida, e redesenhar sem mudar nada não o recomeça
  const lugares = () => $$(seletor, raiz).filter((n) => n.offsetParent !== null).map((n) => [n, n.offsetTop]);
  const antes = new Map(lugares().map(([n, y]) => [chave(n), y]));
  desenhar();
  if (!antes.size) return;
  for (const [n, y] of lugares()) {
    const y0 = antes.get(chave(n));
    if (y0 === undefined) chegar(n, { y: 6 });
    else if (Math.abs(y0 - y) > .5) mover(n, [{ transform: `translateY(${y0 - y}px)` }, { transform: "none" }]);
  }
}

/** Código da linha (k da tabela ESTADOS): aguarda > erro > pronto > ativo = subag > livre > aberta > fim. */
function codigoPartida(t) {
  return classificar(t).k;
}

const desdeDaAba = (t) => (t.info.estado === "ocioso" && t.info.parado_desde) || t.info.estado_desde || t.desdeLocal || null;

/** Abas na ordem do painel: urgência; quem espera há mais tempo primeiro; o resto, a mudança mais recente; a faixa de abas desempata. */
function partidasOrdenadas() {
  const posicao = new Map(ordemAbas().map((id, i) => [id, i]));
  // ATIVO e SUBAG: o carimbo de ENTRADA em N3 (t.n3Desde), não o estado_desde — que muda a cada troca
  // ATIVO↔SUBAG e faria a linha pular a cada task-notification
  const ms = (t, k) => (ehN3(k) && t.n3Desde) || Date.parse(desdeDaAba(t) || "") || 0;
  return [...estado.terminais.values()]
    .map((t) => ({ t, k: codigoPartida(t) }))
    .sort((a, b) => ESTADOS[a.k].ordem - ESTADOS[b.k].ordem
      || (ehN1(a.k) ? ms(a.t, a.k) - ms(b.t, b.k) : ms(b.t, b.k) - ms(a.t, a.k))
      || (posicao.get(a.t.info.tid) ?? 0) - (posicao.get(b.t.info.tid) ?? 0)
      || String(a.t.info.tid).localeCompare(String(b.t.info.tid)));
}

/** Tempo desde a mudança, curto e tabular: agora, 4 min, 2 h, 3 d. */
function tempoCurto(iso) {
  const ms = Date.now() - (Date.parse(iso || "") || NaN);
  if (!(ms >= 0)) return "";
  const m = Math.floor(ms / 60000);
  if (m < 1) return tx("agora");
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  return h < 24 ? `${h} h` : `${Math.floor(h / 24)} d`;
}

/** Título da linha sem o "Projeto · " que o servidor põe no rótulo da aba (o Projeto tem coluna própria). */
function tituloPartida(t) {
  const rot = rotuloAba(t) || "";
  const hub = t.info.hub_nome;
  return hub && rot.startsWith(`${hub} · `) ? rot.slice(hub.length + 3) : rot;
}

function linhaPartida(tid) {
  const b = el("button", { class: "partida", type: "button", "data-tid": tid, draggable: "true", tabindex: "-1" },
    el("span", { class: "pt-cod" }, el("span", { class: "pt-marca", "aria-hidden": "true" }), el("span", { class: "pt-cod-txt" })),
    el("span", { class: "pt-ag", "aria-hidden": "true" }),
    el("span", { class: "pt-textos" }, el("span", { class: "pt-titulo" }), el("span", { class: "pt-projeto" })),
    el("span", { class: "pt-tempo" }));
  b.addEventListener("click", () => ativarAba(tid));
  b.addEventListener("dragstart", (ev) => {
    ev.dataTransfer.effectAllowed = "move";
    ev.dataTransfer.setData("application/x-co-aba", tid);
    document.body.classList.add("arrastando-aba-grade");
  });
  b.addEventListener("dragend", () => document.body.classList.remove("arrastando-aba-grade"));
  return el("li", { "data-tid": tid }, b);
}

/** Arquivos que outra aba do mesmo Projeto também editou há pouco: só quem vê todas as abas pode avisar. */
function seloChoque(t) {
  const n = Number(t.info.choques) || 0;
  if (!n) return null;
  const dica = txp("choqueArquivos", n);
  return el("span", { class: "selo-choque", title: dica, "aria-label": dica }, icone("files"), String(n));
}

function pintarPartida(li, t, k) {
  const b = li.firstChild;
  const i = t.info;
  const p = ESTADOS[k];
  const acesa = ehN1(k); // N1 aceso enquanto o estado durar; visitar não apaga
  const rotulo = rotuloEstado(t, k);
  const titulo = tituloPartida(t);
  const tempo = tempoCurto(desdeDaAba(t));
  const painel = painelDe(i.tid);
  const g = grupoDaAba(i.tid);
  const cor = corDaAba(t);
  const sig = JSON.stringify([k, rotulo, titulo, i.hub_nome, tempo, i.cli, i.modo, i.cli_nome, estado.abaAtiva === i.tid, painel, detalheDe(i), faltaResposta(t) && i.pergunta.texto, g?.nome ?? null, g?.destacado ?? null, cor.e, cor.c, sigSubagentes(t), sigTunel(t), i.segundo_plano?.shells || 0, idiomaAtual(), window.BotsAba?.sig(t), i.choques || 0, i.fila?.length]);
  if (b.dataset.sig === sig) return;
  pintarCorProjeto(b, cor);
  pintarTunelPartida(li, t);
  b.dataset.sig = sig;
  if (b.dataset.k && b.dataset.k !== k && b.dataset.k !== "aberta") realcarMudanca(li, $(".pt-cod", b));
  b.dataset.k = k;
  b.classList.toggle("acesa", acesa);
  b.classList.toggle("nova", k === "pronto");
  if (estado.abaAtiva === i.tid) b.setAttribute("aria-current", "true"); else b.removeAttribute("aria-current");
  if (painel >= 0) b.dataset.painel = String(painel + 1); else delete b.dataset.painel;
  $(".pt-cod-txt", b).textContent = p.codigo;
  $(".pt-cod", b).dataset.k = k;
  const ag = $(".pt-ag", b);
  const agSig = `${i.modo}|${i.cli || ""}|${i.cli_nome || ""}`;
  if (ag.dataset.sig !== agSig) {
    ag.dataset.sig = agSig;
    ag.replaceChildren(i.modo === "shell" ? icone("terminal") : glifoAgente({ cli: i.cli, nome: i.cli_nome }));
  }
  $(".pt-titulo", b).textContent = titulo;
  // projeto (com o quadradinho da cor dele) · grupo da aba — clicar leva ao grupo certo; ↳ subagente rodando; ⧉ n em 2º plano
  const sub = chipsSubagentes(t, "pt-sub");
  const naFila = i.fila?.length ? txp("filaN", i.fila.length) : ""; // pedidos esperando o agente; os recados do túnel têm o balão deles
  $(".pt-projeto", b).replaceChildren(...[
    el("span", { class: "pt-cor", "aria-hidden": "true" }),
    el("span", { class: "pt-hub" }, i.hub_nome || ""),
    g && !sub ? el("span", { class: "pt-grupo" }, g.destacado ? icone("external") : null, g.nome) : null,
    sub,
    turnoCortado(t) ? el("span", { class: "pt-cortado" }, tx("rotEstCortado")) : null,
    faltaResposta(t) ? el("span", { class: "pt-cortado", title: i.pergunta.texto }, tx("rotEstPergunta")) : null,
    naFila ? el("span", { class: "pt-fila" }, naFila) : null,
    window.BotsAba?.rostos(t),
    seloChoque(t),
    seloSegundoPlano(t, "pt-plano")].filter(Boolean));
  $(".pt-tempo", b).textContent = tempo;
  const agente = i.modo === "shell" ? tx("terminal") : nomeAgente(t);
  const noGrupo = g ? tx("noGrupo", { nome: g.nome }) : "";
  const subTxt = textoSubagentes(t);
  const planoTxt = [naFila, textoSegundoPlano(t)].filter(Boolean).join(", ");
  b.title = `${titulo}\n${rotulo}${desdeDaAba(t) ? tx("desde", { dataAbsoluta: dataAbsoluta(desdeDaAba(t)) }) : ""}\n${agente}${i.hub_nome ? ` · ${i.hub_nome}` : ""}${noGrupo ? ` · ${noGrupo}` : ""}${subTxt ? `\n${subTxt}` : ""}${planoTxt ? `\n${planoTxt}` : ""}${detalheDe(i) ? `\n${detalheDe(i)}` : ""}`;
  b.setAttribute("aria-label", `${titulo}, ${rotulo}${tempo && tempo !== tx("agora") ? ` ${tx("haTempo", { tempo })}` : ""}, ${agente}${i.hub_nome ? `, ${i.hub_nome}` : ""}${noGrupo ? `, ${noGrupo}` : ""}${subTxt ? `, ${subTxt}` : ""}${planoTxt ? `, ${planoTxt}` : ""}${painel >= 0 ? tx("painel", { v: painel + 1 }) : ""}`);
}

function renderPartidas() {
  const ul = $("#partidas-lista");
  if (!ul) return;
  const itens = partidasOrdenadas();
  const sig = JSON.stringify([estado.abaAtiva, grade.modo, grade.paineis, assinaturaGrupos(), idiomaAtual(),
    itens.map(({ t, k }) => [t.info.tid, k, rotuloEstado(t, k), tituloPartida(t), t.info.hub_nome, tempoCurto(desdeDaAba(t)), t.info.cli, t.info.modo, detalheDe(t.info), corDaAba(t).e, sigSubagentes(t), sigTunel(t), t.info.segundo_plano?.shells || 0, window.BotsAba?.sig(t), t.info.choques || 0, faltaResposta(t) && t.info.pergunta.texto, t.info.fila?.length])]);
  if (sig === estado.assinaturaPartidas) return;
  estado.assinaturaPartidas = sig;
  $("#partidas-vazia").hidden = itens.length > 0;
  $("#partidas-contador").textContent = itens.length ? String(itens.length) : "";

  // FLIP: posição antes, reordena reaproveitando os nós (a identidade da linha não muda), anima a diferença
  const animar = !reduzMovimento.matches && ul.offsetParent !== null && ul.children.length > 0;
  const antes = new Map();
  if (animar) for (const li of ul.children) antes.set(li.dataset.tid, li.getBoundingClientRect().top);
  const existentes = new Map([...ul.children].map((li) => [li.dataset.tid, li]));
  const focado = document.activeElement?.closest?.(".partida")?.dataset.tid;
  const ficam = new Set();
  itens.forEach(({ t, k }, idx) => {
    const tid = t.info.tid;
    ficam.add(tid);
    const li = existentes.get(tid) || linhaPartida(tid);
    pintarPartida(li, t, k);
    // régua mais forte entre "pede atenção" (N1 + N2) e o resto; sem título de seção
    li.classList.toggle("corte", idx > 0 && nivelDe(itens[idx - 1].k) <= 2 && nivelDe(k) > 2);
    if (ul.children[idx] !== li) ul.insertBefore(li, ul.children[idx] || null);
  });
  for (const [tid, li] of existentes) if (!ficam.has(tid)) li.remove();
  // foco itinerante: Tab entra na linha em foco, senão na aba atual, senão na primeira
  const botoes = $$(".partida", ul);
  const daVez = botoes.find((b) => b.dataset.tid === focado) || botoes.find((b) => b.dataset.tid === estado.abaAtiva) || botoes[0];
  for (const b of botoes) b.tabIndex = b === daVez ? 0 : -1;
  if (focado && document.activeElement !== daVez && daVez?.dataset.tid === focado) daVez.focus({ preventScroll: true });

  if (!animar) return;
  for (const li of ul.children) {
    const y0 = antes.get(li.dataset.tid);
    if (y0 === undefined) {
      li.animate([{ opacity: 0 }, { opacity: 1 }], { duration: FLIP_MS, easing: FLIP_CURVA });
      continue;
    }
    const dy = y0 - li.getBoundingClientRect().top;
    if (Math.abs(dy) > 0.5) li.animate([{ transform: `translateY(${dy}px)` }, { transform: "translateY(0)" }], { duration: FLIP_MS, easing: FLIP_CURVA });
  }
}

// setas navegam nas Partidas; Enter/Espaço abrem (é um botão); Delete fecha a aba
$("#partidas-lista").addEventListener("keydown", (ev) => {
  const botoes = $$("#partidas-lista .partida");
  const i = botoes.indexOf(document.activeElement);
  if (i < 0) return;
  let alvo = null;
  if (ev.key === "ArrowDown") alvo = botoes[Math.min(botoes.length - 1, i + 1)];
  else if (ev.key === "ArrowUp") alvo = botoes[Math.max(0, i - 1)];
  else if (ev.key === "Home") alvo = botoes[0];
  else if (ev.key === "End") alvo = botoes[botoes.length - 1];
  else if (ev.key === "Delete") { ev.preventDefault(); fecharTerminal(botoes[i].dataset.tid); return; }
  if (!alvo) return;
  ev.preventDefault();
  for (const b of botoes) b.tabIndex = b === alvo ? 0 : -1;
  alvo.focus();
});

/** Ctrl+Shift+A: a próxima aba que pede atenção — N1 (aguarda, erro) e depois N2 (pronto), na ordem das Partidas. SUBAG fica fora. */
function irParaProximaAguardando() {
  const fila = partidasOrdenadas().filter(({ k }) => nivelDe(k) <= 2);
  if (!fila.length) return toast(tx("nadaEsperandoVoce"), "info", { duracao: 2200 });
  const i = fila.findIndex(({ t }) => t.info.tid === estado.abaAtiva);
  ativarAba(fila[(i + 1) % fila.length].t.info.tid);
}

/** Contagem por código de um conjunto de abas (a mesma classificação das Partidas). */
function contarEstados(abas) {
  const n = Object.fromEntries(ORDEM_ESTADOS.map((k) => [k, 0]));
  for (const t of abas) if (t) n[codigoPartida(t)]++;
  return n;
}

/** "2 aguardando, 1 erro, 3 prontas": só o que pede atenção (N1 + N2) de um conjunto de abas; "" se nada. */
function resumoGrupo(abas, sep = ", ") {
  const n = contarEstados(abas);
  return [n.aguarda && txp("aguardando", n.aguarda), n.erro && txp("erros", n.erro), n.pronto && txp("prontas", n.pronto)].filter(Boolean).join(sep);
}

/** Quando o limite de uso volta (o mais tarde entre as abas paradas por ele); null = nenhuma. */
function limiteAtual() {
  const v = [...estado.terminais.values()].filter((t) => t.info.vivo && t.info.estado === "limite").map((t) => t.info.limite_volta_em).filter(Boolean);
  return v.sort().pop() || null;
}

/** Linha da marca: "2 aguardando · 1 erro · 3 prontas · 6 ativas" (ativas = ATIVO + SUBAG). */
function renderResumoVivo() {
  const n = contarEstados(estado.terminais.values());
  const ativo = n.ativo + n.subag;
  const abertas = estado.terminais.size - n.fim - n.parada;
  const partes = [];
  if (n.aguarda) partes.push(el("span", { class: "rv-aviso" }, txp("aguardando", n.aguarda)));
  if (n.erro) partes.push(el("span", { class: "rv-erro" }, txp("erros", n.erro)));
  if (n.pronto) partes.push(el("span", { class: "rv-pronto" }, txp("prontas", n.pronto)));
  if (ativo) partes.push(el("span", {}, txp("ativas", ativo)));
  const volta = n.limite ? horaDaVolta(limiteAtual()) : "";
  if (n.limite) partes.push(el("span", { title: tx("rvLimiteDica") }, txp("rvLimite", n.limite, { hora: volta })));
  if (!partes.length && abertas) partes.push(el("span", {}, txp("abasAbertas", abertas)));
  if (!partes.length) partes.push(el("span", {}, estado.hubs.length ? txp("projetos", estado.hubs.length) : tx("nenhumProjetoAinda")));
  const sig = JSON.stringify([n.aguarda, n.erro, n.pronto, ativo, n.limite, volta, abertas, estado.hubs.length, idiomaAtual()]);
  const alvo = $("#resumo-vivo");
  if (alvo.dataset.sig === sig) return;
  alvo.dataset.sig = sig;
  alvo.replaceChildren(...partes.flatMap((p, i) => (i ? [" · ", p] : [p])));
}

/**
 * Cor do Projeto (GET /api/hubs: cor = tema escuro, cor_claro = tema claro; o servidor já resolve o padrão).
 * Aparece só como BORDA (aba, chip de grupo, moldura do painel) e marca (Partidas, avatar); estado nunca.
 */
function corDoHub(h) {
  return h && h.cor ? { e: h.cor, c: h.cor_claro || h.cor } : { e: null, c: null };
}
function corDaAba(t) {
  const i = t?.info || {};
  if (i.hub_cor) return { e: i.hub_cor, c: i.hub_cor_claro || i.hub_cor };
  return corDoHub(estado.hubs.find((h) => h.id === i.hub_id));
}
/** --cp-e / --cp-c no elemento; o CSS escolhe pelo tema (.tem-cor { --cp }). Valores de faixa (degradê em degraus) também servem. */
function pintarCorProjeto(n, cor) {
  if (!n) return;
  if (cor?.e) {
    n.style.setProperty("--cp-e", cor.e);
    n.style.setProperty("--cp-c", cor.c || cor.e);
    n.classList.add("tem-cor");
  } else {
    n.style.removeProperty("--cp-e");
    n.style.removeProperty("--cp-c");
    n.classList.remove("tem-cor");
  }
}

function renderHubs() {
  renderResumoVivo();
  renderPartidas();
  pintarBotaoNovaConversa();
  const lista = estado.hubs;
  const assinatura = JSON.stringify([estado.hubAtual?.id ?? null, estado.vista, lista.map((h) => [h.id, h.nome, h.pasta, h.cor, h.cor_claro]), idiomaAtual()]);
  $("#hubs-contador").textContent = estado.hubs.length ? String(estado.hubs.length) : "";
  $("#hubs-vazio").hidden = estado.hubs.length > 0 || projetosRecolhidos();
  if (assinatura === estado.assinaturaHubs) { estado.pendente.hubs = false; return; }
  if (menuAberto()) { estado.pendente.hubs = true; return; }
  estado.pendente.hubs = false;
  estado.assinaturaHubs = assinatura;

  const ul = $("#lista-hubs");
  const focado = document.activeElement?.closest?.("li[data-hub-id]")?.dataset.hubId;
  const focadoMais = document.activeElement?.classList.contains("hub-mais");
  ul.replaceChildren();
  for (const h of lista) {
    const atual = estado.vista === "projeto" && estado.hubAtual?.id === h.id;
    const mais = el("button", { class: "btn-icone btn-icone-xs hub-mais", type: "button", "aria-label": tx("acoesProjeto", { nome: h.nome }), title: tx("acoes") }, icone("more"));
    ligarBotaoMenu(mais, () => ({ itens: itensMenuHub(h), titulo: h.nome }));
    // "+" no hover: nova conversa neste Projeto com o agente de sempre (o menu ⋯ tem os outros agentes)
    const nova = el("button", {
      class: "btn-icone btn-icone-xs hub-nova escrita", type: "button",
      "aria-label": tx("novaConversaEm", { nome: h.nome }), title: tx("novaConversaEm", { nome: h.nome }),
      onclick: (ev) => { ev.stopPropagation(); abrirTerminal("novo", null, h.id, { cli: cliPreferido(h.id) }); },
    }, icone("plus"));
    // avatar na cor do Projeto (a mesma da borda das abas e dos painéis)
    const avatar = el("span", { class: "hub-inicial", "aria-hidden": "true" }, (h.nome.trim()[0] || "?").toUpperCase());
    pintarCorProjeto(avatar, corDoHub(h));
    ul.append(
      el("li", { "data-hub-id": String(h.id) },
        el("button", {
          class: "hub-item", type: "button", title: `${h.nome}\n${h.pasta}`, "aria-current": atual ? "true" : undefined,
          onclick: () => selecionarHub(h.id),
        },
          avatar,
          el("span", { class: "hub-li-nome" }, h.nome),
        ),
        nova,
        mais,
      ),
    );
  }
  if (focado) {
    const li = $(`li[data-hub-id="${focado}"]`, ul);
    if (li) (focadoMais ? $(".hub-mais", li) : $(".hub-item", li))?.focus({ preventScroll: true });
  }
}

function itensMenuHub(h) {
  return [
    { rotulo: tx("novaConversaNesteProjeto"), icone: "plus", filhos: itensMenuAgentes(h.id) },
    { rotulo: tx("terminal"), icone: "terminal", acao: () => abrirTerminal("shell", null, h.id) },
    { separador: true },
    { rotulo: tx("abrirVsCode"), icone: "code", acao: () => abrirExterno("vscode", h.pasta) },
    { rotulo: tx("abrirExplorer"), icone: "folder", acao: () => abrirExterno("pasta", h.pasta) },
    { separador: true },
    { rotulo: tx("renomearOuTrocarPasta"), icone: "edit", acao: () => abrirDialogoHub(h) },
    { rotulo: tx("copiarCaminho"), icone: "copy", local: true, acao: () => copiar(h.pasta, tx("caminhoCopiado")) },
    { separador: true },
    { rotulo: tx("removerLista"), icone: "trash", perigo: true, acao: () => removerHub(h) },
  ];
}

async function removerHub(h) {
  const ok = await confirmar({
    titulo: tx("removerLista2", { nome: h.nome }),
    mensagem: tx("pastaConversasContinuamSeuComputador"),
    ok: tx("removerLista3"), perigo: true,
  });
  if (!ok) return;
  // vizinho na lista (o de baixo, senão o de cima) para o caso de o removido ser o atual
  const i = estado.hubs.findIndex((x) => x.id === h.id);
  const vizinho = estado.hubs[i + 1] || estado.hubs[i - 1] || null;
  const eraAtual = estado.hubAtual?.id === h.id;
  try {
    await api("DELETE", `/api/hubs/${h.id}`);
  } catch (e) {
    return toast(e.message, "erro");
  }
  if (leitor.hubId === h.id) fecharLeitor();
  try {
    await carregarHubs();
  } catch (e) {
    toast(e.message, "erro");
  }
  toast(tx("saiuLista", { nome: h.nome }), "ok");
  if (eraAtual) {
    // prefere o hub em que o usuário estava antes (ex.: adicionou um hub, olhou e removeu)
    const existe = (x) => x && estado.hubs.find((y) => y.id === x.id);
    const anterior = estado.hubs.find((x) => x.id === estado.hubAnterior);
    const proximo = anterior || (existe(vizinho) ? vizinho : estado.hubs[0]);
    if (proximo) {
      await selecionarHub(proximo.id, { noInicio: estado.vista === "geral" });
      $(`li[data-hub-id="${proximo.id}"] .hub-item`)?.focus({ preventScroll: true });
    } else {
      estado.hubAtual = null;
      armazenamento.apagar("co-hub");
      renderPainel();
      renderHubs();
    }
  } else {
    // outro hub estava aberto: continua nele; o foco volta para ele na lateral
    const atual = estado.hubAtual && $(`li[data-hub-id="${estado.hubAtual.id}"] .hub-item`);
    if (atual && (!document.activeElement || document.activeElement === document.body)) atual.focus({ preventScroll: true });
  }
}

/** O Início de todos os Projetos (a aba Início, Alt+0, "‹ Início" na página do Projeto). */
function irParaInicio() {
  if (estado.vista !== "geral") {
    estado.vista = "geral";
    fecharLeitor({ focarLinha: false });
    estado.editando?.terminar(false);
    renderPainel();
    renderHubs();
    if (estado.abaAtiva === "painel") chegar($("#inicio-geral"), { x: -10, de: .4 });
  }
  ativarAba("painel", { carregar: false });
  $("#painel").scrollTop = 0;
}
/** A página do Projeto atual, para quem precisa da lista de conversas (leitor, "ver no histórico"). */
function mostrarPaginaDoProjeto() {
  if (estado.vista === "projeto") return;
  estado.vista = "projeto";
  renderPainel();
  renderHubs();
  renderSessoes();
}

/** `noInicio`: só escolhe o Projeto da "Nova conversa" (partida do app); a tela fica no Início. */
async function selecionarHub(id, { noInicio = false } = {}) {
  const mudou = estado.hubAtual?.id !== id;
  const doInicio = !noInicio && estado.vista === "geral" && estado.abaAtiva === "painel";
  if (mudou && estado.hubAtual) estado.hubAnterior = estado.hubAtual.id;
  if (mudou && leitor.aberto && leitor.hubId !== id) fecharLeitor();
  estado.hubAtual = estado.hubs.find((h) => h.id === id) || null;
  if (!noInicio) estado.vista = "projeto";
  armazenamento.gravar("co-hub", String(id));
  if (mudou && ehWorkspace(estado.hubAtual)) carregarAgentesWs(id, { forcar: true }); // as pastas mudam fora do app
  if (mudou) {
    estado.editando?.terminar(false);
    estado.sessoes = [];
    estado.grupos = [];
    estado.selecao.clear();
    estado.ancora = null;
    estado.sessoesCarregadas = false;
  }
  renderHubs();
  renderPainel();
  ativarAba("painel", { carregar: false });
  if (doInicio) chegar($("#painel-hub"), { x: 10, de: .4 }); // sentido contrário ao da volta
  await carregarSessoes({ skeleton: mudou, manual: true });
}

/** Caminho com a pasta do usuário abreviada: C:\\Users\\fulano\\Projetos → ~\\Projetos. */
const caminhoCurto = (p) => String(p || "").replace(/^[A-Za-z]:\\Users\\[^\\]+/i, "~");

function renderPainel() {
  const h = estado.hubAtual;
  $("#painel-vazio").hidden = !!h;
  const geral = estado.vista === "geral" && !!h;
  $("#inicio-geral").hidden = !geral;
  $("#painel-hub").hidden = !h || geral;
  $("#btn-vazio-novo-hub").hidden = false;
  $("#painel-vazio h2").textContent = estado.hubs.length ? tx("escolhaProjeto") : tx("comeceAdicionandoProjeto");
  if (!h) return;
  $("#hub-nome").textContent = h.nome;
  $("#hub-pasta").textContent = caminhoCurto(h.pasta);
  $("#hub-pasta").title = ehWorkspace(h) ? tx("wsPastaPrincipalDica", { pasta: h.pasta }) : h.pasta;
  const resumoWs = $("#hub-ws-resumo");
  resumoWs.hidden = !ehWorkspace(h);
  resumoWs.textContent = ehWorkspace(h) ? txp("wsResumo", (h.pastas || []).length) : "";
  renderAgentesWs();
  pintarBotaoNovaConversa();
  atualizarTituloJanela();
}

// lista de Projetos: recolhível (a paleta Ctrl+K é a busca)
const CHAVE_PROJETOS = "co-projetos-recolhido";
function projetosRecolhidos() { return armazenamento.ler(CHAVE_PROJETOS) === "1"; }
function aplicarProjetosRecolhidos() {
  const r = projetosRecolhidos();
  $("#projetos-toggle").setAttribute("aria-expanded", r ? "false" : "true");
  $("#projetos").classList.toggle("recolhida", r);
  $("#lista-hubs").hidden = r;
  $("#hubs-vazio").hidden = r || estado.hubs.length > 0;
}
$("#projetos-toggle").addEventListener("click", () => {
  armazenamento.gravar(CHAVE_PROJETOS, projetosRecolhidos() ? "0" : "1");
  aplicarProjetosRecolhidos();
});
aplicarProjetosRecolhidos();

$("#lista-hubs").addEventListener("keydown", (ev) => {
  if (ev.key !== "ArrowDown" && ev.key !== "ArrowUp" && ev.key !== "Home" && ev.key !== "End") return;
  const itens = $$("#lista-hubs .hub-item");
  const i = itens.indexOf(document.activeElement);
  if (i < 0) return;
  ev.preventDefault();
  if (ev.key === "Home") return itens[0].focus();
  if (ev.key === "End") return itens[itens.length - 1].focus();
  itens[Math.max(0, Math.min(itens.length - 1, i + (ev.key === "ArrowDown" ? 1 : -1)))].focus();
});

// =========================================================================
// sessões — renderizadas por grupos (onda 2: agrupamento) e por diff
// =========================================================================
const ROTULO_ORIGEM = { get novo() { return tx("nova"); }, get resume() { return tx("retomada"); }, get fork() { return tx("copia"); }, get externa() { return tx("foraApp"); }, get shell() { return tx("terminal2"); } };
const DICA_ORIGEM = {
  get novo() { return tx("abertaPeloAppComoConversa"); },
  get resume() { return tx("retomadaPeloApp"); },
  get fork() { return tx("duplicadaOutraConversaPeloApp"); },
  get externa() { return tx("iniciadaForaApp"); },
};

// ---- paleta dos grupos (a cor fica gravada como chave; o CSS resolve por tema) ----
const PALETA = [
  { chave: "laranja", get nome() { return tx("laranja"); } },
  { chave: "ambar", get nome() { return tx("ambar"); } },
  { chave: "verde", get nome() { return tx("verde"); } },
  { chave: "ciano", get nome() { return tx("ciano"); } },
  { chave: "azul", get nome() { return tx("azul"); } },
  { chave: "roxo", get nome() { return tx("roxo"); } },
  { chave: "rosa", get nome() { return tx("rosa"); } },
  { chave: "cinza", get nome() { return tx("cinza"); } },
];
const CORES = new Set(PALETA.map((c) => c.chave));

/** Aplica a cor do grupo num elemento (chave da paleta; hex vindo da API também serve). */
function pintarCor(n, cor) {
  if (cor && CORES.has(cor)) {
    n.dataset.cor = cor;
    n.style.removeProperty("--cor-grupo");
  } else if (cor && /^#[0-9a-f]{3,8}$/i.test(cor)) {
    n.dataset.cor = "hex";
    n.style.setProperty("--cor-grupo", cor);
  } else {
    n.dataset.cor = "";
    n.style.removeProperty("--cor-grupo");
  }
}

const acharSessao = (sid) => estado.sessoes.find((x) => x.session_id === sid) || null;
const acharGrupo = (gid) => estado.grupos.find((g) => g.id === gid) || null;
/** Grupo efetivo da sessão (id órfão cai em "Sem grupo"). */
const grupoDe = (s) => (s.grupo_id != null && acharGrupo(s.grupo_id) ? s.grupo_id : null);
const mostrarArquivadas = () => $("#chk-arquivadas").checked;
const sessoesVisiveis = () => estado.sessoes.filter((s) => mostrarArquivadas() || !s.arquivada);
const chaveSemGrupo = () => `co-sem-grupo-recolhido:${estado.hubAtual?.id ?? ""}`;
const semGrupoRecolhido = () => armazenamento.ler(chaveSemGrupo()) === "1";
const linhaDoSid = (sid) => $(`#tabela-sessoes tr.linha[data-sid="${CSS.escape(sid)}"]`);
const cabecalhoDoGrupo = (gid) => $(`#tabela-sessoes tr.grupo-cab[data-gid="${gid}"]`);
const plural = (n, um, varios) => (n === 1 ? um : varios.replace("#", String(n)));

/**
 * Mudança otimista em voo: descarta o GET que já saiu (traria o estado antigo)
 * e segura o polling até terminar; no fim, sincroniza com o servidor.
 */
async function mutar(fn) {
  estado.mutando++;
  estado.reqSessoes++;
  try {
    return await fn();
  } finally {
    estado.mutando--;
    if (!estado.mutando) {
      clearTimeout(estado.timerSinc);
      estado.timerSinc = setTimeout(() => carregarSessoes(), 300);
    }
  }
}

async function carregarSessoes({ skeleton = false, manual = false } = {}) {
  const h = estado.hubAtual;
  if (!h) return;
  if (estado.mutando && !manual) return;
  const req = ++estado.reqSessoes;
  const externas = $("#chk-externas").checked;
  const arquivadas = mostrarArquivadas();
  const btn = $("#btn-atualizar");
  if (manual) btn.classList.add("girando");
  if (skeleton) renderSkeleton();
  try {
    // em sequência: chamadas simultâneas disputam a conexão SQLite do backend
    const lista = await api("GET", `/api/hubs/${h.id}/sessoes?externas=${externas}&arquivadas=${arquivadas}`);
    const grupos = await api("GET", `/api/hubs/${h.id}/grupos`);
    if (req !== estado.reqSessoes || estado.hubAtual?.id !== h.id) return;
    estado.sessoes = lista;
    for (const s of lista) { s._hub = h.id; estado.cacheSessoes.set(s.session_id, s); }
    estado.grupos = grupos;
    estado.sessoesCarregadas = true;
  } catch (e) {
    if (req !== estado.reqSessoes) return;
    // no polling o erro não vira toast a cada 5 s; só em ação do usuário
    if (manual || !estado.sessoesCarregadas) toast(e.message, "erro");
    if (!estado.sessoesCarregadas) { estado.sessoes = []; estado.sessoesCarregadas = true; }
  } finally {
    if (manual) btn.classList.remove("girando");
  }
  renderSessoes({ forcar: skeleton, soSeMudou: !manual && !skeleton });
  acompanharLeitor();
}

function sessaoAbertaAqui(sid) {
  if (!sid) return null;
  for (const t of estado.terminais.values()) if (t.info.session_id === sid && t.info.vivo) return t;
  return null;
}

/**
 * Seções do histórico: os grupos na ordem do hub e "Sem grupo" por último
 * (o legado v1 é todo sem grupo e empurraria os grupos — e os alvos de drop — para longe;
 * a sessão mais recente já aparece em "Retomar última"). Sem grupos: uma seção sem cabeçalho.
 */
function agruparSessoes(lista) {
  if (!estado.grupos.length) return [{ chave: "sem", titulo: null, grupo: null, recolhido: false, sessoes: lista }];
  const por = new Map(estado.grupos.map((g) => [g.id, []]));
  const sem = [];
  for (const s of lista) (por.get(s.grupo_id) || sem).push(s);
  const secoes = estado.grupos.map((g) => ({ chave: `g:${g.id}`, titulo: g.nome, grupo: g, recolhido: !!g.recolhido, sessoes: por.get(g.id) }));
  secoes.push({ chave: "sem", titulo: tx("semTopico"), grupo: null, recolhido: semGrupoRecolhido(), sessoes: sem });
  return secoes;
}

function renderSkeleton() {
  const tabela = $("#tabela-sessoes");
  $$("tbody", tabela).forEach((tb) => tb.remove());
  const tb = el("tbody", { "data-grupo": "_carregando", "aria-busy": "true" });
  const larguras = [[62, 30], [48, 22], [70, 26], [40, 18]];
  for (const [a, b] of larguras) {
    tb.append(el("tr", { class: "linha-skeleton", "aria-hidden": "true" },
      el("td", { class: "col-sessao" }, el("span", { class: "skeleton", style: `width:${a}%` }), el("span", { class: "skeleton", style: `width:${b}%;margin-top:8px;height:8px` })),
      el("td", { class: "col-agente" }, el("span", { class: "skeleton", style: "width:96px" })),
      el("td", { class: "col-quando" }, el("span", { class: "skeleton", style: "width:70px" })),
      el("td", { class: "col-turnos" }, el("span", { class: "skeleton", style: "width:24px;margin-left:auto" })),
      el("td", { class: "col-acoes" }, el("span", { class: "skeleton", style: "width:28px;height:24px;margin-left:auto;border-radius:var(--raio-xs)" })),
    ));
  }
  tabela.append(tb);
  $("#sessoes-vazio").hidden = true;
  $("#sessoes-contador").textContent = "";
  // os números e a "última" do projeto anterior não valem para este
  $("#desc-ultima").replaceChildren();
  $("#btn-ultima").disabled = true;
  $("#btn-ultima").title = "";
  $("#rotulo-ultima").textContent = tx("retomarUltima");
  estado.assinaturaHistorico = ""; // o esqueleto apagou as linhas: o próximo render desenha tudo
}

/** "encerrando…" vale até o SessionEnd chegar (encerrada_em) ou 30 s depois de fechar a aba. */
function sessaoEncerrando(s) {
  const t0 = estado.encerrando.get(s.session_id);
  if (!t0) return false;
  if (s.encerrada_em || Date.now() - t0 > 30000) { estado.encerrando.delete(s.session_id); return false; }
  return true;
}

/** Status da linha: com aba viva, o mesmo estado (e cor) da aba. */
function statusSessao(s, aberta) {
  if (aberta) {
    const i = aberta.info;
    const desde = desdeDaAba(aberta) ? tx("desde", { dataAbsoluta: dataAbsoluta(desdeDaAba(aberta)) }) : "";
    const det = detalheDe(i) ? `\n${detalheDe(i)}` : "";
    // da tabela única: o mesmo código e rótulo da célula (os badges st-* foram aposentados; só a dica é usada)
    const k = codigoPartida(aberta);
    const rotulo = rotuloEstado(aberta, k);
    if (estadoDaAba(aberta) === "claude_saiu") {
      return { classe: `st-${k}`, k, rotulo, vivo: true,
        dica: tx("abaAbertaMasSaiuTerminal", { nomeAgente: nomeAgente(aberta), motivoSaida: motivoSaida(i.saida?.motivo, i.saida?.codigo), v: i.saida?.em ? ` (${dataAbsoluta(i.saida.em)})` : "", v2: capsDaAba(aberta).retomar ? tx("laRetomarMesmaAba") : "" }) };
    }
    const plano = textoSegundoPlano(aberta);
    return { classe: `st-${k}`, k, rotulo, vivo: true, dica: tx("abaAberta", { textoEstado: textoEstado(aberta), desde, det: (plano ? `\n${plano}` : "") + det }) };
  }
  if (sessaoEncerrando(s)) return { classe: "st-encerrando", rotulo: tx("encerrando"), dica: tx("abaFechadaEsperandoAgenteRegistrar") };
  if (s.encerrada_em) return { classe: "st-encerrada", rotulo: tx("fechada2"), dica: tx("fechada3", { dataAbsoluta: dataAbsoluta(s.encerrada_em) }) };
  if (s.origem === "externa") return { classe: "st-externa", rotulo: "—", dica: tx("conversaExternaAppNaoRegistra") };
  return { classe: "st-sem-fim", rotulo: tx("semFimRegistrado"), curto: tx("semFim"), dica: tx("agenteNaoRegistrouFimProcesso") };
}

/** Rótulo do status com uma forma curta para colunas estreitas (ex.: leitor aberto) — nunca trunca com "…". */
function rotuloStatus(st) {
  if (!st.curto) return el("span", { class: "st-rotulo" }, st.rotulo);
  return el("span", { class: "st-rotulo" }, el("span", { class: "st-longo" }, st.rotulo), el("span", { class: "st-curto", "aria-hidden": "true" }, st.curto));
}

function assinaturaSessao(s, aberta) {
  const i = aberta?.info;
  return JSON.stringify([
    s.titulo, s.origem, s.ultimo_evento_em, s.iniciada_em, s.encerrada_em, s.n_checkpoints, s.n_prompts,
    s.pai_session_id, i?.tid || null, quando(s.ultimo_evento_em || s.iniciada_em), !!s.arquivada,
    s.git_branch, s.detached, s.modelo, s.pr_url, s.pr_numero, s.custo_usd, s.linhas_mais, s.linhas_menos, s.cli || null,
    // estado vivo da aba e "encerrando…" (sem isso a linha não se redesenha)
    i ? [i.estado, i.estado_desde, quando(i.estado_desde), i.precisa_de_voce, detalheDe(i), i.vivo, abaNaoVista(aberta), i.claude_ativo, i.saida?.motivo, i.saida?.em, codigoPartida(aberta), i.segundo_plano?.shells || 0] : null,
    sessaoEncerrando(s),
  ]);
}

// custo continua em US$ (é o que o agente estima), formatado no idioma ativo
const fmtUsd = formatadorIntl((l) => new Intl.NumberFormat(l, { style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2 }));

const dicaCusto = () => tx("estimativaCalculadaPeloProprioAgente");

/** Soma de custo_usd (null quando nenhuma sessão tem custo). */
function somaCusto(lista) {
  let total = 0, n = 0;
  for (const s of lista) if (typeof s.custo_usd === "number") { total += s.custo_usd; n++; }
  return n ? { total, n } : null;
}

/** "HEAD" fora de repositório não é branch: o backend novo manda null (+ `detached` com o SHA curto). */
function branchDaSessao(s) {
  if (s.git_branch && s.git_branch !== "HEAD") return { nome: s.git_branch, dica: tx("branch", { git_branch: s.git_branch }) };
  if (s.detached) return { nome: String(s.detached).slice(0, 8), dica: tx("headDestacado", { detached: s.detached }), destacado: true };
  return null;
}

/**
 * Chips da linha, sempre na mesma ordem e cada um com o seu ícone:
 * branch · PR · modelo · +/− · US$. O que a sessão não tem é omitido; a ordem nunca muda.
 */
function chipsContexto(s) {
  const chips = [];
  const br = branchDaSessao(s);
  if (br) {
    chips.push(el("span", { class: "meta-chip meta-branch" + (br.destacado ? " destacado" : ""), title: br.dica },
      icone("branch"), el("span", {}, br.nome)));
  }
  if (s.pr_url) {
    chips.push(el("button", {
      class: "meta-chip meta-pr", type: "button", draggable: "false",
      title: tx("abrirNavegador", { pr_url: s.pr_url }), "aria-label": tx("abrirPrNavegador", { v: s.pr_numero ?? "" }),
      onclick: (ev) => { ev.stopPropagation(); abrirExterno("url", s.pr_url); },
    }, icone("pr"), el("span", {}, s.pr_numero ? `#${s.pr_numero}` : "PR")));
  }
  if (s.linhas_mais || s.linhas_menos) {
    const mais = fmtInteiro.format(s.linhas_mais ?? 0), menos = fmtInteiro.format(s.linhas_menos ?? 0);
    chips.push(el("span", { class: "meta-chip meta-diff", title: tx("linhasAlteradasPeloAgente", { mais, menos }) },
      el("span", { class: "mais" }, `+${mais}`), el("span", { class: "menos" }, `−${menos}`)));
  }
  if (typeof s.custo_usd === "number" && s.custo_usd > 0) {
    chips.push(el("span", { class: "meta-chip meta-custo", title: `≈ ${fmtUsd.format(s.custo_usd)} — ${dicaCusto()}` },
      el("span", {}, fmtUsd.format(s.custo_usd))));
  }
  return chips;
}

/** Assinatura de tudo que renderSessoes desenha: igual à anterior = nada a fazer no DOM. */
function assinaturaHistorico(lista) {
  return JSON.stringify([
    estado.hubAtual?.id ?? null, estado.sessoesCarregadas, conexao.fora, estado.clis.length,
    estado.grupos.map((g) => [g.id, g.nome, g.cor ?? null, !!g.recolhido, g.ordem ?? null]), semGrupoRecolhido(),
    lista.map((s) => [s.session_id, s.grupo_id ?? null, assinaturaSessao(s, sessaoAbertaAqui(s.session_id))]),
  ]);
}

function renderSessoes({ forcar = false, soSeMudou = false } = {}) {
  if (!forcar && interacaoAberta()) { estado.pendente.sessoes = true; return; }
  estado.pendente.sessoes = false;
  const lista = sessoesVisiveis();
  const sigHistorico = assinaturaHistorico(lista);
  // só o polling sai cedo: os outros chamadores podem estar repondo estado local (seleção, edição, leitor)
  if (soSeMudou && !forcar && sigHistorico === estado.assinaturaHistorico) return;
  estado.assinaturaHistorico = sigHistorico;
  const ativas = lista.filter((s) => !s.arquivada);

  // cabeçalho do hub: última sessão (arquivada não conta)
  const ultima = ativas[0];
  const btnUltima = $("#btn-ultima");
  btnUltima.disabled = !ultima;
  const abertaUltima = ultima && sessaoAbertaAqui(ultima.session_id);
  $("#rotulo-ultima").textContent = abertaUltima ? tx("irUltima") : tx("retomarUltima");
  btnUltima.title = ultima ? `${abertaUltima ? tx("irAba") : tx("retomar")}: ${ultima.titulo || ultima.session_id}` : tx("nenhumaConversaRetomar");
  // metadado numa linha: caminho · ramo (da conversa mais recente que tem) · N conversas · ≈ custo
  const desc = $("#desc-ultima");
  const partes = [];
  const comRamo = ativas.find((s) => branchDaSessao(s));
  const ramo = comRamo ? branchDaSessao(comRamo) : null;
  if (ramo) partes.push(el("span", { title: ramo.dica }, icone("branch"), ramo.nome));
  if (estado.sessoesCarregadas && ativas.length) partes.push(el("span", {}, txp("conversas", ativas.length)));
  // custo total (conversas à vista; arquivadas só contam quando mostradas)
  const custoHub = somaCusto(lista);
  if (custoHub && custoHub.total > 0) {
    partes.push(el("span", {
      id: "hub-custo", class: "hub-custo",
      title: tx("somaCustoRegistrado", { dica: dicaCusto(), plural: txp("conversas", custoHub.n) }),
    }, `≈ ${fmtUsd.format(custoHub.total)}`));
  }
  desc.replaceChildren(...partes);
  // contador = linhas à vista (com "Mostrar arquivadas", inclui as arquivadas)
  const cont = $("#sessoes-contador");
  const nArq = lista.length - ativas.length;
  cont.textContent = estado.sessoesCarregadas && lista.length ? String(lista.length) : "";
  cont.title = nArq ? `${txp("ativas", ativas.length)} + ${txp("arquivadas", nArq)}` : "";
  const comGrupos = estado.grupos.length > 0;
  const semNada = estado.sessoesCarregadas && lista.length === 0 && !comGrupos;
  $("#sessoes-vazio").hidden = !semNada;
  $(".historico").classList.toggle("vazio", semNada);

  const tabela = $("#tabela-sessoes");
  tabela.classList.toggle("com-grupos", comGrupos);
  const secoes = lista.length || comGrupos ? agruparSessoes(lista) : [];
  // linhas reaproveitadas entre seções (mover de grupo não recria a linha)
  const existentes = new Map($$("tr.linha", tabela).map((tr) => [tr.dataset.sid, tr]));
  const ativo = document.activeElement;
  const focoSid = ativo?.closest?.("tr.linha")?.dataset.sid;
  const focoCab = ativo?.closest?.("tr.grupo-cab") ? ativo.closest("tbody")?.dataset.grupo : null;
  const chaves = new Set(secoes.map((g) => g.chave));
  for (const tb of $$("tbody", tabela)) if (!chaves.has(tb.dataset.grupo)) tb.remove();

  let anterior = $("thead", tabela);
  for (const g of secoes) {
    let tb = $(`tbody[data-grupo="${CSS.escape(g.chave)}"]`, tabela);
    if (!tb) tb = el("tbody", { "data-grupo": g.chave, id: `secao-${g.chave.replace(":", "-")}` });
    if (anterior.nextElementSibling !== tb) anterior.after(tb);
    anterior = tb;
    renderGrupo(tb, g, existentes, comGrupos);
  }
  for (const tr of existentes.values()) tr.remove();

  const semFoco = !document.activeElement || document.activeElement === document.body;
  if (semFoco && focoSid) linhaDoSid(focoSid)?.focus({ preventScroll: true });
  else if (semFoco && focoCab) $(`tbody[data-grupo="${CSS.escape(focoCab)}"] > tr.grupo-cab`, tabela)?.focus({ preventScroll: true });

  // a seleção vale só para o que está à vista
  const visiveis = new Set($$("tr.linha", tabela).map((tr) => tr.dataset.sid));
  for (const sid of estado.selecao) if (!visiveis.has(sid)) estado.selecao.delete(sid);
  aplicarSelecao();
  marcarLinhaLida(); // a linha pode ter sido recriada: reaplica a marca do leitor
  ajustarColspan();
  for (const t of estado.terminais.values()) pintarPasse(t); // modelo, ramo e custo também vêm do histórico
  if (conexao.fora) pintarOffline(); // linhas recriadas e o "Retomar a última" (fora da tabela)
}

/**
 * Cabeçalho de grupo e área vazia ocupam a largura toda. colspan fixo em 6 cria colunas
 * fantasmas quando a container query esconde Origem/Turnos/Status (a coluna Sessão encolhe).
 */
function ajustarColspan() {
  const tabela = $("#tabela-sessoes");
  const n = $$("thead th", tabela).filter((th) => getComputedStyle(th).display !== "none").length || 5;
  let mudou = false;
  for (const c of $$("tr.grupo-cab > th, tr.grupo-vazio > td", tabela)) if (c.colSpan !== n) { c.colSpan = n; mudou = true; }
  // Chromium (table-layout: fixed) não recalcula a largura das células que mudaram de colspan:
  // ao fechar o leitor os cabeçalhos de grupo ficavam com a largura do modo leitor até recarregar.
  // Alternar o table-layout força a tabela a refazer as colunas (só quando algo mudou).
  if (mudou) {
    rolagemSemFecharMenuAte = Date.now() + 400; // o relayout pode mexer na rolagem: não é o usuário rolando
    const painel = $("#painel");
    const topo = painel.scrollTop;
    tabela.style.tableLayout = "auto";
    void tabela.offsetWidth;
    tabela.style.tableLayout = "";
    if (painel.scrollTop !== topo) painel.scrollTop = topo;
  }
}
new ResizeObserver(() => ajustarColspan()).observe($(".tabela-wrap"));

function renderGrupo(tb, g, existentes, comGrupos) {
  const recolhido = comGrupos && g.recolhido;
  let cab = $(":scope > tr.grupo-cab", tb);
  if (comGrupos) {
    if (!cab) { cab = el("tr", { class: "grupo-cab", tabindex: "0", "aria-level": "1" }); tb.prepend(cab); }
    atualizarCabecalho(cab, g, tb);
  } else if (cab) { cab.remove(); cab = null; }

  let cursor = cab;
  const nivel = comGrupos ? "2" : "1";
  for (const s of recolhido ? [] : g.sessoes) {
    const aberta = sessaoAbertaAqui(s.session_id);
    const sig = assinaturaSessao(s, aberta);
    let tr = existentes.get(s.session_id);
    existentes.delete(s.session_id);
    if (!tr || tr.dataset.sig !== sig) {
      const novo = linhaSessao(s, aberta);
      novo.dataset.sig = sig;
      if (tr) {
        const tinhaFoco = tr.contains(document.activeElement);
        tr.replaceWith(novo);
        if (tinhaFoco) novo.focus({ preventScroll: true });
      }
      tr = novo;
    }
    if (tr.getAttribute("aria-level") !== nivel) tr.setAttribute("aria-level", nivel);
    const esperado = cursor ? cursor.nextElementSibling : tb.firstElementChild;
    if (esperado !== tr) { if (cursor) cursor.after(tr); else tb.prepend(tr); }
    cursor = tr;
  }

  // grupo vazio: área que também serve de alvo do arraste
  let vazio = $(":scope > tr.grupo-vazio", tb);
  if (comGrupos && !recolhido && g.sessoes.length === 0) {
    const texto = g.grupo
      ? tx("arrasteConversasCaOuUse")
      : tx("nenhumaConversaForaTopicosArraste");
    if (!vazio) {
      vazio = el("tr", { class: "grupo-vazio", "aria-level": "2" },
        el("td", { colspan: "6" }, el("div", { class: "zona-vazia" }, icone(g.grupo ? "folder-move" : "inbox"), el("span", {}, texto))));
    } else $(".zona-vazia span", vazio).textContent = texto;
    const esperado = cursor ? cursor.nextElementSibling : tb.firstElementChild;
    if (esperado !== vazio) { if (cursor) cursor.after(vazio); else tb.prepend(vazio); }
  } else vazio?.remove();
  tb.toggleAttribute("data-recolhido", recolhido);
}

function atualizarCabecalho(cab, g, tb) {
  const gg = g.grupo;
  const n = g.sessoes.filter((s) => !s.arquivada).length;
  const nArq = g.sessoes.length - n;
  const custo = somaCusto(g.sessoes);
  cab.setAttribute("aria-expanded", g.recolhido ? "false" : "true");
  cab.setAttribute("aria-controls", tb.id);
  const sig = JSON.stringify([g.chave, g.titulo, gg?.cor ?? null, !!g.recolhido, n, nArq, custo && Math.round(custo.total * 100), custo?.n]);
  if (cab.dataset.sig === sig) return;
  cab.dataset.sig = sig;

  const focoDentro = cab.contains(document.activeElement) && document.activeElement !== cab;
  cab.classList.toggle("sem-grupo", !gg);
  if (gg) {
    cab.dataset.gid = String(gg.id);
    cab.draggable = true;
    pintarCor(cab, gg.cor);
  } else {
    delete cab.dataset.gid;
    cab.draggable = false;
    pintarCor(cab, null);
  }
  const rotuloN = txp("conversas", n) + (nArq ? `, ${txp("arquivadas", nArq)}` : "");
  cab.setAttribute("aria-label", `${g.titulo}, ${rotuloN}${g.recolhido ? tx("recolhido") : ""}`);

  const acoes = el("span", { class: "grupo-acoes" });
  if (gg) {
    acoes.append(el("button", {
      class: "btn-icone", type: "button", "data-grupo-acao": "continuar", tabindex: "-1", disabled: n === 0,
      "aria-label": tx("novaConversaResumoTopico", { nome: gg.nome }),
      title: n ? tx("novaConversaResumoDasConversas") : tx("topicoNaoTemConversasContinuar"),
      onclick: (ev) => { ev.stopPropagation(); abrirDialogoContinuar(gg.id); },
    }, icone("resume")));
  }
  const mais = el("button", { class: "btn-icone grupo-mais", type: "button", "aria-label": tx("acoesTopico", { titulo: g.titulo }), title: tx("acoesTopico2") }, icone("more"));
  ligarBotaoMenu(mais, () => {
    cab.classList.add("menu-aberto");
    const grupo = gg ? acharGrupo(gg.id) : null;
    if (gg && !grupo) return null;
    return { itens: grupo ? itensMenuGrupo(grupo) : itensMenuSemGrupo(), titulo: grupo ? grupo.nome : tx("semTopico"), aoFechar: () => cab.classList.remove("menu-aberto") };
  });
  acoes.append(mais);

  const bolinha = gg ? el("span", { class: "bolinha", "aria-hidden": "true" }) : icone("inbox", "ic grupo-ic");
  cab.replaceChildren(
    el("th", { colspan: "6", scope: "rowgroup" },
      el("div", { class: "grupo-conteudo" },
        icone("grip", "ic grupo-grip"),
        el("button", {
          class: "grupo-toggle", type: "button", tabindex: "-1", "aria-hidden": "true",
          title: g.recolhido ? tx("expandir") : tx("recolher"),
        }, icone("chevron")),
        bolinha,
        el("span", { class: "grupo-nome", title: gg ? tx("duploCliqueOuF2Renomear", { nome: gg.nome }) : undefined }, g.titulo),
        el("span", { class: "contador", title: rotuloN }, String(n)),
        nArq ? el("span", { class: "grupo-extra" }, `+${txp("arquivadas", nArq)}`) : null,
        custo ? el("span", {
          class: "custo-total custo-grupo",
          title: tx("somaTopicoCustoRegistrado", { plural: txp("conversas", custo.n), dica: dicaCusto() }),
        }, `≈ ${fmtUsd.format(custo.total)}`) : null,
        acoes,
      ),
    ),
  );
  if (focoDentro) cab.focus({ preventScroll: true });
}

function nomeDoCli(id) {
  const c = id || CLI_PADRAO;
  return cliPorId(c)?.nome || (c === CLI_PADRAO ? "Claude Code" : c);
}

function linhaSessao(s, aberta) {
  const st = statusSessao(s, aberta);
  const titulo = s.titulo || "";
  const caps = capsDaSessao(s);
  const cliId = s.cli || CLI_PADRAO;
  const nomeCli = nomeDoCli(cliId);
  const modelo = s.modelo ? s.modelo.replace(/^claude-/, "") : null;
  const externa = s.origem === "externa";
  const copia = s.origem === "fork" || !!s.pai_session_id;
  // conversa iniciada fora do app não tem pontos registrados: conta os pedidos no arquivo (aproximado)
  const msgs = externa
    ? (s.n_prompts != null ? el("span", { title: tx("contagemAproximada") }, `~${s.n_prompts}`) : el("span", { "aria-label": tx("semContagem") }, "—"))
    : String(s.n_checkpoints ?? 0);
  const tipo = aberta ? st.k : null;

  const mais = el("button", { class: "btn-icone btn-mais", type: "button", "aria-label": tx("maisAcoesConversa"), title: tx("maisAcoes") }, icone("more"));
  const tr = el("tr", {
    class: "linha" + (aberta ? " linha-aberta" : "") + (tipo === "aguarda" ? " precisa" : tipo === "erro" ? " erro" : "") + (s.arquivada ? " arquivada" : ""),
    tabindex: "0", draggable: "true",
    "data-sid": s.session_id, "aria-label": (titulo || tx("conversaNova")) + (aberta ? `, ${st.rotulo}` : "") + (s.arquivada ? " (arquivada)" : ""),
    "aria-selected": estado.selecao.has(s.session_id) ? "true" : "false",
  },
    // estado: a mesma célula do painel de Partidas, só com aba aberta (clique vai para a aba)
    el("td", { class: "col-estado" }, aberta ? celulaCodigo(tipo, {
      tag: "button", attrs: {
        type: "button", draggable: "false", title: tx("cliqueIrAba", { dica: st.dica }), "aria-label": tx("irAba2", { v: st.rotulo }),
        onclick: (ev) => { ev.stopPropagation(); ativarAba(aberta.info.tid); },
      },
    }) : null),
    el("td", { class: "col-sessao" },
      el("div", { class: "titulo-linha" },
        glifoAgente({ cli: cliId, nome: nomeCli }, "ag-glifo-inline"),
        el("div", {
          class: "titulo-sessao" + (titulo ? "" : " sem-titulo"),
          title: tx("duploCliqueOuF2Renomear2", { v: titulo || tx("conversaNova") }),
        }, titulo || tx("conversaNova")),
        copia ? el("span", { class: "selo-copia", title: s.pai_session_id ? tx("copiaDe", { pai_session_id: s.pai_session_id }) : tx("copiaOutraConversa") }, tx("copia")) : null,
        externa ? el("span", { class: "selo-fora", title: tx("iniciadaForaApp"), role: "img", "aria-label": tx("iniciadaForaApp") }, icone("log-in")) : null,
        !temEstadoDeTurno(caps) ? seloBasico() : null),
      el("div", { class: "meta-sessao" },
        el("button", {
          class: "id-sessao", type: "button", title: tx("cliqueCopiar", { session_id: s.session_id }),
          "aria-label": tx("copiarIdConversa", { session_id: s.session_id }), draggable: "false",
          onclick: (ev) => { ev.stopPropagation(); copiarId(s.session_id); },
        }, s.session_id.slice(0, 8), icone("copy")),
        s.pai_session_id ? el("button", {
          class: "pai-sessao", type: "button", title: tx("copiaCliqueVerOriginal", { pai_session_id: s.pai_session_id }),
          onclick: (ev) => { ev.stopPropagation(); irParaSessao(s.pai_session_id); },
        }, icone("fork"), tx("de", { v: s.pai_session_id.slice(0, 8) })) : null,
        s.arquivada ? el("span", { class: "badge arquivada", title: tx("arquivadaDesarquivePeloMenuConversa") }, icone("archive"), tx("arquivada")) : null,
        el("span", { class: "quando-inline" }, elTempo(s.ultimo_evento_em || s.iniciada_em)),
        ...chipsContexto(s),
      ),
    ),
    el("td", { class: "col-agente" },
      el("div", { class: "agente-cel", title: [nomeCli, s.modelo].filter(Boolean).join(" · ") },
        glifoAgente({ cli: cliId, nome: nomeCli }),
        el("span", { class: "agente-textos" }, nomeCli, modelo ? el("span", { class: "agente-modelo" }, ` · ${modelo}`) : null))),
    el("td", { class: "col-quando" }, elTempo(s.ultimo_evento_em || s.iniciada_em)),
    el("td", { class: "num col-turnos" }, msgs),
    el("td", { class: "col-acoes" },
      el("div", { class: "acoes-linha" },
        aberta
          ? el("button", { class: "btn-fantasma btn-sm acao-hover", type: "button", title: tx("irAbaDestaConversa"), "aria-label": tx("irAba3"), onclick: () => ativarAba(aberta.info.tid) }, icone("arrow-right"), el("span", { class: "rotulo-btn" }, tx("irAba3")))
          : caps.retomar ? el("button", { class: "btn-fantasma btn-sm acao-hover escrita", type: "button", title: tx("retomarEstaConversaNumaAba"), "aria-label": tx("retomar"), onclick: () => abrirTerminal("resume", s.session_id) }, icone("resume"), el("span", { class: "rotulo-btn" }, tx("retomar"))) : null,
        caps.ler_conversa ? el("button", {
          class: "btn-icone btn-ver acao-hover", type: "button", title: tx("lerConversaEnterSemIniciar"), "aria-label": tx("lerConversa"),
          onclick: (ev) => { ev.stopPropagation(); abrirLeitor(s.session_id, estado.hubAtual?.id); },
        }, icone("eye")) : null,
        caps.bifurcar ? el("button", { class: "btn-icone btn-bifurcar acao-hover escrita", type: "button", title: tx("duplicarAbreCopiaDestaConversa"), "aria-label": tx("duplicar"), onclick: () => abrirTerminal("fork", s.session_id) }, icone("fork")) : null,
        mais,
      ),
    ),
  );
  ligarBotaoMenu(mais, () => {
    tr.classList.add("menu-aberto");
    const atual = acharSessao(s.session_id) || s;
    return { itens: itensMenuSessao(atual), titulo: atual.titulo || tx("conversaNova"), aoFechar: () => tr.classList.remove("menu-aberto") };
  });
  return tr;
}

function irParaSessao(sid) {
  let tr = linhaDoSid(sid);
  const s = acharSessao(sid);
  if (!tr && s) {
    // origem num grupo recolhido: expande e tenta de novo
    const gid = grupoDe(s);
    if (gid != null && acharGrupo(gid)?.recolhido) { alternarGrupo(gid, false); tr = linhaDoSid(sid); }
    else if (gid == null && semGrupoRecolhido() && estado.grupos.length) { alternarSemGrupo(false); tr = linhaDoSid(sid); }
  }
  if (!tr) return toast(tx("conversaOrigemNaoEstaNesta"), "info");
  tr.scrollIntoView({ block: "center", behavior: "smooth" });
  tr.classList.remove("destaque");
  void tr.offsetWidth;
  tr.classList.add("destaque");
  tr.focus({ preventScroll: true });
}

function realcar(n) {
  if (!n) return;
  n.classList.remove("destaque");
  void n.offsetWidth;
  n.classList.add("destaque");
}

// ---- menus -----------------------------------------------------------------

function itensMenuSessao(s) {
  const aberta = sessaoAbertaAqui(s.session_id);
  const externa = s.origem === "externa";
  const sid = s.session_id;
  const caps = capsDaSessao(s);
  return [
    caps.ler_conversa ? { rotulo: tx("lerConversa"), icone: "eye", atalho: "Enter", dica: tx("leConversaSemIniciarAgente"), acao: () => abrirLeitor(sid, estado.hubAtual?.id), restaurarFoco: false } : null,
    aberta
      ? { rotulo: tx("irAba3"), icone: "arrow-right", local: true, acao: () => ativarAba(aberta.info.tid), restaurarFoco: false }
      : caps.retomar ? { rotulo: tx("retomar"), icone: "resume", acao: () => abrirTerminal("resume", sid), restaurarFoco: false } : null,
    caps.bifurcar ? { rotulo: tx("duplicar"), icone: "fork", dica: tx("abreCopiaDestaConversaOriginal"), acao: () => abrirTerminal("fork", sid), restaurarFoco: false } : null,
    caps.ler_conversa ? { rotulo: tx("voltarPonto"), icone: "flag", desabilitado: externa, dica: externa ? tx("conversaIniciadaForaAppNao") : tx("pontosConversaFimCadaMensagem"), acao: () => verCheckpoints(s) } : null,
    { separador: true },
    { rotulo: tx("renomear"), icone: "edit", atalho: "F2", acao: () => editarTituloSessao(sid) },
    { rotulo: tx("moverPara"), icone: "folder-move", filhos: itensMover([sid]) },
    s.arquivada
      ? { rotulo: tx("desarquivar"), icone: "unarchive", acao: () => arquivarSessoes([sid], false) }
      : { rotulo: tx("arquivar"), icone: "archive", dica: tx("someListaPadraoMostrarArquivadas"), acao: () => arquivarSessoes([sid], true) },
    { separador: true },
    s.pr_url ? { rotulo: tx("abrirPrNavegador2", { v: s.pr_numero ? ` #${s.pr_numero}` : "" }), icone: "pr", acao: () => abrirExterno("url", s.pr_url) } : null,
    estado.hubAtual ? {
      rotulo: tx("abrirPasta"), icone: "external", filhos: [
        { rotulo: "VS Code", icone: "code", acao: () => abrirExterno("vscode", estado.hubAtual.pasta) },
        { rotulo: "Explorer", icone: "folder", acao: () => abrirExterno("pasta", estado.hubAtual.pasta) },
      ],
    } : null,
    { rotulo: tx("copiarIdConversa2"), icone: "copy", local: true, acao: () => copiarId(sid) },
    {
      rotulo: tx("copiar"), icone: "copy", local: true, filhos: [
        caps.retomar && (s.cli || CLI_PADRAO) === CLI_PADRAO ? { rotulo: tx("comandoRetomada"), icone: "terminal", local: true, acao: () => copiar(`claude --resume ${sid}`, tx("comandoCopiado")) } : null,
        caps.bifurcar && (s.cli || CLI_PADRAO) === CLI_PADRAO ? { rotulo: tx("comandoDuplicar"), icone: "fork", local: true, acao: () => copiar(`claude --resume ${sid} --fork-session`, tx("comandoCopiado")) } : null,
        { rotulo: tx("titulo"), icone: "edit", local: true, desabilitado: !s.titulo, acao: () => copiar(s.titulo || "", tx("tituloCopiado")) },
        s.pai_session_id ? { rotulo: tx("idConversaOrigem"), icone: "fork", local: true, acao: () => copiarId(s.pai_session_id) } : null,
      ],
    },
  ];
}

/** Destinos de "Mover para": grupos com cor, "Sem grupo" e "Novo grupo…". O atual vem marcado. */
function itensMover(ids) {
  const atuais = new Set(ids.map((sid) => { const s = acharSessao(sid); return s ? grupoDe(s) : null; }));
  const unico = atuais.size === 1 ? [...atuais][0] : undefined;
  const itens = estado.grupos.map((g) => ({
    rotulo: g.nome, cor: g.cor ?? "", marcado: unico === g.id, desabilitado: unico === g.id,
    dica: unico === g.id ? tx("jaEstaNesteTopico") : undefined,
    acao: () => moverSessoes(ids, g.id),
  }));
  if (itens.length) itens.push({ separador: true });
  itens.push({
    rotulo: tx("semTopico"), icone: "inbox", marcado: unico === null, desabilitado: unico === null,
    dica: unico === null ? tx("jaEstaForaTopicos") : undefined, acao: () => moverSessoes(ids, null),
  });
  itens.push({ separador: true });
  itens.push({ rotulo: tx("novoTopico"), icone: "folder-plus", acao: () => abrirDialogoGrupo({ ids }) });
  return itens;
}

function menuSelecao() {
  const ids = [...estado.selecao];
  const todasArq = ids.every((sid) => acharSessao(sid)?.arquivada);
  return {
    titulo: txp("conversasSelecionadas", ids.length),
    itens: [
      { rotulo: tx("moverPara"), icone: "folder-move", filhos: itensMover(ids) },
      { rotulo: tx("novoTopicoSelecao"), icone: "folder-plus", acao: () => abrirDialogoGrupo({ ids }) },
      todasArq
        ? { rotulo: tx("desarquivar2", { length: ids.length }), icone: "unarchive", acao: () => arquivarSessoes(ids, false) }
        : { rotulo: tx("arquivar2", { length: ids.length }), icone: "archive", acao: () => arquivarSessoes(ids, true) },
      { separador: true },
      { rotulo: tx("limparSelecao"), icone: "x", atalho: "Esc", local: true, acao: () => limparSelecao() },
    ],
  };
}

/** Sessões não arquivadas do grupo (é o que o "Continuar assunto" condensa). */
const conversasDoGrupo = (gid) => estado.sessoes.filter((s) => s.grupo_id === gid && !s.arquivada).length;

function itensMenuGrupo(g) {
  const i = estado.grupos.findIndex((x) => x.id === g.id);
  const n = conversasDoGrupo(g.id);
  return [
    {
      rotulo: tx("novaConversaResumoTopico2"), icone: "resume", desabilitado: n === 0,
      dica: n ? tx("conversaNovaResumoDasConversas") : tx("topicoNaoTemConversasContinuar"),
      acao: () => abrirDialogoContinuar(g.id), restaurarFoco: false,
    },
    { separador: true },
    { rotulo: tx("renomear"), icone: "edit", atalho: "F2", acao: () => editarNomeGrupo(g.id) },
    {
      rotulo: tx("cor"), icone: "palette",
      filhos: [
        ...PALETA.map((c) => ({ rotulo: c.nome, cor: c.chave, marcado: g.cor === c.chave, acao: () => mudarCorGrupo(g.id, c.chave) })),
        { separador: true },
        { rotulo: tx("semCor"), cor: "", marcado: !g.cor, acao: () => mudarCorGrupo(g.id, null) },
      ],
    },
    { rotulo: g.recolhido ? tx("expandir2") : tx("recolher2"), icone: "chevron", atalho: g.recolhido ? "→" : "←", acao: () => alternarGrupo(g.id) },
    { rotulo: tx("subir"), icone: "arrow-up", atalho: "Alt ↑", desabilitado: i <= 0, acao: () => moverGrupoPorTeclado(g.id, -1) },
    { rotulo: tx("descer"), icone: "arrow-down", atalho: "Alt ↓", desabilitado: i < 0 || i >= estado.grupos.length - 1, acao: () => moverGrupoPorTeclado(g.id, 1) },
    { separador: true },
    { rotulo: tx("novaConversaNesteTopico"), icone: "plus", dica: tx("conversaNovaSemContextoJa"), acao: () => abrirClaudeNoGrupo(g.id), restaurarFoco: false },
    { separador: true },
    { rotulo: tx("excluirTopico"), icone: "trash", perigo: true, acao: () => excluirGrupo(g.id) },
  ];
}

function itensMenuSemGrupo() {
  const recolhido = semGrupoRecolhido();
  return [
    { rotulo: recolhido ? tx("expandir2") : tx("recolher2"), icone: "chevron", atalho: recolhido ? "→" : "←", acao: () => alternarSemGrupo() },
    { rotulo: tx("novoTopico"), icone: "folder-plus", acao: () => abrirDialogoGrupo({}) },
  ];
}

function abrirMenuDoCabecalho(cab, x, y) {
  const gid = cab.dataset.gid ? Number(cab.dataset.gid) : null;
  const g = gid != null ? acharGrupo(gid) : null;
  if (gid != null && !g) return;
  cab.classList.add("menu-aberto");
  abrirMenuContexto(x, y, g ? itensMenuGrupo(g) : itensMenuSemGrupo(), {
    gatilho: cab, titulo: g ? g.nome : tx("semTopico"), aoFechar: () => cab.classList.remove("menu-aberto"),
  });
}

// ---- desfazer / refazer ----------------------------------------------------------
//   Pilha por hub (últimas 20 ações), independente do toast: Ctrl+Z desfaz, Ctrl+Shift+Z / Ctrl+Y refaz.
//   Entrada: { rotulo, desfazer: async () => {}, refazer: async () => {} } — as funções lançam em erro.
const DESFAZER_MAX = 20;
const pilhasDesfazer = new Map(); // hub_id -> { desfazer: [], refazer: [], ocupado }

function pilhaDoHub(hubId = estado.hubAtual?.id) {
  if (hubId == null) return null;
  if (!pilhasDesfazer.has(hubId)) pilhasDesfazer.set(hubId, { desfazer: [], refazer: [], ocupado: false });
  return pilhasDesfazer.get(hubId);
}

/** Empilha uma ação desfazível; uma ação nova descarta o que havia para refazer. */
function registrarDesfazer(hubId, entrada) {
  const p = pilhaDoHub(hubId);
  entrada.hubId = hubId;
  p.desfazer.push(entrada);
  if (p.desfazer.length > DESFAZER_MAX) p.desfazer.shift();
  p.refazer = [];
  return entrada;
}

/**
 * Ação desfazível ainda esperando o servidor: Ctrl+Z espera ela terminar (senão desfaria a ação
 * anterior, ou diria "Nada para desfazer", com a última ainda em voo).
 */
function marcarEmVoo(hubId) {
  const p = pilhaDoHub(hubId);
  let fim;
  const promessa = new Promise((r) => { fim = r; });
  p.voo = Promise.all([p.voo, promessa]);
  return fim;
}

const acaoDesfazer = (entrada) => ({ rotulo: tx("desfazer"), icone: "undo", atalho: "Ctrl Z", entrada, fn: () => desfazerAcao(entrada) });

function dispensarToastsDe(entrada) {
  for (const t of $$("#toasts .toast")) if (t._entrada === entrada) t._sair?.();
}

/** Desfaz `entrada` (ou a última do hub atual). Sem nada na pilha: avisa em vez de ficar mudo. */
/** Ctrl+Z / Ctrl+Shift+Z seguidos entram em fila: cada tecla vale uma ação (nenhuma é engolida). */
function enfileirarDesfazer(entrada, fn) {
  const p = pilhaDoHub(entrada?.hubId);
  if (!p) return fn(null, entrada);
  const vez = (p.fila || Promise.resolve()).then(() => p.voo).then(() => fn(p, entrada));
  p.fila = vez.catch(() => {});
  return vez;
}

const desfazerAcao = (entrada = null) => enfileirarDesfazer(entrada, executarDesfazer);
const refazerAcao = (entrada = null) => enfileirarDesfazer(entrada, executarRefazer);

async function executarDesfazer(p, entrada) {
  entrada = entrada || p?.desfazer.at(-1);
  if (!p || !entrada) return toast(tx("nadaDesfazer"), "info", { duracao: 2000 });
  const i = p.desfazer.lastIndexOf(entrada);
  if (i < 0) return; // já desfeita (ex.: botão de um toast antigo)
  p.desfazer.splice(i, 1);
  dispensarToastsDe(entrada);
  p.ocupado = true;
  try {
    await entrada.desfazer();
  } catch (e) {
    p.desfazer.splice(Math.min(i, p.desfazer.length), 0, entrada); // continua desfazível
    return toast(tx("naoFoiPossivelDesfazer", { message: e.message }), "erro");
  } finally {
    p.ocupado = false;
  }
  if (entrada.refazer) p.refazer.push(entrada);
  toast(tx("desfeito", { rotulo: entrada.rotulo }), "ok", {
    duracao: 4200,
    acao: entrada.refazer ? { rotulo: tx("refazer"), icone: "redo", atalho: "Ctrl Shift Z", entrada, fn: () => refazerAcao(entrada) } : null,
  });
}

async function executarRefazer(p, entrada) {
  entrada = entrada || p?.refazer.at(-1);
  if (!p || !entrada) return toast(tx("nadaRefazer"), "info", { duracao: 2000 });
  const i = p.refazer.lastIndexOf(entrada);
  if (i < 0) return;
  p.refazer.splice(i, 1);
  dispensarToastsDe(entrada);
  p.ocupado = true;
  try {
    await entrada.refazer();
  } catch (e) {
    p.refazer.splice(Math.min(i, p.refazer.length), 0, entrada);
    return toast(tx("naoFoiPossivelRefazer", { message: e.message }), "erro");
  } finally {
    p.ocupado = false;
  }
  p.desfazer.push(entrada);
  toast(tx("refeito", { rotulo: entrada.rotulo }), "ok", { duracao: 4200, acao: acaoDesfazer(entrada) });
}

// ---- ações de sessão ---------------------------------------------------------

/** Aplica {sid → grupo} no servidor (e na lista, se for o hub à vista). Lança em erro. */
async function aplicarGrupos(hubId, mapa) {
  const aqui = estado.hubAtual?.id === hubId;
  const porGrupo = new Map();
  for (const [sid, g] of mapa) {
    if (!porGrupo.has(g)) porGrupo.set(g, []);
    porGrupo.get(g).push(sid);
    const s = aqui ? acharSessao(sid) : null;
    if (s) s.grupo_id = g;
  }
  if (aqui) renderSessoes();
  await mutar(async () => {
    for (const [g, ids] of porGrupo) await api("POST", "/api/sessoes/mover", { hub_id: hubId, session_ids: ids, grupo_id: g });
  });
}

async function moverSessoes(ids, gid) {
  const h = estado.hubAtual;
  if (!h || !ids.length) return;
  const destino = gid == null ? null : acharGrupo(gid);
  if (gid != null && !destino) return toast(tx("topicoNaoEncontradoAtualizeHistorico"), "erro");
  const antes = new Map();
  for (const sid of ids) {
    const s = acharSessao(sid);
    antes.set(sid, s ? grupoDe(s) : null);
    if (s) s.grupo_id = gid;
  }
  limparSelecao();
  renderSessoes();
  const fimVoo = marcarEmVoo(h.id);
  try {
    await mutar(() => api("POST", "/api/sessoes/mover", { hub_id: h.id, session_ids: ids, grupo_id: gid }));
  } catch (e) {
    fimVoo();
    for (const [sid, g] of antes) { const s = acharSessao(sid); if (s) s.grupo_id = g; }
    renderSessoes();
    return toast(tx("naoFoiPossivelMover", { message: e.message }), "erro");
  }
  const nome = destino ? `“${destino.nome}”` : tx("semTopico2");
  const depois = new Map(ids.map((sid) => [sid, gid]));
  const entrada = registrarDesfazer(h.id, {
    rotulo: txp("moverConversas", ids.length, { nome }),
    desfazer: () => aplicarGrupos(h.id, antes),
    refazer: () => aplicarGrupos(h.id, depois),
  });
  fimVoo();
  toast(txp("conversasMovidas", ids.length, { nome }), "ok", { acao: acaoDesfazer(entrada) });
  // onde foram parar: linhas (ou o cabeçalho, se o grupo está recolhido)
  const linhas = ids.map(linhaDoSid).filter(Boolean);
  if (linhas.length) linhas.forEach(realcar);
  else realcar(gid != null ? cabecalhoDoGrupo(gid) : $("#tabela-sessoes tbody[data-grupo='sem'] > tr.grupo-cab"));
}

/** Arquiva/desarquiva no servidor (e na lista, se for o hub à vista). Lança em erro (e desfaz o otimista). */
async function aplicarArquivo(hubId, ids, arquivar) {
  const aqui = estado.hubAtual?.id === hubId;
  const antes = new Map();
  if (aqui) {
    for (const sid of ids) {
      const s = acharSessao(sid);
      if (s) { antes.set(sid, !!s.arquivada); s.arquivada = arquivar; }
    }
    renderSessoes();
  }
  try {
    await mutar(async () => {
      try {
        await api("POST", "/api/sessoes/arquivar", { hub_id: hubId, session_ids: ids, arquivada: arquivar });
      } catch (e) {
        if (!e.rotaAusente) throw e;
        // backend sem a rota em lote: um PUT por sessão, em sequência (não disputa o SQLite)
        for (const sid of ids) await api("PUT", `/api/sessoes/${encodeURIComponent(sid)}`, { hub_id: hubId, arquivada: arquivar });
      }
    });
  } catch (e) {
    for (const [sid, v] of antes) { const s = acharSessao(sid); if (s) s.arquivada = v; }
    if (aqui) renderSessoes();
    throw e;
  }
}

async function arquivarSessoes(ids, arquivar) {
  const h = estado.hubAtual;
  if (!h || !ids.length) return;
  limparSelecao();
  const fimVoo = marcarEmVoo(h.id);
  try {
    await aplicarArquivo(h.id, ids, arquivar);
  } catch (e) {
    fimVoo();
    return toast(tx("naoFoiPossivel", { v: arquivar ? tx("arquivar3") : tx("desarquivar3"), message: e.message }), "erro");
  }
  const msg = arquivar
    ? txp("conversasArquivadas", ids.length) + (mostrarArquivadas() ? "" : tx("mostrarArquivadasTrazVolta"))
    : txp("conversasDesarquivadas", ids.length);
  const entrada = registrarDesfazer(h.id, {
    rotulo: arquivar ? txp("arquivarConversas", ids.length) : txp("desarquivarConversas", ids.length),
    desfazer: () => aplicarArquivo(h.id, ids, !arquivar),
    refazer: () => aplicarArquivo(h.id, ids, arquivar),
  });
  fimVoo();
  toast(msg, "ok", { acao: acaoDesfazer(entrada) });
}

async function renomearSessao(sid, novo) {
  const h = estado.hubAtual;
  const s = acharSessao(sid);
  if (!h || !s) return;
  if (!novo && !s.titulo_manual) return; // já está no automático
  const antes = { titulo: s.titulo, titulo_manual: s.titulo_manual };
  const abas = [...estado.terminais.values()].filter((t) => t.info.session_id === sid);
  const titulosAba = abas.map((t) => t.info.titulo_sessao);
  const pintarAbas = (titulo) => {
    // o polling pode trazer o título antigo por alguns segundos: o local vence até o servidor alcançar
    estado.tituloLocal.set(sid, { titulo, ate: Date.now() + 20000 });
    for (const t of abas) { t.info = { ...t.info, titulo_sessao: titulo }; atualizarAba(t); }
    atualizarTituloJanela();
  };
  if (novo) { s.titulo = novo; s.titulo_manual = true; pintarAbas(novo); }
  renderSessoes();
  if (leitor.sid === sid && novo) $("#lt-titulo").textContent = novo;
  try {
    const r = await mutar(() => api("PUT", `/api/sessoes/${encodeURIComponent(sid)}`, { hub_id: h.id, titulo: novo }));
    const s2 = acharSessao(sid);
    if (s2) { s2.titulo = r.titulo; s2.titulo_manual = r.titulo_manual; }
    if (r.titulo) pintarAbas(r.titulo);
    if (leitor.sid === sid && r.titulo) $("#lt-titulo").textContent = r.titulo;
    renderSessoes();
    if (!novo) toast(tx("tituloAutomaticoRestaurado"), "ok", { duracao: 2200 });
  } catch (e) {
    const s2 = acharSessao(sid);
    if (s2) Object.assign(s2, antes);
    abas.forEach((t, k) => { t.info = { ...t.info, titulo_sessao: titulosAba[k] }; atualizarAba(t); });
    renderSessoes();
    toast(tx("naoFoiPossivelRenomear", { message: e.message }), "erro");
  }
}

// ---- ações de grupo ------------------------------------------------------------

async function editarGrupo(gid, campos, erroPrefixo) {
  const g = acharGrupo(gid);
  if (!g) return;
  const antes = Object.fromEntries(Object.keys(campos).map((k) => [k, g[k]]));
  Object.assign(g, campos);
  renderSessoes();
  try {
    await mutar(() => api("PUT", `/api/grupos/${gid}`, campos));
    return true;
  } catch (e) {
    const g2 = acharGrupo(gid);
    if (g2) Object.assign(g2, antes);
    renderSessoes();
    toast(`${erroPrefixo}: ${e.message}`, "erro");
    return false;
  }
}

function alternarGrupo(gid, recolher) {
  const g = acharGrupo(gid);
  if (!g) return;
  const novo = recolher ?? !g.recolhido;
  if (novo === !!g.recolhido) return;
  return editarGrupo(gid, { recolhido: novo }, tx("naoFoiPossivelRecolherExpandir"));
}

function alternarSemGrupo(recolher) {
  const novo = recolher ?? !semGrupoRecolhido();
  armazenamento.gravar(chaveSemGrupo(), novo ? "1" : "0");
  renderSessoes();
}

function alternarSecao(cab, recolher) {
  if (cab.dataset.gid) return alternarGrupo(Number(cab.dataset.gid), recolher);
  return alternarSemGrupo(recolher);
}

const mudarCorGrupo = (gid, cor) => editarGrupo(gid, { cor }, tx("naoFoiPossivelMudarCor"));

async function renomearGrupo(gid, nome) {
  const g = acharGrupo(gid);
  if (!g || !nome || nome === g.nome) return;
  if (estado.grupos.some((x) => x.id !== gid && x.nome === nome)) return toast(tx("jaExisteTopicoChamado", { nome }), "erro");
  await editarGrupo(gid, { nome }, tx("naoFoiPossivelRenomearTopico"));
}

async function reordenarGrupos(ordem) {
  const h = estado.hubAtual;
  if (!h) return;
  const antes = estado.grupos.slice();
  const porId = new Map(antes.map((g) => [g.id, g]));
  estado.grupos = ordem.map((id) => porId.get(id)).filter(Boolean);
  renderSessoes();
  try {
    await mutar(() => api("PUT", `/api/hubs/${h.id}/grupos/ordem`, { ids: ordem }));
  } catch (e) {
    estado.grupos = antes;
    renderSessoes();
    toast(tx("naoFoiPossivelReordenar", { message: e.message }), "erro");
  }
}

async function moverGrupoPorTeclado(gid, delta) {
  const ids = estado.grupos.map((g) => g.id);
  const i = ids.indexOf(gid);
  const j = i + delta;
  if (i < 0 || j < 0 || j >= ids.length) return;
  [ids[i], ids[j]] = [ids[j], ids[i]];
  await reordenarGrupos(ids);
  cabecalhoDoGrupo(gid)?.focus({ preventScroll: false });
}

async function excluirGrupo(gid) {
  const h = estado.hubAtual;
  const g = acharGrupo(gid);
  if (!h || !g) return;
  const n = estado.sessoes.filter((s) => s.grupo_id === gid && !s.arquivada).length;
  const ok = await confirmar({
    titulo: tx("excluirTopico2", { nome: g.nome }),
    mensagem: n
      ? tx("semTopicoNenhumaConversaApagada", { plural: txp("conversasDeleVoltam", n) })
      : tx("topicoEstaVazioNenhumaConversa"),
    ok: tx("excluirTopico3"), perigo: true,
  });
  if (!ok || !acharGrupo(gid)) return;
  let apagado;
  const fimVoo = marcarEmVoo(h.id);
  try {
    apagado = await apagarGrupo(h.id, gid);
  } catch (e) {
    fimVoo();
    return toast(tx("naoFoiPossivelExcluirGrupo", { message: e.message }), "erro");
  }
  // o "refazer" apaga o grupo recriado pelo "desfazer" (que ganha um id novo)
  let gidAtual = gid;
  const entrada = registrarDesfazer(h.id, {
    rotulo: tx("excluirTopico4", { nome: apagado.copia.nome }),
    desfazer: async () => { gidAtual = (await restaurarGrupo(h.id, apagado.copia, apagado.idx, apagado.ids)).id; },
    refazer: async () => { apagado = await apagarGrupo(h.id, gidAtual); },
  });
  fimVoo();
  toast(tx("topicoExcluido", { nome: apagado.copia.nome }), "ok", { acao: acaoDesfazer(entrada) });
}

/** Apaga o grupo (sem confirmar) e devolve o que o desfazer precisa: cópia, posição e membros. Lança em erro. */
async function apagarGrupo(hubId, gid) {
  const aqui = estado.hubAtual?.id === hubId;
  const g = aqui ? acharGrupo(gid) : null;
  const membros = aqui ? estado.sessoes.filter((s) => s.grupo_id === gid) : [];
  // membros inclusive arquivados (a lista padrão não os traz)
  let ids = membros.map((s) => s.session_id);
  let copia = g ? { ...g } : null;
  let idx = aqui ? estado.grupos.findIndex((x) => x.id === gid) : -1;
  try {
    const todas = await api("GET", `/api/hubs/${hubId}/sessoes?externas=false&arquivadas=true`);
    ids = [...new Set(ids.concat(todas.filter((s) => s.grupo_id === gid).map((s) => s.session_id)))];
    if (!copia) {
      const grupos = await api("GET", `/api/hubs/${hubId}/grupos`);
      idx = grupos.findIndex((x) => x.id === gid);
      copia = grupos[idx] ? { ...grupos[idx] } : null;
    }
  } catch {}
  if (!copia) throw new Error(tx("topicoNaoExisteMais"));
  if (aqui && idx >= 0) {
    estado.grupos.splice(idx, 1);
    for (const s of membros) s.grupo_id = null;
    renderSessoes();
  }
  try {
    await mutar(() => api("DELETE", `/api/grupos/${gid}`));
  } catch (e) {
    if (aqui && idx >= 0 && g) {
      estado.grupos.splice(idx, 0, g);
      for (const s of membros) s.grupo_id = gid;
      renderSessoes();
    }
    throw e;
  }
  return { copia, idx: Math.max(0, idx), ids };
}

/** Recria o grupo na mesma posição, com cor, recolhimento e membros. Devolve o grupo novo; lança em erro. */
async function restaurarGrupo(hubId, g, idx, ids) {
  return mutar(async () => {
    const criado = await api("POST", `/api/hubs/${hubId}/grupos`, { nome: g.nome, cor: g.cor ?? null });
    const atuais = (await api("GET", `/api/hubs/${hubId}/grupos`)).map((x) => x.id).filter((id) => id !== criado.id);
    atuais.splice(Math.min(idx, atuais.length), 0, criado.id);
    await api("PUT", `/api/hubs/${hubId}/grupos/ordem`, { ids: atuais });
    if (g.recolhido) await api("PUT", `/api/grupos/${criado.id}`, { recolhido: true });
    if (ids.length) await api("POST", "/api/sessoes/mover", { hub_id: hubId, session_ids: ids, grupo_id: criado.id });
    return criado;
  });
}

async function abrirClaudeNoGrupo(gid) {
  const h = estado.hubAtual;
  const g = acharGrupo(gid);
  if (!h || !g) return;
  // a conversa já nasce no grupo (grupo_id no POST); o backend valida que o grupo é do hub.
  // Só agente com ID de conversa conhecido registra conversa: os básicos não entrariam no Tópico.
  const pref = cliPreferido(h.id);
  const cli = capsDoCli(pref).id_controlavel ? pref : CLI_PADRAO;
  const info = await abrirTerminal("novo", null, h.id, { grupo_id: g.id, cli });
  if (!info) return;
  toast(tx("conversaNovaTopico", { nome: g.nome }), "ok", { duracao: 2400 });
  carregarSessoes();
}

// ---- diálogo "Novo grupo" ------------------------------------------------------

let grupoDialogo = null;

(function montarPaleta() {
  const opcoes = el("div", { class: "paleta-opcoes", role: "radiogroup", "aria-label": tx("corTopico") });
  for (const c of PALETA) {
    const rotulo = el("label", { class: "cor-opcao", title: c.nome },
      el("input", { type: "radio", name: "cor", value: c.chave, "aria-label": c.nome }),
      el("span", { class: "cor-amostra", "aria-hidden": "true" }));
    pintarCor(rotulo, c.chave);
    opcoes.append(rotulo);
  }
  $("#paleta-grupo").append(opcoes);
})();

function abrirDialogoGrupo({ ids = [] } = {}) {
  const h = estado.hubAtual;
  if (!h) return toast(tx("selecioneProjetoPrimeiro"), "info");
  grupoDialogo = { ids: [...ids], hubId: h.id };
  const f = $("#form-grupo");
  f.nome.value = "";
  f.nome.removeAttribute("aria-invalid");
  $("#dlg-grupo-erro").hidden = true;
  $("#dlg-grupo-sub").textContent = ids.length
    ? txp("conversasEscolhidasVaoEle", ids.length)
    : tx("assuntoJuntarConversasDepoisSo", { nome: h.nome });
  $("#btn-salvar-grupo").textContent = ids.length ? tx("criarMover") : tx("criarTopico");
  const usadas = new Set(estado.grupos.map((g) => g.cor));
  const sugerida = PALETA.find((c) => !usadas.has(c.chave)) || PALETA[estado.grupos.length % PALETA.length];
  $(`#paleta-grupo input[value="${sugerida.chave}"]`).checked = true;
  fecharMenuContexto(false);
  $("#dlg-grupo").showModal();
  f.nome.focus();
}

function erroGrupo(msg) {
  const p = $("#dlg-grupo-erro");
  p.textContent = msg;
  p.hidden = false;
  const nome = $("#form-grupo").nome;
  nome.setAttribute("aria-invalid", "true");
  nome.focus();
}

$("#form-grupo").addEventListener("input", (ev) => {
  if (ev.target.name === "nome") { ev.target.removeAttribute("aria-invalid"); $("#dlg-grupo-erro").hidden = true; }
});

$("#form-grupo").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const ctx = grupoDialogo;
  if (!ctx) return;
  const f = ev.target;
  const nome = f.nome.value.trim();
  if (!nome) return erroGrupo(tx("nomeAoTopico"));
  if (estado.hubAtual?.id === ctx.hubId && estado.grupos.some((g) => g.nome === nome)) return erroGrupo(tx("jaExisteTopicoChamadoNeste", { nome }));
  const btn = $("#btn-salvar-grupo");
  btn.disabled = true;
  let g;
  try {
    g = await mutar(() => api("POST", `/api/hubs/${ctx.hubId}/grupos`, { nome, cor: f.cor.value || null }));
  } catch (e) {
    return erroGrupo(e.message);
  } finally {
    btn.disabled = false;
  }
  grupoDialogo = null;
  $("#dlg-grupo").close("ok");
  if (estado.hubAtual?.id !== ctx.hubId) return;
  if (!acharGrupo(g.id)) estado.grupos.push(g);
  if (ctx.ids.length) await moverSessoes(ctx.ids, g.id);
  else {
    renderSessoes();
    toast(tx("topicoCriadoArrasteConversasEle", { nome: g.nome }), "ok");
  }
  const cab = cabecalhoDoGrupo(g.id);
  if (cab) { cab.scrollIntoView({ block: "nearest" }); realcar(cab); if (!ctx.ids.length) cab.focus({ preventScroll: true }); }
});

$("#dlg-grupo").addEventListener("close", () => { grupoDialogo = null; });

// ---- renomear inline -----------------------------------------------------------

/** Troca `alvo` por um campo; Enter salva, Esc cancela, perder o foco salva. */
function editarInline(alvo, { linha, valor, rotulo, placeholder, vazioPermitido, dica, aoSalvar }) {
  if (!alvo || !linha) return;
  estado.editando?.terminar(false);
  fecharMenuContexto(false);
  const input = el("input", {
    class: "editor-inline", type: "text", maxlength: "200", spellcheck: "false", autocomplete: "off",
    "aria-label": rotulo, placeholder, "aria-describedby": dica ? "dica-inline" : undefined,
  });
  input.value = valor;
  const dicaEl = dica ? el("span", { class: "dica-inline", id: "dica-inline" },
    el("kbd", {}, "Enter"), tx("salva"), el("kbd", {}, "Esc"), tx("cancelaVazioVoltaAoTitulo")) : null;
  const meta = dica ? $(".meta-sessao", linha) : null;
  alvo.hidden = true;
  if (meta) meta.hidden = true;
  alvo.after(input);
  if (dicaEl) input.after(dicaEl);
  const eraArrastavel = linha.draggable;
  linha.draggable = false; // selecionar texto no campo não pode arrastar a linha

  let feito = false;
  const terminar = (salvar) => {
    if (feito) return;
    feito = true;
    const novo = input.value.trim();
    const tinhaFoco = document.activeElement === input;
    input.remove();
    dicaEl?.remove();
    alvo.hidden = false;
    if (meta) meta.hidden = false;
    linha.draggable = eraArrastavel;
    estado.editando = null;
    if (tinhaFoco && linha.isConnected) linha.focus({ preventScroll: true });
    if (salvar && novo !== (valor || "").trim() && (novo || vazioPermitido)) {
      Promise.resolve(aoSalvar(novo)).catch((e) => toast(e.message, "erro"));
    }
    setTimeout(aplicarPendentes, 0);
  };
  estado.editando = { terminar, input };

  input.addEventListener("keydown", (ev) => {
    ev.stopPropagation();
    if (ev.key === "Enter") {
      ev.preventDefault();
      if (!input.value.trim() && !vazioPermitido) { input.setAttribute("aria-invalid", "true"); return; }
      terminar(true);
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      terminar(false);
    }
  });
  input.addEventListener("input", () => input.removeAttribute("aria-invalid"));
  input.addEventListener("blur", () => terminar(true));
  for (const tipo of ["click", "dblclick", "mousedown", "dragstart"]) input.addEventListener(tipo, (ev) => ev.stopPropagation());
  input.focus();
  input.select();
}

function editarTituloSessao(sid) {
  const tr = linhaDoSid(sid);
  const s = acharSessao(sid);
  if (!tr || !s) return;
  editarInline($(".titulo-sessao", tr), {
    linha: tr, valor: s.titulo || "", rotulo: tx("tituloConversa"), placeholder: tx("vazioTituloAutomatico"),
    vazioPermitido: true, dica: true, aoSalvar: (novo) => renomearSessao(sid, novo),
  });
}

function editarNomeGrupo(gid) {
  const cab = cabecalhoDoGrupo(gid);
  const g = acharGrupo(gid);
  if (!cab || !g) return;
  editarInline($(".grupo-nome", cab), {
    linha: cab, valor: g.nome, rotulo: tx("nomeTopico", { nome: g.nome }), placeholder: tx("nomeTopico2"),
    vazioPermitido: false, dica: false, aoSalvar: (novo) => renomearGrupo(gid, novo),
  });
}

// ---- seleção múltipla ----------------------------------------------------------

const linhasSelecionadas = () => $$("#tabela-sessoes tr.linha.selecionada");

function aplicarSelecao() {
  for (const tr of $$("#tabela-sessoes tr.linha")) {
    const sel = estado.selecao.has(tr.dataset.sid);
    tr.classList.toggle("selecionada", sel);
    tr.setAttribute("aria-selected", sel ? "true" : "false");
  }
  const n = estado.selecao.size;
  const barra = $("#barra-selecao");
  barra.hidden = n === 0;
  if (!n) return;
  $("#sel-contagem").textContent = txp("conversasSelecionadas", n);
  const todasArq = [...estado.selecao].every((sid) => acharSessao(sid)?.arquivada);
  $("#sel-arquivar-rotulo").textContent = todasArq ? tx("desarquivar") : tx("arquivar");
  $("#sel-arquivar use").setAttribute("href", todasArq ? "#i-unarchive" : "#i-archive");
}

function limparSelecao() {
  estado.selecao.clear();
  aplicarSelecao();
}

function alternarSelecao(sid) {
  if (estado.selecao.has(sid)) estado.selecao.delete(sid);
  else estado.selecao.add(sid);
  estado.ancora = sid;
  aplicarSelecao();
}

function selecionarIntervalo(ate, somar) {
  const ordem = $$("#tabela-sessoes tr.linha").map((tr) => tr.dataset.sid);
  const b = ordem.indexOf(ate);
  if (b < 0) return;
  let a = ordem.indexOf(estado.ancora);
  if (a < 0) { a = b; estado.ancora = ate; }
  if (!somar) estado.selecao.clear();
  for (const sid of ordem.slice(Math.min(a, b), Math.max(a, b) + 1)) estado.selecao.add(sid);
  aplicarSelecao();
}

function selecionarTodas() {
  for (const tr of $$("#tabela-sessoes tr.linha")) estado.selecao.add(tr.dataset.sid);
  aplicarSelecao();
}

ligarBotaoMenu($("#sel-mover"), () => (estado.selecao.size ? { itens: itensMover([...estado.selecao]), titulo: tx("moverPara") } : null));
$("#sel-novo-grupo").addEventListener("click", () => abrirDialogoGrupo({ ids: [...estado.selecao] }));
$("#sel-arquivar").addEventListener("click", () => {
  const ids = [...estado.selecao];
  arquivarSessoes(ids, !ids.every((sid) => acharSessao(sid)?.arquivada));
});
$("#sel-limpar").addEventListener("click", () => limparSelecao());

// ---- mouse e teclado na árvore ---------------------------------------------------

(function ligarArvore() {
  const tabela = $("#tabela-sessoes");
  let timerNome = null;
  let timerLinha = null;
  let timerSeguir = null;
  // com o leitor aberto, navegar pelas setas troca a sessão lida (como um painel de visualização)
  const seguirNoLeitor = (tr) => {
    if (!leitor.aberto || !tr?.classList.contains("linha") || tr.dataset.sid === leitor.sid) return;
    clearTimeout(timerSeguir);
    timerSeguir = setTimeout(() => { if (tr.isConnected && document.activeElement === tr) abrirLeitor(tr.dataset.sid, estado.hubAtual?.id); }, 250);
  };

  // Shift+clique não seleciona texto
  tabela.addEventListener("mousedown", (ev) => {
    if (ev.shiftKey && ev.target.closest("tr.linha") && !ev.target.closest("input")) ev.preventDefault();
  });

  tabela.addEventListener("click", (ev) => {
    if (ev.target.closest("input")) return;
    const cab = ev.target.closest("tr.grupo-cab");
    if (cab) {
      if (ev.target.closest(".grupo-acoes")) return;
      if (ev.target.closest(".grupo-nome") && cab.dataset.gid) {
        // espera um possível duplo clique (renomear) antes de recolher
        clearTimeout(timerNome);
        if (ev.detail > 1) return;
        timerNome = setTimeout(() => cab.isConnected && alternarSecao(cab), 240);
        return;
      }
      alternarSecao(cab);
      return;
    }
    const tr = ev.target.closest("tr.linha");
    if (!tr || ev.target.closest("button, a")) return;
    const sid = tr.dataset.sid;
    if (ev.shiftKey) selecionarIntervalo(sid, ev.ctrlKey || ev.metaKey);
    else if (ev.ctrlKey || ev.metaKey) alternarSelecao(sid);
    else {
      estado.ancora = sid;
      if (estado.selecao.size) limparSelecao();
      // ação primária da linha: ver a conversa. No título espera um possível duplo clique (renomear),
      // senão o leitor abre, a tabela reflui e o segundo clique cai em outra linha.
      clearTimeout(timerLinha);
      if (ev.detail > 1) { /* segundo clique do duplo: não reabre */ }
      else if (ev.target.closest(".titulo-sessao") && !(leitor.aberto && leitor.sid === sid)) {
        timerLinha = setTimeout(() => { if (tr.isConnected && !estado.editando) abrirLeitor(sid, estado.hubAtual?.id); }, 260);
      } else abrirLeitor(sid, estado.hubAtual?.id);
    }
    if (document.activeElement !== tr) tr.focus({ preventScroll: true });
  });

  tabela.addEventListener("dblclick", (ev) => {
    if (ev.target.closest("input, button")) return;
    const nome = ev.target.closest("tr.grupo-cab[data-gid] .grupo-nome");
    if (nome) {
      clearTimeout(timerNome);
      return editarNomeGrupo(Number(nome.closest("tr").dataset.gid));
    }
    const titulo = ev.target.closest("tr.linha .titulo-sessao");
    if (titulo) { clearTimeout(timerLinha); editarTituloSessao(titulo.closest("tr").dataset.sid); }
  });

  tabela.addEventListener("keydown", (ev) => {
    if (ev.target.closest("input")) return;
    const tr = ev.target.closest("tr.linha, tr.grupo-cab");
    if (!tr) return;
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && ev.key.toLowerCase() === "a") {
      ev.preventDefault();
      return selecionarTodas();
    }
    if (ev.target !== tr) return; // tecla num botão da linha: comportamento do botão
    const ehCab = tr.classList.contains("grupo-cab");
    const itens = () => $$("tr.linha, tr.grupo-cab", tabela);
    const focar = (alvo) => { if (alvo) { alvo.focus({ preventScroll: true }); alvo.scrollIntoView({ block: "nearest" }); } };
    switch (ev.key) {
      case "ArrowDown":
      case "ArrowUp": {
        ev.preventDefault();
        if (ehCab && ev.altKey && tr.dataset.gid) return moverGrupoPorTeclado(Number(tr.dataset.gid), ev.key === "ArrowUp" ? -1 : 1);
        const lista = itens();
        const dir = ev.key === "ArrowDown" ? 1 : -1;
        let k = lista.indexOf(tr) + dir;
        // com o leitor aberto cada seta é a próxima SESSÃO: pula os cabeçalhos de grupo
        if (leitor.aberto && !ev.shiftKey) while (lista[k] && !lista[k].classList.contains("linha")) k += dir;
        const prox = lista[k];
        if (!prox) return;
        focar(prox);
        if (!prox.classList.contains("linha")) return;
        if (!ev.shiftKey) seguirNoLeitor(prox);
        if (ev.shiftKey) {
          if (estado.ancora == null || !linhaDoSid(estado.ancora)) estado.ancora = ehCab ? prox.dataset.sid : tr.dataset.sid;
          selecionarIntervalo(prox.dataset.sid, false);
        } else if (!CO_MAC.comando(ev)) estado.ancora = prox.dataset.sid;
        return;
      }
      case "Home": ev.preventDefault(); return focar(itens()[0]);
      case "End": ev.preventDefault(); return focar(itens().at(-1));
      case " ":
        ev.preventDefault();
        if (ehCab) return alternarSecao(tr);
        return alternarSelecao(tr.dataset.sid);
      case "Enter":
        ev.preventDefault();
        if (ehCab) alternarSecao(tr);
        else abrirLeitor(tr.dataset.sid, estado.hubAtual?.id);
        return;
      case "ArrowLeft":
        ev.preventDefault();
        if (ehCab) { if (tr.getAttribute("aria-expanded") === "true") alternarSecao(tr, true); }
        else focar($(":scope > tr.grupo-cab", tr.parentElement));
        return;
      case "ArrowRight":
        ev.preventDefault();
        if (!ehCab) return;
        if (tr.getAttribute("aria-expanded") === "false") alternarSecao(tr, false);
        else focar($(":scope > tr.linha", tr.parentElement));
        return;
      case "F2":
        ev.preventDefault();
        if (ehCab) { if (tr.dataset.gid) editarNomeGrupo(Number(tr.dataset.gid)); }
        else editarTituloSessao(tr.dataset.sid);
        return;
    }
  });
})();

// ---- arrastar e soltar (HTML5 nativo) ----------------------------------------------

function definirFantasma(ev, ic, rotulo) {
  const f = el("div", { class: "fantasma", "aria-hidden": "true" }, icone(ic), el("span", {}, rotulo));
  document.body.append(f);
  try { ev.dataTransfer.setDragImage(f, 16, 16); } catch {}
  setTimeout(() => f.remove(), 0);
}

function marcarAlvo(alvo) {
  const ant = estado.alvoDrop;
  estado.alvoDrop = alvo;
  if (ant && alvo && ant.tipo === alvo.tipo && ant.tb === alvo.tb && ant.lado === alvo.lado) return;
  for (const n of $$("#tabela-sessoes tbody.alvo-drop, #tabela-sessoes tbody.drop-antes, #tabela-sessoes tbody.drop-depois")) {
    n.classList.remove("alvo-drop", "drop-antes", "drop-depois");
  }
  $("#btn-novo-grupo").classList.remove("alvo-drop");
  if (!alvo) return;
  if (alvo.tipo === "sessoes") alvo.tb.classList.add("alvo-drop");
  else if (alvo.tipo === "grupo") alvo.tb.classList.add(alvo.lado === "antes" ? "drop-antes" : "drop-depois");
  else if (alvo.tipo === "novo-grupo") $("#btn-novo-grupo").classList.add("alvo-drop");
}

function terminarArraste() {
  if (!estado.arrastando && !estado.alvoDrop) return;
  marcarAlvo(null);
  estado.arrastando = null;
  document.body.classList.remove("arrastando-itens");
  for (const n of $$("#tabela-sessoes .arrastado")) n.classList.remove("arrastado");
  setTimeout(aplicarPendentes, 0);
}

/** Alvo válido do arraste sobre `tb`, ou null (drop inválido não faz nada). */
function calcularAlvo(d, tb, y) {
  const chave = tb.dataset.grupo;
  if (!chave || chave === "_carregando") return null;
  if (d.tipo === "sessoes") {
    const gid = chave.startsWith("g:") ? Number(chave.slice(2)) : null;
    const jaLa = d.ids.every((sid) => { const s = acharSessao(sid); return s && grupoDe(s) === gid; });
    return jaLa ? null : { tipo: "sessoes", gid, tb };
  }
  const ids = estado.grupos.map((g) => g.id);
  const resto = ids.filter((id) => id !== d.gid);
  let pos, lado;
  if (chave === "sem") {
    pos = resto.length;
    lado = "antes";
  } else {
    const gid = Number(chave.slice(2));
    if (gid === d.gid) return null;
    const cab = $(":scope > tr.grupo-cab", tb);
    const r = cab.getBoundingClientRect();
    const antes = y < r.top + r.height / 2;
    pos = resto.indexOf(gid) + (antes ? 0 : 1);
    lado = antes ? "antes" : "depois";
  }
  const ordem = resto.slice();
  ordem.splice(pos, 0, d.gid);
  if (ordem.every((v, i) => v === ids[i])) return null;
  return { tipo: "grupo", ordem, tb, lado };
}

function autoRolar(y) {
  const p = $("#painel");
  const r = p.getBoundingClientRect();
  const m = 56;
  if (y < r.top + m) p.scrollTop -= Math.ceil((r.top + m - y) / 3);
  else if (y > r.bottom - m) p.scrollTop += Math.ceil((y - (r.bottom - m)) / 3);
}

(function ligarArraste() {
  const tabela = $("#tabela-sessoes");
  const btnNovo = $("#btn-novo-grupo");

  tabela.addEventListener("dragstart", (ev) => {
    const tr = ev.target instanceof Element ? ev.target.closest("tr") : null;
    if (estado.editando || !tr || conexao.fora) { ev.preventDefault(); return; }
    fecharMenuContexto(false);
    let rotulo;
    if (tr.matches("tr.linha")) {
      const sid = tr.dataset.sid;
      const ids = estado.selecao.has(sid) && estado.selecao.size > 1 ? linhasSelecionadas().map((t) => t.dataset.sid) : [sid];
      const s = acharSessao(sid);
      rotulo = ids.length > 1 ? tx("conversas2", { length: ids.length }) : (s?.titulo || sid.slice(0, 8));
      estado.arrastando = { tipo: "sessoes", ids, rotulo, visto: Date.now() };
      definirFantasma(ev, "folder-move", rotulo);
      ev.dataTransfer.setData("application/x-co-sessoes", JSON.stringify(ids));
      ev.dataTransfer.setData("text/plain", ids.join("\n"));
      requestAnimationFrame(() => ids.forEach((id) => linhaDoSid(id)?.classList.add("arrastado")));
    } else if (tr.matches("tr.grupo-cab[data-gid]")) {
      const g = acharGrupo(Number(tr.dataset.gid));
      if (!g) { ev.preventDefault(); return; }
      rotulo = g.nome;
      estado.arrastando = { tipo: "grupo", gid: g.id, rotulo, visto: Date.now() };
      definirFantasma(ev, "grip", tx("topico", { nome: g.nome }));
      ev.dataTransfer.setData("application/x-co-grupo", String(g.id));
      ev.dataTransfer.setData("text/plain", g.nome);
      requestAnimationFrame(() => tr.classList.add("arrastado"));
    } else {
      ev.preventDefault();
      return;
    }
    ev.dataTransfer.effectAllowed = "move";
    document.body.classList.add("arrastando-itens");
  });

  tabela.addEventListener("dragover", (ev) => {
    const d = estado.arrastando;
    if (!d) return;
    d.visto = Date.now();
    autoRolar(ev.clientY);
    const tb = ev.target instanceof Element ? ev.target.closest("tbody[data-grupo]") : null;
    const alvo = tb ? calcularAlvo(d, tb, ev.clientY) : null;
    marcarAlvo(alvo);
    if (!alvo) { ev.dataTransfer.dropEffect = "none"; return; }
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "move";
  });

  tabela.addEventListener("drop", (ev) => {
    ev.preventDefault();
    const alvo = estado.alvoDrop;
    const d = estado.arrastando;
    terminarArraste(); // antes do render otimista: a linha de origem pode ser trocada
    if (!alvo || !d) return;
    if (alvo.tipo === "sessoes") moverSessoes(d.ids, alvo.gid);
    else if (alvo.tipo === "grupo") reordenarGrupos(alvo.ordem);
  });

  // soltar sessões no botão "Novo grupo" cria o grupo já com elas
  btnNovo.addEventListener("dragover", (ev) => {
    if (estado.arrastando?.tipo !== "sessoes") return;
    estado.arrastando.visto = Date.now();
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "move";
    marcarAlvo({ tipo: "novo-grupo" });
  });
  btnNovo.addEventListener("drop", (ev) => {
    ev.preventDefault();
    const ids = estado.arrastando?.tipo === "sessoes" ? estado.arrastando.ids : null;
    terminarArraste();
    if (ids) abrirDialogoGrupo({ ids });
  });

  document.addEventListener("dragover", (ev) => {
    if (!estado.arrastando) return;
    if (!(ev.target instanceof Element) || !ev.target.closest("#tabela-sessoes, #btn-novo-grupo")) {
      estado.arrastando.visto = Date.now();
      marcarAlvo(null);
      autoRolar(ev.clientY);
    }
  });
  // rede de segurança: dragend sempre limpa (captura: chega mesmo se a origem sumiu)
  document.addEventListener("dragend", terminarArraste, true);
})();

$("#btn-novo-grupo").addEventListener("click", () => abrirDialogoGrupo({}));
$("#chk-arquivadas").addEventListener("change", () => {
  armazenamento.gravar("co-arquivadas", $("#chk-arquivadas").checked ? "1" : "0");
  carregarSessoes({ manual: true });
});

async function verCheckpoints(s) {
  const dlg = $("#dlg-checkpoints");
  $("#ck-sessao").textContent = `${s.titulo || tx("semTitulo")} · ${s.session_id}`;
  const tb = $("#tbody-ck");
  const hubId = s.hub_id ?? estado.hubAtual?.id;
  tb.replaceChildren(...[0, 1, 2].map(() => el("tr", { "aria-hidden": "true" },
    ...[18, 90, 260, 180].map((w) => el("td", {}, el("span", { class: "skeleton", style: `width:${w}px` }))))));
  fecharMenuContexto(false);
  dlg.showModal();
  let lista;
  try {
    lista = await api("GET", `/api/sessoes/${s.session_id}/checkpoints`);
  } catch (e) {
    dlg.close();
    return toast(e.message, "erro");
  }
  tb.replaceChildren();
  for (const c of lista) {
    // turno_conversa (backend da onda 3) casa com a conversa; sem ele, o turno do checkpoint
    const turno = c.turno_conversa ?? c.turno;
    const nl = c.linhas ?? 0;
    const dica = tx("arquivoConversaNestePonto", { linhas: txp("linhasArquivo", nl), tamanho: tamanho(c.bytes) });
    tb.append(el("tr", { title: dica },
      el("td", { class: "num" }, String(turno)),
      el("td", { class: "col-quando" }, elTempo(c.ts)),
      el("td", { class: "titulo-ck", title: c.prompt_resumo || "", "data-turno": String(turno) },
        el("div", { class: "ck-prompt" }, c.prompt_resumo || "—"),
        el("div", { class: "ck-resposta carregando", "aria-live": "polite" }, el("span", { class: "skeleton", style: "width:70%;height:8px" }))),
      el("td", { class: "col-acoes" },
        el("div", { class: "acoes-linha" },
          el("button", {
            class: "btn btn-sm ck-ver", type: "button", title: tx("lerConversaAteMensagemSem", { turno }),
            onclick: () => { dlg.close(); abrirLeitor(s.session_id, hubId, { ateTurno: turno }); },
          }, icone("eye"), tx("lerAteAqui")),
          el("button", {
            class: "btn btn-sm ck-bifurcar", type: "button", hidden: !!estado.bifurcarEmIndisponivel,
            title: tx("abreCopiaConversaAteMensagem", { turno }),
            onclick: async () => { const r = await bifurcarEm(s.session_id, hubId, turno); if (r) dlg.close(); },
          }, icone("fork"), tx("duplicarAteAqui")),
        ),
      ),
    ));
  }
  if (!lista.length) tb.append(el("tr", {}, el("td", { colspan: "4" }, el("div", { class: "estado-vazio compacto" }, el("p", {}, tx("nenhumaMensagemConcluidaAinda"))))));
  else pintarRespostasCk(s.session_id, hubId, lista.map((c) => c.turno_conversa ?? c.turno));
}

/** Resumo de uma resposta para caber numa linha: sem cercas de código, marcadores nem quebras. */
function resumoResposta(texto, max = 150) {
  const inteiro = String(texto || ""), antes = inteiro.split(/^\s*\|/m)[0];
  const t = (antes.trim() ? antes : inteiro) // para antes da tabela: sem as linhas ela vira uma frase corrida
    .replace(/```[\s\S]*?(```|$)/g, tx("codigo"))
    .replace(/^\s*\|[\s:|-]+$/gm, "").replace(/^\s*\|.*$/gm, (l) => l.replace(/\|/g, " ")) // tabelas
    .replace(/^\s{0,3}(#{1,6}\s|>|[-*+]\s)\s*/gm, "") // títulos, citações e itens no começo da linha
    .replace(/\*\*|__|`/g, "")
    .replace(/\s+/g, " ").trim();
  return t.length > max ? `${t.slice(0, max - 1).trimEnd()}…` : t;
}

/** Checkpoints: mostra o início da resposta do Claude em cada turno (uma chamada à conversa). */
async function pintarRespostasCk(sid, hubId, turnos) {
  const validos = turnos.filter((n) => Number(n) > 0);
  const celulas = () => $$("#tbody-ck td.titulo-ck[data-turno]");
  const pintar = (mapa) => {
    for (const td of celulas()) {
      const alvo = $(".ck-resposta", td);
      if (!alvo) continue;
      const texto = mapa?.get(Number(td.dataset.turno));
      alvo.classList.remove("carregando");
      alvo.replaceChildren(...(texto
        ? [el("span", { class: "papel assistant" }, tx("agente")), el("span", { class: "ck-resposta-texto" }, resumoResposta(texto))]
        : [el("span", { class: "ck-resposta-vazia" }, mapa ? tx("semTextoRespostaNestaMensagem") : tx("respostaIndisponivel"))]));
      if (texto) td.title = tx("agente2", { v: td.title ? `${td.title}\n\n` : "", resumoResposta: resumoResposta(texto, 600) });
    }
  };
  if (!validos.length) return pintar(new Map());
  const min = Math.min(...validos), max = Math.max(...validos);
  const q = new URLSearchParams({ desde_turno: String(min), limite: String(Math.min(500, max - min + 1)) });
  if (hubId != null) q.set("hub_id", String(hubId));
  let r;
  try {
    r = await api("GET", `/api/sessoes/${encodeURIComponent(sid)}/conversa?${q}`);
  } catch {
    return pintar(null);
  }
  const mapa = new Map();
  for (const m of r.turnos || []) {
    const texto = (m.texto || "").trim();
    if (m.papel === "assistant" && texto && !mapa.has(Number(m.turno))) mapa.set(Number(m.turno), texto);
  }
  if ($("#dlg-checkpoints").open) pintar(mapa);
}

$("#btn-atualizar").addEventListener("click", () => carregarSessoes({ manual: true }));
$("#chk-externas").addEventListener("change", () => carregarSessoes({ manual: true }));
// "Exibir": os dois filtros da lista num popover (as caixas seguem no DOM, ocultas; o código lê o estado delas)
function alternarFiltro(sel) {
  const c = $(sel);
  c.checked = !c.checked;
  c.dispatchEvent(new Event("change", { bubbles: true }));
}
ligarBotaoMenu($("#btn-exibir"), () => ({
  titulo: tx("exibirLista"),
  itens: [
    { rotulo: tx("conversasIniciadasForaApp"), icone: "log-in", caixa: true, local: true, marcado: $("#chk-externas").checked, acao: () => alternarFiltro("#chk-externas") },
    { rotulo: tx("arquivadas2"), icone: "archive", caixa: true, local: true, marcado: mostrarArquivadas(), acao: () => alternarFiltro("#chk-arquivadas") },
  ],
}));

// =========================================================================
// abas
// =========================================================================
function ativarAba(id, { focarTerminal = true, carregar = true } = {}) {
  // janela destacada: só as abas dela (o Início mora na janela principal)
  if (MODO_JANELA && !estado.terminais.has(id)) id = primeiraAbaDaJanela() || id;
  // as salas cobrem as abas: escolher uma aba com a sala aberta tem de mostrar a aba
  window.Torre?.fechar({ foco: false });
  window.OpenBot?.fechar();
  if (typeof Compositor !== "undefined") Compositor.fecharFila(id); // o painel da fila é da aba que estava à vista
  const entrou = id === "painel" && (estado.abaAtiva !== "painel" || $("#inicio-geral").dataset.vista !== estado.vista);
  $("#inicio-geral").dataset.vista = id === "painel" ? estado.vista : "";
  estado.abaAtiva = id;
  if (!MODO_JANELA && !retomada.segurarAba && (id === "painel" || estado.terminais.has(id))) espelhoUi.anotar("aba", String(id));
  sincronizarBotaoBordo();
  // grupos: a aba leva ao grupo dela (a grade inteira troca); aba solta = grupo de um, um painel só
  if (estado.terminais.has(id)) mostrarGrupoDaAba(id);
  // visita primeiro: PRONTO vira LIVRE antes de a faixa, o resumo e o título se pintarem
  const t = estado.terminais.get(id);
  if (t) marcarVisto(t);
  marcarPaineisAVista(); // a grade inteira do grupo entrou em vista
  renderFaixa();
  for (const b of $$(".aba")) {
    const ativa = b.dataset.aba === id;
    b.classList.toggle("ativa", ativa);
    b.setAttribute("aria-selected", ativa ? "true" : "false");
    b.tabIndex = ativa ? 0 : -1;
    if (ativa) b.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  aplicarGrade();
  if (t) {
    requestAnimationFrame(() => {
      for (const x of terminaisVisiveis()) ajustar(x);
      if (focarTerminal && t.painelParada) t.painelParada.focus(); // o painel, não o botão: um Enter solto não abre o agente
      else if (focarTerminal && !(typeof Compositor !== "undefined" && Compositor.focar(t))) t.term.focus();
    });
    carregarContextoAba(t);
  }
  if (id === "painel" && carregar) carregarSessoes();
  if (entrou && estado.vista === "geral") window.Inicio?.entrar();
  atualizarCursorBlink();
  atualizarTituloJanela();
  pintarBotaoNovaConversa();
  renderResumoVivo();
  renderPartidas();
  atualizarAvisoN1();
  renderGaveta();
}

// ---- estado vivo das abas ----------------------------------------------------

const rotuloAba = (t) => t.info.titulo_sessao || t.info.titulo;

/** Cursor piscando só no terminal da aba ativa com a janela visível (os outros param de redesenhar). */
function atualizarCursorBlink() {
  const visivel = document.visibilityState === "visible";
  for (const t of estado.terminais.values()) {
    const piscar = visivel && estado.abaAtiva === t.info.tid;
    if (t.term.options.cursorBlink !== piscar) t.term.options.cursorBlink = piscar;
  }
}

/**
 * Título da janela: "(n) …" com n = abas em N1 (AGUARDA + ERRO) pela classificação única; sem N1 e com
 * PRONTO não visto, "• …". Único lugar que escreve document.title. (Janela destacada: só as abas dela.)
 */
function atualizarTituloJanela() {
  let base = NOME_PRODUTO;
  const t = estado.terminais.get(estado.abaAtiva);
  const gJanela = MODO_JANELA?.grupo != null ? estado.gruposAbas.get(MODO_JANELA.grupo) : null;
  if (gJanela) base = `${gJanela.nome} · ${NOME_PRODUTO}`; // janela destacada: o nome do grupo (como a janela nativa)
  else if (estado.abaAtiva === "painel" && estado.vista === "projeto" && estado.hubAtual) base = `${estado.hubAtual.nome} · ${NOME_PRODUTO}`;
  else if (t) base = `${rotuloAba(t)} · ${NOME_PRODUTO}`;
  const n = contarEstados(estado.terminais.values());
  const n1 = n.aguarda + n.erro;
  const titulo = (n1 ? `(${n1}) ` : n.pronto ? "• " : "") + base;
  if (document.title !== titulo) document.title = titulo;
  nativo.titulo(titulo); // janela nativa: o pywebview não espelha document.title (só envia quando muda)
  nativo.selo(n1); // o mesmo n no botão da barra de tarefas (selo numérico; 0 tira)
}

/**
 * Motivo do SessionEnd (ou da rede de segurança do backend) em português.
 * Motivos do Claude Code: prompt_input_exit, clear, logout, other; do app: processo_encerrado.
 */
const MOTIVOS_SAIDA = {
  get prompt_input_exit() { return tx("voceSaiuAgenteExitOu"); },
  get clear() { return tx("conversaFoiLimpaClear"); },
  get logout() { return tx("contaFoiDesconectadaLogout"); },
  get other() { return tx("agenteNaoInformouMotivo"); },
  get processo_encerrado() { return tx("processoTerminouSemAvisarFalhou"); },
  get terminal_encerrado() { return tx("terminalAbaFoiEncerrado"); },
  get bypass_permissions_disabled() { return tx("modoSemPermissoesFoiDesativado"); },
};
function motivoSaida(m, codigo = null) {
  const cod = codigo != null && codigo !== 0 ? tx("codigo2", { codigo }) : "";
  // o marcador de fim do app sabe o código de saída: 0 é saída normal, o resto é falha
  if (m === "processo_encerrado" && codigo === 0) return tx("saiuNormalmente");
  if (m === "processo_encerrado" && codigo != null) return tx("saiuErroExFalhaAo", { cod });
  if (!m) return tx("semMotivoRegistrado", { cod });
  return (MOTIVOS_SAIDA[m] || tx("motivo", { replace: String(m).replace(/_/g, " ") })) + cod;
}

/** Aba de Claude cujo PowerShell segue vivo, mas o `claude` terminou (claude_ativo:false do backend). */
function claudeSaiu(t) {
  const i = t.info;
  return !!i.vivo && i.modo !== "shell" && (i.claude_ativo === false || i.estado === "claude_saiu");
}

function estadoDaAba(t) {
  if (!t.info.vivo) return "encerrado";
  if (claudeSaiu(t)) return "claude_saiu";
  return t.info.estado || null; // PowerShell vivo: sem estado
}

/** Uma frase só, da tabela única (dica da aba, histórico, menus) — a mesma de rotuloEstado. */
function textoEstado(t) {
  const e = estadoDaAba(t);
  const k = codigoPartida(t);
  if (e === "claude_saiu" && k === "fim") return tx("encerrouTerminalSegueAberto", { nomeAgente: nomeAgente(t) });
  return rotuloEstado(t, k);
}

/** "Não visto": concluído cujo estado_desde nenhuma janela marcou como visto (info.visto, do servidor) nem esta
 * janela acabou de ver (estado.vistos: o otimista até o push/sincronização trazer o visto). */
function abaNaoVista(t) {
  const i = t.info;
  return estadoDaAba(t) === "concluido" && !!i.estado_desde && !i.visto && estado.vistos.get(i.tid) !== i.estado_desde;
}

/** Marca o estado atual como visto aqui e, se for um concluído que o servidor ainda não sabe, lá (uma vez por
 * estado_desde: o push "visto" que volta não gera outro POST). */
function registrarVisto(info) {
  const desde = info.estado_desde || null;
  estado.vistos.set(info.tid, desde);
  // "já mandei" num conjunto próprio, não em estado.vistos: o otimista local não pode impedir o POST (senão o
  // servidor nunca sabe e as outras janelas seguem com PRONTO)
  const chave = `${info.tid}|${desde}`;
  if (!desde || info.visto || info.estado !== "concluido" || info.claude_ativo === false || estado.vistosEnviados.has(chave)) return;
  estado.vistosEnviados.add(chave);
  api("POST", `/api/terminais/${encodeURIComponent(info.tid)}/visto`, { estado_desde: desde })
    .catch(() => { estado.vistosEnviados.delete(chave); });
}

const abaEmFoco = (tid) => estado.abaAtiva === tid && document.visibilityState === "visible" && document.hasFocus();
/** A aba está à vista nesta janela: a ativa, ou um painel da grade do grupo em vista (não no Início). */
const abaAVista = (tid) => document.visibilityState === "visible" && estado.abaAtiva !== "painel" && (estado.abaAtiva === tid || painelDe(tid) >= 0);
/** "Olhando" = janela do Cais COM FOCO e a aba à vista (não basta a página estar visível num 2º monitor). */
// Torre e Equipe OpenBot cobrem as abas: com uma delas aberta, nenhuma aba está sendo vista
const olhandoAba = (tid) => document.hasFocus() && !window.Torre?.aberta() && !window.OpenBot?.aberta() && abaAVista(tid);

/** Painéis da grade que o usuário está olhando (janela com foco) contam como vistos, não só a aba ativa. */
function marcarPaineisAVista() {
  for (const t of estado.terminais.values()) {
    if (t.info.tid !== estado.abaAtiva && olhandoAba(t.info.tid) && abaNaoVista(t)) marcarVisto(t);
  }
}

function marcarVisto(t) {
  registrarVisto(t.info);
  // visitar NÃO apaga AGUARDA/ERRO (ficam acesos enquanto durarem); só tira o toast de N1 desta aba e
  // cancela o lembrete de 5 min deste episódio (o usuário viu)
  const chave = estado.avisoN1.get(t.info.tid) ?? (ehN1(codigoPartida(t)) ? chaveAvisoN1(t) : null);
  estado.avisoN1.delete(t.info.tid);
  if (chave) encerrarLembrete(t.info.tid, chave);
  atualizarAba(t);
}

/** O episódio de N1 `chave` foi visto, resolvido ou dispensado: o lembrete de 5 min dele não sai (Python e
 * navegador). Uma chamada de ponte por episódio; o Python ignora chave de episódio antigo. */
function encerrarLembrete(tid, chave) {
  if (nativo.vistos.get(tid) !== chave) { nativo.vistos.set(tid, chave); nativo.chamar("visto", tid, chave); }
  lembreteNavegador.cancelar(tid);
}

/** Repinta tudo que depende da classificação (visita, fim da carência, Dispensar): faixa, Partidas, resumo, título, aviso. */
function repintarEstados() {
  renderFaixa();
  renderHubs();
  atualizarTituloJanela();
  atualizarAvisoN1();
  atualizarAbasOcultas();
}

/** "Dispensar" (ERRO): o erro conhecido deixa de acender; a aba vira LIVRE (ou FIM, se o agente saiu). O servidor
 * guarda o estado_desde dispensado (vale em todas as janelas e no reload; as outras repintam pelo push); aqui
 * fica o otimista até a resposta. Falhou: volta a acender e avisa. */
function dispensarErro(t) {
  if (!t || codigoPartida(t) !== "erro") return;
  const tid = t.info.tid;
  const chave = chaveErro(t);
  nativo.chamar("esquecer", tid); // saiu de N1 por aqui: sem lembrete nem flash pendente
  nativo.vistos.delete(tid);
  lembreteNavegador.esquecer(tid);
  estado.dispensados.set(tid, chave);
  api("POST", `/api/terminais/${encodeURIComponent(tid)}/dispensado`, { estado_desde: t.info.estado_desde || null })
    .then(() => sincronizarTerminais())
    .catch((e) => {
      if (estado.dispensados.get(tid) === chave) estado.dispensados.delete(tid);
      if (e.status !== 404) toast(e.message, "erro");
      atualizarAba(t);
      repintarEstados();
    });
  estado.avisoN1.delete(t.info.tid);
  t.kUlt = codigoPartida(t);
  t.chaveUlt = chaveAvisoN1(t);
  atualizarAba(t);
  repintarEstados();
  renderSessoes();
}

// ---- avisos: toast único de N1 e a região aria-live -------------------------------------------------
//   O painel é o aviso permanente. O toast existe para "entrou em N1 e você não está olhando" (janela sem
//   foco, ou aba fora da vista). Um toast só para todos os N1 ("3 conversas aguardam você" + Próxima), que
//   fica até a aba ser visitada ou o estado mudar e não conta no limite da pilha. PRONTO nunca vira toast.
const chaveAvisoN1 = (t) => `${codigoPartida(t)}|${t.info.estado_desde || ""}|${t.info.saida?.em || ""}`;
let toastN1 = null;

function fraseN1(t) {
  const rot = tituloPartida(t);
  if (codigoPartida(t) === "erro") return claudeSaiu(t) ? tx("saiuInesperadoAviso", { rot, nomeAgente: nomeAgente(t) }) : tx("erro5", { rot });
  return `“${rot}” ${t.info.estado === "aguardando_permissao" && !perguntaAoAbrir(t) ? tx("pedeSuaPermissao") : tx("precisaVoce")}`;
}
const detalheCurto = (t, max = 90) => {
  const d = String(detalheDe(t.info) || "").replace(/\s+/g, " ").trim();
  return d.length > max ? `${d.slice(0, max - 1)}…` : d;
};

function atualizarAvisoN1() {
  for (const [tid, chave] of estado.avisoN1) {
    const t = estado.terminais.get(tid);
    // abaEmOutraJanela: o grupo pode ter sido destacado depois do aviso; quem avisa agora é a janela dele
    if (!t || !ehN1(codigoPartida(t)) || chaveAvisoN1(t) !== chave || olhandoAba(tid) || abaEmOutraJanela(t)) {
      estado.avisoN1.delete(tid);
      // resolvido (inclusive AGUARDA → concluído direto), visto num painel da grade, aba fechada: sem lembrete.
      // Grupo destacado depois do aviso: o lembrete fica com a janela que relatou (o Python decide pelo foco).
      if (!t || !abaEmOutraJanela(t)) encerrarLembrete(tid, chave);
    }
  }
  const ts = [...estado.avisoN1.keys()].map((tid) => estado.terminais.get(tid));
  if (!ts.length) {
    if (toastN1) { toastN1._sair(); toastN1 = null; }
    return;
  }
  const aguarda = ts.some((t) => codigoPartida(t) === "aguarda");
  const um = ts.length === 1 ? ts[0] : null;
  const msg = um ? fraseN1(um) : txp("conversasAguardamVoce", ts.length);
  const sub = um ? detalheCurto(um) || null : null;
  const sig = JSON.stringify([msg, sub, aguarda, ts.map((t) => t.info.tid), idiomaAtual()]);
  if (toastN1?.isConnected && !toastN1.classList.contains("saindo") && toastN1.dataset.sigN1 === sig) return;
  if (toastN1) toastN1._sair();
  const acao = um
    ? { rotulo: tx("ir"), icone: "arrow-right", fn: () => ativarAba(um.info.tid) }
    : { rotulo: tx("proxima"), icone: "arrow-right", atalho: "Ctrl Shift A", manter: true, fn: () => irParaProximaAguardando() };
  const novo = toast(msg, aguarda ? "precisa" : "erro", {
    acao, sub, fixo: true, semAnuncio: true, // sem "linha": a frase quebra em até 2 linhas, o verbo não some
    aoDispensar: () => {
      for (const [tid, chave] of estado.avisoN1) encerrarLembrete(tid, chave); // fechou o toast: "já sei"
      estado.avisoN1.clear();
      if (toastN1 === novo) toastN1 = null;
    },
  });
  novo.dataset.sigN1 = sig;
  toastN1 = novo;
}

/** Região aria-live única (polite): só entrada em N1 e PRONTO agrupado. Nada para ATIVO, SUBAG, LIVRE, FIM. */
const anuncio = { n1: [], pronto: [], timerN1: 0, timerPronto: 0 };
function anunciar(texto) {
  const r = $("#anuncio-estado");
  if (!r || !texto) return;
  r.textContent = "";
  setTimeout(() => { r.textContent = texto; }, 60); // limpar e reescrever: o leitor anuncia de novo o mesmo texto
}
function anunciarN1(t) {
  anuncio.n1.push(t.info.tid);
  clearTimeout(anuncio.timerN1);
  // junção: entradas em N1 em 2 s viram um anúncio só
  anuncio.timerN1 = setTimeout(() => {
    const ts = [...new Set(anuncio.n1)].map((tid) => estado.terminais.get(tid)).filter((x) => x && ehN1(codigoPartida(x)));
    anuncio.n1 = [];
    if (ts.length === 1) {
      const t = ts[0];
      const det = detalheCurto(t, 120);
      anunciar(`${tituloPartida(t)}, ${rotuloEstado(t)}${det ? `: ${det}` : ""}`);
    } else if (ts.length > 1) anunciar(txp("conversasAguardamVoce", ts.length));
  }, 2000);
}
function anunciarPronto(t) {
  anuncio.pronto.push(t.info.tid);
  if (anuncio.timerPronto) return;
  // PRONTO agrupado: espera 10 s para juntar ("2 conversas terminaram")
  anuncio.timerPronto = setTimeout(() => {
    anuncio.timerPronto = 0;
    const ts = [...new Set(anuncio.pronto)].map((tid) => estado.terminais.get(tid)).filter((x) => x && codigoPartida(x) === "pronto");
    anuncio.pronto = [];
    if (ts.length === 1) anunciar(tx("terminouAnuncio", { rot: tituloPartida(ts[0]) }));
    else if (ts.length > 1) anunciar(txp("conversasTerminaram", ts.length));
  }, 10000);
}

/** Limite de uso: um aviso por limite, e não um por conversa nem por tentativa. Sem som nem aviso do Windows. */
const limitesAvisados = new Set();
function avisarLimite(volta) {
  const chave = String(volta || "").slice(0, 16);
  if (MODO_JANELA || !chave || limitesAvisados.has(chave)) return;
  limitesAvisados.add(chave);
  toast(tx("limiteAviso", { hora: horaDaVolta(volta) }), "info", { sub: tx("limiteAvisoSub"), duracao: 12000 });
}

/**
 * Transição de código de uma aba (sincronização ou fim da carência). Só N1 avisa; PRONTO só anuncia
 * (agrupado) ao leitor de tela; ATIVO↔SUBAG, LIVRE, ABERTA e FIM normal não fazem nada.
 */
function notificarTransicao(t, kAntes, chaveAntes) {
  const i = t.info;
  const k = codigoPartida(t);
  if (k === "limite" && kAntes !== "limite") avisarLimite(i.limite_volta_em);
  // saiu de N1/PRONTO: o aviso nativo ainda na fila (junção/agrupamento) não sai mais
  if ((ehN1(kAntes) || kAntes === "pronto") && !ehN1(k) && k !== "pronto") {
    nativo.chamar("esquecer", i.tid);
    nativo.vistos.delete(i.tid);
    lembreteNavegador.esquecer(i.tid);
  }
  if (!i.vivo) return;
  // a janela que hospeda a aba avisa: na principal, aba destacada (sozinha ou membro de grupo destacado)
  // fica para a janela dela
  if (abaEmOutraJanela(t)) return;
  if (ehN1(k)) {
    const chave = chaveAvisoN1(t);
    if (ehN1(kAntes) && chave === chaveAntes) return; // segue no mesmo N1
    if (olhandoAba(i.tid)) return; // você está vendo
    estado.avisoN1.set(i.tid, chave);
    anunciarN1(t);
    avisarFora(t, "n1"); // som, notificação do Windows/navegador e flash (só com o app sem foco)
  } else if (k === "pronto" && kAntes !== "pronto" && !olhandoAba(i.tid)) {
    anunciarPronto(t);
    avisarFora(t, "pronto");
  }
}

/**
 * Fim da carência de 3 s: lê o servidor de novo antes de decidir (o polling é de 5/15 s, e a volta a
 * ATIVO por task-notification só seria vista depois). Se seguiu concluído, vira PRONTO e reordena uma vez só
 * — a própria sincronização já faz a transição; aqui é a rede para quando ela não mudou nada.
 */
async function fimCarencia(t) {
  if (estado.terminais.get(t.info.tid) !== t) return;
  try { await sincronizarTerminais(); } catch { /* sem servidor: decide com o que tem */ }
  if (estado.terminais.get(t.info.tid) !== t) return;
  const kAntes = t.kUlt;
  const chaveAntes = t.chaveUlt;
  const k = codigoPartida(t);
  if (k === kAntes) return;
  t.kUlt = k;
  t.chaveUlt = chaveAvisoN1(t);
  atualizarAba(t);
  notificarTransicao(t, kAntes, chaveAntes);
  repintarEstados();
}

const ordemAbas = () => $$(".aba[data-aba]").map((b) => b.dataset.aba);

/** Ctrl+Tab / Ctrl+Shift+Tab: entre os itens da faixa (Início, grupos e abas soltas), não entre abas de um grupo. */
function alternarAba(delta) {
  const itens = (MODO_JANELA ? [] : [{ chave: "painel" }]).concat(entradasFaixa());
  if (itens.length < 2) return;
  const atual = chaveDaVista();
  const i = Math.max(0, itens.findIndex((x) => x.chave === atual));
  irParaEntrada(itens[(i + delta + itens.length) % itens.length]);
}

async function fecharAbaAtual() {
  if (estado.abaAtiva === "painel") return;
  await fecharTerminal(estado.abaAtiva);
}

/** Move a aba de terminal uma posição (Alt+Shift+←/→); o Painel fica sempre em primeiro. */
function moverAba(aba, delta) {
  if (!aba || aba.dataset.aba === "painel") return false;
  // aba de grupo: a ordem dela é a dos painéis — mover troca de painel com a vizinha
  const g = grupoDaAba(aba.dataset.aba);
  if (g) {
    const tid = aba.dataset.aba;
    const d = distribuir(g);
    const de = d.painel.get(tid);
    const para = de + delta;
    if (de == null || para < 0 || para >= d.n) return false;
    for (const x of d.pilhas[para]) { const m = g.membros.find((y) => y.tid === x); if (m) m.posicao = de; }
    const meu = g.membros.find((y) => y.tid === tid);
    if (meu) meu.posicao = para;
    if (d.paineis[para]) g.topo[de] = d.paineis[para];
    g.topo[para] = tid;
    salvarMembros(g);
    if (grade.gid === g.id) { sincronizarGrade(); grade.foco = para; aplicarGrade(); }
    renderFaixa();
    aba.scrollIntoView({ block: "nearest", inline: "nearest" });
    return true;
  }
  const irma = delta < 0 ? aba.previousElementSibling : aba.nextElementSibling;
  if (!irma) return false;
  if (delta < 0) irma.before(aba); else irma.after(aba);
  aba.scrollIntoView({ block: "nearest", inline: "nearest" });
  salvarOrdemAbas();
  return true;
}

$("#aba-painel").addEventListener("click", irParaInicio);
$("#btn-voltar-inicio").addEventListener("click", irParaInicio);
$("#abas").addEventListener("keydown", (ev) => {
  const aba = ev.target.closest?.(".aba, .grupo-chip");
  if (!aba || ev.target.closest(".fechar, .gc-menu, .editor-inline")) return;
  const chip = aba.classList.contains("grupo-chip");
  if (ev.altKey && ev.shiftKey && (ev.key === "ArrowLeft" || ev.key === "ArrowRight")) {
    ev.preventDefault();
    ev.stopPropagation(); // o atalho global faria o mesmo com a aba ativa
    if (!chip && moverAba(aba, ev.key === "ArrowLeft" ? -1 : 1)) aba.focus();
    return;
  }
  // só o que está à vista: abas de um grupo recolhido não entram nas setas
  const abas = $$(".aba[data-aba], .grupo-chip", $("#abas")).filter((x) => x.offsetParent !== null);
  const i = abas.indexOf(aba);
  const ativar = (x, opcoes) => (x.classList.contains("grupo-chip") ? ativarGrupo(Number(x.dataset.grupo), opcoes) : ativarAba(x.dataset.aba, opcoes));
  let alvo = null;
  if (ev.key === "ArrowRight") alvo = abas[(i + 1) % abas.length];
  else if (ev.key === "ArrowLeft") alvo = abas[(i - 1 + abas.length) % abas.length];
  else if (ev.key === "Home") alvo = abas[0];
  else if (ev.key === "End") alvo = abas[abas.length - 1];
  else if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); return aba.dataset.aba === "painel" ? irParaInicio() : ativar(aba); }
  else if (ev.key === "F2" && chip) { ev.preventDefault(); return renomearGrupoAba(Number(aba.dataset.grupo)); }
  else if (ev.key === "F2" && aba.dataset.aba !== "painel") {
    ev.preventDefault();
    const t = estado.terminais.get(aba.dataset.aba);
    if (t) renomearAba(t);
    return;
  }
  else if (ev.key === "Delete" && !chip && aba.dataset.aba !== "painel") {
    ev.preventDefault();
    return fecharTerminal(aba.dataset.aba);
  }
  if (alvo) {
    ev.preventDefault();
    ativar(alvo, { focarTerminal: false });
    // o grupo pode ter se expandido/recolhido: o alvo continua no DOM (só muda de lugar)
    requestAnimationFrame(() => alvo.focus());
  }
});
// arrastar abas de terminal para reordenar (a ordem vai para o backend reabrir igual)
//   Aba sobre o meio de outra aba (ou sobre o chip de um grupo) cria/junta grupo; nas bordas, reordena.
//   O chip de um grupo arrasta o grupo inteiro (só reordena).
(function ligarArrasteAbas() {
  const faixa = $("#abas-terminais");
  let arrastada = null; // .aba ou .grupo-chip
  let alvo = null;      // { el, modo: "antes" | "depois" | "juntar" }
  const limpar = () => {
    for (const a of $$(".drop-antes, .drop-depois, .drop-juntar", faixa)) a.classList.remove("drop-antes", "drop-depois", "drop-juntar");
    alvo = null;
  };
  const caixa = (x) => x.closest(".grupo-aba") || x; // o grupo se move como um bloco
  faixa.addEventListener("dragstart", (ev) => {
    const el0 = ev.target instanceof Element ? ev.target.closest(".aba[data-aba], .grupo-chip") : null;
    if (!el0 || MODO_JANELA) { if (MODO_JANELA) ev.preventDefault(); return; }
    arrastada = el0;
    el0.classList.add("arrastando-aba");
    ev.dataTransfer.effectAllowed = "move";
    if (el0.dataset.aba) ev.dataTransfer.setData("application/x-co-aba", el0.dataset.aba);
    else ev.dataTransfer.setData("application/x-co-grupo", el0.dataset.grupo);
    fecharMenuContexto(false);
  });
  faixa.addEventListener("dragover", (ev) => {
    if (!arrastada) return;
    const x = ev.target instanceof Element ? ev.target.closest(".aba[data-aba], .grupo-chip") : null;
    if (!x || x === arrastada || (arrastada.classList.contains("grupo-chip") && arrastada.closest(".grupo-aba")?.contains(x))) { limpar(); return; }
    const r = x.getBoundingClientRect();
    const f = (ev.clientX - r.left) / Math.max(1, r.width);
    const deAba = !!arrastada.dataset.aba;
    let modo;
    if (x.classList.contains("grupo-chip")) modo = deAba ? "juntar" : f < 0.5 ? "antes" : "depois";
    else if (deAba && f > 0.28 && f < 0.72) modo = "juntar";
    else modo = f < 0.5 ? "antes" : "depois";
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "move";
    if (alvo?.el === x && alvo.modo === modo) return;
    limpar();
    alvo = { el: x, modo };
    x.classList.add(`drop-${modo}`);
  });
  faixa.addEventListener("drop", (ev) => {
    ev.preventDefault();
    const a = alvo;
    const src = arrastada;
    limpar();
    if (!src || !a) return;
    if (src.dataset.aba) {
      const tid = src.dataset.aba;
      if (a.modo === "juntar") {
        if (a.el.classList.contains("grupo-chip")) moverParaGrupo(tid, Number(a.el.dataset.grupo));
        else {
          const g = grupoDaAba(a.el.dataset.aba);
          if (g) moverParaGrupo(tid, g.id);
          else novoGrupoCom([a.el.dataset.aba, tid], { foco: tid });
        }
        return;
      }
      // reordenar: na borda de uma aba de grupo, entra no grupo; na de uma aba solta, fica solta
      const ref = a.el.classList.contains("grupo-chip") ? caixa(a.el) : a.el;
      if (a.modo === "antes") ref.before(src); else ref.after(src);
      const gAlvo = a.el.dataset.aba ? grupoDaAba(a.el.dataset.aba) : null;
      const gSrc = grupoDaAba(tid);
      if (gAlvo && gAlvo !== gSrc) moverParaGrupo(tid, gAlvo.id);
      else if (!gAlvo && gSrc) soltarDoGrupo(tid);
      salvarOrdemAbas();
      renderFaixa();
      return;
    }
    // grupo inteiro: o bloco vai antes/depois do alvo (fora de outro grupo)
    const bloco = caixa(src);
    const ref = caixa(a.el);
    if (a.modo === "antes") ref.before(bloco); else ref.after(bloco);
    salvarOrdemAbas();
    renderFaixa();
  });
  faixa.addEventListener("dragend", () => {
    arrastada?.classList.remove("arrastando-aba");
    arrastada = null;
    limpar();
  });
})();

// roda do mouse rola as abas na horizontal
$("#abas-terminais").addEventListener("wheel", (ev) => {
  const r = ev.currentTarget;
  if (r.scrollWidth <= r.clientWidth || Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) return;
  ev.preventDefault();
  r.scrollLeft += ev.deltaY;
}, { passive: false });

function itensMenuAba(t) {
  const i = t.info;
  const hub = estado.hubs.find((h) => h.id === i.hub_id);
  const sid = i.session_id;
  const agente = i.modo !== "shell";
  const caps = capsDaAba(t);
  const todas = [...estado.terminais.values()];
  const outras = todas.filter((x) => x !== t);
  const terminadas = todas.filter((x) => !x.info.parada && (!x.info.vivo || claudeSaiu(x)));
  const g = grupoDaAba(i.tid);
  return [
    i.parada ? { rotulo: tx("paradaAbrir", { nome: nomeAgente(t) }), icone: "play", acao: () => abrirParada(t), restaurarFoco: false } : null,
    sid && agente ? { rotulo: tx("renomear"), icone: "edit", atalho: "F2", acao: () => renomearAba(t), restaurarFoco: false } : null,
    sid && agente && caps.ler_conversa ? { rotulo: tx("lerConversa"), icone: "eye", acao: () => abrirLeitor(sid, i.hub_id), restaurarFoco: false } : null,
    sid && agente && caps.bifurcar ? { rotulo: tx("duplicar"), icone: "fork", dica: tx("abreCopiaDestaConversaOriginal"), acao: () => abrirTerminal("fork", sid, i.hub_id), restaurarFoco: false } : null,
    hub ? { rotulo: tx("novaConversaNesteProjeto"), icone: "plus", filhos: itensMenuAgentes(hub.id, { destino: destinoNoGrupo(g) }) } : null,
    hub && !MODO_JANELA ? { rotulo: tx("irProjeto", { nome: hub.nome }), icone: "home", local: true, acao: () => selecionarHub(hub.id), restaurarFoco: false } : null,
    // também no cartão, que os esconde quando o painel estreita
    hub ? { rotulo: tx("abrirProjetoVsCode"), icone: "code", acao: () => abrirExterno("vscode", hub.pasta) } : null,
    hub ? { rotulo: tx("abrirPastaExplorer"), icone: "folder", acao: () => abrirExterno("pasta", hub.pasta) } : null,
    sid ? { rotulo: tx("copiarIdConversa2"), icone: "copy", local: true, acao: () => copiarId(sid) } : null,
    { separador: true },
    ...itensGrupoDaAba(t),
    ...itensTunelDaAba(t),
    { separador: true },
    {
      rotulo: tx("terminalClaroTemaClaro"), icone: "terminal", interruptor: true, local: true, marcado: terminalAcompanhaTema(),
      dica: tx("padraoTerminalFicaEscuroQualquer2"), acao: () => definirTerminalAcompanha(!terminalAcompanhaTema()),
    },
    { separador: true },
    { rotulo: i.vivo ? tx("encerrarFechar") : tx("fecharAba"), icone: "x", atalho: "Ctrl W", perigo: i.vivo, acao: () => fecharTerminal(i.tid), restaurarFoco: false },
    { rotulo: tx("fecharOutras"), icone: "x", desabilitado: !outras.length, acao: () => fecharVarias(outras), restaurarFoco: false },
    { rotulo: tx("fecharTerminaram"), icone: "x", desabilitado: !terminadas.length, dica: tx("abasCujaConversaOuTerminal"), acao: () => fecharVarias(terminadas), restaurarFoco: false },
  ];
}

/** Fecha várias abas; se alguma ainda está aberta, pede uma confirmação só. */
async function fecharVarias(lista) {
  const vivas = lista.filter((x) => x.info.vivo && !claudeSaiu(x));
  if (vivas.length) {
    const ok = await confirmar({
      titulo: tx("fechar", { plural: txp("abas", lista.length) }),
      mensagem: tx("conversasAgenteContinuamListaRetomar", { plural: txp("aindaEstaoAbertasSeraoEncerradas", vivas.length) }),
      ok: tx("fechar2"), perigo: true,
    });
    if (!ok) return;
  }
  for (const x of lista) if (estado.terminais.has(x.info.tid)) await fecharTerminal(x.info.tid, { confirmar: false });
}

/** Renomear pela aba (F2 ou menu): edita o título no lugar; vale para conversa de qualquer Projeto. */
function renomearAba(t) {
  const i = t.info;
  if (!i.session_id) return;
  // aba de um grupo recolhido: abre o grupo (a aba aparece na faixa) antes de editar
  if (t.aba.offsetParent === null) ativarAba(i.tid, { focarTerminal: false });
  editarInline($(".rotulo", t.aba), {
    linha: t.aba, valor: i.titulo_sessao || "", rotulo: tx("tituloConversa"), placeholder: tx("vazioTituloAutomatico"),
    vazioPermitido: true, dica: false,
    aoSalvar: async (novo) => {
      if (estado.hubAtual?.id === i.hub_id && acharSessao(i.session_id)) return renomearSessao(i.session_id, novo);
      const r = await api("PUT", `/api/sessoes/${encodeURIComponent(i.session_id)}`, { hub_id: i.hub_id, titulo: novo });
      if (r?.titulo) {
        estado.tituloLocal.set(i.session_id, { titulo: r.titulo, ate: Date.now() + 20000 });
        t.info = { ...t.info, titulo_sessao: r.titulo };
        atualizarAba(t);
        atualizarTituloJanela();
      }
    },
  });
}

// "▾ N": menu de grupos e abas — todos os itens da faixa (cada grupo abre as abas dele); N = fora da vista
/** O pior código de um conjunto de abas, pela ordem da tabela única (aguarda, erro, pronto, ativo = subag, livre, aberta, fim). */
const piorCodigo = (ts) => ORDEM_ESTADOS.find((k) => ts.some((t) => t && codigoPartida(t) === k)) || "aberta";
ligarBotaoMenu($("#btn-abas-ocultas"), () => {
  // o estado entra no TEXTO do item (o glifo é aria-hidden)
  const itemAba = (t) => {
    const k = codigoPartida(t);
    return { rotulo: nivelDe(k) <= 2 ? `${tituloPartida(t)} — ${rotuloEstado(t, k)}` : tituloPartida(t), estadoGlifo: k, dica: textoEstado(t), local: true, acao: () => ativarAba(t.info.tid), restaurarFoco: false };
  };
  const itens = entradasFaixa().map((e) => {
    if (e.tid) { const t = estado.terminais.get(e.tid); return t ? itemAba(t) : null; }
    const g = estado.gruposAbas.get(e.gid);
    const ts = membrosVivos(g).map((m) => estado.terminais.get(m.tid));
    const pior = piorCodigo(ts);
    const resumo = resumoGrupo(ts);
    return {
      rotulo: `${g.nome} ×${ts.length}${resumo ? ` — ${resumo}` : ""}`, estadoGlifo: pior, local: true, dica: g.destacado ? tx("emOutraJanela") : undefined,
      filhos: [{ rotulo: tx("irParaGrupo"), icone: LAYOUTS[g.layout]?.icone || "grid", local: true, acao: () => ativarGrupo(g.id), restaurarFoco: false }, { separador: true }, ...ts.map(itemAba)],
    };
  });
  return { titulo: tx("gruposEAbas"), itens };
});
$("#abas-terminais").addEventListener("scroll", () => atualizarAbasOcultas(), { passive: true });
new ResizeObserver(() => atualizarAbasOcultas()).observe($("#abas-terminais"));

// "Nova conversa ▾" da lateral: agentes do Projeto da aba atual e "Em outro Projeto"
$("#btn-nova-conversa").addEventListener("click", () => {
  const h = hubAlvo();
  if (!h) return abrirDialogoHub(null);
  abrirTerminal("novo", null, h.id, { cli: cliPreferido(h.id) });
});
ligarBotaoMenu($("#btn-nova-conversa-menu"), () => {
  const h = hubAlvo();
  const outros = estado.hubs.filter((x) => x.id !== h?.id);
  const itens = [];
  if (h) {
    itens.push({ titulo: h.nome });
    itens.push(...itensMenuAgentes(h.id, { atalho: true }));
  }
  if (outros.length) {
    if (h) itens.push({ separador: true });
    itens.push({
      rotulo: h ? tx("outroProjeto") : tx("escolherProjeto"), icone: "folder",
      filhos: outros.map((o) => ({ rotulo: o.nome, icone: "folder", filhos: itensMenuAgentes(o.id) })),
    });
  }
  if (!itens.length) itens.push({ rotulo: tx("adicionarProjeto"), icone: "plus", acao: () => abrirDialogoHub(null) });
  return { itens };
});

// "+" no fim da faixa: nova conversa no Projeto do grupo à vista (entra no grupo se houver painel livre); ▾ escolhe o agente
$("#btn-nova-aba").addEventListener("click", () => novaConversaAqui());
ligarBotaoMenu($("#btn-nova-aba-menu"), () => ({ itens: itensNovaAba(), titulo: tx("novaConversa2") }));
// cabeçalho do Projeto (Início): nova conversa neste Projeto
$("#btn-hub-nova").addEventListener("click", () => {
  const h = estado.hubAtual;
  if (h) abrirTerminal("novo", null, h.id, { cli: cliPreferido(h.id) });
});
ligarBotaoMenu($("#btn-hub-nova-menu"), () => (estado.hubAtual ? { itens: itensMenuAgentes(estado.hubAtual.id, { preferidoPrimeiro: true }), titulo: estado.hubAtual.nome } : null));
// Partidas vazias: a ação está ali mesmo
$("#btn-partidas-nova").addEventListener("click", () => {
  const h = hubAlvo();
  if (!h) return abrirDialogoHub(null);
  abrirTerminal("novo", null, h.id, { cli: cliPreferido(h.id) });
});

// =========================================================================
// terminais
// =========================================================================
function ajustar(t) {
  if (!t.host.classList.contains("ativo")) return;
  // com o chat por cima, só a largura conta: a caixa de mensagem muda de altura e cada resize faz o agente redesenhar
  // a tela (e o terminal perder o lugar). A altura certa volta quando o chat sai.
  if (t.chat && t.ajustado) {
    try { const d = t.fit.proposeDimensions(); if (!d || !(d.cols > 0) || d.cols === t.term.cols) return; } catch { return; }
  }
  try { t.fit.fit(); t.ajustado = true; } catch {}
  if (!t.chat) registrarFolga(t); // com o chat, a caixa de mensagem tira altura
}

/** Quanto do #conteudo o terminal não usa (respiros, barra de rolagem): o tamanhoInicial desconta o mesmo. */
let folgaTerminal = null;
function registrarFolga(t) {
  const c = t.term?._core?._renderService?.dimensions?.css?.cell;
  if (!(c?.width > 0) || t.faixa || t.faixaMorta) return; // com uma faixa a altura útil é outra
  if ($("#conteudo").classList.contains("em-grade")) return; // na grade cada painel é uma fração do #conteudo
  const a = $("#conteudo").getBoundingClientRect();
  folgaTerminal = { w: a.width - (t.term.cols + 0.5) * c.width, h: a.height - (t.term.rows + 0.5) * c.height };
}

/** Vários ResizeObserver no mesmo quadro (arrastar a lateral): um fit só, no próximo quadro. */
function agendarAjuste(t) {
  if (t.rafAjuste) return;
  t.rafAjuste = requestAnimationFrame(() => { t.rafAjuste = 0; ajustar(t); });
}

/** Resize ao PTY com debounce: só o último {c, r} vai, ~100 ms depois do último fit (o agente redesenha a tela a cada um). */
const RESIZE_DEBOUNCE_MS = 100;
/** Aba que a janela destacada mostra (vista da principal): a principal não mexe no tamanho do PTY dela. */
function abaEmOutraJanela(t) {
  return !MODO_JANELA && (!!t.info.janela_id || !!grupoDaAba(t.info.tid)?.destacado);
}

function agendarResize(t, cols, rows) {
  if (abaEmOutraJanela(t)) return;
  t.resizePendente = { c: cols, r: rows };
  clearTimeout(t.timerResize);
  t.timerResize = setTimeout(() => enviarResize(t), RESIZE_DEBOUNCE_MS);
}

function enviarResize(t) {
  clearTimeout(t.timerResize);
  const p = t.resizePendente;
  t.resizePendente = null;
  if (!p || t.ws?.readyState !== 1) return;
  if (t.resizeEnviado && t.resizeEnviado.c === p.c && t.resizeEnviado.r === p.r) return;
  t.resizeEnviado = p;
  t.ws.send(JSON.stringify({ t: "r", c: p.c, r: p.r }));
}

/** A área mudou de uma vez só (Bordo abre ou fecha): ajusta e avisa o agente já. No próximo quadro o terminal nasce na
 *  largura certa; esperando o ResizeObserver ele aparecia cortado, sumia e só depois quebrava as linhas. */
function ajustarJa() {
  for (const t of estado.terminais.values()) {
    if (!t.host.classList.contains("ativo")) continue;
    ajustar(t);
    enviarResize(t);
  }
}

/** Fonte do terminal: a mesma pilha de --mono (CSS), 13px e entrelinha 1,2 (respiro sem abrir frestas nas molduras). */
const OPCOES_FONTE_TERMINAL = {
  fontFamily: getComputedStyle(document.documentElement).getPropertyValue("--mono").trim() || '"Cascadia Mono", Consolas, monospace',
  fontSize: 13, lineHeight: 1.2,
};

/** Célula real do terminal: de um xterm aberto (renderer), senão medida com a fonte dele num canvas. */
let celulaMedida = null;
function medirCelula() {
  for (const t of estado.terminais.values()) {
    const c = t.term?._core?._renderService?.dimensions?.css?.cell;
    if (c?.width > 0 && c?.height > 0) return (celulaMedida = { w: c.width, h: c.height });
  }
  if (celulaMedida) return celulaMedida;
  try {
    const ctx = document.createElement("canvas").getContext("2d");
    const { fontFamily, fontSize, lineHeight } = OPCOES_FONTE_TERMINAL;
    ctx.font = `${fontSize}px ${fontFamily}`;
    const m = ctx.measureText("W".repeat(40));
    const w = m.width / 40;
    const alturaFonte = (m.fontBoundingBoxAscent ?? fontSize * 0.8) + (m.fontBoundingBoxDescent ?? fontSize * 0.25);
    if (w > 0) celulaMedida = { w, h: Math.ceil(alturaFonte) * lineHeight };
  } catch {}
  return celulaMedida || { w: 8.4, h: 18 };
}

/** Tamanho em que o PTY nasce: o mesmo que o fit vai achar (sem um resize logo depois de abrir). */
function tamanhoInicial(destino = null) {
  const r = $("#conteudo").getBoundingClientRect();
  // na grade a aba nova nasce no tamanho de um painel (do grupo de destino, se houver)
  const layout = destino?.gid != null ? (estado.gruposAbas.get(destino.gid)?.layout || "1") : grade.layout;
  const { cols: gc, rows: gr } = LAYOUTS[layout] || LAYOUTS["1"];
  const naGrade = gc * gr > 1;
  const area = naGrade ? { width: r.width / gc, height: r.height / gr } : r;
  const { w, h } = medirCelula();
  // sem terminal medido ainda: respiro da área (16 + 8 dos lados, 12 + 8 em cima/embaixo), a barra
  // de rolagem (~8px) e o cartão da aba em cima (40px + borda)
  const folga = (!naGrade && folgaTerminal) || { w: 24 + 10, h: 20 + 41 };
  return { cols: Math.max(40, Math.floor((area.width - folga.w) / w)), rows: Math.max(10, Math.floor((area.height - folga.h) / h)) };
}

/** Abre o terminal e devolve o resumo dele (null se falhou). */
async function abrirTerminal(modo, sessionId, hubId, extra = {}) {
  const id = hubId ?? estado.hubAtual?.id;
  if (id == null) { toast(tx("selecioneProjetoPrimeiro"), "info"); return null; }
  // destino (só do front): {gid, posicao} — a aba nova entra nesse grupo, nesse painel
  const { destino = null, ...resto } = extra;
  // conversa nova sem agente escolhido: o padrão do Projeto, senão o último usado
  const corpo = { modo, session_id: sessionId, ...resto, ...tamanhoInicial(destino) };
  if (modo === "novo" && !corpo.cli && !corpo.comando) corpo.cli = cliPreferido(id);
  try {
    const info = await api("POST", `/api/hubs/${id}/terminais`, corpo);
    if (modo === "novo" && corpo.cli) { armazenamento.gravar(CHAVE_ULTIMO_CLI, corpo.cli); pintarBotaoNovaConversa(); }
    montarTerminal(info, true);
    if (destino?.gid != null && estado.gruposAbas.has(destino.gid)) moverParaGrupo(info.tid, destino.gid, destino.posicao ?? null, { ativar: false });
    ativarAba(info.tid);
    renderHubs();
    renderSessoes();
    salvarOrdemAbas();
    return info;
  } catch (e) {
    toast(e.message, "erro");
    return null;
  }
}

/** Combinações que o app intercepta mesmo com o foco no terminal. */
function atalhoNoTerminal(ev) {
  // Alt+Shift+←/→ move a aba ativa mesmo com o foco no terminal
  if (ev.altKey && ev.shiftKey && !ev.ctrlKey && !ev.metaKey && (ev.key === "ArrowLeft" || ev.key === "ArrowRight")) return true;
  // Alt+1…9 / Alt+0: ir para a aba N / Início (não Ctrl+Alt+dígito, que é AltGr no ABNT2)
  if (ehAltDigito(ev)) return true;
  // Ctrl+Alt+1…9: grupo N — só Ctrl+Alt de verdade; AltGr (que o Windows manda como Ctrl+Alt) fica com o terminal
  if (ehCtrlAltDigito(ev)) return true;
  if (ehCtrlTab(ev)) return true;                              // Ctrl+Tab / Ctrl+Shift+Tab
  if (!CO_MAC.soComando(ev) || ev.altKey) return false;
  if (CO_MAC.eh && /^[twk]$/i.test(ev.key)) return true;       // macOS: Cmd+T/W/K não são do terminal
  if (ehBarraInvertida(ev)) return true;                       // Ctrl+\ e Ctrl+Shift+\ (grade)
  if (!ev.shiftKey && emGrade() && /^Digit[1-6]$/.test(ev.code)) return true; // Ctrl+1…6: painel da grade
  if (ev.shiftKey && /^[twkfaedumol]$/i.test(ev.key)) return true; // Ctrl+Shift+T/W/K/F/A/E/D/U/M/O/L (O: Equipe OpenBot; L: Torre)
  return false;
}

/** Alt+1…9 / Alt+0. No macOS, só Ctrl+Option+0: Option+dígito escreve caracteres. */
function ehAltDigito(ev) {
  if (!ev.altKey || ev.metaKey || ev.shiftKey) return false;
  return CO_MAC.eh ? ev.ctrlKey && ev.code === "Digit0" : !ev.ctrlKey && /^Digit[0-9]$/.test(ev.code);
}

/** Ctrl+Tab e Ctrl+Shift+Tab, iguais nos dois sistemas (Cmd+Tab troca de programa no macOS). */
function ehCtrlTab(ev) { return ev.ctrlKey && !ev.altKey && !ev.metaKey && ev.key === "Tab"; }

/** Ctrl+Alt+dígito sem AltGr (no ABNT2 o AltGr+2 escreve "²" e chega como Ctrl+Alt). */
function ehCtrlAltDigito(ev) {
  return ev.ctrlKey && ev.altKey && !ev.metaKey && !ev.shiftKey && /^Digit[1-9]$/.test(ev.code)
    && !(ev.getModifierState && ev.getModifierState("AltGraph"));
}

/** Ctrl+V, Ctrl+Shift+V e Shift+Insert: colar no terminal. No macOS o Cmd+V chega como evento `paste` (colarDoEvento). */
function teclaDeColar(ev) {
  if (CO_MAC.eh) return false;
  if (ev.altKey || ev.metaKey) return false;
  if (ev.ctrlKey && (ev.key === "v" || ev.key === "V" || ev.code === "KeyV")) return true;
  return ev.shiftKey && !ev.ctrlKey && ev.key === "Insert";
}

/**
 * Cola no terminal sem depender do colar nativo do WebView2: lê o texto da área de
 * transferência (servidor local → API do Windows; navegador como reserva) e entrega ao
 * xterm com `term.paste()`, que faz o bracketed paste que o Claude espera. Sem texto e
 * com imagem, manda ^V: é assim que o Claude cola imagem (ele mesmo lê a área de
 * transferência), como no Windows Terminal.
 */
async function colarNoTerminal(t) {
  let lido = null;
  try { lido = await api("GET", "/api/area-de-transferencia"); } catch { lido = null; }
  let texto = lido && typeof lido.texto === "string" ? lido.texto : null;
  if (texto === null && (!lido || lido.erro)) {
    try { texto = await navigator.clipboard.readText(); } catch { texto = null; }
  }
  // Arquivos copiados no Explorer vencem; imagem sem texto (um print) também vira anexo.
  // O texto que o Excel/Word mandam junto com a imagem continua sendo colado como texto.
  if (lido && (lido.tem_arquivos || (lido.tem_imagem && !texto))) {
    await anexarDaAreaDeTransferencia(t);
  } else if (texto) {
    t.term.paste(texto);
  } else {
    toast(tx("nadaColarAreaTransferenciaEsta"));
  }
  t.term.focus();
}

/**
 * macOS: o Cmd+V (e o Colar do menu Editar) traz o conteúdo no próprio evento, sem o app precisar ler a área de transferência, o que
 * faria o sistema pedir permissão. Arquivos copiados no Finder e prints viram anexo; imagem que veio junto com texto (planilha, editor de
 * texto) é colada como texto, como no Windows.
 */
async function colarDoEvento(t, ev) {
  ev.preventDefault();
  ev.stopPropagation();
  const arquivos = [...(ev.clipboardData?.files || [])];
  const texto = ev.clipboardData?.getData("text/plain") || "";
  const soNomes = texto.split(/[\r\n]+/).every((x) => !x || arquivos.some((f) => x === f.name || x.endsWith(`/${f.name}`)));
  if (arquivos.length && soNomes) await anexarArquivosSoltos(t, arquivos);
  else if (texto) t.term.paste(texto);
  else toast(tx("nadaColarAreaTransferenciaEsta"));
  t.term.focus();
}

// ---- anexos: arquivo/imagem → pasta no disco → caminho no prompt --------------------------------
//   O Claude no terminal não recebe arquivo pela área de transferência; o app grava o arquivo
//   numa pasta (C:\Cais\anexos\<hub>\<data>\) e cola o caminho, que o Claude lê.

async function anexarDaAreaDeTransferencia(t) {
  let r;
  try {
    r = await api("POST", `/api/terminais/${encodeURIComponent(t.info.tid)}/anexos/area-de-transferencia`);
  } catch (e) {
    return toast(e.message || tx("naoFoiPossivelAnexar"), "erro");
  }
  entregarAnexos(t, r);
}

async function anexarArquivosSoltos(t, arquivos) {
  const juntos = { arquivos: [], avisos: [], pasta: null, texto: "" };
  for (const f of arquivos) {
    try {
      const resp = await fetch(`/api/terminais/${encodeURIComponent(t.info.tid)}/anexos?nome=${encodeURIComponent(f.name)}`, {
        method: "POST", headers: cabecalhosApi({ "Content-Type": "application/octet-stream" }), body: f,
      });
      const r = await resp.json().catch(() => ({}));
      if (!resp.ok) { juntos.avisos.push(r.detail || tx("erro6", { name: f.name, status: resp.status })); continue; }
      juntos.arquivos.push(...(r.arquivos || []));
      juntos.texto += r.texto || "";
      juntos.pasta = r.pasta || juntos.pasta;
    } catch (e) {
      juntos.avisos.push(`${f.name}: ${e.message}`);
    }
  }
  entregarAnexos(t, juntos);
}

function entregarAnexos(t, r) {
  const lista = r.arquivos || [];
  // no modo Chat o caminho entra na caixa de mensagem; no terminal vai para o prompt do terminal
  const naCaixa = !!r.texto && typeof Compositor !== "undefined" && Compositor.receberAnexo(t, r.texto);
  if (r.texto && !naCaixa) t.term.paste(r.texto);
  if (lista.length && gaveta.aberta && estado.abaAtiva === t.info.tid) carregarBordo(t, { forcar: true });
  for (const aviso of r.avisos || []) toast(aviso, lista.length ? "aviso" : "erro");
  if (!lista.length) return;
  const nomes = lista.map((a) => a.nome).join(", ");
  const msg = lista.length === 1 ? tx("anexado", { nomes }) : tx("anexos", { length: lista.length, nomes });
  const salvo = lista.find((a) => a.tipo === "arquivo" || a.tipo === "imagem");
  toast(msg, "ok", salvo ? {
    acoes: [{ rotulo: tx("mostrarPasta"), icone: "folder", fn: () => abrirExterno("pasta_do_arquivo", salvo.caminho) }],
  } : {});
  if (!naCaixa) t.term.focus();
}

const temArquivosNoArraste = (ev) => Array.from(ev.dataTransfer?.types || []).includes("Files");

// arquivo solto fora do terminal não pode navegar a janela (o WebView2 abriria o arquivo no lugar do app)
document.addEventListener("dragover", (ev) => { if (temArquivosNoArraste(ev)) ev.preventDefault(); });
document.addEventListener("drop", (ev) => { if (temArquivosNoArraste(ev)) ev.preventDefault(); });

function aceitarArquivosSoltos(t, host) {
  let profundidade = 0;
  host.addEventListener("dragenter", (ev) => {
    if (!temArquivosNoArraste(ev)) return;
    profundidade += 1;
    host.classList.add("soltando");
  });
  host.addEventListener("dragover", (ev) => {
    if (!temArquivosNoArraste(ev)) return;
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "copy";
  });
  host.addEventListener("dragleave", () => {
    profundidade = Math.max(0, profundidade - 1);
    if (!profundidade) host.classList.remove("soltando");
  });
  host.addEventListener("drop", (ev) => {
    if (!temArquivosNoArraste(ev)) return;
    ev.preventDefault();
    ev.stopPropagation();
    profundidade = 0;
    host.classList.remove("soltando");
    const arquivos = Array.from(ev.dataTransfer.files || []);
    if (arquivos.length) anexarArquivosSoltos(t, arquivos);
  });
}

/** Respostas automáticas do xterm: Device Attributes (ESC [ ? 1 ; 2 c), posição do cursor (ESC [ l ; c R), status (ESC [ 0 n). */
const RE_RESPOSTA_TERMINAL = /^(?:\x1b\[[?>]?[\d;]*c|\x1b\[\d+;\d+R|\x1b\[0n)+$/;

const indicadorAbrindo = (info) => el("div", { class: "terminal-carregando", "aria-hidden": "true" },
  el("span", { class: "girador" }), info.modo === "shell" ? tx("abrindoTerminal") : tx("iniciando", { v: info.cli_nome || tx("oAgente2") }));

function montarTerminal(info, nova = false) {
  if (estado.terminais.has(info.tid)) return estado.terminais.get(info.tid);
  const hostId = `term-${info.tid}`;
  const host = el("div", { class: "terminal-host", id: hostId, role: "tabpanel", "data-conteudo": info.tid, "aria-label": info.titulo });
  // até o primeiro byte do PowerShell/Claude (~2 s) o terminal ficaria todo preto: indicador discreto
  const carregando = nova && !info.parada ? indicadorAbrindo(info) : null;
  if (carregando) host.append(carregando);
  $("#leitor").before(host);

  const term = new Terminal({
    ...OPCOES_FONTE_TERMINAL,
    cursorBlink: false, // ligado só na aba ativa (atualizarCursorBlink)
    scrollback: 5000,
    minimumContrastRatio: 4.5,
    // ConPTY do Windows: reflow e quebra de linha do jeito que o PTY manda (sem buildNumber o
    // navegador não sabe a build; o xterm então trata como ConPTY moderno, com reflow)
    ...(CO_MAC.eh ? {} : { windowsPty: { backend: "conpty" } }),
    allowProposedApi: true,
    theme: temaTerminal(),
    // links que o agente manda prontos (OSC 8): sem isto o xterm usa confirm() + window.open() vazio, e na janela
    // nativa o Windows recebia "about:blank" e oferecia a loja. Só http/https (allowNonHttpProtocols fica desligado).
    linkHandler: { activate: (_ev, url) => abrirExterno("url", url) },
  });
  Larguras.usar(term);
  const fit = new FitAddon.FitAddon();
  term.loadAddon(fit);
  // o xterm mora numa área própria: a faixa "Claude encerrou" entra acima dela sem cobrir a saída.
  // O espaçamento (e a margem de baixo) fica na área; o xterm abre numa tela interna SEM padding,
  // porque o FitAddon mede a altura do pai (border-box): com padding no pai ele contava linhas a mais
  // e as últimas (prompt e linha de status do Claude) ficavam abaixo da borda.
  const tela = el("div", { class: "terminal-tela" });
  const area = el("div", { class: "terminal-area" }, tela);
  const passe = el("div", { class: "passe", role: "group", "aria-label": tx("cartaoAba") });
  host.append(passe, area);
  term.open(tela);

  term.attachCustomKeyEventHandler((ev) => {
    // atalhos do app: o xterm não consome; o keydown sobe até o document
    if (atalhoNoTerminal(ev)) return false;
    // colar: o app trata (o colar nativo do WebView2 falhava com texto de várias linhas)
    if (teclaDeColar(ev)) {
      if (ev.type === "keydown") { ev.preventDefault(); colarNoTerminal(t); }
      return false;
    }
    // Ctrl+C com seleção copia; sem seleção vai para o processo (interrompe). No macOS quem copia é o Cmd+C.
    if (ev.type === "keydown" && CO_MAC.soComando(ev) && !ev.shiftKey && !ev.altKey && ev.key.toLowerCase() === "c" && term.hasSelection()) {
      navigator.clipboard.writeText(term.getSelection()).catch(() => {});
      term.clearSelection();
      return false;
    }
    return true;
  });

  if (CO_MAC.eh) area.addEventListener("paste", (ev) => colarDoEvento(t, ev), true);

  // URLs no terminal abrem no navegador padrão (nunca navegam esta janela)
  term.registerLinkProvider({
    provideLinks(y, cb) {
      const links = urlsDaLinha(term.buffer.active, y).map((u) => ({ ...u, activate: (_ev, url) => abrirExterno("url", url) }));
      cb(links.length ? links : undefined);
    },
  });

  const rotuloInicial = info.titulo_sessao || info.titulo;
  const fechar = el("button", { class: "fechar", type: "button", tabindex: "-1", "aria-label": tx("fechar3", { rotuloInicial }), title: tx("fecharCtrlWCliqueMeio") }, icone("x"));
  const aba = el("div", {
    class: "aba" + (nova ? " entrando" : ""), role: "tab", tabindex: "-1", "aria-selected": "false",
    "aria-controls": hostId, "data-aba": info.tid, "data-tipo": "terminal", title: rotuloInicial, draggable: "true",
  },
    el("span", { class: "aba-slot", "aria-hidden": "true" }),
    el("span", { class: "rotulo" }, rotuloInicial),
    el("span", { class: "aba-sub", hidden: true }),
    el("span", { class: "aba-projeto", hidden: true }),
    el("span", { class: "aba-tun", hidden: true }),
    fechar,
  );
  aba.addEventListener("click", (ev) => { if (!ev.target.closest(".fechar, .tun-n")) ativarAba(info.tid); });
  fechar.addEventListener("click", (ev) => { ev.stopPropagation(); fecharTerminal(info.tid); });
  aba.addEventListener("mousedown", (ev) => { if (ev.button === 1) ev.preventDefault(); }); // sem auto-scroll
  aba.addEventListener("auxclick", (ev) => { if (ev.button === 1) { ev.preventDefault(); fecharTerminal(info.tid); } });
  $("#abas-terminais").append(aba);

  const t = {
    info, term, fit, host, aba, passe, faixaMorta: null, desdeLocal: new Date().toISOString(), ctx: null, ws: null, carregando, tentativas: 0, linha: "", faixa: null, otimista: null, retomando: null,
    obs: null, rafAjuste: 0, timerResize: null, resizePendente: null, resizeEnviado: null,
  };
  aceitarArquivosSoltos(t, host);  // arquivos soltos na aba viram anexo (caminho no prompt)
  ligarPainelDaGrade(t);           // clique foca o painel; uma linha das Partidas solta aqui ocupa o painel
  if (carregando) setTimeout(() => tirarCarregando(t), 15000);
  estado.terminais.set(info.tid, t);
  // o estado com que a aba nasce (ou volta, num reload/reabrir) conta como visto, menos o concluído: esse é o
  // info.visto do servidor que decide (PRONTO que ninguém viu segue PRONTO no reload e na janela destacada)
  if (info.estado !== "concluido") estado.vistos.set(info.tid, info.estado_desde || null);
  estado.digitado.set(info.tid, info.estado_desde || null);
  atualizarAba(t);
  if (!info.parada) conectar(t);

  term.onData((d) => {
    if (t.ws?.readyState !== 1) return;
    if (t.reproduzindo && RE_RESPOSTA_TERMINAL.test(d)) return; // resposta do xterm a uma consulta do histórico
    t.ws.send(JSON.stringify({ t: "i", d }));
    observarDigitacao(t, d);
  });
  term.onResize(({ cols, rows }) => agendarResize(t, cols, rows));
  // a tela interna é o que o fit mede: faixa, banner de conexão e barra de abas mudam o tamanho dela
  t.obs = new ResizeObserver(() => agendarAjuste(t));
  t.obs.observe(tela);
  atualizarCursorBlink();
  atualizarSufixosAbas();
  if (typeof Compositor !== "undefined" && Compositor.carregado) { Compositor.montar(t); Compositor.aplicarVisivel(t); }
  return t;
}

// ---- "trabalhando" otimista: Enter com texto numa aba de Claude ativa ----------------------------
//   O hook UserPromptSubmit confirma alguns segundos depois; até lá a aba, a linha do histórico e a
//   lateral já mostram "trabalhando" (o backend desfaz sozinho se nenhum hook chegar em 15 s).

/** Acompanha a linha digitada (texto imprimível desde o último Enter; colar conta; setas não). */
function observarDigitacao(t, d) {
  const digitou = d.includes("\x1b[200~") || (d.charCodeAt(0) !== 0x1b && /[\r\x20-\x7e\u00a0-\uffff]/.test(d));
  if (digitou && t.preencher) t.preencher = null; // o usu\u00e1rio come\u00e7ou a escrever: o prompt sugerido n\u00e3o entra por cima
  if (t.info.modo !== "shell" && digitou) marcarDigitado(t);
  if (t.info.modo === "shell" || capsDaAba(t).hooks !== "completo") return; // sem hooks para confirmar: sem otimista
  if (d.includes("\x1b[200~")) { // colado (bracketed paste): quebras de linha dentro do colado não enviam
    t.linha += d.replace(/\x1b\[20[01]~/g, "").replace(/[\r\n]+/g, " ");
    return;
  }
  if (d.charCodeAt(0) === 0x1b) return; // setas, Home/End e outras sequências de escape
  for (const ch of d) {
    if (ch === "\r") { enviouLinha(t, t.linha.trim()); t.linha = ""; }
    else if (ch === "\x7f" || ch === "\b") t.linha = t.linha.slice(0, -1);
    else if (ch === "\x03" || ch === "\x15" || ch === "\x1b") t.linha = ""; // Ctrl+C, Ctrl+U, Esc
    else if (ch >= " ") t.linha += ch;
  }
}

function marcarDigitado(t) {
  const i = t.info;
  if (estado.digitado.get(i.tid) === (i.estado_desde || null)) return;
  estado.digitado.set(i.tid, i.estado_desde || null);
  renderHubs();
}

function enviouLinha(t, texto) {
  const i = t.info;
  // comandos de barra (/exit, /model…), bash (!) e memória (#) não abrem um turno do Claude
  if (!texto || /^[/!#]/.test(texto)) return;
  if (!i.vivo || claudeSaiu(t)) return;
  // Enter com o Claude trabalhando entra na fila; numa pergunta de permissão é a resposta, não um prompt
  if (i.estado === "trabalhando" || i.estado === "aguardando_permissao") return;
  const agora = new Date();
  t.otimista = { desde: agora.getTime(), ate: agora.getTime() + 15000 };
  t.info = { ...i, estado: "trabalhando", estado_desde: agora.toISOString(), precisa_de_voce: false, detalhe: null, segundo_plano: null };
  if (olhandoAba(i.tid)) estado.vistos.set(i.tid, t.info.estado_desde);
  t.carencia = null;
  if (!ehN3(t.kUlt)) t.n3Desde = agora.getTime();
  t.kUlt = codigoPartida(t);
  t.chaveUlt = chaveAvisoN1(t);
  atualizarAba(t);
  atualizarAvisoN1();
  atualizarTituloJanela();
  renderHubs();
  renderSessoes();
  api("POST", `/api/terminais/${encodeURIComponent(i.tid)}/estado`, { estado: "trabalhando" }).catch(() => {
    // backend sem a rota (ou recusou): o otimista local vale até o hook confirmar ou 15 s passarem
  });
}

/** Na sincronização, o "trabalhando" local vence o estado velho do servidor até algo mais novo chegar. */
function aplicarOtimista(t, info) {
  const o = t.otimista;
  if (!o) return info;
  const desdeServidor = Date.parse(info.estado_desde || "") || 0;
  const maisNovo = desdeServidor >= o.desde - 1500; // o próprio POST /estado, o hook, ou o fim do turno
  if (Date.now() > o.ate || maisNovo || !info.vivo || info.claude_ativo === false || info.estado === "claude_saiu") {
    t.otimista = null;
    return info;
  }
  return { ...info, estado: "trabalhando", estado_desde: t.info.estado_desde, precisa_de_voce: false, detalhe: null, segundo_plano: null };
}

// ---- confirmação de abertura (toast de sucesso só com o Claude de pé) ------------------------------
const CONFIRMAR_APOS_MS = 4000; // o marcador de fim do backend acusa na hora o claude que sai logo ao abrir

function esperarConfirmacao(t, msg) {
  t.confirmar = { msg, desde: Date.now(), ate: Date.now() + 30000 };
  for (const ms of [2500, 5000, CONFIRMAR_APOS_MS + 300]) setTimeout(() => { if (t.confirmar) sincronizarTerminais(); }, ms);
}

function confirmarAbertura(t) {
  const c = t.confirmar;
  if (!c) return;
  const i = t.info;
  if (!i.vivo || claudeSaiu(t) || Date.now() > c.ate) { t.confirmar = null; return; } // saiu: a faixa explica
  if (i.evento && Date.now() - c.desde >= CONFIRMAR_APOS_MS) { t.confirmar = null; toast(c.msg, "ok", { duracao: 3600 }); }
}

// ---- faixa "{agente} encerrou" (o terminal continua vivo na aba) ------------------------------------

// ---- aba parada: voltou na partida no lugar dela, sem abrir o agente (ele não retoma a conversa) ------
//   Escolher a aba não abre nada: só o botão (ou o menu da aba). O terminal fica escondido até lá.
function pintarParada(t) {
  const parada = !!t.info.parada;
  t.host.classList.toggle("parada", parada);
  if (!parada) { t.painelParada?.remove(); t.painelParada = null; return; }
  if (t.painelParada) return;
  const nome = nomeAgente(t);
  const p = el("div", { class: "aba-parada", role: "group", "aria-label": tx("paradaTitulo", { nome }), tabindex: "-1" },
    el("strong", {}, tx("paradaTitulo", { nome })),
    el("p", {}, tx("paradaPorque", { nome })),
    el("div", { class: "aba-parada-acoes" },
      el("button", { class: "btn btn-sm primario escrita", type: "button", onclick: () => abrirParada(t) }, icone("play"), tx("paradaAbrir", { nome })),
      el("button", { class: "btn-fantasma btn-sm", type: "button", onclick: () => fecharTerminal(t.info.tid, { confirmar: false }) }, icone("x"), tx("fecharAba"))));
  t.host.append(p);
  t.painelParada = p;
  if (conexao.fora) pintarOffline(p);
}

/** O agente abriu nesta aba (pelo botão daqui ou em outra janela): o terminal aparece e se liga. */
function paradaAbriu(t) {
  if (t.ws || t.info.parada) return;
  tirarCarregando(t);
  t.carregando = indicadorAbrindo(t.info);
  t.host.append(t.carregando);
  setTimeout(() => tirarCarregando(t), 15000);
  conectar(t);
}

async function abrirParada(t) {
  if (!t.info.parada || t.abrindoParada) return;
  const tid = t.info.tid, fica = ondeEstou();
  t.abrindoParada = true;
  for (const b of $$("button", t.painelParada || t.host)) b.disabled = true;
  try {
    const info = await api("POST", `/api/terminais/${encodeURIComponent(tid)}/abrir`, tamanhoInicial());
    if (estado.terminais.get(tid) !== t) return;
    t.info = { ...t.info, ...info };
    atualizarAba(t);
    paradaAbriu(t);
    renderHubs();
    renderFaixa();
    if (estado.abaAtiva === tid) requestAnimationFrame(() => { ajustar(t); if (fica()) t.term.focus(); });
  } catch (e) {
    for (const b of $$("button", t.painelParada || t.host)) b.disabled = false;
    toast(tx("paradaNaoAbriu", { nome: nomeAgente(t), message: e.message }), "erro");
  } finally {
    t.abrindoParada = false;
  }
}

/** Aba morta: faixa de 40px sobre o rodapé, "Conversa fechada. [Retomar] [Fechar aba]". */
function pintarFaixaMorta(t) {
  const i = t.info;
  pintarParada(t);
  if (i.vivo || i.parada) {
    if (t.faixaMorta) { t.faixaMorta.remove(); t.faixaMorta = null; requestAnimationFrame(() => ajustar(t)); }
    return;
  }
  if (t.faixaMorta) return;
  const agente = i.modo !== "shell";
  const podeRetomar = agente && i.session_id && capsDaAba(t).retomar;
  const f = el("div", { class: "faixa-morta", role: "status" },
    el("strong", {}, agente ? tx("conversaFechada") : tx("terminalEncerrado")),
    podeRetomar ? el("button", {
      class: "btn btn-sm escrita", type: "button", title: tx("retomaConversaNumaAbaNova"),
      onclick: async () => { const r = await abrirTerminal("resume", i.session_id, i.hub_id); if (r) fecharTerminal(i.tid, { confirmar: false }); },
    }, icone("resume"), tx("retomar")) : null,
    el("button", { class: "btn-fantasma btn-sm", type: "button", onclick: () => fecharTerminal(i.tid, { confirmar: false }) }, icone("x"), tx("fecharAba")));
  t.host.append(f);
  t.faixaMorta = f;
  if (conexao.fora) pintarOffline(f);
  requestAnimationFrame(() => ajustar(t));
}

function pintarFaixaSaida(t) {
  const i = t.info;
  pintarFaixaMorta(t);
  if (!claudeSaiu(t)) {
    t.retomando = null;
    if (t.faixa) { t.faixa.remove(); t.faixa = null; requestAnimationFrame(() => ajustar(t)); }
    return;
  }
  const retomando = !!t.retomando;
  const sig = JSON.stringify([i.saida?.motivo ?? null, i.saida?.em ?? null, i.session_id ?? null, retomando, quando(i.saida?.em)]);
  if (t.faixa?.dataset.sig === sig) return;
  const motivo = motivoSaida(i.saida?.motivo, i.saida?.codigo);
  const nome = nomeAgente(t);
  const podeRetomar = capsDaAba(t).retomar;
  const faixa = el("div", { class: "faixa-saida" + (retomando ? " retomando" : ""), role: "status", "data-sig": sig },
    el("span", { class: "faixa-ic", "aria-hidden": "true" }, retomando ? el("span", { class: "girador" }) : icone("power")),
    el("div", { class: "faixa-texto" },
      el("strong", {}, retomando ? tx("retomandoConversaNestaAba") : tx("encerrouTerminalSegueAberto2", { nome })),
      el("span", { class: "faixa-motivo", title: motivo }, retomando ? tx("terminalRecebeuComandoRetomada") : `${motivo}${i.saida?.em ? ` · ${quando(i.saida.em)}` : ""}`)),
    el("div", { class: "faixa-acoes" },
      !retomando && i.session_id && podeRetomar ? el("button", {
        class: "btn btn-sm primario escrita faixa-retomar", type: "button",
        title: tx("retomaConversaNestaMesmaAba", { v: i.session_id.slice(0, 8) }), onclick: () => retomarAqui(t),
      }, icone("resume"), tx("retomarAqui")) : null,
      !retomando ? el("button", {
        class: "btn btn-sm escrita faixa-nova", type: "button", title: tx("conversaNovaNumaAbaNova", { nome }),
        onclick: () => abrirTerminal("novo", null, i.hub_id, i.cli ? { cli: i.cli } : {}),
      }, icone("plus"), tx("novaConversa2")) : null,
      el("button", {
        class: "btn-fantasma btn-sm faixa-fechar", type: "button", title: tx("fechaAbaEncerraTerminal"),
        onclick: () => fecharTerminal(i.tid, { confirmar: false }),
      }, icone("x"), tx("fecharAba"))));
  // clicar na faixa fora dos botões não tira o foco do terminal
  faixa.addEventListener("mousedown", (ev) => { if (!ev.target.closest("button")) ev.preventDefault(); });
  if (t.faixa) t.faixa.replaceWith(faixa);
  else { t.passe.after(faixa); requestAnimationFrame(() => ajustar(t)); }
  t.faixa = faixa;
  if (conexao.fora) pintarOffline(faixa);
}

async function retomarAqui(t) {
  const tid = t.info.tid;
  t.retomando = Date.now();
  pintarFaixaSaida(t);
  // o botão clicado some com a faixa redesenhada: o foco vai já para o terminal (não cai no body)
  if (estado.abaAtiva === tid) t.term.focus();
  const fica = ondeEstou();
  try {
    // a resposta já é o terminal no ciclo novo (claude_ativo: true, ocioso): a faixa some sem esperar o polling
    const info = await api("POST", `/api/terminais/${encodeURIComponent(tid)}/retomar-aqui`);
    if (info?.tid === tid && estado.terminais.get(tid) === t) {
      t.info = { ...t.info, ...info };
      atualizarAba(t);
      renderHubs();
      renderSessoes();
    }
  } catch (e) {
    t.retomando = null;
    pintarFaixaSaida(t);
    return toast(e.rotaAusente
      ? tx("retomarMesmaAbaAindaNao")
      : tx("naoFoiPossivelRetomarNesta", { message: e.message }), "erro");
  }
  if (estado.abaAtiva === tid && fica()) t.term.focus();
  // a faixa some quando o Claude voltar (SessionStart → claude_ativo: true); sem isso em 20 s, volta a oferecer
  const marca = t.retomando;
  for (const ms of [1200, 3000, 6000, 10000]) setTimeout(() => { if (t.retomando === marca) sincronizarTerminais(); }, ms);
  setTimeout(() => {
    if (t.retomando !== marca || !estado.terminais.has(tid)) return;
    t.retomando = null;
    pintarFaixaSaida(t);
    toast(tx("naoVoltouNestaAba20", { nomeAgente: nomeAgente(t) }), "aviso", { acao: { rotulo: tx("irAba3"), icone: "arrow-right", fn: () => ativarAba(tid) } });
  }, 20000);
}

function atualizarAba(t) {
  const i = t.info;
  if (typeof Compositor !== "undefined") Compositor.aoAtualizar(t); // fila do compositor: solta a próxima quando o turno acaba
  const vivo = !!i.vivo;
  const est = estadoDaAba(t);
  t.aba.classList.toggle("morta", !vivo);
  // cor do Projeto: borda de cima da aba e moldura do painel na grade (estado continua no código e na forma)
  const cor = corDaAba(t);
  pintarCorProjeto(t.aba, cor);
  pintarCorProjeto(t.host, cor);
  t.aba.classList.toggle("destacada", !!i.janela_id && !MODO_JANELA);
  if (est) t.aba.dataset.estado = est; else delete t.aba.dataset.estado;
  // um slot só: em repouso o glifo do agente (ou o ícone do Terminal); com estado, o glifo do estado
  const k = codigoPartida(t);
  t.aba.dataset.cod = k; // (não data-k: as regras [data-k] .pt-marca valeriam para tudo dentro da aba)
  const slot = $(".aba-slot", t.aba);
  const slotSig = `${k}|${i.modo}|${i.cli || ""}`;
  if (slot && slot.dataset.sig !== slotSig) {
    slot.dataset.sig = slotSig;
    // LIVRE e ABERTA (repouso): o glifo do agente; nos outros, a marca do estado
    slot.replaceChildren(k === "livre" || k === "aberta"
      ? (i.modo === "shell" ? icone("terminal") : glifoAgente({ cli: i.cli, nome: i.cli_nome }))
      : glifoEstado(k, ""));
  }
  // AGUARDA / ERRO: rótulo em âmbar (texto, nunca fundo); PRONTO: rótulo 600 em tinta
  t.aba.classList.toggle("precisa", ehN1(k));
  t.aba.classList.toggle("nao-visto", k === "pronto");
  const rot = rotuloAba(t);
  const saiu = est === "claude_saiu";
  const txt = textoEstado(t);
  const desde = desdeDaAba(t) ? tx("desde", { dataAbsoluta: dataAbsoluta(desdeDaAba(t)) }) : ""; // a hora exata não envelhece na dica
  // no claude_saiu o backend põe o motivo cru em `detalhe`: a aba mostra a versão legível
  const extra = saiu ? `\n${motivoSaida(i.saida?.motivo, i.saida?.codigo)}` : detalheDe(i) ? `\n${detalheDe(i)}` : "";
  const subTxt = textoSubagentes(t);
  const planoTxt = textoSegundoPlano(t);
  t.aba.title = `${rot} — ${txt}${desde}${extra}${subTxt ? `\n${subTxt}` : ""}${planoTxt ? `\n${planoTxt}` : ""}`;
  t.aba.setAttribute("aria-label", `${rot}, ${txt}${subTxt ? `, ${subTxt}` : ""}${planoTxt ? `, ${planoTxt}` : ""}`);
  $(".rotulo", t.aba).textContent = tituloPartida(t);
  // ↳ alias · Nome: o subagente que roda agora (workspace), na cor da pasta
  const sub = $(".aba-sub", t.aba);
  const subSig = JSON.stringify([sigSubagentes(t), idiomaAtual()]);
  if (sub && sub.dataset.sig !== subSig) {
    sub.dataset.sig = subSig;
    const chips = chipsSubagentes(t);
    sub.replaceChildren(...(chips ? [chips] : []));
    sub.hidden = !chips;
  }
  $(".fechar", t.aba).setAttribute("aria-label", tx("fechar4", { rot }));
  t.host.setAttribute("aria-label", rot);
  pintarTunelAba(t);
  pintarFaixaSaida(t);
  pintarPasse(t);
}


/** Nome do Projeto ao lado do título da aba só quando é preciso distinguir: outra aba com o mesmo título. */
function atualizarSufixosAbas() {
  const contagem = new Map();
  for (const t of estado.terminais.values()) {
    const k = normalizar(tituloPartida(t));
    contagem.set(k, (contagem.get(k) || 0) + 1);
  }
  for (const t of estado.terminais.values()) {
    const n = $(".aba-projeto", t.aba);
    if (!n) continue;
    const repetido = contagem.get(normalizar(tituloPartida(t))) > 1;
    const nome = repetido ? (t.info.hub_nome || estado.hubs.find((h) => h.id === t.info.hub_id)?.nome || "") : "";
    if (n.textContent !== nome) n.textContent = nome;
    n.hidden = !nome;
  }
  atualizarAbasOcultas();
}

/** Abas de terminal fora da área visível da faixa (rolagem horizontal). */
function abasOcultas() {
  const faixa = $("#abas-terminais");
  const r = faixa.getBoundingClientRect();
  // itens da faixa à vista no DOM (abas soltas, chips de grupo e abas do grupo aberto) que a rolagem escondeu
  return $$(".aba[data-aba], .grupo-chip", faixa).filter((a) => {
    if (a.offsetParent === null) return false;
    const x = a.getBoundingClientRect();
    return x.right > r.right + 2 || x.left < r.left - 2;
  });
}

function atualizarAbasOcultas() {
  const faixa = $("#abas-terminais");
  faixa.classList.toggle("transborda-dir", faixa.scrollLeft + faixa.clientWidth < faixa.scrollWidth - 2);
  faixa.classList.toggle("transborda-esq", faixa.scrollLeft > 2);
  const ocultas = abasOcultas();
  const b = $("#btn-abas-ocultas");
  b.hidden = !ocultas.length;
  if (!ocultas.length) return;
  $("#abas-ocultas-n").textContent = String(ocultas.length);
  const aviso = ocultas.some((a) => a.classList.contains("precisa"));
  b.classList.toggle("tem-aviso", aviso);
  const r = txp("itensForaVista", ocultas.length) + (aviso ? tx("algumaAguardandoVoce") : "");
  b.title = r;
  b.setAttribute("aria-label", r);
}

const RE_URL = /\bhttps?:\/\/[^\s"'<>`{}|\\^[\]]+[^\s"'<>`{}|\\^[\].,;:!?)]/g;

const LINHAS_URL = 12; // teto de linhas emendadas para cada lado

/**
 * As URLs que passam pela linha `y` (1 = primeira do buffer), com o endereço inteiro mesmo quando ele quebrou no fim
 * da tela (isWrapped): antes, clicar na 1ª metade abria um endereço cortado. A posição sai da célula, não do índice
 * do texto, porque emoji e ideograma ocupam duas colunas.
 */
function urlsDaLinha(buffer, y) {
  let ini = y - 1, fim = y - 1;
  if (!buffer.getLine(ini)) return [];
  while (ini > 0 && y - 1 - ini < LINHAS_URL && buffer.getLine(ini).isWrapped) ini--;
  while (fim - (y - 1) < LINHAS_URL && buffer.getLine(fim + 1)?.isWrapped) fim++;
  let texto = "";
  const onde = []; // índice no texto → célula { x, y } (1 = primeira) e a largura dela
  for (let l = ini; l <= fim; l++) {
    const linha = buffer.getLine(l);
    for (let c = 0; c < linha.length; c++) {
      const cel = linha.getCell(c);
      if (!cel || !cel.getWidth()) continue; // 2ª metade de um caractere largo
      const s = cel.getChars() || " ";
      for (let k = 0; k < s.length; k++) onde.push({ x: c + 1, y: l + 1 });
      texto += s;
    }
  }
  return [...texto.matchAll(RE_URL)]
    .map((m) => ({ text: m[0], range: { start: onde[m.index], end: onde[m.index + m[0].length - 1] } }))
    .filter((u) => u.range.start.y <= y && u.range.end.y >= y);
}

/** Ordem das abas para o backend reabrir igual (coalesce chamadas seguidas). */
let timerOrdemAbas = null;
function salvarOrdemAbas() {
  if (MODO_JANELA) return; // a janela destacada só vê parte das abas: a ordem é da principal
  clearTimeout(timerOrdemAbas);
  timerOrdemAbas = setTimeout(() => {
    const tids = ordemAbas().filter((id) => estado.terminais.has(id));
    api("PUT", "/api/terminais/ordem", { tids }).catch(() => {});
    // a ordem dos grupos acompanha a da faixa (o reabrir devolve igual)
    const ids = entradasFaixa().filter((e) => e.gid != null).map((e) => e.gid);
    const atual = gruposOrdenados().map((g) => g.id);
    if (ids.length > 1 && ids.join() !== atual.slice(0, ids.length).join()) {
      ids.forEach((id, i) => { const g = estado.gruposAbas.get(id); if (g) g.ordem = i; });
      comGrupos(() => api("PUT", "/api/grupos-abas/ordem", { ids: [...ids, ...atual.filter((x) => !ids.includes(x))] })).catch(() => {});
    }
  }, 300);
}

function tirarCarregando(t) {
  if (!t.carregando) return;
  t.carregando.remove();
  t.carregando = null;
}

function conectar(t) {
  clearTimeout(t.timerReconexao);
  if (conexao.fora) return; // servidor fora: a recuperação reconecta as abas vivas
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/terminais/${t.info.tid}?token=${encodeURIComponent(TOKEN)}`);
  t.ws = ws;
  ws.onopen = () => {
    t.tentativas = 0;
    t.term.reset();
    // o primeiro frame é o histórico: até o xterm terminar de escrevê-lo, respostas automáticas dele (DA/CPR)
    // não vão para o PTY (senão viram "[?1;2c" digitado no prompt). Teto de 1,5 s se o histórico vier vazio.
    t.reproduzindo = true;
    t.replayPedido = false;
    clearTimeout(t.timerReplay);
    t.timerReplay = setTimeout(() => { t.reproduzindo = false; }, 1500);
    ajustar(t);
    // na (re)conexão o tamanho vai já: o servidor pode ter o de outra janela — exceto quando a aba está
    // destacada em outra janela: o PTY tem um tamanho só, e quem manda nele é a janela que a mostra
    clearTimeout(t.timerResize);
    t.resizePendente = null;
    if (abaEmOutraJanela(t)) { t.resizeEnviado = null; return; }
    t.resizeEnviado = { c: t.term.cols, r: t.term.rows };
    ws.send(JSON.stringify({ t: "r", c: t.term.cols, r: t.term.rows }));
  };
  ws.onmessage = (ev) => {
    t.ultimaSaida = Date.now(); // o prompt sugerido ("Nova conversa com este agente") espera a saída assentar
    tirarCarregando(t);
    if (t.reproduzindo && !t.replayPedido) {
      t.replayPedido = true;
      t.term.write(ev.data, () => { t.reproduzindo = false; clearTimeout(t.timerReplay); });
    } else t.term.write(ev.data);
  };
  ws.onclose = () => {
    if (t.ws !== ws) return;
    if (estado.terminais.get(t.info.tid) !== t || !t.info.vivo) return;
    sincronizarTerminais(); // o terminal caiu: o estado da aba muda já, não no próximo polling
    // sem spam: espera crescente, e nada enquanto o servidor estiver fora (a recuperação reconecta)
    t.tentativas++;
    if (t.tentativas >= 2) conexao.verificar();
    const espera = Math.min(10000, 1500 * 2 ** Math.min(t.tentativas - 1, 3));
    t.timerReconexao = setTimeout(() => conectar(t), espera);
  };
}

async function fecharTerminal(tid, { confirmar: pedirConfirmacao = true } = {}) {
  const t = estado.terminais.get(tid);
  if (!t) return;
  const saiu = claudeSaiu(t);
  const claude = t.info.modo !== "shell" && !saiu;
  if (t.info.vivo && conexao.fora) {
    return toast(tx("semConexaoInternaTerminalNao"), "aviso");
  }
  if (t.info.vivo && pedirConfirmacao) {
    const rot = rotuloAba(t); // título real da conversa (o mesmo da aba), não o rótulo fixo da abertura
    const nome = nomeAgente(t);
    const naFila = (t.info.fila || []).filter((m) => !m.de).length;
    const fica = (capsDaAba(t).retomar ? tx("conversaContinuaListaRetomar") : "")
      + (naFila ? ` ${txp(t.info.session_id && capsDaAba(t).retomar ? "fecharFilaGuardada" : "fecharFilaPerdida", naFila)}` : "");
    const ok = await confirmar({
      titulo: tx("encerrarEsteTerminal"),
      mensagem: claude
        ? tx("seraFinalizadoRecebeCtrlC", { rot, nome, fica })
        : saiu
          ? tx("jaTinhaEncerradoTerminalAba", { nome, rot, fica })
          : tx("seraFinalizado", { rot }),
      ok: tx("encerrar"), perigo: true,
    });
    if (!ok || !estado.terminais.has(tid)) return;
  }
  // até o SessionEnd chegar, a linha do histórico mostra "encerrando…"
  const sidFechado = claude && t.info.vivo && t.info.session_id;
  if (sidFechado) estado.encerrando.set(sidFechado, Date.now());
  // vizinha para ativar se a aba fechada era a atual: no mesmo grupo primeiro (a grade continua), senão na faixa
  const gFechado = grupoDaAba(tid);
  const ordem = ordemAbas();
  const i = ordem.indexOf(tid);
  const doGrupo = gFechado ? gFechado.membros.map((m) => m.tid).filter((x) => x !== tid && estado.terminais.has(x)) : [];
  const vizinha = doGrupo.find((x) => grade.paineis.includes(x)) || doGrupo[0] || ordem[i + 1] || ordem[i - 1] || (MODO_JANELA ? null : "painel");

  estado.terminais.delete(tid);
  window.BotsAba?.esquecer(tid);
  if (typeof Compositor !== "undefined") Compositor.aoFechar(t); // o WebSocket do modo Chat fecha junto
  estado.vistos.delete(tid);
  for (const k of estado.vistosEnviados) if (k.startsWith(`${tid}|`)) estado.vistosEnviados.delete(k);
  estado.digitado.delete(tid);
  estado.dispensados.delete(tid);
  if (estado.saiuNoTurno.delete(tid)) gravarMapaLocal(CHAVE_SAIU_NO_TURNO, estado.saiuNoTurno);
  estado.avisoN1.delete(tid);
  nativo.chamar("esquecer", tid); // aba fechada: nada de aviso, lembrete ou flash por ela
  nativo.vistos.delete(tid);
  lembreteNavegador.esquecer(tid);
  atualizarAvisoN1();
  desligarWebgl(t);
  // o backend tira a aba fechada do grupo sozinho; aqui só o espelho local (grupo vazio é apagado)
  if (gFechado) tirarDoGrupoLocal(tid, { persistir: false });
  sincronizarGrade();
  t.info.vivo = false;
  clearTimeout(t.timerReconexao);
  clearTimeout(t.timerResize);
  if (t.rafAjuste) cancelAnimationFrame(t.rafAjuste);
  try { t.obs?.disconnect(); } catch {}
  t.obs = null;
  try { t.ws?.close(); } catch {}
  t.host.remove();
  t.aba.remove();
  // o xterm agenda refresh em requestAnimationFrame; descartar antes disso (aba recém-aberta)
  // estoura "reading 'dimensions'" dentro dele — então descarta depois de dois quadros
  requestAnimationFrame(() => requestAnimationFrame(() => { try { t.term.dispose(); } catch {} }));
  if (estado.abaAtiva === tid) ativarAba(vizinha);
  else { aplicarGrade(); renderFaixa(); }
  if (sidFechado) renderSessoes();
  await api("DELETE", `/api/terminais/${tid}`).catch(() => {});
  salvarOrdemAbas();
  atualizarTituloJanela();
  atualizarSufixosAbas();
  renderHubs();
  if (estado.abaAtiva === "painel") carregarSessoes();
  // o SessionEnd leva alguns segundos: consulta mais cedo que o polling de 5 s
  if (sidFechado) for (const ms of [1500, 3500, 7000]) setTimeout(() => { if (estado.encerrando.has(sidFechado)) carregarSessoes(); }, ms);
}

/** Uma consulta de /api/terminais por vez: quem chama no meio pega a que está em voo, mais uma rodada no fim. */
let sincEmVoo = null;
let sincDeNovo = false;
function sincronizarTerminais() {
  if (sincEmVoo) { sincDeNovo = true; return sincEmVoo; }
  sincEmVoo = (async () => {
    try {
      do { sincDeNovo = false; await sincronizarTerminaisAgora(); } while (sincDeNovo);
    } finally {
      sincEmVoo = null;
    }
  })();
  return sincEmVoo;
}

async function sincronizarTerminaisAgora() {
  let lista;
  // os grupos vêm junto (fechar a janela destacada em outro lugar só aparece aqui)
  const versao = estado.versaoGrupos;
  const pedidoGrupos = api("GET", "/api/grupos-abas").catch(() => null);
  try {
    lista = await api("GET", "/api/terminais");
  } catch {
    return;
  }
  const grupos = await pedidoGrupos;
  if (grupos && versao === estado.versaoGrupos) aplicarGruposDoServidor(grupos.grupos || []);
  // janela destacada: só as abas dela (as outras nem montam: o PTY tem um tamanho só)
  if (MODO_JANELA) {
    lista = lista.filter(pertenceAJanela);
    for (const t of [...estado.terminais.values()]) if (!lista.some((x) => x.tid === t.info.tid)) desmontarLocal(t);
    verificarJanelaViva(lista);
  }
  const noServidor = new Set();
  // o que outra janela viu sair no meio do turno desde a última sincronização
  estado.saiuNoTurno = lerMapaLocal(CHAVE_SAIU_NO_TURNO, estado.saiuNoTurno);
  let janelaMudou = false; // aba solta destacada/devolvida em outro lugar: a vista (aviso x terminal) muda
  const CAMPOS = ["vivo", "parada", "titulo", "titulo_sessao", "session_id", "estado", "estado_desde", "parado_desde", "detalhe", "precisa_de_voce", "claude_ativo", "cli_nome", "visto", "dispensado", "detalhe_codigo", "abrindo", "limite_volta_em",
    "hub_cor", "hub_cor_claro", "janela_id", "hub_nome"];
  for (let info of lista) {
    noServidor.add(info.tid);
    // aba destacada sozinha voltou (a janela dela fechou em outro lugar): reconecta na largura daqui
    const velho = estado.terminais.get(info.tid);
    if (!MODO_JANELA && velho && (velho.info.janela_id || null) !== (info.janela_id || null)) janelaMudou = true;
    if (!MODO_JANELA && velho?.info.janela_id && !info.janela_id) setTimeout(() => reconectarAba(info.tid), 0);
    const local = info.session_id && estado.tituloLocal.get(info.session_id);
    if (local) {
      if (info.titulo_sessao === local.titulo || Date.now() > local.ate) estado.tituloLocal.delete(info.session_id);
      else info.titulo_sessao = local.titulo;
    }
    const existente = estado.terminais.get(info.tid);
    if (existente) info = aplicarOtimista(existente, info);
    const t = existente || montarTerminal(info);
    const antes = t.info;
    const acompanha = existente && !estado.primeiraSinc; // transições só depois da 1ª sincronização (nada de aviso de estado antigo)
    const kAntes = existente ? (t.kUlt ?? codigoPartida(t)) : null;
    const chaveAntes = existente ? (t.chaveUlt ?? chaveAvisoN1(t)) : null;
    let mudou = CAMPOS.some((k) => antes[k] !== info[k]) || quando(antes.estado_desde) !== quando(info.estado_desde)
      || JSON.stringify(antes.saida ?? null) !== JSON.stringify(info.saida ?? null) || (claudeSaiu(t) && quando(info.saida?.em) !== quando(antes.saida?.em))
      || JSON.stringify(antes.subagentes_ativos ?? []) !== JSON.stringify(info.subagentes_ativos ?? [])
      || JSON.stringify(antes.segundo_plano ?? null) !== JSON.stringify(info.segundo_plano ?? null)
      || JSON.stringify(antes.pergunta ?? null) !== JSON.stringify(info.pergunta ?? null)
      || JSON.stringify([antes.fila ?? [], antes.respondendo ?? null, antes.lista ?? null]) !== JSON.stringify([info.fila ?? [], info.respondendo ?? null, info.lista ?? null])
      || JSON.stringify([antes.bots ?? [], antes.bots_passaram ?? [], antes.choques ?? 0]) !== JSON.stringify([info.bots ?? [], info.bots_passaram ?? [], info.choques ?? 0])
      || sigTunelInfo(antes) !== sigTunelInfo(info);
    t.info = info;
    // saída no meio do turno (trabalhando/subagentes → saiu): é ERRO, não FIM
    if (acompanha && claudeSaiu(t) && !claudeSaiu({ info: antes }) && ["trabalhando", "aguardando_subagentes"].includes(antes.estado)) {
      t.saiuNoTurno = info.saida?.em || "?";
      estado.saiuNoTurno.set(info.tid, t.saiuNoTurno);
      gravarMapaLocal(CHAVE_SAIU_NO_TURNO, estado.saiuNoTurno);
    }
    registrarSubagentes(t, !existente || estado.primeiraSinc);
    if (JSON.stringify(antes.bots ?? []) !== JSON.stringify(info.bots ?? [])) window.OpenBot?.presencaMudou();
    confirmarAbertura(t);
    if (olhandoAba(info.tid)) registrarVisto(info); // ativa ou painel da grade à vista
    // carência de 3 s ao virar PRONTO vindo de ATIVO/SUBAG (relógio local: o polling é de 5/15 s)
    if (codigoBruto(t) !== "pronto") t.carencia = null;
    else if (acompanha && !t.carencia && ehN3(kAntes)) {
      t.carencia = { k: kAntes, ate: Date.now() + CARENCIA_PRONTO_MS };
      setTimeout(() => fimCarencia(t), CARENCIA_PRONTO_MS + 60);
    }
    const k = codigoPartida(t);
    // carimbo de entrada em N3: ATIVO↔SUBAG não reordena a linha
    if (!ehN3(k)) t.n3Desde = null;
    else if (!t.n3Desde || !ehN3(kAntes)) t.n3Desde = acompanha ? Date.now() : (Date.parse(info.estado_desde || "") || Date.now());
    if (k !== kAntes) mudou = true;
    t.kUlt = k;
    t.chaveUlt = chaveAvisoN1(t);
    if (acompanha) notificarTransicao(t, kAntes, chaveAntes);
    if (mudou) atualizarAba(t);
    if (antes.parada && !info.parada && info.vivo) paradaAbriu(t);
  }
  for (const t of estado.terminais.values()) {
    if (!noServidor.has(t.info.tid) && (t.info.vivo || t.info.parada)) { t.info = { ...t.info, vivo: false, parada: false, precisa_de_voce: false }; atualizarAba(t); }
  }
  if (!MODO_JANELA) { // abas que já não existem no servidor saem do localStorage (a destacada só vê as dela)
    let podou = false;
    for (const tid of [...estado.saiuNoTurno.keys()]) if (!noServidor.has(tid)) { estado.saiuNoTurno.delete(tid); podou = true; }
    if (podou) gravarMapaLocal(CHAVE_SAIU_NO_TURNO, estado.saiuNoTurno);
    for (const tid of [...estado.dispensados.keys()]) if (!noServidor.has(tid)) estado.dispensados.delete(tid);
  }
  estado.primeiraSinc = false;
  if (abaAbrindo() && !polling.emVoo) agendarPolling(); // a rodada marcada pode estar a 20 s
  if (janelaMudou) aplicarGrade();
  atualizarTituloJanela();
  renderFaixa(); // contagem e código dos grupos
  atualizarSufixosAbas();
  renderHubs();
  atualizarAvisoN1(); // toast único de N1: entra quem chegou, sai quem foi resolvido
  // cartão: branch, modelo, custo e arquivos das abas à vista (nada disso passa pelo caminho de saída do PTY)
  for (const t of estado.terminais.values()) {
    if (t.host.classList.contains("ativo") || !t.ctx) carregarContextoAba(t);
  }
  // Bordo aberto: Agora e Tripulação acompanham o estado (o conteúdo do transcript vem no ciclo do Bordo)
  renderBordo();
  if (leitor.aberto && leitor.sid) pintarCabecalhoLeitor(); // "Retomar" ↔ "Ir para aba"
  tunelAposSincronizar();
  window.Torre?.aoSincronizar();
  window.Inicio?.aoSincronizar();
  window.Distribuir?.aoSincronizar();
}

// janela voltou ao foco: a aba ativa e os painéis da grade à vista contam como vistos
window.addEventListener("focus", () => {
  nativo.chamar("focou"); // o app voltou ao foco: nenhuma janela do Cais segue piscando na barra de tarefas
  nativo.seloForcar = true; // reaplica o selo (Explorer reiniciado ou falha depois do "ok"); o repintar envia
  const t = estado.terminais.get(estado.abaAtiva);
  if (t) marcarVisto(t);
  marcarPaineisAVista();
  repintarEstados(); // PRONTO visto vira LIVRE em todas as superfícies; o toast de N1 da aba à vista sai
});

// outra janela (principal ou destacada) viu uma saída no meio do turno (Dispensar e visto chegam pelo push)
window.addEventListener("storage", (e) => {
  if (e.key !== CHAVE_SAIU_NO_TURNO && e.key !== null) return;
  estado.saiuNoTurno = lerMapaLocal(CHAVE_SAIU_NO_TURNO, estado.saiuNoTurno);
  for (const t of estado.terminais.values()) { t.kUlt = codigoPartida(t); t.chaveUlt = chaveAvisoN1(t); atualizarAba(t); }
  repintarEstados();
  renderSessoes();
});

// =========================================================================
// diálogo de hub
// =========================================================================
let hubEditando = null;

// ---- cor do Projeto no diálogo: paleta do servidor (GET /api/cores-projeto); só vai no PUT se o usuário escolher ----
const corHub = { escolhida: undefined }; // undefined = não mexeu; null = volta à automática; "chave" da paleta

async function carregarCoresProjeto() {
  if (estado.coresProjeto) return estado.coresProjeto;
  try { estado.coresProjeto = await api("GET", "/api/cores-projeto"); } catch { estado.coresProjeto = null; }
  return estado.coresProjeto || [];
}

function pintarCoresHub(hub) {
  const caixa = $("#hub-cores");
  const lista = estado.coresProjeto || [];
  caixa.hidden = !lista.length;
  if (!lista.length) return;
  const valorAtual = corHub.escolhida !== undefined ? (corHub.escolhida ?? "auto")
    : hub?.cor_definida ? (hub.cor_chave || "custom") : "auto";
  const opcao = (valor, nome, cor, extra = null) => {
    const amostra = el("span", { class: "cor-amostra", "aria-hidden": "true" }, extra);
    pintarCorProjeto(amostra, cor);
    return el("label", { class: "cor-opcao cor-projeto", title: nome },
      el("input", { type: "radio", name: "cor_projeto", value: valor, "aria-label": nome, checked: valorAtual === valor }), amostra);
  };
  // "Automática": a cor que o servidor dá pelo id (na criação ainda não existe: amostra neutra)
  const auto = opcao("auto", hub ? tx("corAutomaticaNome", { nome: lista.find((c) => c.chave === hub.cor_chave)?.nome || "" }) : tx("corAutomatica"),
    hub && !hub.cor_definida ? { e: hub.cor, c: hub.cor_claro } : { e: null, c: null }, el("span", { class: "cor-auto-a" }, "A"));
  const opcoes = [auto, ...lista.map((c) => opcao(c.chave, c.nome, { e: c.hex, c: c.hex_claro }))];
  if (hub?.cor_definida && !hub.cor_chave) opcoes.push(opcao("custom", tx("corPersonalizada"), { e: hub.cor, c: hub.cor_claro }));
  $("#hub-cores-opcoes").replaceChildren(...opcoes);
  const nomePadrao = hub && !hub.cor_definida ? lista.find((c) => c.chave === hub.cor_chave)?.nome : null;
  const nomeSel = valorAtual === "auto" ? (nomePadrao ? tx("corAutomaticaNome", { nome: nomePadrao }) : tx("corAutomatica"))
    : valorAtual === "custom" ? tx("corPersonalizada") : lista.find((c) => c.chave === valorAtual)?.nome || "";
  $("#hub-cor-nome").textContent = nomeSel;
}

$("#hub-cores-opcoes").addEventListener("change", (ev) => {
  const v = ev.target.value;
  if (v === "custom") return;
  corHub.escolhida = v === "auto" ? null : v;
  pintarCoresHub(hubEditando);
  $(`#hub-cores-opcoes input[value="${CSS.escape(v)}"]`)?.focus();
});

function abrirDialogoHub(hub, { focar = null } = {}) {
  hubEditando = hub || null;
  const f = $("#form-hub");
  f.nome.value = hub?.nome || "";
  f.pasta.value = hub?.pasta || "";
  f.subpasta.checked = false;
  // tipo e pastas do workspace (Projeto do tipo pasta: o formulário de sempre)
  f.tipo.value = ehWorkspace(hub) ? "workspace" : "pasta";
  wsForm.linhas = ehWorkspace(hub) ? (hub.pastas || []).map(linhaWsDe) : [];
  limparEntradasWs();
  aplicarTipoForm();
  corHub.escolhida = undefined;
  pintarCoresHub(hub);
  carregarCoresProjeto().then(() => {
    if (!$("#dlg-hub").open || hubEditando !== (hub || null)) return;
    pintarCoresHub(hub);
    if (tipoDoForm() === "workspace") renderWs(); // a cor automática de cada pasta sai da paleta
  });
  preencherAgentePadrao(hub?.cli_padrao || "");
  atualizarPastaFinal();
  f.nome.removeAttribute("aria-invalid");
  f.pasta.removeAttribute("aria-invalid");
  $("#dlg-hub-titulo").textContent = hub ? tx("editarProjeto") : tx("adicionarProjeto2");
  $("#btn-salvar-hub").textContent = hub ? tx("salvarAlteracoes") : tx("adicionar");
  f.nome.dataset.auto = hub ? "" : "1"; // nome ainda não digitado: acompanha o nome da pasta
  $("#btn-salvar-hub").disabled = false;
  $("#dlg-hub-erro").hidden = true;
  $("#dlg-hub-abrir-existente").hidden = true;
  fecharMenuContexto(false);
  $("#dlg-hub").showModal();
  const campo = focar && f[focar] ? f[focar] : hub ? f.nome : f.pasta;
  campo.focus();
  campo.select?.();
}

/** Opções do "Agente padrão": vazio = o último usado; agente fora do PATH continua escolhível (com aviso). */
function preencherAgentePadrao(atual) {
  const sel = $("#hub-cli-padrao");
  const lista = estado.clis.length ? estado.clis : [{ id: CLI_PADRAO, nome: "Claude Code", disponivel: true }];
  const opcoes = [el("option", { value: "" }, tx("nenhumUsaUltimoAgenteAberto"))];
  for (const c of lista) opcoes.push(el("option", { value: c.id }, c.nome + (c.disponivel === false ? tx("naoEncontradoPath3") : "")));
  if (atual && !lista.some((c) => c.id === atual)) opcoes.push(el("option", { value: atual }, tx("removido", { atual })));
  sel.replaceChildren(...opcoes);
  sel.value = atual || "";
}

function erroHub(msg, campo, acao = null) {
  const p = $("#dlg-hub-erro");
  $("#dlg-hub-erro-msg").textContent = msg;
  const b = $("#dlg-hub-abrir-existente");
  b.hidden = !acao;
  b.onclick = null;
  if (acao) { b.textContent = acao.rotulo; b.onclick = acao.fn; }
  p.hidden = false;
  if (campo) { campo.setAttribute("aria-invalid", "true"); campo.focus(); }
}

/** Mesmo nome de pasta que o servidor usa (store.nome_de_pasta): "Operação" → "Operacao". */
function nomeDePasta(nome) {
  const s = String(nome || "").normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/[^\x20-\x7e]/g, "")
    .replace(/[<>:"/\\|?*]+/g, "").replace(/\s+/g, " ").trim().replace(/^\.+|\.+$/g, "").replace(/ /g, "-");
  return s.slice(0, 60) || "projeto";
}

const mesmaPasta = (a, b) => String(a || "").replace(/[\\/]+$/, "").toLowerCase() === String(b || "").replace(/[\\/]+$/, "").toLowerCase();

/** Prévia de onde os agentes vão rodar quando o hub mora numa subpasta. */
function atualizarPastaFinal() {
  const f = $("#form-hub");
  const p = $("#hub-pasta-final");
  const base = f.pasta.value.trim();
  if (f.subpasta.checked && base) {
    p.textContent = tx("agentesVaoRodarCriadaAo", { replace: base.replace(/[\\/]+$/, ""), nomeDePasta: nomeDePasta(f.nome.value) });
    p.hidden = false;
  } else {
    p.hidden = true;
  }
}

$("#form-hub").addEventListener("input", (ev) => {
  ev.target.removeAttribute?.("aria-invalid");
  $("#dlg-hub-erro").hidden = true;
  const f = ev.currentTarget;
  // pasta que já é de outro hub: liga a subpasta sozinho (é o jeito de ter vários hubs nela)
  if (ev.target === f.nome) f.nome.dataset.auto = f.nome.value.trim() ? "" : "1";
  // a Pasta vem primeiro: o Nome é preenchido com o nome da pasta até o usuário digitar um
  if (ev.target === f.pasta && !hubEditando && f.nome.dataset.auto === "1") {
    f.nome.value = f.pasta.value.trim().split(/[\\/]/).filter(Boolean).pop() || "";
  }
  if (ev.target === f.pasta && !hubEditando) {
    f.subpasta.checked = estado.hubs.some((h) => mesmaPasta(h.pasta, f.pasta.value.trim()) || mesmaPasta(h.pasta_base, f.pasta.value.trim()));
  }
  atualizarPastaFinal();
});
$("#form-hub").addEventListener("change", atualizarPastaFinal);

/** 409: a pasta já é de outro hub — oferece abrir esse hub em vez de duplicar. */
function erroPastaDuplicada(e, campo) {
  const existente = e.dados?.hub_existente;
  const hub = existente && (estado.hubs.find((h) => h.id === existente.id) || existente);
  if (!hub?.id) return erroHub(e.message, campo);
  const sugestao = e.dados?.sugestao_subpasta;
  if (sugestao) {
    // vários hubs na mesma pasta: este vai para uma subpasta com o nome dele
    erroHub(tx("essaPastaJaProjetoTer", { nome: hub.nome, sugestao }), campo, {
      rotulo: tx("criarSubpasta"),
      fn: () => {
        const f = $("#form-hub");
        f.subpasta.checked = true;
        atualizarPastaFinal();
        f.requestSubmit();
      },
    });
    $("#dlg-hub-abrir-existente").focus();
    return;
  }
  erroHub(tx("essaPastaJaProjeto", { nome: hub.nome }), campo, {
    rotulo: tx("abrir2", { nome: hub.nome }),
    fn: async () => {
      $("#dlg-hub").close("cancel");
      if (!estado.hubs.find((h) => h.id === hub.id)) await carregarHubs().catch(() => {});
      await selecionarHub(hub.id);
      $(`li[data-hub-id="${hub.id}"] .hub-item`)?.focus({ preventScroll: true });
    },
  });
  $("#dlg-hub-abrir-existente").focus();
}

$("#form-hub").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  const tipo = tipoDoForm();
  let corpo;
  if (tipo === "workspace") {
    corpo = { nome: f.nome.value.trim(), tipo: "workspace" };
    if (!validarWs()) return;
    if (!corpo.nome) return erroHub(tx("nomeAoProjeto"), f.nome);
    corpo.pastas = wsForm.linhas.map((l) => ({ pasta: l.pasta, alias: l.alias || undefined, principal: l.principal, cor: l.cor }));
  } else {
    // Projeto do tipo pasta: o corpo de sempre (o tipo só vai quando um workspace volta a ser pasta)
    corpo = { nome: f.nome.value.trim(), pasta: f.pasta.value.trim(), subpasta: f.subpasta.checked };
    if (ehWorkspace(hubEditando)) corpo.tipo = "pasta";
    if (!corpo.nome) return erroHub(tx("nomeAoProjeto"), f.nome);
    if (!corpo.pasta) return erroHub(tx("informePastaProjeto"), f.pasta);
  }
  // agente padrão: na edição vai sempre ("" volta a "último usado"); na criação, só se escolhido
  const cliPadrao = f.cli_padrao.value || null;
  if (hubEditando || cliPadrao) corpo.cli_padrao = cliPadrao;
  // cor: só se o usuário escolheu (a chave da paleta; null = volta à automática) — mandar a resolvida fixaria o padrão
  if (corHub.escolhida !== undefined && (hubEditando || corHub.escolhida)) corpo.cor = corHub.escolhida;
  const btn = $("#btn-salvar-hub");
  btn.disabled = true;
  try {
    const hub = hubEditando
      ? await api("PUT", `/api/hubs/${hubEditando.id}`, corpo)
      : await api("POST", "/api/hubs", corpo);
    const editou = !!hubEditando;
    $("#dlg-hub").close("ok");
    agentesWs.delete(hub.id); // pastas novas ou trocadas: o catálogo de agentes é relido
    await carregarHubs();
    if (editou && ("cor" in corpo || "pastas" in corpo)) sincronizarTerminais(); // a cor nova vai já para as bordas e os chips
    await selecionarHub(hub.id);
    toast(editou ? tx("projetoAtualizado") : tx("projetoAdicionado", { nome: hub.nome }), "ok");
  } catch (e) {
    if (tipo === "workspace" && e.status === 400 && atribuirErroWs(e.message)) return;
    if (e.status === 409) erroPastaDuplicada(e, f.pasta);
    else erroHub(e.message, /agente|agent/i.test(e.message) ? f.cli_padrao : /pasta|caminho|folder|path/i.test(e.message) ? (tipo === "workspace" ? $("#ws-add-campo") : f.pasta)
      : /\bcor\b|colou?r|contraste|contrast/i.test(e.message) ? $("#hub-cores-opcoes input:checked") : /nome|name/i.test(e.message) ? f.nome : null);
  } finally {
    btn.disabled = false;
  }
});

$("#btn-escolher-pasta").addEventListener("click", async () => {
  const btn = $("#btn-escolher-pasta");
  btn.disabled = true;
  try {
    const { pasta } = await api("POST", "/api/escolher-pasta");
    if (pasta) {
      const f = $("#form-hub");
      f.pasta.value = pasta;
      f.pasta.removeAttribute("aria-invalid");
      if (!f.nome.value.trim()) f.nome.value = pasta.split(/[\\/]/).filter(Boolean).pop() || "";
      f.pasta.dispatchEvent(new Event("input", { bubbles: true }));  // liga a subpasta se a pasta já for de outro hub
    }
  } catch (e) {
    erroHub(e.status === 501 ? tx("seletorPastaIndisponivelModoNavegador") : e.message, $("#form-hub").pasta);
  } finally {
    btn.disabled = false;
  }
});

// =========================================================================
// workspaces: Projeto com várias pastas (hubs.tipo = "workspace")
//   Cada pasta tem um alias, que é o nome do plugin gerado no lançamento: os agentes dela viram
//   "alias:Nome". A cor da pasta sai da paleta de Projeto (o servidor resolve a padrão pela ordem) e,
//   como a do Projeto, só aparece como borda ou marca. O Projeto do tipo pasta não muda em nada.
// =========================================================================
const ehWorkspace = (h) => h?.tipo === "workspace";
const RE_ALIAS = /^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/;
const ALIAS_MAX = 64;
const ALIAS_RESERVADOS = new Set(["cais"]); // nome do plugin de ferramentas do app
const caminhoAbsoluto = (p) => /^[A-Za-z]:[\\/]/.test(p) || /^\\\\[^\\]/.test(p);
const nomeFinalPasta = (p) => String(p || "").split(/[\\/]/).filter(Boolean).pop() || "";
const corDaPasta = (p) => (p?.cor ? { e: p.cor, c: p.cor_claro || p.cor } : { e: null, c: null });

/** O mesmo slug do servidor para o alias padrão: "Back End" → "back-end". */
function slugAlias(nome) {
  const s = String(nome || "").normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, ALIAS_MAX).replace(/-+$/g, "");
  return s || "pasta";
}

/** Marca quadrada na cor da pasta (o mesmo quadradinho do Projeto nas Partidas). */
function marcaPasta(cor, classe = "") {
  const m = el("span", { class: `ws-marca${classe ? ` ${classe}` : ""}`, "aria-hidden": "true" });
  pintarCorProjeto(m, cor);
  return m;
}

/** Selo "■ alias" de uma pasta: borda e marca na cor dela, o texto continua tinta. */
function seloPasta(p) {
  const n = el("span", { class: "ws-selo", title: p.pasta || undefined }, marcaPasta(corDaPasta(p)), el("span", { class: "ws-selo-alias" }, p.alias || "—"));
  pintarCorProjeto(n, corDaPasta(p));
  return n;
}

// ---- subagente rodando agora: "↳ alias · Nome" (aba, linha das Partidas, cartão; histórico na gaveta) ----
//   Em TODA aba de Claude (o servidor manda a lista para toda aba com hooks completos); alias e cor da
//   pasta só em aba de workspace — fora dele o chip é neutro, só o nome.
const subagentesDaAba = (t) => {
  const l = Array.isArray(t?.info?.subagentes_ativos) && t.info.modo !== "shell" ? t.info.subagentes_ativos : [];
  return l.length > 1 ? [...l].sort((a, b) => String(b.desde || "").localeCompare(String(a.desde || ""))) : l; // o mais novo primeiro
};
// agent_id é a chave confiável (o backend casa por ele); o DTO de hoje ainda não o expõe, então cai no tool_use_id
const chaveSubagente = (s) => s.agent_id || s.tool_use_id || `${s.subagent_type}|${s.desde}`;
// o `em` do catálogo entra na assinatura: quando ele chega, o subagente sem prefixo ganha a pasta principal
const sigSubagentes = (t) => {
  const l = subagentesDaAba(t);
  return l.length ? [agentesWs.get(t.info.hub_id)?.em ?? 0, ...l.map((s) => [chaveSubagente(s), s.subagent_type, s.cor, s.cor_claro])] : [];
};

/**
 * Pasta de um subagente. O servidor dá alias/cor pelo prefixo "alias:"; sem prefixo, um agente da
 * pasta principal (carregado nativo) ainda é reconhecido pelo catálogo, se ele já foi lido.
 */
function resolverSubagente(hubId, s) {
  const nome = s.nome || s.subagent_type || "?";
  // fora de workspace: chip neutro só com o nome (o prefixo "plugin:" cortaria o que importa); o tipo
  // inteiro ("plugin:Nome") fica na dica, sem alias nem cor
  if (!ehWorkspace(estado.hubs.find((h) => h.id === hubId))) return { alias: null, nome, tipo: s.subagent_type || null, cor: { e: null, c: null }, pasta: null };
  if (s.alias) return { alias: s.alias, nome, cor: s.cor ? { e: s.cor, c: s.cor_claro || s.cor } : { e: null, c: null }, pasta: s.pasta || null };
  if (!agentesWs.has(hubId) && ehWorkspace(estado.hubs.find((h) => h.id === hubId))) carregarAgentesWs(hubId); // repinta ao chegar
  const princ = (agentesWs.get(hubId)?.dados || []).find((p) => p.principal && p.alias);
  if (princ?.agentes?.some((a) => a.nome === nome)) return { alias: princ.alias, nome, cor: corDaPasta(princ), pasta: princ.pasta };
  return { alias: null, nome, cor: { e: null, c: null }, pasta: null };
}
const rotuloSubagente = (r) => (r.alias ? `${r.alias} · ${r.nome}` : r.tipo || r.nome);

function chipSubagente(t, s, { pulsar = false } = {}) {
  const r = resolverSubagente(t.info.hub_id, s);
  const n = el("span", { class: "sub-chip" + (pulsar ? " pulsa" : "") + (r.cor.e ? "" : " neutro"), title: r.tipo || undefined },
    el("span", { class: "sub-seta", "aria-hidden": "true" }, "↳"),
    r.alias ? el("span", { class: "sub-alias" }, r.alias) : null,
    r.alias ? el("span", { class: "sub-sep", "aria-hidden": "true" }, "·") : null,
    el("span", { class: "sub-nome" }, r.nome));
  pintarCorProjeto(n, r.cor);
  return n;
}

/** O mais novo em chip, "+N" para os outros; a lista inteira vai na dica. null sem subagente rodando. */
function chipsSubagentes(t, classe = "") {
  const lista = subagentesDaAba(t);
  if (!lista.length) return null;
  const primeiro = lista[0];
  return el("span", { class: `sub-chips ${classe}`.trim(), title: textoSubagentes(t) },
    chipSubagente(t, primeiro, { pulsar: !!t.subPulsar?.has(chaveSubagente(primeiro)) }),
    lista.length > 1 ? el("span", { class: "sub-mais" }, `+${lista.length - 1}`) : null);
}

/** "Subagente rodando: backend · Carlos-Agente" (dica e leitor de tela). */
function textoSubagentes(t) {
  const lista = subagentesDaAba(t);
  if (!lista.length) return "";
  return txp("subagentesRodando", lista.length, { lista: lista.map((s) => rotuloSubagente(resolverSubagente(t.info.hub_id, s))).join(", ") });
}

/** Pulso curto só para o subagente que acabou de aparecer (nunca na 1ª sincronização; nada com movimento reduzido). */
function registrarSubagentes(t, primeira) {
  t.subVistos ??= new Set();
  const novos = subagentesDaAba(t).map(chaveSubagente).filter((k) => !t.subVistos.has(k));
  for (const k of novos) t.subVistos.add(k);
  if (primeira || !novos.length || reduzMovimento.matches) return;
  t.subPulsar ??= new Set();
  for (const k of novos) t.subPulsar.add(k);
  setTimeout(() => { for (const k of novos) t.subPulsar?.delete(k); }, 1500);
}

function duracaoSubagente(s) {
  const ms = (Date.parse(s.fim || "") || 0) - (Date.parse(s.desde || "") || 0);
  if (!(ms > 0)) return null;
  const seg = Math.round(ms / 1000);
  return seg < 60 ? `${seg} s` : `${Math.round(seg / 60)} min`;
}

// ---- painel do Projeto: "Agentes do workspace", por pasta --------------------------------------------
const agentesWs = new Map(); // hubId → { em, dados, erro, voo }
const CHAVE_WS_RECOLHIDO = "co-ws-agentes-recolhido";

async function carregarAgentesWs(hubId, { forcar = false } = {}) {
  const c = agentesWs.get(hubId);
  if (c?.voo) return c.voo;
  if (!forcar && c?.dados && Date.now() - c.em < 60000) return c.dados;
  const voo = api("GET", `/api/hubs/${hubId}/agentes`)
    .then((dados) => { agentesWs.set(hubId, { em: Date.now(), dados: Array.isArray(dados) ? dados : [], erro: null }); })
    .catch((e) => { agentesWs.set(hubId, { em: Date.now(), dados: c?.dados || null, erro: e.message }); });
  agentesWs.set(hubId, { ...(c || {}), voo });
  await voo;
  if (estado.hubAtual?.id === hubId) renderAgentesWs(); // o usuário pode ter trocado de Projeto no meio
  // abas deste workspace com subagente da principal (sem prefixo) ganham a pasta agora que o catálogo chegou
  let repintar = false;
  for (const t of estado.terminais.values()) if (t.info.hub_id === hubId && subagentesDaAba(t).length) { atualizarAba(t); repintar = true; }
  if (repintar) { renderPartidas(); gaveta.sig = ""; renderGaveta(); }
  return agentesWs.get(hubId)?.dados;
}

function renderAgentesWs() {
  const sec = $("#ws-agentes");
  const h = estado.hubAtual;
  if (!ehWorkspace(h)) { sec.hidden = true; return; }
  sec.hidden = false;
  const recolhido = armazenamento.ler(CHAVE_WS_RECOLHIDO) === "1";
  $("#ws-agentes-toggle").setAttribute("aria-expanded", recolhido ? "false" : "true");
  sec.classList.toggle("recolhida", recolhido);
  const corpo = $("#ws-agentes-corpo");
  corpo.hidden = recolhido;
  const c = agentesWs.get(h.id);
  if (!c) carregarAgentesWs(h.id);
  const dados = c?.dados || null;
  $("#ws-agentes-n").textContent = dados ? String(dados.reduce((n, p) => n + p.agentes.length, 0)) : "";
  const sig = JSON.stringify([h.id, dados, c?.erro ?? null, !!c?.voo, idiomaAtual(), h.pastas]);
  if (corpo.dataset.sig === sig) return;
  corpo.dataset.sig = sig;
  if (!dados) {
    return corpo.replaceChildren(el("p", { class: "ws-ag-aviso" + (c?.erro ? " erro" : ""), role: c?.erro ? "alert" : undefined }, c?.erro || tx("wsLendoAgentes")));
  }
  corpo.replaceChildren(...dados.map((p) => blocoPastaAgentes(h, p)));
}

function blocoPastaAgentes(h, p) {
  const extras = [];
  if (p.skills.length) extras.push(el("span", { title: p.skills.map((s) => s.invocacao).join("\n") }, txp("wsNSkills", p.skills.length)));
  if (p.comandos.length) extras.push(el("span", { title: p.comandos.map((s) => `/${s.invocacao}`).join("\n") }, txp("wsNComandos", p.comandos.length)));
  if (p.mcp.length) extras.push(el("span", { title: p.mcp.map((m) => `${m.nome} (${m.tipo})`).join("\n") }, txp("wsNMcp", p.mcp.length)));
  return el("section", { class: "ws-ag-pasta", "aria-label": tx("wsPastaAria", { alias: p.alias || "", pasta: p.pasta }) },
    el("header", { class: "ws-ag-cab" },
      seloPasta(p),
      p.principal ? el("span", { class: "ws-tag", title: tx("wsPrincipalDica") }, tx("wsPrincipal")) : null,
      el("code", { class: "ws-ag-caminho", title: p.pasta }, caminhoCurto(p.pasta)),
      p.existe === false ? el("span", { class: "ws-tag perigo", title: tx("wsNaoEncontradaDica") }, tx("wsNaoEncontrada")) : null,
      extras.length ? el("span", { class: "ws-ag-extras" }, ...extras.flatMap((x, i) => (i ? [" · ", x] : [x]))) : null),
    p.agentes.length
      ? el("ul", { class: "ws-ag-lista" }, ...p.agentes.map((a) => linhaAgenteWs(h, a)))
      : el("p", { class: "ws-ag-vazio" }, p.existe === false ? tx("wsPastaSumiu") : tx("wsSemAgentes")));
}

function linhaAgenteWs(h, a) {
  return el("li", { class: "ws-ag" },
    el("span", { class: "ws-ag-nome" }, a.nome),
    el("span", { class: "ws-ag-desc", title: a.descricao || undefined }, a.descricao || "—"),
    el("code", { class: "ws-ag-inv", title: tx("wsInvocacaoDica") }, a.invocacao),
    el("button", {
      class: "btn-fantasma btn-sm escrita ws-ag-nova", type: "button",
      "aria-label": tx("wsNovaComAgenteAria", { inv: a.invocacao }), title: tx("wsNovaComAgenteDica", { inv: a.invocacao }),
      onclick: () => novaConversaComAgente(h.id, a),
    }, icone("plus"), tx("wsNovaComAgente")));
}

$("#ws-agentes-toggle").addEventListener("click", () => {
  armazenamento.gravar(CHAVE_WS_RECOLHIDO, armazenamento.ler(CHAVE_WS_RECOLHIDO) === "1" ? "0" : "1");
  renderAgentesWs();
});
$("#ws-agentes-atualizar").addEventListener("click", () => { if (estado.hubAtual) carregarAgentesWs(estado.hubAtual.id, { forcar: true }); });

/**
 * "Nova conversa com este agente": conversa nova de Claude Code na pasta principal (de onde vale o
 * `invocacao`) e, quando o agente assenta, o pedido "use o subagente alias:Nome" fica escrito no
 * prompt, sem Enter: o usuário completa a tarefa e envia. A rota de abrir aba não aceita prompt
 * inicial; por isso o texto entra pelo terminal (como um colar) e não pela linha de comando.
 */
async function novaConversaComAgente(hubId, a) {
  if (estado.clis.length && !cliUtilizavel(CLI_PADRAO)) return toast(tx("wsClaudeIndisponivel"), "erro");
  const texto = tx("wsPromptAgente", { inv: a.invocacao });
  const info = await abrirTerminal("novo", null, hubId, { cli: CLI_PADRAO });
  const t = info && estado.terminais.get(info.tid);
  if (t) preencherPromptQuandoPronto(t, texto);
}

const PREENCHER_MIN_MS = 2500;   // o Claude leva ~2 s para desenhar a caixa de prompt
const PREENCHER_QUIETO_MS = 1200; // saída parada há esse tempo = caixa de prompt pronta
const PREENCHER_MAX_MS = 25000;

function preencherPromptQuandoPronto(t, texto) {
  const inicio = Date.now();
  t.preencher = { texto };
  const tentar = () => {
    if (estado.terminais.get(t.info.tid) !== t || t.preencher?.texto !== texto) return; // fechada, ou o usuário já digitou
    if (!t.info.vivo || claudeSaiu(t)) { t.preencher = null; return; }
    const agora = Date.now();
    if (agora - inicio >= PREENCHER_MIN_MS && t.ultimaSaida && agora - t.ultimaSaida >= PREENCHER_QUIETO_MS && t.ws?.readyState === 1) {
      t.preencher = null;
      t.term.paste(texto);
      if (estado.abaAtiva === t.info.tid) t.term.focus();
      return;
    }
    if (agora - inicio > PREENCHER_MAX_MS) { t.preencher = null; copiar(texto, tx("wsPromptCopiado")); return; }
    setTimeout(tentar, 300);
  };
  setTimeout(tentar, 300);
}

// ---- diálogo do Projeto: "Pasta | Workspace" e a lista de pastas -----------------------------------
const wsForm = { linhas: [], uid: 0, arrastando: null };
const tipoDoForm = () => ($("#form-hub").tipo.value === "workspace" ? "workspace" : "pasta");

/** Linha do formulário a partir de uma pasta do DTO (cor: só a escolhida; a padrão segue a ordem). */
function linhaWsDe(p) {
  return {
    uid: ++wsForm.uid, pasta: p.pasta || "", alias: p.alias || "", aliasAuto: !p.alias, principal: !!p.principal,
    cor: p.cor_definida ? (p.cor_chave || p.cor) : null, existe: p.existe !== false, erro: null,
  };
}

/** Alias livre na lista: o slug, depois "-2", "-3"… (como o servidor faz). */
function aliasUnico(nome, uid = null) {
  const base = slugAlias(nome);
  const usados = new Set(wsForm.linhas.filter((l) => l.uid !== uid).map((l) => l.alias));
  if (!usados.has(base) && !ALIAS_RESERVADOS.has(base)) return base;
  for (let n = 2; ; n++) {
    const c = `${base.slice(0, ALIAS_MAX - String(n).length - 1).replace(/-+$/, "")}-${n}`;
    if (!usados.has(c)) return c;
  }
}

const paletaPastas = () => estado.coresProjeto || [];
function corAutoDaLinha(i) {
  const pal = paletaPastas();
  const c = pal.length ? pal[i % pal.length] : null;
  return c ? { e: c.hex, c: c.hex_claro || c.hex } : { e: null, c: null };
}
function corDaLinha(l, i) {
  if (!l.cor) return corAutoDaLinha(i);
  const c = paletaPastas().find((x) => x.chave === l.cor);
  return c ? { e: c.hex, c: c.hex_claro || c.hex } : { e: l.cor, c: l.cor };
}
function nomeCorDaLinha(l, i) {
  const pal = paletaPastas();
  if (!l.cor) return tx("wsCorAuto", { nome: pal.length ? pal[i % pal.length].nome : "" });
  return pal.find((x) => x.chave === l.cor)?.nome || tx("corPersonalizada");
}

function aplicarTipoForm() {
  const ws = tipoDoForm() === "workspace";
  $("#hub-bloco-pasta").hidden = ws;
  $("#hub-bloco-subpasta").hidden = ws;
  $("#hub-bloco-ws").hidden = !ws;
  $("#dlg-hub").classList.toggle("dlg-ws", ws);
  $("#hub-tipo-ajuda").textContent = ws ? tx("wsTipoAjudaWs") : tx("wsTipoAjudaPasta");
  if (ws) renderWs();
}

function limparEntradasWs() {
  for (const id of ["#ws-add-campo", "#ws-importar-campo"]) { $(id).value = ""; $(id).removeAttribute("aria-invalid"); }
  for (const id of ["#ws-add-erro", "#ws-importar-erro"]) $(id).hidden = true;
  $("#ws-importar").hidden = true;
  $("#ws-importar-abrir").setAttribute("aria-expanded", "false");
}

function erroEntradaWs(campo, alvoErro, msg) {
  const e = $(alvoErro);
  e.textContent = msg;
  e.hidden = !msg;
  if (msg) { $(campo).setAttribute("aria-invalid", "true"); $(campo).focus(); } else $(campo).removeAttribute("aria-invalid");
  return null;
}

/** Acrescenta uma pasta à lista (do campo, do seletor ou do .code-workspace). Devolve a linha ou null. */
function adicionarPastaWs(bruto, { alias = null, existe = true, silencioso = false } = {}) {
  let pasta = String(bruto || "").trim().replace(/^"(.*)"$/, "$1");
  if (!/^[A-Za-z]:[\\/]?$/.test(pasta)) pasta = pasta.replace(/[\\/]+$/, "");
  const falha = (msg) => (silencioso ? null : erroEntradaWs("#ws-add-campo", "#ws-add-erro", msg));
  if (!pasta) return falha(tx("wsInformeCaminho"));
  if (!caminhoAbsoluto(pasta)) return falha(tx("wsCaminhoAbsoluto"));
  if (wsForm.linhas.some((l) => mesmaPasta(l.pasta, pasta))) return falha(tx("wsPastaJaNaLista"));
  const l = {
    uid: ++wsForm.uid, pasta, alias: aliasUnico(alias || nomeFinalPasta(pasta)), aliasAuto: !alias,
    principal: !wsForm.linhas.length, cor: null, existe, erro: null,
  };
  wsForm.linhas.push(l);
  const f = $("#form-hub");
  if (!hubEditando && f.nome.dataset.auto === "1" && wsForm.linhas.length === 1) f.nome.value = nomeFinalPasta(pasta);
  $("#dlg-hub-erro").hidden = true;
  if (!silencioso) erroEntradaWs("#ws-add-campo", "#ws-add-erro", "");
  return l;
}

function renderWs({ focar = null } = {}) {
  const ol = $("#ws-lista");
  if (wsForm.linhas.length && !wsForm.linhas.some((l) => l.principal)) wsForm.linhas[0].principal = true;
  ol.replaceChildren(...wsForm.linhas.map((l, i) => linhaWsEl(l, i)));
  $("#ws-vazio").hidden = wsForm.linhas.length > 0;
  $("#ws-cab").hidden = !wsForm.linhas.length;
  $("#ws-n").textContent = wsForm.linhas.length ? String(wsForm.linhas.length) : "";
  if (focar) {
    const li = $(`li[data-uid="${focar.uid}"]`, ol);
    (li && $(focar.sel || "input.ws-alias", li))?.focus();
  }
}

function moverLinhaWs(uid, delta, sel) {
  const i = wsForm.linhas.findIndex((l) => l.uid === uid);
  const j = i + delta;
  if (i < 0 || j < 0 || j >= wsForm.linhas.length) return;
  const [l] = wsForm.linhas.splice(i, 1);
  wsForm.linhas.splice(j, 0, l);
  renderWs({ focar: { uid, sel } });
  avisarLeitor(tx("wsMovida", { alias: l.alias || nomeFinalPasta(l.pasta), pos: j + 1, total: wsForm.linhas.length }));
}

/** Anúncio curto para leitor de tela (reordenar não muda o foco de lugar). */
function avisarLeitor(msg) {
  const sr = $("#ws-anuncio") || $("#hub-bloco-ws").appendChild(el("span", { id: "ws-anuncio", class: "sr-only", "aria-live": "polite" }));
  sr.textContent = msg;
}

function linhaWsEl(l, i) {
  const idErro = `ws-erro-${l.uid}`;
  const rotulo = l.alias || nomeFinalPasta(l.pasta);
  const cor = corDaLinha(l, i);
  const nomeCor = nomeCorDaLinha(l, i);

  const principal = el("input", { type: "radio", name: "ws_principal", class: "ws-principal", checked: l.principal, "aria-label": tx("wsPrincipalDe", { alias: rotulo }) });
  principal.addEventListener("change", () => {
    for (const x of wsForm.linhas) x.principal = x === l;
    renderWs({ focar: { uid: l.uid, sel: ".ws-principal" } });
  });

  const corBtn = el("button", { type: "button", class: "ws-cor", "aria-haspopup": "menu", "aria-label": tx("wsCorDe", { alias: rotulo, cor: nomeCor }), title: nomeCor }, marcaPasta(cor, "grande"));
  ligarBotaoMenu(corBtn, () => {
    const escolher = (v) => () => { l.cor = v; renderWs({ focar: { uid: l.uid, sel: ".ws-cor" } }); };
    const pal = paletaPastas();
    return {
      titulo: tx("wsCorPasta", { alias: rotulo }),
      itens: [
        { rotulo: tx("wsCorAuto", { nome: pal.length ? pal[i % pal.length].nome : "" }), corPasta: corAutoDaLinha(i), marcado: !l.cor, acao: escolher(null), restaurarFoco: false },
        { separador: true },
        ...pal.map((c) => ({ rotulo: c.nome, corPasta: { e: c.hex, c: c.hex_claro || c.hex }, marcado: l.cor === c.chave, acao: escolher(c.chave), restaurarFoco: false })),
      ],
    };
  });

  const alias = el("input", {
    class: "ws-alias", type: "text", value: l.alias, autocomplete: "off", spellcheck: "false", maxlength: String(ALIAS_MAX),
    placeholder: slugAlias(nomeFinalPasta(l.pasta)), "aria-label": tx("wsAliasDe", { pasta: nomeFinalPasta(l.pasta) || l.pasta }),
    "aria-invalid": l.erro?.campo === "alias" ? "true" : undefined, "aria-describedby": l.erro ? idErro : undefined,
  });
  alias.addEventListener("input", () => {
    l.alias = alias.value.trim();
    l.aliasAuto = false;
    if (l.erro) {
      l.erro = null;
      alias.removeAttribute("aria-invalid");
      alias.closest("li")?.classList.remove("invalida");
      $(`#${idErro}`)?.remove();
    }
  });

  const remover = el("button", { type: "button", class: "btn-icone btn-icone-xs ws-remover", "aria-label": tx("wsRemoverPasta", { alias: rotulo }), title: tx("wsRemoverDaLista") }, icone("x"));
  remover.addEventListener("click", () => {
    const idx = wsForm.linhas.indexOf(l);
    wsForm.linhas.splice(idx, 1);
    const vizinha = wsForm.linhas[idx] || wsForm.linhas[idx - 1];
    renderWs({ focar: vizinha ? { uid: vizinha.uid, sel: ".ws-remover" } : null });
    if (!vizinha) $("#ws-add-campo").focus();
  });

  const grip = el("span", { class: "ws-grip", draggable: "true", title: tx("wsArrasteReordenar"), "aria-hidden": "true" }, icone("grip"));
  grip.addEventListener("dragstart", (ev) => {
    wsForm.arrastando = l.uid;
    ev.dataTransfer.effectAllowed = "move";
    ev.dataTransfer.setData("text/plain", rotulo);
    const li = grip.closest("li");
    ev.dataTransfer.setDragImage(li, 12, 16);
    requestAnimationFrame(() => li.classList.add("arrastando"));
  });
  grip.addEventListener("dragend", () => {
    wsForm.arrastando = null;
    for (const x of $$("#ws-lista li")) x.classList.remove("arrastando", "drop-antes", "drop-depois");
  });

  const caminho = el("span", { class: "ws-caminho-cel" },
    el("span", { class: "ws-caminho", title: l.pasta }, caminhoCurto(l.pasta)),
    l.existe ? null : el("span", { class: "ws-tag perigo", title: tx("wsNaoEncontradaDica") }, tx("wsNaoEncontrada")));

  return el("li", { class: "ws-linha" + (l.erro ? " invalida" : ""), "data-uid": String(l.uid) },
    grip,
    el("span", { class: "ws-principal-cel" }, principal),
    corBtn, alias, caminho, remover,
    l.erro ? el("span", { class: "ws-erro", id: idErro }, icone("alert"), l.erro.msg) : null);
}

/** Validação antes de mandar: o erro aparece na linha da pasta, e o foco vai até ela. */
function validarWs() {
  const linhas = wsForm.linhas;
  for (const l of linhas) l.erro = null;
  if (!linhas.length) {
    renderWs();
    erroEntradaWs("#ws-add-campo", "#ws-add-erro", tx("wsSemPastas"));
    return false;
  }
  const aliases = new Set();
  const pastas = [];
  for (const l of linhas) {
    if (!caminhoAbsoluto(l.pasta)) l.erro = { campo: "pasta", msg: tx("wsCaminhoAbsoluto") };
    else if (pastas.some((p) => mesmaPasta(p, l.pasta))) l.erro = { campo: "pasta", msg: tx("wsPastaJaNaLista") };
    else if (l.alias && (!RE_ALIAS.test(l.alias) || l.alias.length > ALIAS_MAX)) l.erro = { campo: "alias", msg: tx("wsAliasInvalido") };
    else if (l.alias && ALIAS_RESERVADOS.has(l.alias)) l.erro = { campo: "alias", msg: tx("wsAliasReservado", { alias: l.alias }) };
    else if (l.alias && aliases.has(l.alias)) l.erro = { campo: "alias", msg: tx("wsAliasRepetido", { alias: l.alias }) };
    pastas.push(l.pasta);
    if (l.alias) aliases.add(l.alias);
  }
  const primeira = linhas.find((l) => l.erro);
  if (!primeira) return true;
  renderWs({ focar: { uid: primeira.uid, sel: primeira.erro.campo === "alias" ? "input.ws-alias" : ".ws-remover" } });
  return false;
}

/** 400 do servidor: se a mensagem cita um alias ou uma pasta da lista, o erro vai para a linha dela. */
function atribuirErroWs(msg) {
  const baixa = String(msg || "").toLowerCase();
  const l = wsForm.linhas.find((x) => x.alias && baixa.includes(`'${x.alias}'`))
    || wsForm.linhas.find((x) => x.pasta && baixa.includes(x.pasta.toLowerCase()));
  if (!l) return false;
  const campo = l.alias && baixa.includes(`'${l.alias}'`) ? "alias" : "pasta";
  for (const x of wsForm.linhas) x.erro = null;
  l.erro = { campo, msg };
  renderWs({ focar: { uid: l.uid, sel: campo === "alias" ? "input.ws-alias" : ".ws-remover" } });
  return true;
}

// tipo: Pasta ↔ Workspace leva junto o que já foi preenchido (a pasta vira a 1ª da lista, e volta)
$("#hub-tipo").addEventListener("change", () => {
  const f = $("#form-hub");
  if (tipoDoForm() === "workspace") {
    if (!wsForm.linhas.length && f.pasta.value.trim()) adicionarPastaWs(f.pasta.value, { silencioso: true });
  } else if (!f.pasta.value.trim() && wsForm.linhas.length) {
    f.pasta.value = (wsForm.linhas.find((l) => l.principal) || wsForm.linhas[0]).pasta;
  }
  $("#dlg-hub-erro").hidden = true;
  aplicarTipoForm();
});

$("#ws-add").addEventListener("click", () => {
  const l = adicionarPastaWs($("#ws-add-campo").value);
  if (!l) return;
  $("#ws-add-campo").value = "";
  renderWs();
  $("#ws-add-campo").focus();
});
$("#ws-add-campo").addEventListener("keydown", (ev) => {
  if (ev.key !== "Enter") return;
  ev.preventDefault(); // Enter aqui adiciona a pasta, não salva o Projeto
  $("#ws-add").click();
});
$("#ws-add-escolher").addEventListener("click", async () => {
  const btn = $("#ws-add-escolher");
  btn.disabled = true;
  try {
    const { pasta } = await api("POST", "/api/escolher-pasta");
    if (pasta && adicionarPastaWs(pasta)) { renderWs(); btn.focus(); }
  } catch (e) {
    erroEntradaWs("#ws-add-campo", "#ws-add-erro", e.status === 501 ? tx("wsSeletorIndisponivel") : e.message);
  } finally {
    btn.disabled = false;
  }
});

$("#ws-importar-abrir").addEventListener("click", () => {
  const caixa = $("#ws-importar");
  caixa.hidden = !caixa.hidden;
  $("#ws-importar-abrir").setAttribute("aria-expanded", caixa.hidden ? "false" : "true");
  if (!caixa.hidden) $("#ws-importar-campo").focus();
});
$("#ws-importar-campo").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") { ev.preventDefault(); $("#ws-importar-ok").click(); }
  else if (ev.key === "Escape" && ev.target.value === "") { ev.preventDefault(); ev.stopPropagation(); $("#ws-importar-abrir").click(); $("#ws-importar-abrir").focus(); }
});
$("#ws-importar-ok").addEventListener("click", async () => {
  const campo = $("#ws-importar-campo");
  const arquivo = campo.value.trim().replace(/^"(.*)"$/, "$1");
  if (!arquivo) return erroEntradaWs("#ws-importar-campo", "#ws-importar-erro", tx("wsInformeArquivo"));
  const btn = $("#ws-importar-ok");
  btn.disabled = true;
  try {
    const r = await api("POST", "/api/workspaces/importar", { arquivo });
    let novas = 0, primeira = null;
    for (const p of r.pastas || []) {
      const l = adicionarPastaWs(p.pasta, { alias: p.alias, existe: p.existe !== false, silencioso: true });
      if (l) { novas++; primeira ??= l; }
    }
    const f = $("#form-hub");
    if (!hubEditando && f.nome.dataset.auto === "1" && r.nome) f.nome.value = r.nome;
    erroEntradaWs("#ws-importar-campo", "#ws-importar-erro", "");
    campo.value = "";
    $("#ws-importar").hidden = true;
    $("#ws-importar-abrir").setAttribute("aria-expanded", "false");
    renderWs({ focar: primeira ? { uid: primeira.uid } : null });
    const faltando = (r.pastas || []).filter((p) => p.existe === false).length;
    toast(novas ? txp("wsImportadas", novas) + (faltando ? ` ${txp("wsImportadasFaltando", faltando)}` : "") : tx("wsNadaNovoImportar"), novas ? "ok" : "info");
  } catch (e) {
    erroEntradaWs("#ws-importar-campo", "#ws-importar-erro", e.message);
  } finally {
    btn.disabled = false;
  }
});

// lista: Alt+↑/↓ reordena a linha em foco (o foco fica no mesmo controle); arrastar pela alça também
$("#ws-lista").addEventListener("keydown", (ev) => {
  if (!ev.altKey || ev.ctrlKey || ev.metaKey || ev.shiftKey || (ev.key !== "ArrowUp" && ev.key !== "ArrowDown")) return;
  const li = ev.target.closest("li[data-uid]");
  if (!li) return;
  ev.preventDefault();
  ev.stopPropagation();
  const sel = ev.target.classList.contains("ws-principal") ? ".ws-principal" : ev.target.classList.contains("ws-cor") ? ".ws-cor"
    : ev.target.classList.contains("ws-remover") ? ".ws-remover" : "input.ws-alias";
  moverLinhaWs(Number(li.dataset.uid), ev.key === "ArrowUp" ? -1 : 1, sel);
});
$("#ws-lista").addEventListener("dragover", (ev) => {
  if (wsForm.arrastando == null) return;
  const li = ev.target.closest("li[data-uid]");
  if (!li) return;
  ev.preventDefault();
  ev.dataTransfer.dropEffect = "move";
  const r = li.getBoundingClientRect();
  const antes = ev.clientY < r.top + r.height / 2;
  for (const x of $$("#ws-lista li")) x.classList.remove("drop-antes", "drop-depois");
  if (Number(li.dataset.uid) !== wsForm.arrastando) li.classList.add(antes ? "drop-antes" : "drop-depois");
});
$("#ws-lista").addEventListener("drop", (ev) => {
  if (wsForm.arrastando == null) return;
  ev.preventDefault();
  const li = ev.target.closest("li[data-uid]");
  const uid = wsForm.arrastando;
  wsForm.arrastando = null;
  if (!li || Number(li.dataset.uid) === uid) return renderWs();
  const r = li.getBoundingClientRect();
  const antes = ev.clientY < r.top + r.height / 2;
  const l = wsForm.linhas.find((x) => x.uid === uid);
  wsForm.linhas.splice(wsForm.linhas.indexOf(l), 1);
  const alvo = wsForm.linhas.findIndex((x) => x.uid === Number(li.dataset.uid));
  wsForm.linhas.splice(antes ? alvo : alvo + 1, 0, l);
  renderWs({ focar: { uid, sel: "input.ws-alias" } });
});

// =========================================================================
// botões do painel
// =========================================================================
for (const id of ["#btn-novo-hub", "#btn-primeiro-hub", "#btn-vazio-novo-hub"]) $(id).addEventListener("click", () => abrirDialogoHub(null));
$("#btn-copiar-pasta").addEventListener("click", () => estado.hubAtual && copiar(estado.hubAtual.pasta, tx("caminhoCopiado")));
$("#btn-atalhos").addEventListener("click", () => $("#dlg-atalhos").showModal());
ligarBotaoMenu($("#btn-menu-hub"), () => {
  const h = estado.hubAtual;
  if (!h) return null;
  return {
    itens: [
      { rotulo: tx("abrirVsCode"), icone: "code", acao: () => abrirExterno("vscode", h.pasta) },
      { rotulo: tx("abrirExplorer"), icone: "folder", acao: () => abrirExterno("pasta", h.pasta) },
      { separador: true },
      { rotulo: tx("renomearOuTrocarPasta"), icone: "edit", acao: () => abrirDialogoHub(h) },
      { rotulo: tx("copiarCaminho"), icone: "copy", local: true, acao: () => copiar(h.pasta, tx("caminhoCopiado")) },
      { separador: true },
      { rotulo: tx("removerLista"), icone: "trash", perigo: true, acao: () => removerHub(h) },
    ],
  };
});

document.addEventListener("click", (ev) => {
  const b = ev.target.closest?.("[data-acao]");
  if (!b || b.disabled) return;
  const acao = b.dataset.acao;
  if (acao === "ultima") {
    const s = estado.sessoes.find((x) => !x.arquivada);
    if (!s) return;
    const aberta = sessaoAbertaAqui(s.session_id);
    return aberta ? ativarAba(aberta.info.tid) : abrirTerminal("resume", s.session_id);
  }
  abrirTerminal(acao);
});

// =========================================================================
// onda 2 — abrir fora do app (navegador / Explorer / VS Code)
// =========================================================================
const NOME_EXTERNO = { get url() { return tx("noNavegador"); }, get pasta() { return tx("noExplorer"); }, get vscode() { return tx("vsCode"); }, get vscode_arquivo() { return tx("vsCode"); }, get arquivo() { return tx("programaPadrao"); } };

/** Nome curto do alvo para o toast: último trecho da pasta, ou host + caminho da URL. */
function alvoCurto(tipo, alvo) {
  if (!alvo) return "";
  if (tipo === "url") {
    try { const u = new URL(alvo); return (u.host + u.pathname).replace(/\/$/, "").slice(0, 60); } catch { return alvo.slice(0, 60); }
  }
  return String(alvo).split(/[\\/]/).filter(Boolean).pop() || alvo;
}

async function abrirExterno(tipo, alvo) {
  const onde = NOME_EXTERNO[tipo] || "";
  let r;
  try {
    r = await api("POST", "/api/abrir-externo", { tipo, alvo });
  } catch (e) {
    // o backend da onda 3 manda um detail legível (ex.: "VS Code (code) não encontrado no PATH")
    const generico = /^Erro \d+$/.test(e.message);
    if (e.status === 501 && (tipo === "vscode" || tipo === "vscode_arquivo")) {
      if (generico) return toast(tx("vsCodeNaoEncontradoInstale"), "erro");
      return toast(/vs ?code/i.test(e.message) ? e.message : tx("vsCodeNaoEncontrado", { message: e.message }), "erro");
    }
    if (e.status === 501 && generico) return toast(tx("vsCodeNaoEncontradoInstale"), "erro");
    if (e.status === 403 && generico) return toast(tx("soAbrirPastaProjetoCadastrado"), "erro");
    return toast(tx("naoFoiPossivelAbrir", { onde, message: e.message }), "erro");
  }
  const nome = alvoCurto(r?.tipo || tipo, r?.alvo || alvo);
  toast(tx("abrindo", { v: nome ? `“${nome}” ` : "", onde }), "ok", { duracao: 2600 });
}

/*
 * Rede de segurança: nenhum link navega nem abre janela dentro do app. Na janela nativa o pywebview entrega ao
 * Windows o que vier do window.open, até "about:blank" (que cai na loja); no navegador, as janelas destacadas
 * usam window.open de verdade, então ali ele fica como é.
 */
const windowOpenOriginal = window.open.bind(window);
window.open = (url = "", ...resto) => {
  if (!window.pywebview && estado.janelaNativa !== true) return windowOpenOriginal(url, ...resto);
  if (/^https?:\/\//i.test(String(url || ""))) abrirExterno("url", String(url));
  return null;
};
function linkParaFora(ev) {
  if (ev.type === "auxclick" && ev.button !== 1) return;
  const a = ev.target.closest?.("a[href]");
  if (!a || !/^https?:$/.test(a.protocol) || a.origin === location.origin || a.hasAttribute("download")) return;
  ev.preventDefault();
  ev.stopPropagation();
  abrirExterno("url", a.href);
}
document.addEventListener("click", linkParaFora, true);
document.addEventListener("auxclick", linkParaFora, true);

// =========================================================================
// onda 2 — busca nas conversas (Ctrl+Shift+F)
// =========================================================================
// escopo padrão "Em todos", lembrando a última escolha
const pesquisa = { req: 0, timer: null, escopo: armazenamento.ler("co-busca-escopo") === "hub" ? "hub" : "todos", ativo: -1, resultados: [] };
const dlgBusca = $("#dlg-busca");
const campoBusca = $("#busca-q");

function abrirBusca() {
  if (dlgBusca.open) { campoBusca.focus(); campoBusca.select(); return; }
  fecharMenuContexto(false);
  const temHub = !!estado.hubAtual;
  $("#busca-escopo-hub").disabled = !temHub;
  $("#busca-escopo-hub").textContent = tx("nesteProjeto");
  if (!temHub) pesquisa.escopo = "todos";
  marcarEscopo();
  dlgBusca.showModal();
  campoBusca.focus();
  campoBusca.select();
  if (campoBusca.value.trim()) executarBusca();
  else renderBuscaVazia();
}

function marcarEscopo() {
  for (const b of $$(".segmentado [data-escopo]", dlgBusca)) b.setAttribute("aria-checked", b.dataset.escopo === pesquisa.escopo ? "true" : "false");
}

function renderBuscaVazia(msg) {
  pesquisa.resultados = [];
  pesquisa.ativo = -1;
  campoBusca.setAttribute("aria-expanded", "false");
  campoBusca.removeAttribute("aria-activedescendant");
  $("#busca-status").replaceChildren();
  $("#busca-resultados").replaceChildren(el("div", { class: "busca-vazio" },
    msg || tx("buscaTodasConversasTodasPalavras")));
}

async function executarBusca() {
  const termo = campoBusca.value.trim();
  const id = ++pesquisa.req;
  if (!termo) return renderBuscaVazia();
  const hub = pesquisa.escopo === "hub" && estado.hubAtual ? String(estado.hubAtual.id) : "todos";
  const status = $("#busca-status");
  if (!pesquisa.resultados.length) status.replaceChildren(el("span", { class: "indexando" }, tx("buscando")));
  // enquanto houver sessões por indexar, repete a MESMA busca assim que a resposta chega (nunca em timer)
  for (let volta = 0; volta < 60; volta++) {
    let r;
    try {
      r = await api("GET", `/api/busca?q=${encodeURIComponent(termo)}&hub_id=${hub}&limite=50`);
    } catch (e) {
      if (id === pesquisa.req) status.replaceChildren(el("span", { class: "git-sujo" }, e.message));
      return;
    }
    if (id !== pesquisa.req || !dlgBusca.open) return;
    renderResultados(r);
    if (!(r.pendentes > 0)) return;
  }
}

/** «termo» → <mark>; o resto vira texto (nunca HTML). */
function trechoMarcado(trecho) {
  const partes = [];
  const re = /«([^»]*)»/g;
  let i = 0;
  for (const m of (trecho || "").matchAll(re)) {
    if (m.index > i) partes.push(trecho.slice(i, m.index));
    partes.push(el("mark", {}, m[1]));
    i = m.index + m[0].length;
  }
  if (i < (trecho || "").length) partes.push(trecho.slice(i));
  return partes;
}

function renderResultados(r) {
  const lista = r.resultados || [];
  const alvo = $("#busca-resultados");
  const status = $("#busca-status");
  const porSessao = new Map();
  for (const x of lista) {
    if (!porSessao.has(x.session_id)) porSessao.set(x.session_id, []);
    porSessao.get(x.session_id).push(x);
  }
  pesquisa.resultados = lista;
  const partes = [lista.length
    ? tx("em", { plural: txp("trechos", lista.length), plural2: txp("conversas", porSessao.size) })
    : tx("nenhumResultado")];
  if (lista.length >= 50) partes.push(tx("mostrando50MaisRecentes"));
  if (r.modo === "like") partes.push(tx("buscaSimplesSemIndiceFts"));
  status.replaceChildren(el("span", {}, partes.join(" · ")));
  if (r.pendentes > 0) status.append(el("span", { class: "indexando" }, tx("indexandoHistorico", { pendentes: r.pendentes })));
  if (!lista.length) {
    renderBuscaVaziaSemStatus(r.pendentes > 0 ? tx("aindaIndexandoResultadosAparecemAqui") : tx("nadaEncontradoTenteMenosTermos"));
    return;
  }
  const nomeHub = (id) => estado.hubs.find((h) => h.id === id)?.nome;
  let k = 0;
  const blocos = [];
  for (const [sid, hits] of porSessao) {
    const primeiro = hits[0];
    const aberta = sessaoAbertaAqui(sid);
    const cab = el("div", { class: "busca-sessao-cab" },
      el("span", { class: "bs-titulo", title: primeiro.titulo || sid }, primeiro.titulo || sid.slice(0, 8)),
      el("span", { class: `badge ${primeiro.origem}` }, ROTULO_ORIGEM[primeiro.origem] || primeiro.origem),
      pesquisa.escopo === "todos" && nomeHub(primeiro.hub_id) ? el("span", { class: "bs-meta" }, nomeHub(primeiro.hub_id)) : null,
      el("span", { class: "bs-acoes" },
        el("button", { class: "btn-fantasma btn-sm", type: "button", title: tx("mostrarEstaConversaListaCtrl"), onclick: () => verNoHistorico(sid, primeiro.hub_id) }, tx("mostrarLista")),
        el("button", { class: "btn-fantasma btn-sm", type: "button", title: tx("lerConversaPrimeiroTrechoEncontrado"), onclick: () => lerResultado(primeiro) }, icone("eye"), tx("ler")),
        el("button", { class: "btn btn-sm", type: "button", title: aberta ? tx("irAbaShiftEnter") : tx("retomarConversaShiftEnter"), onclick: () => acaoPrimaria(sid, primeiro.hub_id) },
          icone(aberta ? "arrow-right" : "resume"), aberta ? tx("irAba3") : tx("retomar")),
      ),
    );
    const linhas = hits.map((x) => {
      const i = k++;
      const n = el("div", {
        class: "busca-hit", role: "option", id: `busca-hit-${i}`, "aria-selected": "false", "data-i": String(i),
        title: tx("enterOuDuploCliqueAbrir"),
      },
        el("span", { class: `papel ${x.papel}` }, x.papel === "user" ? tx("voce") : tx("agente")),
        el("span", { class: "busca-trecho" }, ...trechoMarcado(x.trecho)),
        el("span", { class: "busca-quando" }, x.turno ? tx("mensagem", { turno: x.turno }) : "", elTempo(x.ts)),
      );
      n.addEventListener("click", () => marcarAtivo(i));
      n.addEventListener("dblclick", () => lerResultado(x));
      return n;
    });
    blocos.push(el("section", { class: "busca-sessao", "aria-label": primeiro.titulo || sid }, cab, ...linhas));
  }
  alvo.replaceChildren(...blocos);
  campoBusca.setAttribute("aria-expanded", "true");
  marcarAtivo(Math.min(Math.max(pesquisa.ativo, 0), lista.length - 1), false);
}

function renderBuscaVaziaSemStatus(msg) {
  pesquisa.ativo = -1;
  campoBusca.setAttribute("aria-expanded", "false");
  campoBusca.removeAttribute("aria-activedescendant");
  $("#busca-resultados").replaceChildren(el("div", { class: "busca-vazio" }, msg));
}

function marcarAtivo(i, rolar = true) {
  const hits = $$(".busca-hit", dlgBusca);
  if (!hits.length) return;
  pesquisa.ativo = Math.max(0, Math.min(i, hits.length - 1));
  for (const h of hits) {
    const ativo = Number(h.dataset.i) === pesquisa.ativo;
    h.classList.toggle("ativo", ativo);
    h.setAttribute("aria-selected", ativo ? "true" : "false");
    if (ativo && rolar) h.scrollIntoView({ block: "nearest" });
  }
  campoBusca.setAttribute("aria-activedescendant", `busca-hit-${pesquisa.ativo}`);
}

/** Resultado da busca global → leitor aberto no turno, com os termos marcados. */
function lerResultado(x) {
  const termo = campoBusca.value.trim();
  dlgBusca.close();
  abrirLeitor(x.session_id, x.hub_id, { turno: x.turno || null, termo });
}

async function acaoPrimaria(sid, hubId) {
  dlgBusca.close();
  const aberta = sessaoAbertaAqui(sid);
  if (aberta) return ativarAba(aberta.info.tid);
  await abrirTerminal("resume", sid, hubId);
}

async function verNoHistorico(sid, hubId) {
  dlgBusca.close();
  if (estado.hubAtual?.id !== hubId) await selecionarHub(hubId);
  else if (estado.abaAtiva !== "painel") ativarAba("painel", { carregar: false });
  mostrarPaginaDoProjeto();
  if (!acharSessao(sid) && !mostrarArquivadas()) {
    // pode estar arquivada: liga o filtro e recarrega
    $("#chk-arquivadas").checked = true;
    armazenamento.gravar("co-arquivadas", "1");
    await carregarSessoes({ manual: true });
  }
  irParaSessao(sid);
}

campoBusca.addEventListener("input", () => {
  clearTimeout(pesquisa.timer);
  pesquisa.ativo = 0;
  pesquisa.timer = setTimeout(executarBusca, 250);
});
campoBusca.addEventListener("keydown", (ev) => {
  const hits = pesquisa.resultados;
  if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
    if (!hits.length) return;
    ev.preventDefault();
    marcarAtivo(pesquisa.ativo + (ev.key === "ArrowDown" ? 1 : -1));
  } else if (ev.key === "Enter") {
    ev.preventDefault();
    clearTimeout(pesquisa.timer);
    const x = hits[pesquisa.ativo];
    if (!x) return executarBusca();
    if (CO_MAC.comando(ev)) verNoHistorico(x.session_id, x.hub_id);
    else if (ev.shiftKey) acaoPrimaria(x.session_id, x.hub_id);
    else lerResultado(x);
  }
});
for (const b of $$(".segmentado [data-escopo]", dlgBusca)) {
  b.addEventListener("click", () => {
    if (b.disabled || pesquisa.escopo === b.dataset.escopo) return;
    pesquisa.escopo = b.dataset.escopo;
    armazenamento.gravar("co-busca-escopo", pesquisa.escopo);
    marcarEscopo();
    // os resultados anteriores continuam navegáveis (↑/↓) até os do escopo novo chegarem
    executarBusca();
    campoBusca.focus();
  });
}
dlgBusca.addEventListener("close", () => { pesquisa.req++; clearTimeout(pesquisa.timer); });
$("#btn-buscar-conversas").addEventListener("click", () => abrirBusca());

// =========================================================================
// onda 3 — markdown básico, sempre em DOM (nunca innerHTML com texto do transcript)
// =========================================================================
const RE_INLINE = new RegExp([
  "(`+)([^`]|[^`][\\s\\S]*?[^`])\\1(?!`)",                         // 1,2 código
  "\\*\\*(?=\\S)([\\s\\S]*?\\S)\\*\\*",                             // 3 negrito
  "__(?=\\S)([\\s\\S]*?\\S)__",                                     // 4 negrito
  "\\[([^\\]\\n]+)\\]\\((https?:\\/\\/[^\\s)]+)\\)",                // 5,6 link
  "(https?:\\/\\/[^\\s<>()\"'`]*[^\\s<>()\"'`.,;:!?])",             // 7 url solta
  "(?<![\\w*])\\*(?=[^\\s*])([^*\\n]*?[^\\s*])\\*(?![\\w*])",       // 8 itálico
  "(?<![\\w_])_(?=[^\\s_])([^_\\n]*?[^\\s_])_(?![\\w_])",           // 9 itálico
].join("|"), "g");

function linkExterno(url, filhos) {
  const a = el("a", { class: "md-link", href: url, title: tx("abreNavegadorPadrao", { url }), rel: "noreferrer" }, ...filhos);
  // nunca navega a própria janela
  a.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); abrirExterno("url", url); });
  a.addEventListener("auxclick", (ev) => { ev.preventDefault(); ev.stopPropagation(); if (ev.button === 1) abrirExterno("url", url); });
  a.addEventListener("dragstart", (ev) => ev.preventDefault());
  return a;
}

function mdInline(texto) {
  const out = [];
  let i = 0;
  RE_INLINE.lastIndex = 0;
  for (const m of texto.matchAll(RE_INLINE)) {
    if (m.index > i) out.push(texto.slice(i, m.index));
    if (m[2] !== undefined) out.push(el("code", { class: "md-code-inline" }, m[2]));
    else if (m[3] !== undefined || m[4] !== undefined) out.push(el("strong", {}, ...mdInline(m[3] ?? m[4])));
    else if (m[5] !== undefined) out.push(linkExterno(m[6], mdInline(m[5])));
    else if (m[7] !== undefined) out.push(linkExterno(m[7], [m[7]]));
    else if (m[8] !== undefined || m[9] !== undefined) out.push(el("em", {}, ...mdInline(m[8] ?? m[9])));
    i = m.index + m[0].length;
  }
  if (i < texto.length) out.push(texto.slice(i));
  return out;
}

/** Texto com quebras de linha simples (dentro de um parágrafo) viram <br>. */
function mdLinhas(linhas) {
  const out = [];
  linhas.forEach((l, k) => { if (k) out.push(el("br")); out.push(...mdInline(l)); });
  return out;
}

const RE_FENCE = /^\s*(`{3,}|~{3,})\s*([\w.+#-]*)/;
const RE_LISTA = /^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$/;
const RE_TITULO = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const RE_REGRA = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;

function blocoCodigo(codigo, lang) {
  const copiarBtn = el("button", {
    class: "btn-icone btn-icone-xs md-copiar", type: "button", "aria-label": tx("copiarCodigo"), title: tx("copiarCodigo"),
    onclick: (ev) => { ev.stopPropagation(); copiar(codigo, tx("codigoCopiado")); },
  }, icone("copy"));
  return el("div", { class: "md-bloco" },
    el("div", { class: "md-bloco-cab" }, el("span", {}, lang || tx("codigo3")), copiarBtn),
    el("pre", { class: "md-pre" }, el("code", {}, codigo)));
}

function renderMarkdown(texto) {
  const frag = document.createDocumentFragment();
  const linhas = String(texto || "").replace(/\r\n?/g, "\n").split("\n");
  let par = [];
  const fecharPar = () => { if (par.length) { frag.append(el("p", {}, ...mdLinhas(par))); par = []; } };
  for (let i = 0; i < linhas.length; i++) {
    const l = linhas[i];
    const fence = l.match(RE_FENCE);
    if (fence) {
      fecharPar();
      const marca = fence[1];
      const corpo = [];
      i++;
      while (i < linhas.length && !(linhas[i].trim().startsWith(marca[0].repeat(3)) && linhas[i].trim().replace(/[`~]/g, "") === "")) corpo.push(linhas[i++]);
      frag.append(blocoCodigo(corpo.join("\n"), fence[2]));
      continue;
    }
    if (!l.trim()) { fecharPar(); continue; }
    const tit = l.match(RE_TITULO);
    if (tit) { fecharPar(); frag.append(el(`h${Math.min(6, tit[1].length + 2)}`, { class: "md-h" }, ...mdInline(tit[2]))); continue; }
    if (RE_REGRA.test(l)) { fecharPar(); frag.append(el("hr", { class: "md-hr" })); continue; }
    if (/^\s{0,3}>/.test(l)) {
      fecharPar();
      const cit = [];
      while (i < linhas.length && /^\s{0,3}>/.test(linhas[i])) cit.push(linhas[i++].replace(/^\s{0,3}>\s?/, ""));
      i--;
      frag.append(el("blockquote", { class: "md-citacao" }, renderMarkdown(cit.join("\n"))));
      continue;
    }
    if (/^\s*\|/.test(l)) {
      fecharPar();
      const tab = [];
      while (i < linhas.length && /^\s*\|/.test(linhas[i])) tab.push(linhas[i++].trim());
      i--;
      frag.append(tabelaMd(tab));
      continue;
    }
    const li = l.match(RE_LISTA);
    if (li) {
      fecharPar();
      const ordenada = /\d/.test(li[2]);
      const lista = el(ordenada ? "ol" : "ul", { class: "md-lista" });
      if (ordenada && parseInt(li[2], 10) !== 1) lista.setAttribute("start", String(parseInt(li[2], 10)));
      while (i < linhas.length) {
        const m = linhas[i].match(RE_LISTA);
        if (!m || /\d/.test(m[2]) !== ordenada) break;
        const nivel = Math.min(3, Math.floor(m[1].replace(/\t/g, "  ").length / 2));
        const cont = [m[3]];
        // linhas de continuação (recuadas, não são item novo)
        while (i + 1 < linhas.length && /^\s{2,}\S/.test(linhas[i + 1]) && !RE_LISTA.test(linhas[i + 1])) cont.push(linhas[++i].trim());
        const item = el("li", { "data-nivel": nivel ? String(nivel) : undefined }, ...mdLinhas(cont));
        const tarefa = m[3].match(/^\[( |x|X)\]\s+/);
        if (tarefa) { item.replaceChildren(el("span", { class: "md-tarefa" }, tarefa[1] === " " ? "☐ " : "☑ "), ...mdLinhas([m[3].slice(tarefa[0].length), ...cont.slice(1)])); }
        lista.append(item);
        i++;
        if (i < linhas.length && !linhas[i].trim() && linhas[i + 1] && RE_LISTA.test(linhas[i + 1])) i++; // lista "solta"
      }
      i--;
      frag.append(lista);
      continue;
    }
    par.push(l);
  }
  fecharPar();
  return frag;
}

function tabelaMd(linhas) {
  const celulas = (l) => l.replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
  const sep = linhas[1] && /^\|?\s*:?-{2,}/.test(linhas[1]);
  if (!sep) return el("pre", { class: "md-pre md-pre-solto" }, linhas.join("\n"));
  const cab = celulas(linhas[0]);
  const corpo = linhas.slice(2).map(celulas);
  return el("div", { class: "md-tabela-wrap" }, el("table", { class: "md-tabela" },
    el("thead", {}, el("tr", {}, ...cab.map((c) => el("th", {}, ...mdInline(c))))),
    el("tbody", {}, ...corpo.map((r) => el("tr", {}, ...r.map((c) => el("td", {}, ...mdInline(c))))))));
}

// =========================================================================
// onda 3 — leitor de conversa (só leitura; não sobe o Claude)
//   GET /api/sessoes/{sid}/conversa?hub_id=&desde_turno=&limite=&ate_turno=
// =========================================================================
const LEITOR_PAGINA = 50;
const leitor = {
  aberto: false, sid: null, hubId: null, titulo: "", req: 0,
  turnos: new Map(),   // turno -> [mensagens]; uma página nova substitui o turno inteiro
  total: null, fonte: null, ate: null, min: null, max: null,
  fim: false, carregando: false, semProgresso: false, erro: null,
  busca: { termo: "", marcas: [], atual: -1, req: 0 },
  observador: null,
};

const corpoLeitor = () => $("#lt-corpo");

function marcarLinhaLida() {
  for (const tr of $$("#tabela-sessoes tr.linha.lendo")) if (tr.dataset.sid !== leitor.sid || !leitor.aberto) tr.classList.remove("lendo");
  if (leitor.aberto && leitor.sid) linhaDoSid(leitor.sid)?.classList.add("lendo");
}

function hubDoLeitor() {
  return estado.hubs.find((h) => h.id === leitor.hubId) || null;
}

/**
 * Abre o leitor. Uma entrada só para a linha, a busca global (turno + termo) e o checkpoint (ateTurno).
 * Se a mesma sessão já está aberta no mesmo modo, só rola até o turno.
 */
async function abrirLeitor(sid, hubId, { turno = null, ateTurno = null, termo = "" } = {}) {
  hubId = hubId ?? estado.hubAtual?.id;
  if (!sid || hubId == null) return;
  mostrarPaginaDoProjeto();
  if (estado.abaAtiva !== "painel") ativarAba("painel", { carregar: false });
  const mesma = leitor.aberto && leitor.sid === sid && leitor.hubId === hubId && (leitor.ate ?? null) === (ateTurno ?? null) && !leitor.erro;
  const s = acharSessao(sid);
  leitor.aberto = true;
  mostrarLeitor(true);
  if (mesma) {
    if (termo) { $("#lt-q").value = termo; await buscarNoLeitor(termo, { aPartirDoTurno: turno }); }
    else if (turno) irParaTurnoLeitor(turno);
    return;
  }
  const req = ++leitor.req;
  Object.assign(leitor, {
    sid, hubId, titulo: s?.titulo || "", turnos: new Map(), total: null, fonte: null, ate: ateTurno ?? null,
    min: null, max: null, fim: false, carregando: false, semProgresso: false, erro: null, marca: marcaDoLeitor(s),
  });
  leitor.busca = { termo: "", marcas: [], atual: -1, req: leitor.busca.req + 1 };
  $("#lt-q").value = termo || "";
  pintarContagemBusca();
  pintarCabecalhoLeitor();
  const corpo = corpoLeitor();
  corpo.replaceChildren(...[0, 1, 2].map(() => el("div", { class: "lt-skeleton", "aria-hidden": "true" },
    el("span", { class: "skeleton", style: "width:30%" }), el("span", { class: "skeleton", style: "width:92%;margin-top:10px" }),
    el("span", { class: "skeleton", style: "width:76%;margin-top:8px" }))));
  corpo.setAttribute("aria-busy", "true");
  marcarLinhaLida();

  const desde = ateTurno ? Math.max(1, ateTurno - LEITOR_PAGINA + 1) : turno ? Math.max(1, turno - 3) : 1;
  const ok = await carregarPaginaLeitor(desde, req);
  if (req !== leitor.req) return;
  corpo.removeAttribute("aria-busy");
  if (!ok) return;
  if (termo) await buscarNoLeitor(termo, { aPartirDoTurno: turno });
  else if (turno) irParaTurnoLeitor(turno);
  else if (ateTurno) requestAnimationFrame(() => { corpo.scrollTop = corpo.scrollHeight; });
  else corpo.scrollTop = 0;
}

function mostrarLeitor(sim) {
  $("#leitor").hidden = !sim;
  $("#painel").classList.toggle("com-leitor", sim);
  $("#conteudo").classList.toggle("com-leitor", sim);
  requestAnimationFrame(ajustarColspan);
}

function fecharLeitor({ focarLinha = true } = {}) {
  if (!leitor.aberto) return;
  const sid = leitor.sid;
  leitor.aberto = false;
  leitor.req++;
  leitor.observador?.disconnect();
  mostrarLeitor(false);
  marcarLinhaLida();
  const tr = sid && linhaDoSid(sid);
  if (focarLinha && tr && (document.activeElement === document.body || $("#leitor").contains(document.activeElement))) tr.focus({ preventScroll: true });
}

function pintarCabecalhoLeitor() {
  const s = acharSessao(leitor.sid);
  const titulo = s?.titulo || leitor.titulo || tx("conversa", { v: leitor.sid.slice(0, 8) });
  $("#lt-titulo").textContent = titulo;
  $("#lt-titulo").title = `${titulo}\n${leitor.sid}`;
  const meta = [];
  if (leitor.total != null) meta.push(txp("mensagens", leitor.total));
  if (s) meta.push(tx("ultimaAtividade", { quando: quando(s.ultimo_evento_em || s.iniciada_em) }));
  const hub = hubDoLeitor();
  if (hub && hub.id !== estado.hubAtual?.id) meta.push(tx("projeto", { nome: hub.nome }));
  if (s && typeof s.custo_usd === "number") meta.push(tx("estimativa", { custo_usd: fmtUsd.format(s.custo_usd) }));
  $("#lt-meta").textContent = meta.join(" · ");
  // ações do topo
  const aberta = sessaoAbertaAqui(leitor.sid);
  const caps = capsDaSessao(s);
  $("#lt-retomar").hidden = !aberta && !caps.retomar;
  $("#lt-retomar-rotulo").textContent = aberta ? tx("irAba3") : tx("retomar");
  $("#lt-retomar use").setAttribute("href", aberta ? "#i-arrow-right" : "#i-resume");
  $("#lt-retomar").title = aberta ? tx("irAbaDestaConversa") : tx("retomarEstaConversaNumaAba");
  const bifEm = leitor.ate && !estado.bifurcarEmIndisponivel && caps.bifurcar_em_turno;
  $("#lt-bifurcar").hidden = !caps.bifurcar;
  $("#lt-bifurcar-rotulo").textContent = bifEm ? tx("duplicarAteMensagem", { ate: leitor.ate }) : tx("duplicar");
  $("#lt-bifurcar").title = bifEm
    ? tx("abreCopiaConversaAteMensagem2", { ate: leitor.ate })
    : tx("abreCopiaDestaConversaOriginal");
  // avisos: recorte por checkpoint e leitura do espelho
  const aviso = $("#lt-aviso");
  const partes = [];
  if (leitor.ate) {
    partes.push(el("span", {}, icone("flag"), tx("ateMensagem", { ate: leitor.ate, v: leitor.total != null ? tx("de2", { total: leitor.total }) : "" })),
      el("button", { class: "btn-fantasma btn-sm", type: "button", onclick: () => abrirLeitor(leitor.sid, leitor.hubId, { turno: leitor.ate }) }, tx("lerConversaInteira")));
  }
  if (leitor.fonte === "espelho") {
    partes.push(el("span", { class: "lt-aviso-espelho", title: tx("appGuardaCopiaSegurancaCada") }, icone("info"), tx("mostrandoCopiaSegurancaArquivoOriginal")));
  }
  aviso.replaceChildren(...partes);
  aviso.hidden = !partes.length;
}

/** Muda no começo e no fim de cada turno (não a cada evento: reler uma conversa longa custa caro no servidor). */
const marcaDoLeitor = (s) => (s ? `${s.n_prompts ?? 0}|${s.n_checkpoints ?? 0}` : null);

/** A conversa aberta no leitor continuou em outra aba: busca o fim de novo, sem mexer na posição da leitura. */
function acompanharLeitor() {
  const marca = leitor.aberto && !leitor.ate ? marcaDoLeitor(acharSessao(leitor.sid)) : null;
  // com busca aberta, trocar a mensagem apagaria as marcas; com página em curso, as duas se cruzariam. O fim de cada uma chama de novo
  if (!marca || marca === leitor.marca || leitor.carregando || leitor.erro || leitor.busca.termo) return;
  leitor.marca = marca;
  if (!leitor.fim) return; // ainda há páginas por carregar: elas já vêm atualizadas
  leitor.fim = leitor.semProgresso = false;
  carregarPaginaLeitor(leitor.max ?? 1).catch(() => {});
}

/** Busca uma página; devolve false em erro (o estado vazio já foi pintado). */
async function carregarPaginaLeitor(desde, req = leitor.req, { frente = true } = {}) {
  const q = new URLSearchParams({ hub_id: String(leitor.hubId), desde_turno: String(Math.max(1, desde)), limite: String(LEITOR_PAGINA) });
  if (leitor.ate) q.set("ate_turno", String(leitor.ate));
  leitor.carregando = true;
  pintarSentinela();
  let r;
  try {
    r = await api("GET", `/api/sessoes/${encodeURIComponent(leitor.sid)}/conversa?${q}`);
  } catch (e) {
    if (req !== leitor.req) return false;
    leitor.carregando = false;
    if (!leitor.turnos.size) {
      leitor.erro = e;
      pintarErroLeitor(e);
    } else {
      toast(tx("naoFoiPossivelCarregarMais", { message: e.message }), "erro");
      pintarSentinela();
    }
    return false;
  }
  if (req !== leitor.req) return false;
  leitor.carregando = false;
  if (r.titulo && !acharSessao(leitor.sid)?.titulo) leitor.titulo = r.titulo;
  if (typeof r.total_turnos === "number") leitor.total = r.total_turnos;
  if (r.fonte) leitor.fonte = r.fonte;
  const lista = Array.isArray(r.turnos) ? r.turnos : [];
  const porTurno = new Map();
  for (const m of lista) {
    const t = Number(m.turno) || 0;
    if (!porTurno.has(t)) porTurno.set(t, []);
    porTurno.get(t).push(m);
  }
  const antesMax = leitor.max;
  const corpo = corpoLeitor();
  if (!leitor.turnos.size) corpo.replaceChildren();
  // prepender turnos anteriores não pode pular o que está na tela
  const prepend = leitor.min != null && [...porTurno.keys()].some((t) => t < leitor.min);
  const altura = corpo.scrollHeight, topo = corpo.scrollTop;
  for (const [t, msgs] of [...porTurno].sort((a, b) => a[0] - b[0])) {
    const igual = leitor.turnos.has(t) && JSON.stringify(leitor.turnos.get(t)) === JSON.stringify(msgs);
    leitor.turnos.set(t, msgs);
    if (!igual) renderTurnoLeitor(t); // igual fica como está: seleção e detalhes abertos continuam
    leitor.min = leitor.min == null ? t : Math.min(leitor.min, t);
    leitor.max = leitor.max == null ? t : Math.max(leitor.max, t);
  }
  if (prepend) corpo.scrollTop = topo + (corpo.scrollHeight - altura);
  const teto = leitor.ate ?? leitor.total;
  if (frente) {
    leitor.semProgresso = antesMax != null && leitor.max === antesMax;
    if (!lista.length || (teto != null && leitor.max != null && leitor.max >= teto)) leitor.fim = true;
  }
  if (!leitor.turnos.size) pintarVazioLeitor();
  pintarCabecalhoLeitor();
  pintarSentinela();
  acompanharLeitor(); // o aviso que chegou durante a página. Só depois de sucesso, e só se a conversa mudou de novo: não repete erro nem entra em laço
  return true;
}

/** Próxima página: recarrega o último turno (tolera `limite` contado em mensagens) e anda quando não houver progresso. */
async function carregarProximaLeitor() {
  if (!leitor.aberto || leitor.fim || leitor.carregando || leitor.erro || leitor.max == null) return false;
  const desde = leitor.semProgresso ? leitor.max + 1 : leitor.max;
  const antes = leitor.max;
  await carregarPaginaLeitor(desde);
  if (leitor.max === antes && leitor.semProgresso && desde === antes + 1) leitor.fim = true;
  return true;
}

async function carregarAnterioresLeitor() {
  if (leitor.carregando || leitor.min == null || leitor.min <= 1) return;
  const desde = Math.max(1, leitor.min - LEITOR_PAGINA);
  await carregarPaginaLeitor(desde, leitor.req, { frente: false });
}

/** Carrega tudo (busca interna e copiar em Markdown precisam da conversa inteira). */
async function carregarTudoLeitor() {
  const req = leitor.req;
  let guarda = 0;
  while (req === leitor.req && leitor.min != null && leitor.min > 1 && guarda++ < 200) {
    const antes = leitor.min;
    await carregarPaginaLeitor(Math.max(1, leitor.min - LEITOR_PAGINA), req, { frente: false });
    if (leitor.min === antes) break;
  }
  guarda = 0;
  while (req === leitor.req && !leitor.fim && !leitor.erro && guarda++ < 400) {
    if (!(await carregarProximaLeitor())) break;
  }
  return req === leitor.req;
}

function pintarErroLeitor(e) {
  const corpo = corpoLeitor();
  corpo.removeAttribute("aria-busy");
  const nada = e.status === 404;
  corpo.replaceChildren(el("div", { class: "estado-vazio lt-vazio" },
    icone(nada ? "inbox" : "alert", "ic ic-grande"),
    el("p", {}, nada
      ? tx("nadaLerArquivoDestaConversa")
      : tx("naoFoiPossivelCarregarConversa", { message: e.message })),
    nada ? null : el("button", { class: "btn btn-sm", type: "button", onclick: () => { const { sid, hubId, ate } = leitor; leitor.erro = null; leitor.aberto = false; abrirLeitor(sid, hubId, { ateTurno: ate }); } }, icone("refresh"), tx("tentarNovo"))));
  pintarCabecalhoLeitor();
}

function pintarVazioLeitor() {
  corpoLeitor().replaceChildren(el("div", { class: "estado-vazio lt-vazio" },
    icone("inbox", "ic ic-grande"), el("p", {}, tx("conversaAindaNaoTemNenhum"))));
}

function sentinelaLeitor() {
  const corpo = corpoLeitor();
  let s = $(":scope > .lt-sentinela", corpo);
  if (!s) {
    s = el("div", { class: "lt-sentinela" });
    corpo.append(s);
    leitor.observador?.disconnect();
    leitor.observador = new IntersectionObserver((ents) => {
      if (ents.some((x) => x.isIntersecting)) carregarProximaLeitor();
    }, { root: corpo, rootMargin: "0px 0px 400px 0px" });
    leitor.observador.observe(s);
  }
  return s;
}

function pintarSentinela() {
  if (!leitor.turnos.size) return;
  const corpo = corpoLeitor();
  const s = sentinelaLeitor();
  if (s.nextElementSibling) corpo.append(s);
  if (leitor.carregando) s.replaceChildren(el("span", { class: "indexando" }, tx("carregandoMensagens")));
  else if (!leitor.fim) s.replaceChildren(el("button", { class: "btn-fantasma btn-sm", type: "button", onclick: () => carregarProximaLeitor() }, icone("chevron-down"), tx("carregarMaisMensagens")));
  else s.replaceChildren(el("span", { class: "lt-fim" }, leitor.ate ? tx("fimRecorteMensagem", { ate: leitor.ate }) : tx("fimConversa")));
  // topo: turnos anteriores ainda não carregados
  let topo = $(":scope > .lt-anteriores", corpo);
  if (leitor.min != null && leitor.min > 1) {
    if (!topo) { topo = el("div", { class: "lt-anteriores" }); corpo.prepend(topo); }
    topo.replaceChildren(el("button", { class: "btn-fantasma btn-sm", type: "button", onclick: () => carregarAnterioresLeitor() },
      icone("chevron-up"), tx("carregarMensagensAnteriores1", { v: leitor.min - 1 })));
  } else topo?.remove();
}

function renderTurnoLeitor(t) {
  const corpo = corpoLeitor();
  const msgs = leitor.turnos.get(t) || [];
  const sec = el("section", { class: "lt-turno", "data-turno": String(t), id: `lt-t-${t}`, "aria-label": t ? tx("mensagem2", { t }) : tx("antesPrimeiraMensagem") });
  const primeiroTs = msgs.find((m) => m.ts)?.ts;
  // ações por turno (vale também para sessão externa: o leitor já sabe os turnos)
  const sid = leitor.sid, hubId = leitor.hubId;
  const acoes = t ? el("span", { class: "lt-turno-acoes" },
    leitor.ate === t ? null : el("button", {
      class: "btn-fantasma btn-sm lt-ver-aqui", type: "button", title: tx("lerConversaSoAteMensagem", { t }),
      "aria-label": tx("lerAteMensagem", { t }), onclick: () => abrirLeitor(sid, hubId, { ateTurno: t }),
    }, icone("eye"), tx("lerAteAqui")),
    el("button", {
      class: "btn-fantasma btn-sm lt-bifurcar-aqui escrita", type: "button", hidden: !!estado.bifurcarEmIndisponivel || !capsDaSessao(acharSessao(sid)).bifurcar_em_turno,
      title: tx("abreCopiaConversaAteMensagem3", { t }), "aria-label": tx("duplicarAteMensagem2", { t }),
      onclick: () => bifurcarEm(sid, hubId, t),
    }, icone("fork"), tx("duplicarAteAqui"))) : null;
  sec.append(el("div", { class: "lt-turno-cab" },
    el("span", { class: "lt-turno-n" }, t ? tx("mensagem2", { t }) : tx("inicioConversa")),
    primeiroTs ? elTempo(primeiroTs) : null,
    acoes));
  let ferrAcum = [];
  let ultimoPapel = null;
  const soltarFerramentas = () => {
    if (!ferrAcum.length) return;
    sec.append(blocoFerramentas(ferrAcum));
    ferrAcum = [];
  };
  for (const m of msgs) {
    const texto = (m.texto || "").trim();
    const ferramentas = Array.isArray(m.ferramentas) ? m.ferramentas : [];
    if (m.papel === "assistant" && !texto) { ferrAcum.push(...ferramentas); ultimoPapel = "assistant"; continue; }
    soltarFerramentas();
    const continuacao = m.papel === "assistant" && ultimoPapel === "assistant";
    const art = el("article", { class: `lt-msg lt-${m.papel === "user" ? "user" : "assistant"}${continuacao ? " continuacao" : ""}` });
    if (!continuacao) {
      art.append(el("header", { class: "lt-msg-cab" },
        el("span", { class: `papel ${m.papel === "user" ? "user" : "assistant"}` }, m.papel === "user" ? tx("voce") : tx("agente")),
        m.ts ? elTempo(m.ts) : null));
    }
    const copiarMsg = el("button", {
      class: "btn-icone btn-icone-xs lt-copiar", type: "button", "aria-label": tx("copiarMensagem"), title: tx("copiarMensagem"),
      onclick: () => copiar(m.texto || "", tx("mensagemCopiada")),
    }, icone("copy"));
    art.append(copiarMsg);
    const corpoMsg = el("div", { class: "lt-texto md" });
    if (m.papel === "user") {
      // prompt do usuário: texto como veio (quebras preservadas), com links clicáveis
      corpoMsg.classList.add("lt-texto-user");
      corpoMsg.append(...mdLinhas(texto.split("\n")));
    } else corpoMsg.append(renderMarkdown(texto));
    art.append(corpoMsg);
    if (ferramentas.length) art.append(blocoFerramentas(ferramentas));
    sec.append(art);
    ultimoPapel = m.papel;
  }
  soltarFerramentas();
  const existente = $(`:scope > section.lt-turno[data-turno="${t}"]`, corpo);
  if (existente) { existente.replaceWith(sec); return; }
  const depois = $$(":scope > section.lt-turno", corpo).find((x) => Number(x.dataset.turno) > t);
  if (depois) depois.before(sec);
  else {
    const sent = $(":scope > .lt-sentinela", corpo);
    if (sent) sent.before(sec); else corpo.append(sec);
  }
}

function blocoFerramentas(lista) {
  const nomes = [...new Set(lista.map((f) => f.nome).filter(Boolean))];
  return el("details", { class: "lt-ferr" },
    el("summary", {}, icone("terminal"),
      el("span", {}, txp("ferramentas", lista.length)),
      nomes.length ? el("span", { class: "lt-ferr-nomes" }, nomes.slice(0, 4).join(", ") + (nomes.length > 4 ? ` +${nomes.length - 4}` : "")) : null),
    el("ul", {}, ...lista.map((f) => el("li", {}, el("code", {}, f.resumo || f.nome || "?")))));
}

function irParaTurnoLeitor(turno) {
  const sec = $(`#lt-t-${turno}`) || $$("#lt-corpo > section.lt-turno").find((x) => Number(x.dataset.turno) >= turno);
  if (!sec) return;
  sec.scrollIntoView({ block: "start" });
  realcar(sec);
}

// ---- busca dentro da conversa --------------------------------------------------

function limparMarcasLeitor() {
  for (const m of $$("#lt-corpo mark.lt-marca")) {
    const pai = m.parentNode;
    m.replaceWith(document.createTextNode(m.textContent));
    pai.normalize();
  }
  leitor.busca.marcas = [];
  leitor.busca.atual = -1;
}

/** Marca todas as ocorrências (sem acento/caixa; cada termo vale sozinho, como prefixo). */
function marcarTermosLeitor(termos) {
  const marcas = [];
  const alvos = $$("#lt-corpo .lt-texto, #lt-corpo .lt-ferr li");
  for (const raiz of alvos) {
    const andador = document.createTreeWalker(raiz, NodeFilter.SHOW_TEXT);
    const nos = [];
    while (andador.nextNode()) nos.push(andador.currentNode);
    for (const no of nos) {
      const orig = no.nodeValue;
      let norm = "";
      const mapa = [];
      for (let k = 0; k < orig.length; k++) {
        const n = normalizar(orig[k]);
        for (let j = 0; j < n.length; j++) { norm += n[j]; mapa.push(k); }
      }
      const faixas = [];
      for (const termo of termos) {
        let p = norm.indexOf(termo);
        while (p >= 0) { faixas.push([mapa[p], mapa[p + termo.length - 1] + 1]); p = norm.indexOf(termo, p + termo.length); }
      }
      if (!faixas.length) continue;
      faixas.sort((a, b) => a[0] - b[0]);
      const unidas = [];
      for (const f of faixas) { const u = unidas.at(-1); if (u && f[0] <= u[1]) u[1] = Math.max(u[1], f[1]); else unidas.push([...f]); }
      const frag = document.createDocumentFragment();
      let i = 0;
      for (const [a, b] of unidas) {
        if (a > i) frag.append(orig.slice(i, a));
        const mk = el("mark", { class: "lt-marca" }, orig.slice(a, b));
        frag.append(mk);
        marcas.push(mk);
        i = b;
      }
      if (i < orig.length) frag.append(orig.slice(i));
      no.replaceWith(frag);
    }
  }
  return marcas;
}

function pintarContagemBusca() {
  const b = leitor.busca;
  const n = b.marcas.length;
  $("#lt-q-n").textContent = b.termo ? (b.carregando ? tx("buscando2") : n ? tx("de3", { v: b.atual + 1, n }) : tx("nenhuma")) : "";
  $("#lt-q-ant").disabled = n < 2 && !(n === 1 && b.atual !== 0);
  $("#lt-q-prox").disabled = n < 1;
}

async function buscarNoLeitor(q, { aPartirDoTurno = null } = {}) {
  const termos = normalizar(q || "").split(/\s+/).filter(Boolean);
  const b = leitor.busca;
  const req = ++b.req;
  limparMarcasLeitor();
  b.termo = termos.join(" ");
  if (!termos.length) { b.carregando = false; pintarContagemBusca(); acompanharLeitor(); return; }
  b.carregando = true;
  pintarContagemBusca();
  const ok = await carregarTudoLeitor(); // a busca vale para a conversa inteira
  if (!ok || req !== b.req) return;
  limparMarcasLeitor();
  b.marcas = marcarTermosLeitor(termos);
  b.carregando = false;
  let i = 0;
  if (aPartirDoTurno != null) {
    const k = b.marcas.findIndex((m) => Number(m.closest("section.lt-turno")?.dataset.turno) >= aPartirDoTurno);
    i = k >= 0 ? k : 0;
  }
  irParaMarca(b.marcas.length ? i : -1);
}

function irParaMarca(i) {
  const b = leitor.busca;
  b.marcas[b.atual]?.classList.remove("atual");
  if (!b.marcas.length || i < 0) { b.atual = -1; pintarContagemBusca(); return; }
  b.atual = ((i % b.marcas.length) + b.marcas.length) % b.marcas.length;
  const m = b.marcas[b.atual];
  const det = m.closest("details");
  if (det) det.open = true;
  m.classList.add("atual");
  m.scrollIntoView({ block: "center" });
  pintarContagemBusca();
}

// ---- Markdown da conversa inteira ------------------------------------------------

async function copiarConversaMarkdown() {
  if (!leitor.sid) return;
  const btn = $("#lt-copiar-md");
  btn.classList.add("girando");
  const ok = await carregarTudoLeitor();
  btn.classList.remove("girando");
  if (!ok) return;
  const s = acharSessao(leitor.sid);
  const titulo = s?.titulo || leitor.titulo || tx("conversa", { v: leitor.sid.slice(0, 8) });
  const partes = [`# ${titulo}`, "",
    tx("conversaExportada", { sid: leitor.sid, v: leitor.total != null ? ` · ${txp("mensagens", leitor.total)}` : "", v2: leitor.ate ? tx("ateMensagem2", { ate: leitor.ate }) : "", NOME_PRODUTO, v3: fmtAbsoluto.format(new Date()) }), ""];
  for (const t of [...leitor.turnos.keys()].sort((a, b) => a - b)) {
    partes.push(`## ${t ? tx("mensagem2", { t }) : tx("inicioConversa")}`, "");
    let ultimo = null;
    for (const m of leitor.turnos.get(t)) {
      const texto = (m.texto || "").trim();
      if (texto) {
        if (m.papel !== ultimo || m.papel === "user") partes.push(`**${m.papel === "user" ? tx("voce") : tx("agente")}**${m.ts ? ` — ${dataAbsoluta(m.ts)}` : ""}`, "");
        partes.push(texto, "");
      }
      const f = Array.isArray(m.ferramentas) ? m.ferramentas : [];
      if (f.length) partes.push(tx("ferramentas2", { v: f.map((x) => `\`${(x.resumo || x.nome || "?").replace(/`/g, "'")}\``).join(", ") }), "");
      ultimo = m.papel;
    }
  }
  await copiar(partes.join("\n"), tx("conversaCopiadaMarkdown"));
}

// ---- ações do leitor ----------------------------------------------------------------

async function bifurcarEm(sid, hubId, turno) {
  if (estado.bifurcarEmIndisponivel) { toast(tx("duplicarAteMensagemNaoEsta", { bifurcarEmIndisponivel: estado.bifurcarEmIndisponivel }), "info"); return null; }
  try {
    const info = await api("POST", `/api/sessoes/${encodeURIComponent(sid)}/bifurcar-em`, { hub_id: hubId, turno, ...tamanhoInicial() });
    const t = montarTerminal(info, true);
    ativarAba(info.tid);
    renderHubs();
    salvarOrdemAbas();
    // sucesso só depois que o Claude deu sinal de vida na aba: se ele sair na hora (ex.: "No conversation
    // found"), quem fala é a faixa "Claude encerrou" — nunca um toast de sucesso
    esperarConfirmacao(t, tx("copiaAbertaConversaAteMensagem", { turno }));
    // o fork nasce registrado (e no mesmo grupo do pai): o histórico já pode mostrá-lo
    if (estado.hubAtual?.id === hubId) setTimeout(() => carregarSessoes(), 400);
    return info;
  } catch (e) {
    if (e.status === 501 || e.rotaAusente) {
      estado.bifurcarEmIndisponivel = e.status === 501 ? e.message : tx("servidorAindaNaoTemEssa");
      for (const b of $$(".ck-bifurcar, .lt-bifurcar-aqui")) b.hidden = true;
      if (leitor.aberto) pintarCabecalhoLeitor();
      toast(tx("duplicarAteMensagemNaoEsta", { bifurcarEmIndisponivel: estado.bifurcarEmIndisponivel }), "info", { duracao: 7000 });
      return null;
    }
    toast(tx("naoFoiPossivelDuplicar", { message: e.message }), "erro");
    return null;
  }
}

$("#lt-fechar").addEventListener("click", () => fecharLeitor());
$("#lt-retomar").addEventListener("click", () => {
  if (!leitor.sid) return;
  const aberta = sessaoAbertaAqui(leitor.sid);
  if (aberta) return ativarAba(aberta.info.tid);
  abrirTerminal("resume", leitor.sid, leitor.hubId);
});
$("#lt-bifurcar").addEventListener("click", () => {
  if (!leitor.sid) return;
  if (leitor.ate && !estado.bifurcarEmIndisponivel) return bifurcarEm(leitor.sid, leitor.hubId, leitor.ate);
  abrirTerminal("fork", leitor.sid, leitor.hubId);
});
$("#lt-copiar-md").addEventListener("click", () => copiarConversaMarkdown());
ligarBotaoMenu($("#lt-mais"), () => {
  if (!leitor.sid) return null;
  const sid = leitor.sid, hubId = leitor.hubId;
  const s = acharSessao(sid);
  return {
    titulo: s?.titulo || leitor.titulo || sid.slice(0, 8),
    itens: [
      { rotulo: tx("mostrarLista"), icone: "arrow-right", acao: () => verNoHistorico(sid, hubId), restaurarFoco: false },
      s && s.origem !== "externa" ? { rotulo: tx("voltarPonto"), icone: "flag", acao: () => verCheckpoints(s) } : null,
      { separador: true },
      { rotulo: tx("copiarConversaMarkdown"), icone: "markdown", acao: () => copiarConversaMarkdown() },
      { rotulo: tx("copiarIdConversa2"), icone: "copy", local: true, acao: () => copiarId(sid) },
      { rotulo: tx("copiarComandoRetomada"), icone: "terminal", local: true, acao: () => copiar(`claude --resume ${sid}`, tx("comandoCopiado")) },
    ],
  };
});

const campoLeitor = $("#lt-q");
let timerBuscaLeitor = null;
campoLeitor.addEventListener("input", () => {
  clearTimeout(timerBuscaLeitor);
  timerBuscaLeitor = setTimeout(() => buscarNoLeitor(campoLeitor.value), 220);
});
campoLeitor.addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") {
    ev.preventDefault();
    const b = leitor.busca;
    if (normalizar(campoLeitor.value).split(/\s+/).filter(Boolean).join(" ") !== b.termo) {
      clearTimeout(timerBuscaLeitor);
      return buscarNoLeitor(campoLeitor.value);
    }
    irParaMarca(b.atual + (ev.shiftKey ? -1 : 1));
  } else if (ev.key === "Escape") {
    ev.preventDefault();
    ev.stopPropagation();
    if (campoLeitor.value) { campoLeitor.value = ""; buscarNoLeitor(""); }
    else fecharLeitor();
  }
});
$("#lt-q-prox").addEventListener("click", () => irParaMarca(leitor.busca.atual + 1));
$("#lt-q-ant").addEventListener("click", () => irParaMarca(leitor.busca.atual - 1));
$("#leitor").addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && !ev.target.closest("input") && !menuAberto()) { ev.preventDefault(); ev.stopPropagation(); fecharLeitor(); }
});

// =========================================================================
// onda 2 — reabrir as abas da última execução
// =========================================================================
const reabrir = { itens: [], escolhendo: false };

// -------------------------------------------------------------------------
// restauração automática: ao abrir, as abas da última execução voltam sozinhas (Claude via --resume,
// Terminal na mesma pasta, os outros agentes parados até alguém clicar em abrir), com grupos, painéis, aba ativa e as janelas
// destacadas. O servidor abre em levas pequenas (POST /api/restauracao/proximos) e a janela já está à vista.
// Desligada (Preferências), volta a faixa "Reabrir conversas", agrupada por grupo.
// -------------------------------------------------------------------------
const retomada = { ligada: true, titulo: true, copia: false, emCurso: false, segurarAba: !MODO_JANELA };
const PAUSA_LEVA_MS = 350;

async function carregarRetomar() {
  try { retomada.ligada = !!(await api("GET", "/api/preferencias/retomar")).ligada; } catch { /* backend antigo */ }
  try { retomada.titulo = !!(await api("GET", "/api/preferencias/titulo")).ligada; } catch { /* backend antigo */ }
  try { retomada.copia = !!(await api("GET", "/api/preferencias/copia")).ligada; } catch { /* backend antigo */ }
}

/** Segunda cópia das conversas do Claude: desligada por padrão. */
async function definirCopia(ligada) {
  try { retomada.copia = !!(await api("PUT", "/api/preferencias/copia", { ligada })).ligada; }
  catch (e) { return toast(e.message, "erro"); }
  toast(tx(retomada.copia ? "copiaConversasLigada" : "copiaConversasDesligada"), "ok", { duracao: 4200 });
}

/** Título automático: usa o `claude` do usuário (modelo leve), então gasta a cota dele. Desligado, vale o primeiro pedido. */
async function definirTituloAuto(ligada) {
  try { retomada.titulo = !!(await api("PUT", "/api/preferencias/titulo", { ligada })).ligada; }
  catch (e) { return toast(e.message, "erro"); }
  toast(tx(retomada.titulo ? "tituloAutoLigado" : "tituloAutoDesligado"), "ok", { duracao: 3200 });
}

async function definirRetomar(ligada) {
  try {
    retomada.ligada = !!(await api("PUT", "/api/preferencias/retomar", { ligada })).ligada;
  } catch (e) {
    return toast(e.message, "erro");
  }
  toast(retomada.ligada ? tx("retomarLigado") : tx("retomarDesligado"), "ok", { duracao: 3200 });
}

/** A Vista do Túnel que estava aberta reabre quando há abas (sem abas, o Bordo volta à vista Bordo). */
function reabrirVistaTunel() {
  if (tunel.gaveta.reabrir && estado.terminais.size) abrirGavetaTunel(null, { focar: false });
  else if (tunel.gaveta.reabrir && bordo.aberto && bordo.vista === "tunel") mostrarBordo("bordo");
}

/** Partida (ou servidor que reiniciou): restaura sozinho com a preferência ligada; senão, a faixa. */
async function retomarOuOferecer({ reiniciou = false } = {}) {
  if (MODO_JANELA || retomada.emCurso) return;
  let plano = null;
  try { plano = await api("GET", "/api/restauracao"); } catch { /* backend antigo: só a faixa */ }
  if (plano) retomada.ligada = !!plano.ligada;
  if (!plano?.ligada || !plano.itens?.length) {
    retomada.segurarAba = false;
    reabrirVistaTunel();
    return oferecerReabrir();
  }
  retomada.emCurso = true;
  const abaSalva = plano.ui?.aba || null;
  // a aba (e com ela o grupo e o painel) em que o usuário estava entra assim que a leva dela chega; se ele já
  // trocou de aba durante as levas, a escolha dele vale e nada rouba o foco
  let abaEsperada = estado.abaAtiva;
  const usuarioMudou = () => estado.abaAtiva !== abaEsperada;
  const paraDestacar = (plano.grupos || []).filter((g) => g.destacado).map((g) => g.id);
  const mapa = {};
  let abertas = 0, paradas = 0;
  try {
    for (let leva = 0; leva < 200; leva++) {
      let r;
      try {
        r = await api("POST", "/api/restauracao/proximos", { ...tamanhoInicial(), n: plano.lote || undefined });
      } catch (e) {
        toast(tx("naoFoiPossivelRestaurar", { message: e.message }), "erro");
        break;
      }
      for (const a of r.abertos || []) {
        // servidor que reiniciou com a janela aberta: a aba morta dá lugar à restaurada
        const velha = estado.terminais.get(a.chave);
        if (reiniciou && velha && !velha.info.vivo) {
          const antes = estado.abaAtiva;
          desmontarLocal(velha);
          if (abaEsperada === antes) abaEsperada = estado.abaAtiva; // a troca foi nossa, não do usuário
        }
        montarTerminal(a.terminal, true);
        mapa[a.chave] = a.terminal.tid;
        if (a.terminal.parada) paradas++; else abertas++;
      }
      for (const dto of r.grupos || []) guardarGrupo(dto);
      if (r.abertos?.length || r.grupos?.length) {
        marcarGrupos();
        renderFaixa();
        renderHubs();
        atualizarTituloJanela();
      }
      const novoSalvo = abaSalva && abaSalva !== "painel" ? mapa[abaSalva] : null;
      if (novoSalvo && estado.terminais.has(novoSalvo) && !usuarioMudou() && estado.abaAtiva !== novoSalvo) {
        ativarAba(novoSalvo);
        abaEsperada = estado.abaAtiva;
      } else if (r.abertos?.length && estado.terminais.has(estado.abaAtiva)) {
        // membros do grupo à vista chegaram nesta leva: a grade se completa sem clique e sem trocar o foco
        const g = grupoDaAba(estado.abaAtiva);
        if (g && (r.grupos || []).some((d) => d.id === g.id)) { mostrarGrupoDaAba(estado.abaAtiva); aplicarGrade(); }
      }
      for (const a of r.avisos || []) {
        const nome = a.titulo || (a.tipo === "terminal" ? tx("terminal") : a.tipo === "claude" ? "Claude" : tx("oAgente2"));
        toast(tx("naoRestaurou", { v: nome, motivo: a.motivo }), "erro");
      }
      if (!r.restam || (!r.abertos?.length && !r.avisos?.length)) break;
      await new Promise((ok) => setTimeout(ok, PAUSA_LEVA_MS));
    }
  } finally {
    retomada.emCurso = false;
    retomada.segurarAba = false;
  }
  const voltaram = [abertas && txp("abasRestauradas", abertas), paradas && txp("abasParadas", paradas)].filter(Boolean);
  if (voltaram.length) toast(voltaram.join(". "), "ok");
  salvarOrdemAbas();
  // a aba ativa agora (a salva, ou a que o usuário escolheu durante as levas) vira a lembrada
  if (abaSalva || usuarioMudou()) espelhoUi.anotar("aba", String(estado.abaAtiva));
  reabrirVistaTunel();
  // grupos que estavam numa janela destacada: só com janela nativa (no navegador, window.open fora de um
  // clique vira pop-up bloqueado) e com algum membro de volta; senão ficam na principal
  if (estado.janelaNativa === null || estado.janelaNativa === undefined) {
    try { estado.janelaNativa = !!(await api("GET", "/api/janelas"))?.nativo; } catch {}
  }
  if (estado.janelaNativa) {
    for (const gid of paraDestacar) {
      const g = estado.gruposAbas.get(gid);
      if (g && membrosVivos(g).length) await destacar({ gid });
    }
  }
  oferecerReabrir(); // conversas de execuções mais antigas que ninguém reabriu (a faixa de antes)
}

async function oferecerReabrir() {
  let lista;
  try {
    lista = await api("GET", "/api/terminais/anteriores");
  } catch {
    return;
  }
  if (!lista?.length) return;
  reabrir.itens = lista;
  reabrir.escolhendo = false;
  renderBannerReabrir();
  $("#banner-reabrir").hidden = false;
}

function idsEscolhidos() {
  if (!reabrir.escolhendo) return reabrir.itens.filter((i) => i.disponivel).map((i) => i.session_id);
  return $$("#reabrir-lista input:checked").map((c) => c.value);
}

/** Grupos da oferta: "Grupo 1 · 6 conversas" com "Reabrir grupo" (abas, painéis e layout voltam juntos). */
function renderGruposReabrir() {
  const grupos = new Map();
  for (const i of reabrir.itens) {
    if (!i.grupo_aba_id || !i.disponivel) continue;
    const g = grupos.get(i.grupo_aba_id) || { nome: i.grupo_nome || tx("grupo"), ids: [] };
    g.ids.push(i.session_id);
    grupos.set(i.grupo_aba_id, g);
  }
  const ul = $("#reabrir-grupos");
  ul.hidden = !grupos.size;
  ul.replaceChildren(...[...grupos].map(([gid, g]) => {
    const b = el("button", { class: "btn btn-sm", type: "button", "aria-label": tx("reabrirGrupoNome", { nome: g.nome }) }, tx("reabrirGrupo"));
    b.addEventListener("click", () => reabrirGrupoOferta(gid, g.ids));
    return el("li", { "data-grupo": String(gid) },
      el("span", { class: "rg-nome" }, tx("grupoConversas", { nome: g.nome, plural: txp("conversasN", g.ids.length) })), b);
  }));
}

async function reabrirGrupoOferta(gid, ids) {
  const titulos = new Map(reabrir.itens.filter((i) => ids.includes(i.session_id))
    .map((i) => [i.session_id, i.titulo || i.session_id.slice(0, 8)]));
  reabrir.itens = reabrir.itens.filter((i) => !ids.includes(i.session_id));
  if (!reabrir.itens.length) fecharBannerReabrir();
  else { $("#reabrir-lista").replaceChildren(); renderBannerReabrir(); }
  await reabrirSessoes(ids, titulos);
}

function renderBannerReabrir() {
  renderGruposReabrir();
  const itens = reabrir.itens;
  const disp = itens.filter((i) => i.disponivel);
  $("#reabrir-titulo").textContent = txp("reabrirConversasAntes", itens.length);
  const nomes = itens.slice(0, 3).map((i) => `“${i.titulo || i.session_id.slice(0, 8)}”`).join(", ") + (itens.length > 3 ? tx("eMais", { v: itens.length - 3 }) : "");
  const indisp = itens.length - disp.length;
  $("#reabrir-sub").textContent = nomes + (indisp ? ` · ${txp("indisponiveis", indisp)}` : "");
  $("#reabrir-sub").title = itens.map((i) => `${i.titulo || i.session_id} — ${i.hub_nome || tx("projetoRemovido")}`).join("\n");
  const lista = $("#reabrir-lista");
  lista.hidden = !reabrir.escolhendo;
  $("#reabrir-escolher").setAttribute("aria-expanded", reabrir.escolhendo ? "true" : "false");
  $("#reabrir-escolher").textContent = reabrir.escolhendo ? tx("ocultarLista") : tx("escolher");
  if (reabrir.escolhendo && !lista.childElementCount) {
    lista.replaceChildren(...itens.map((i) => el("li", { class: i.disponivel ? "" : "indisponivel" },
      el("label", { title: i.motivo || `${i.titulo || i.session_id}\n${i.session_id}` },
        el("input", { type: "checkbox", value: i.session_id, checked: i.disponivel, disabled: !i.disponivel }),
        el("span", { class: "ra-titulo" }, i.titulo || i.session_id.slice(0, 8)),
        el("span", { class: "ra-meta" }, tx("aberta4", { v: i.hub_nome || tx("projetoRemovido"), v2: ROTULO_ORIGEM[i.modo] || i.modo, quando: quando(i.aberto_em) })),
        i.motivo ? el("span", { class: "ra-motivo" }, i.motivo) : null,
      ))));
    lista.addEventListener("change", atualizarBotaoReabrir);
  }
  atualizarBotaoReabrir();
}

function atualizarBotaoReabrir() {
  const n = idsEscolhidos().length;
  const ok = $("#reabrir-ok");
  ok.textContent = reabrir.escolhendo ? tx("reabrir", { plural: txp("selecionadas", n) }) : tx("reabrirTodas");
  ok.disabled = n === 0;
}

function fecharBannerReabrir() {
  $("#banner-reabrir").hidden = true;
  $("#reabrir-lista").replaceChildren();
  $("#reabrir-grupos").replaceChildren();
  reabrir.itens = [];
}

async function confirmarReabrir() {
  const ids = idsEscolhidos();
  const resto = reabrir.itens.map((i) => i.session_id).filter((sid) => !ids.includes(sid));
  const titulos = new Map(reabrir.itens.map((i) => [i.session_id, i.titulo || i.session_id.slice(0, 8)]));
  fecharBannerReabrir();
  await reabrirSessoes(ids, titulos);
  // o que não foi reaberto sai da oferta (senão volta na próxima partida)
  if (resto.length) api("POST", "/api/terminais/anteriores/descartar", { session_ids: resto }).catch(() => {});
}

async function reabrirSessoes(ids, titulos) {
  if (ids.length) {
    try {
      const r = await api("POST", "/api/terminais/reabrir", { session_ids: ids, ...tamanhoInicial() });
      for (const info of r.abertos || []) montarTerminal(info, true);
      // os grupos da execução anterior voltam com o mesmo nome, layout e painéis (o servidor os adota)
      for (const dto of r.grupos || []) guardarGrupo(dto);
      marcarGrupos();
      renderFaixa();
      if (r.abertos?.length) toast(txp("conversasReabertas", r.abertos.length), "ok");
      for (const a of r.avisos || []) toast(tx("naoReabriu", { v: titulos.get(a.session_id) || a.session_id.slice(0, 8), motivo: a.motivo }), "erro");
      salvarOrdemAbas();
      renderHubs();
      atualizarTituloJanela();
    } catch (e) {
      toast(tx("naoFoiPossivelReabrir", { message: e.message }), "erro");
    }
  }
}

$("#reabrir-ok").addEventListener("click", () => confirmarReabrir());
$("#reabrir-escolher").addEventListener("click", () => { reabrir.escolhendo = !reabrir.escolhendo; renderBannerReabrir(); });
$("#reabrir-nao").addEventListener("click", async () => {
  fecharBannerReabrir();
  try {
    await api("POST", "/api/terminais/anteriores/descartar", {});
  } catch (e) {
    return toast(e.message, "erro");
  }
  toast(tx("tudoBemEssasConversasContinuam"), "info");
});

// =========================================================================
// onda 2 — continuar assunto (sessão nova com o contexto do grupo)
// =========================================================================
let continuarCtx = null;

function abrirDialogoContinuar(gid) {
  const g = acharGrupo(gid);
  const h = estado.hubAtual;
  if (!g || !h) return;
  const n = conversasDoGrupo(gid);
  if (!n) return toast(tx("topicoNaoTemConversasContinuar2", { nome: g.nome }), "info");
  continuarCtx = { gid, hubId: h.id, nome: g.nome };
  const f = $("#form-continuar");
  f.instrucao.value = "";
  $("#ct-erro").hidden = true;
  $("#ct-titulo").textContent = tx("continuar", { nome: g.nome });
  $("#ct-sub").textContent = tx("abreConversaNovaResumoDeste", { plural: txp("conversas", n) });
  fecharMenuContexto(false);
  $("#dlg-continuar").showModal();
  f.instrucao.focus();
}

$("#form-continuar").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const ctx = continuarCtx;
  if (!ctx) return;
  const btn = $("#btn-continuar");
  btn.disabled = true;
  const instrucao = ev.target.instrucao.value.trim();
  let info;
  try {
    info = await api("POST", `/api/grupos/${ctx.gid}/continuar`, { instrucao: instrucao || null, ...tamanhoInicial() });
  } catch (e) {
    const p = $("#ct-erro");
    p.textContent = e.message;
    p.hidden = false;
    btn.disabled = false;
    ev.target.instrucao.focus();
    return;
  } finally {
    btn.disabled = false;
  }
  continuarCtx = null;
  $("#dlg-continuar").close("ok");
  montarTerminal(info, true);
  ativarAba(info.tid);
  renderHubs();
  salvarOrdemAbas();
  carregarSessoes(); // a sessão nova já está no grupo (n_sessoes sobe)
  const stats = [
    info.n_sessoes != null ? txp("conversas", info.n_sessoes) : null,
    info.n_mensagens != null ? txp("mensagens", info.n_mensagens) : null,
    info.bytes != null ? tamanho(info.bytes) : null,
  ].filter(Boolean).join(" · ");
  toast(tx("continuando", { nome: ctx.nome, v: stats ? tx("contextoDe", { stats }) : "" }), "ok", { duracao: 5000 });
});
$("#form-continuar").addEventListener("keydown", (ev) => {
  // Ctrl+Enter envia a partir do textarea
  if (ev.key === "Enter" && CO_MAC.comando(ev)) { ev.preventDefault(); $("#form-continuar").requestSubmit(); }
});
$("#dlg-continuar").addEventListener("close", () => { continuarCtx = null; });

// =========================================================================
// lateral: redimensionar e recolher
// =========================================================================
const LATERAL_MIN = 280, LATERAL_MAX = 460, LATERAL_PADRAO = 336;
function definirLargura(px, salvar) {
  const w = Math.round(Math.max(LATERAL_MIN, Math.min(LATERAL_MAX, px)));
  document.documentElement.style.setProperty("--lateral-w", `${w}px`);
  $("#redimensionador").setAttribute("aria-valuenow", String(w));
  if (salvar) armazenamento.gravar("co-lateral-w", String(w));
}
/**
 * Janela estreita (< LATERAL_LIMIAR): a lateral recolhe sozinha — sem gravar a preferência — e,
 * se o usuário abrir, ela vem SOBREPOSTA ao conteúdo (fecha com Esc, clique fora ou ao escolher um hub).
 */
const LATERAL_LIMIAR = 1100;
const mqEstreita = window.matchMedia(`(max-width: ${LATERAL_LIMIAR - 1}px)`);
const janelaEstreita = () => mqEstreita.matches;

function recolherLateral(recolher, { salvar = true, focar = true } = {}) {
  const raiz = document.documentElement;
  if (recolher) raiz.dataset.lateral = "recolhida";
  else if (janelaEstreita()) raiz.dataset.lateral = "sobreposta";
  else delete raiz.dataset.lateral;
  // em janela estreita o abrir/fechar é momentâneo: a preferência gravada é a da janela larga
  if (salvar && !janelaEstreita()) armazenamento.gravar("co-lateral", recolher ? "recolhida" : "aberta");
  fecharMenuContexto(false);
  if (focar) (recolher ? $("#btn-mostrar-lateral") : (raiz.dataset.lateral === "sobreposta" ? $("#btn-nova-conversa") : $("#btn-recolher"))).focus();
}
const lateralRecolhida = () => document.documentElement.dataset.lateral === "recolhida";

function aplicarLarguraJanela() {
  const raiz = document.documentElement;
  raiz.toggleAttribute("data-estreita", janelaEstreita());
  if (janelaEstreita()) raiz.dataset.lateral = "recolhida";
  else if (armazenamento.ler("co-lateral") === "recolhida") raiz.dataset.lateral = "recolhida";
  else delete raiz.dataset.lateral;
}
mqEstreita.addEventListener?.("change", () => { aplicarLarguraJanela(); fecharMenuContexto(false); });
document.addEventListener("pointerdown", (ev) => {
  if (document.documentElement.dataset.lateral !== "sobreposta") return;
  if (ev.target.closest?.("#lateral, #btn-mostrar-lateral, .menu, dialog")) return;
  recolherLateral(true, { salvar: false, focar: false });
});

(function iniciarRedimensionador() {
  const r = $("#redimensionador");
  r.setAttribute("aria-valuemin", String(LATERAL_MIN));
  r.setAttribute("aria-valuemax", String(LATERAL_MAX));
  r.setAttribute("aria-valuenow", String(Math.round($("#lateral").getBoundingClientRect().width) || LATERAL_PADRAO));
  r.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    r.setPointerCapture(ev.pointerId);
    document.body.classList.add("arrastando");
    const mover = (e) => definirLargura(e.clientX, false);
    const soltar = (e) => {
      r.removeEventListener("pointermove", mover);
      document.body.classList.remove("arrastando");
      definirLargura(e.clientX, true);
    };
    r.addEventListener("pointermove", mover);
    r.addEventListener("pointerup", soltar, { once: true });
    r.addEventListener("pointercancel", soltar, { once: true });
  });
  r.addEventListener("dblclick", () => definirLargura(LATERAL_PADRAO, true));
  r.addEventListener("keydown", (ev) => {
    const atual = $("#lateral").getBoundingClientRect().width;
    if (ev.key === "ArrowLeft") { ev.preventDefault(); definirLargura(atual - 16, true); }
    else if (ev.key === "ArrowRight") { ev.preventDefault(); definirLargura(atual + 16, true); }
    else if (ev.key === "Home") { ev.preventDefault(); definirLargura(LATERAL_MIN, true); }
    else if (ev.key === "End") { ev.preventDefault(); definirLargura(LATERAL_MAX, true); }
  });
  $("#btn-recolher").addEventListener("click", () => recolherLateral(true));
  $("#btn-mostrar-lateral").addEventListener("click", () => recolherLateral(false));
  // escolher um hub na lateral sobreposta a recolhe
  $("#lateral").addEventListener("click", (ev) => {
    if (document.documentElement.dataset.lateral === "sobreposta" && ev.target.closest(".hub-item, .partida")) recolherLateral(true, { salvar: false, focar: false });
  });
})();

// =========================================================================
// atalhos globais
//   Fora do terminal: Ctrl+T, Ctrl+W, Ctrl+K, Ctrl+Tab, Ctrl+\, Ctrl+1…4 (grade).
//   Dentro do terminal só Ctrl+Tab, Ctrl+\, Ctrl+1…4 (grade) e Ctrl+Shift+T/W/K/F/A/E (o resto é do agente/terminal).
// =========================================================================
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && menuAberto()) { ev.preventDefault(); fecharMenuContexto(true); return; }
  const noTerminal = !!ev.target.closest?.(".terminal-host");
  const emCampo = !!ev.target.closest?.("input, textarea, select, [contenteditable]");
  const dialogo = !!document.querySelector("dialog[open]");
  if (ev.key === "Escape" && estado.selecao.size && !noTerminal && !emCampo && !dialogo) {
    ev.preventDefault();
    limparSelecao();
    return;
  }
  // lateral sobreposta (janela estreita): Esc recolhe
  if (ev.key === "Escape" && document.documentElement.dataset.lateral === "sobreposta" && !dialogo && !noTerminal) {
    ev.preventDefault();
    recolherLateral(true, { salvar: false });
    return;
  }
  // Esc fora de campo, com o leitor aberto e sem seleção: fecha o leitor
  if (ev.key === "Escape" && leitor.aberto && estado.abaAtiva === "painel" && !noTerminal && !emCampo && !dialogo && !estado.editando) {
    ev.preventDefault();
    fecharLeitor();
    return;
  }
  // Alt+Shift+←/→: move a aba ativa (também com o foco no terminal); em campos fica com o campo
  if (ev.altKey && ev.shiftKey && !ev.ctrlKey && !ev.metaKey && (ev.key === "ArrowLeft" || ev.key === "ArrowRight")) {
    if (dialogo || (emCampo && !noTerminal) || estado.abaAtiva === "painel") return;
    const t = estado.terminais.get(estado.abaAtiva);
    if (!t) return;
    ev.preventDefault();
    moverAba(t.aba, ev.key === "ArrowLeft" ? -1 : 1);
    return;
  }
  // Ctrl+Alt+1…9 e Alt+1…9: item N da faixa (grupo ou aba solta); Alt+0: Início.
  // Ctrl+Alt sem AltGr (ehCtrlAltDigito); Alt+N é o caminho que nunca colide com o AltGr do ABNT2.
  const altDigito = ehAltDigito(ev);
  if (altDigito || ehCtrlAltDigito(ev)) {
    if (dialogo || (emCampo && !noTerminal)) return;
    const n = Number(ev.code.slice(5));
    if (n === 0) { if (!MODO_JANELA) { ev.preventDefault(); irParaInicio(); } return; }
    const alvo = entradasFaixa()[n - 1];
    if (alvo) { ev.preventDefault(); fecharMenuContexto(false); irParaEntrada(alvo); }
    return;
  }
  if ((!CO_MAC.soComando(ev) || ev.altKey) && !ehCtrlTab(ev)) return;
  if (dialogo) return; // diálogo tem o teclado
  const tecla = ev.key.length === 1 ? ev.key.toLowerCase() : ev.key;

  // Ctrl+F com o leitor aberto: busca dentro da conversa (no terminal o Ctrl+F é do Claude)
  if (tecla === "f" && !ev.shiftKey && !noTerminal && leitor.aberto && estado.abaAtiva === "painel") {
    ev.preventDefault();
    campoLeitor.focus();
    campoLeitor.select();
    return;
  }

  // histórico: Ctrl+Z desfaz (pilha do hub, não depende do toast); Ctrl+Shift+Z / Ctrl+Y refaz;
  // Ctrl+A seleciona tudo (fora de campos e do terminal — lá o Ctrl+Z é do campo/Claude)
  if (!noTerminal && !emCampo && (tecla === "z" || (tecla === "y" && !ev.shiftKey))) {
    ev.preventDefault();
    if (tecla === "z" && !ev.shiftKey) desfazerAcao();
    else refazerAcao();
    return;
  }
  if (!noTerminal && !emCampo && !ev.shiftKey && tecla === "a" && !ev.defaultPrevented
      && estado.abaAtiva === "painel" && estado.vista === "projeto" && estado.hubAtual
      && (document.activeElement === document.body || $("#painel-hub").contains(document.activeElement))) {
    ev.preventDefault();
    return selecionarTodas();
  }

  if (tecla === "Tab") {
    ev.preventDefault();
    fecharMenuContexto(false);
    return alternarAba(ev.shiftKey ? -1 : 1);
  }
  if (ev.shiftKey && tecla === "f") {
    ev.preventDefault();
    fecharMenuContexto(false);
    return abrirBusca();
  }
  if (ev.shiftKey && tecla === "a") {
    ev.preventDefault();
    fecharMenuContexto(false);
    return irParaProximaAguardando();
  }
  // grade: Ctrl+\ divide à direita, Ctrl+Shift+\ 2×2 — nasce um grupo (de novo: desagrupa); Ctrl+1…6 foca o painel
  if (ehBarraInvertida(ev)) {
    ev.preventDefault();
    fecharMenuContexto(false);
    return dividir(ev.shiftKey ? "2x2" : "2");
  }
  if (!ev.shiftKey && emGrade() && /^Digit[1-6]$/.test(ev.code)) {
    ev.preventDefault();
    return focarPainel(Number(ev.code.slice(5)));
  }
  // Ctrl+Shift+D: destaca o grupo (ou a aba solta) em nova janela
  if (ev.shiftKey && tecla === "d") {
    ev.preventDefault();
    fecharMenuContexto(false);
    return destacarVistaAtual();
  }
  // Ctrl+Shift+E: o Bordo (o Ctrl+Shift+F segue sendo a busca nas conversas)
  if (ev.shiftKey && tecla === "e") {
    ev.preventDefault();
    fecharMenuContexto(false);
    return alternarGaveta();
  }
  // Ctrl+Shift+M: modo Chat da aba atual (a caixa de mensagem vem com ele)
  if (ev.shiftKey && tecla === "m" && typeof Chat !== "undefined") {
    ev.preventDefault();
    fecharMenuContexto(false);
    const aba = estado.terminais.get(estado.abaAtiva);
    if (!aba) return undefined;
    if (!Chat.pode(aba) && !Chat.ligado(aba)) return toast(tx("chatNaoPode"), "info", { duracao: 2500 });
    Compositor.montar(aba);
    return Chat.alternar(aba);
  }
  // Ctrl+Shift+U: o Bordo já na vista Túnel (a conversa entre as abas do canal)
  if (ev.shiftKey && tecla === "u") {
    ev.preventDefault();
    fecharMenuContexto(false);
    return alternarGavetaTunel();
  }
  // Ctrl+Shift+O: a Equipe OpenBot (static/openbot.js)
  if (ev.shiftKey && tecla === "o" && window.OpenBot) {
    ev.preventDefault();
    fecharMenuContexto(false);
    return window.OpenBot.alternar();
  }
  // Ctrl+Shift+L: Modo Torre (static/torre.js)
  if (ev.shiftKey && tecla === "l" && window.Torre) {
    ev.preventDefault();
    fecharMenuContexto(false);
    return window.Torre.alternar();
  }
  if (noTerminal && !ev.shiftKey && !CO_MAC.eh) return; // Ctrl+T/W/K sem Shift ficam com o terminal
  if (ev.shiftKey && !noTerminal && !["t", "w", "k"].includes(tecla)) return;

  if (tecla === "t") {
    ev.preventDefault();
    fecharMenuContexto(false);
    // Ctrl+T: agente de sempre; Ctrl+Shift+T: escolhe o agente (o de sempre no topo — Enter repete o Ctrl+T).
    // As duas entram no grupo à vista quando ele tem painel livre (senão, aba solta).
    if (ev.shiftKey) return abrirMenuNovaAba();
    novaConversaAqui();
  } else if (tecla === "w") {
    ev.preventDefault();
    fecharMenuContexto(false);
    fecharAbaAtual();
  } else if (tecla === "k") {
    ev.preventDefault();
    fecharMenuContexto(false);
    abrirPaleta();
  }
});

// =========================================================================
// grupos de abas (backend: grupos_abas — não confundir com Tópicos, que são `estado.grupos`)
//   A faixa do topo mostra GRUPOS; aba solta = grupo de um, virtual: só existe no backend quando ganha
//   layout de grade ou um 2º membro. Cada grupo guarda o layout e o painel (posicao) de cada aba; várias
//   abas no mesmo painel empilham (fica por cima a última ativada). Trocar de grupo troca a grade inteira:
//   os hosts continuam filhos diretos de #conteudo (o xterm nunca muda de pai), a grade só posiciona.
//   Regra de vida: quem esvazia um grupo (nenhuma aba viva, ou uma só no layout "1") o apaga.
// =========================================================================
const ehBarraInvertida = (ev) => ev.code === "Backslash" || ev.code === "IntlBackslash" || ev.key === "\\" || ev.key === "|";
const temAbaNoArraste = (ev) => Array.from(ev.dataTransfer?.types || []).includes("application/x-co-aba");
const ORDEM_LAYOUTS = ["1", "2", "3", "2x2", "2x3"];
const CRESCER = { "1": "2", "2": "2x2", "3": "2x3", "2x2": "2x3" }; // sem painel livre, o grupo cresce até 2×3
const gruposPendentes = { n: 0, timers: new Map() };

function grupoDaAba(tid) {
  if (!tid) return null;
  for (const g of estado.gruposAbas.values()) if (g.membros.some((m) => m.tid === tid)) return g;
  return null;
}
const membrosVivos = (g) => g.membros.filter((m) => estado.terminais.has(m.tid));
const gruposOrdenados = () => [...estado.gruposAbas.values()].sort((a, b) => a.ordem - b.ordem || a.id - b.id);
const grupoDaVista = () => (grade.gid != null ? estado.gruposAbas.get(grade.gid) || null : null);
const assinaturaGrupos = () => gruposOrdenados().map((g) => [g.id, g.nome, g.layout, g.destacado, g.janela_id, g.membros.map((m) => `${m.tid}:${m.posicao}`).join(",")]);
const marcarGrupos = () => { estado.versaoGrupos++; };

/** Projeto "do grupo": o da aba em foco nele, senão o do 1º membro. */
function hubDoGrupo(g) {
  if (!g) return null;
  const tid = g.membros.some((m) => m.tid === estado.abaAtiva) ? estado.abaAtiva : membrosVivos(g)[0]?.tid;
  const id = estado.terminais.get(tid)?.info.hub_id;
  return estado.hubs.find((h) => h.id === id) || null;
}

/** Chamada de escrita nos grupos: a sincronização não aplica o GET enquanto houver alguma em voo. */
async function comGrupos(fn) {
  gruposPendentes.n++;
  marcarGrupos();
  try { return await fn(); } finally { gruposPendentes.n--; marcarGrupos(); }
}

/** Espelho local do grupo que o servidor devolveu (o "topo" de cada painel e a última aba são só daqui). */
function guardarGrupo(dto) {
  const membros = (dto.membros || []).map((m) => ({ tid: m.tid, posicao: m.posicao ?? null }));
  // o mesmo objeto é atualizado no lugar: quem guardou a referência (menus, closures) vê o estado novo
  const velho = estado.gruposAbas.get(dto.id);
  if (velho) return Object.assign(velho, dto, { membros });
  const g = { ...dto, membros, topo: {}, ultima: null };
  estado.gruposAbas.set(g.id, g);
  return g;
}

/** GET /api/grupos-abas (na sincronização): troca o espelho e percebe a janela destacada que fechou lá fora. */
function aplicarGruposDoServidor(lista) {
  if (gruposPendentes.n || gruposPendentes.timers.size) return;
  const antes = JSON.stringify(assinaturaGrupos());
  const destacadosAntes = new Map([...estado.gruposAbas.values()].map((g) => [g.id, g.destacado]));
  const ids = new Set();
  for (const dto of lista) { ids.add(dto.id); guardarGrupo(dto); }
  for (const id of [...estado.gruposAbas.keys()]) if (!ids.has(id)) estado.gruposAbas.delete(id);
  // janela fechada (ou grupo trazido de volta em outro lugar): os terminais voltam para cá na largura daqui
  if (!MODO_JANELA) for (const [id, era] of destacadosAntes) {
    const g = estado.gruposAbas.get(id);
    if (era && (!g || !g.destacado)) for (const tid of (g ? membrosVivos(g).map((m) => m.tid) : [])) setTimeout(() => reconectarAba(tid), 0);
  }
  if (antes === JSON.stringify(assinaturaGrupos())) return;
  if (grade.gid != null && !estado.gruposAbas.has(grade.gid)) grade.gid = null;
  if (estado.terminais.has(estado.abaAtiva)) mostrarGrupoDaAba(estado.abaAtiva); else sincronizarGrade();
  aplicarGrade();
  renderFaixa();
  renderPartidas();
}

/** Painel de cada membro: posicao do backend; sem posição (ou fora do layout) vai ao 1º painel livre, senão empilha no último. */
function distribuir(g) {
  const n = capacidade(g.layout);
  const pilhas = Array.from({ length: n }, () => []);
  const sobra = [];
  for (const m of g.membros) {
    if (!estado.terminais.has(m.tid)) continue;
    const p = m.posicao ?? -1;
    if (p >= 0 && p < n) pilhas[p].push(m.tid); else sobra.push(m.tid);
  }
  for (const tid of sobra) {
    const livre = pilhas.findIndex((x) => !x.length);
    pilhas[livre >= 0 ? livre : n - 1].push(tid);
  }
  const painel = new Map();
  pilhas.forEach((pl, i) => pl.forEach((tid) => painel.set(tid, i)));
  const topo = g.topo || (g.topo = {});
  const paineis = pilhas.map((pl, i) => (pl.includes(topo[i]) ? topo[i] : pl[0] ?? null));
  return { n, pilhas, paineis, painel };
}

/** Recalcula a vista (grade) a partir do grupo mostrado. */
function sincronizarGrade() {
  const g = grupoDaVista();
  if (!g) {
    grade.gid = null; grade.layout = "1"; grade.modo = 1; grade.paineis = []; grade.foco = 0;
    return null;
  }
  const d = distribuir(g);
  grade.layout = g.layout;
  grade.modo = d.n;
  grade.paineis = d.n > 1 ? d.paineis : [];
  if (grade.foco >= d.n) grade.foco = 0;
  return d;
}

/** A aba vira a vista: o grupo dela (o painel dela em foco, ela por cima da pilha) ou ela sozinha. */
function mostrarGrupoDaAba(tid) {
  const g = grupoDaAba(tid);
  grade.gid = g ? g.id : null;
  if (!g) { sincronizarGrade(); return; }
  const p = distribuir(g).painel.get(tid) ?? 0;
  g.topo[p] = tid;
  g.ultima = tid;
  sincronizarGrade();
  grade.foco = Math.min(p, grade.modo - 1);
}

/** Vai ao grupo: a aba em que o usuário estava nele, senão a do 1º painel. */
function ativarGrupo(gid, opcoes = {}) {
  const g = estado.gruposAbas.get(gid);
  if (!g) return;
  const vivos = membrosVivos(g).map((m) => m.tid);
  if (!vivos.length) return;
  const alvo = (grade.gid === gid && vivos.includes(estado.abaAtiva) && estado.abaAtiva)
    || (vivos.includes(g.ultima) && g.ultima) || distribuir(g).paineis.find(Boolean) || vivos[0];
  ativarAba(alvo, opcoes);
}

// ---- faixa: grupos e abas soltas, na ordem global das abas -------------------------------------------

/** Itens da faixa: a ordem das abas manda; o grupo fica onde está o 1º membro dele. */
function entradasFaixa() {
  const vistos = new Set();
  const out = [];
  for (const tid of ordemAbas()) {
    if (!estado.terminais.has(tid)) continue;
    const g = grupoDaAba(tid);
    if (!g) out.push({ chave: tid, tid });
    else if (!vistos.has(g.id)) { vistos.add(g.id); out.push({ chave: `g${g.id}`, gid: g.id }); }
  }
  return out;
}
const chaveDaVista = () => (estado.abaAtiva === "painel" ? "painel" : grade.gid != null ? `g${grade.gid}` : estado.abaAtiva);
function irParaEntrada(x) {
  if (!x) return;
  if (x.chave === "painel") return ativarAba("painel");
  if (x.gid != null) return ativarGrupo(x.gid);
  return ativarAba(x.tid);
}

const caixasGrupo = new Map(); // gid -> { caixa, chip, membros, nome, n, cod, fora, menu }

function caixaDoGrupo(gid) {
  let c = caixasGrupo.get(gid);
  if (c) return c;
  const nome = el("span", { class: "gc-nome" });
  const n = el("span", { class: "gc-n" });
  const cod = el("span", { class: "gc-cod", hidden: true, "aria-hidden": "true" }, el("span", { class: "pt-marca" }), el("span", { class: "gc-cod-txt" }), el("span", { class: "gc-cod-n" }));
  const fora = el("span", { class: "gc-fora", hidden: true, "aria-hidden": "true" }, icone("external"));
  const menu = el("button", { class: "gc-menu", type: "button", tabindex: "-1", "aria-label": tx("acoesGrupo") }, icone("chevron-down"));
  const chip = el("div", {
    class: "grupo-chip", role: "tab", tabindex: "-1", "aria-selected": "false", "data-grupo": String(gid), draggable: MODO_JANELA ? "false" : "true",
  }, cod, nome, n, fora, menu);
  const membros = el("div", { class: "grupo-membros", role: "presentation" });
  const caixa = el("div", { class: "grupo-aba", "data-gid": String(gid), role: "presentation" }, chip, membros);
  chip.addEventListener("click", (ev) => { if (!ev.target.closest(".gc-menu, .editor-inline")) ativarGrupo(gid); });
  chip.addEventListener("dblclick", (ev) => { if (!ev.target.closest(".gc-menu, .editor-inline") && !MODO_JANELA) renomearGrupoAba(gid); });
  ligarBotaoMenu(menu, () => {
    const g = estado.gruposAbas.get(gid);
    return g ? { itens: itensMenuGrupoAba(g), titulo: g.nome } : null;
  });
  c = { caixa, chip, membros, nome, n, cod, fora, menu };
  caixasGrupo.set(gid, c);
  return c;
}

/** Faixa de cor do chip: a cor do Projeto; grupo misto vira faixa em degraus (um trecho por Projeto). */
function corDoGrupo(vivos) {
  const cores = [];
  for (const t of vivos) {
    const c = corDaAba(t);
    if (c.e && !cores.some((x) => x.e === c.e)) cores.push(c);
  }
  if (cores.length <= 1) return { cor: cores[0] || { e: null, c: null }, misto: false };
  const degraus = (k) => `linear-gradient(90deg, ${cores.map((c, i) => `${c[k]} ${(i * 100) / cores.length}% ${((i + 1) * 100) / cores.length}%`).join(", ")})`;
  return { cor: { e: degraus("e"), c: degraus("c") }, misto: true };
}

function pintarChipGrupo(c, g) {
  const vivos = membrosVivos(g).map((m) => estado.terminais.get(m.tid));
  // agregação única: o PIOR nível do grupo, com contagem. Só N1 ganha código em texto; PRONTO é check verde
  // com o número; N3 só a marca do ATIVO; N4 nada. O chip do grupo ABERTO fica só com o nome (as abas dizem).
  const n = contarEstados(vivos);
  const n1 = n.aguarda + n.erro;
  const ativo = chaveDaVista() === `g${g.id}`;
  const aberto = ativo || !!MODO_JANELA;
  const k = aberto ? null : n.aguarda ? "aguarda" : n.erro ? "erro" : n.pronto ? "pronto" : n.ativo + n.subag ? "ativo" : null;
  const num = k === "aguarda" || k === "erro" ? n1 : k === "pronto" ? n.pronto : 0;
  const { cor, misto } = corDoGrupo(vivos);
  const fora = !!g.destacado && !MODO_JANELA;
  const sig = JSON.stringify([g.nome, vivos.length, k, num, n.aguarda, n.erro, n.pronto, fora, ativo, aberto, g.layout, cor.e, cor.c, idiomaAtual()]);
  if (c.chip.dataset.sig === sig) return;
  c.chip.dataset.sig = sig;
  c.nome.textContent = g.nome;
  c.n.textContent = `×${vivos.length}`;
  c.cod.hidden = !k;
  c.cod.dataset.k = k || "";
  $(".gc-cod-txt", c.cod).textContent = ehN1(k) ? ESTADOS[k].codigo : "";
  $(".gc-cod-n", c.cod).textContent = num > 1 || k === "pronto" ? String(num) : "";
  c.fora.hidden = !fora;
  pintarCorProjeto(c.chip, cor);
  c.chip.classList.toggle("misto", misto);
  c.chip.classList.toggle("ativa", ativo);
  c.chip.classList.toggle("precisa", ehN1(k));
  c.chip.classList.toggle("nova", k === "pronto");
  c.chip.classList.toggle("destacado", fora);
  c.chip.setAttribute("aria-selected", ativo ? "true" : "false");
  c.chip.tabIndex = ativo ? 0 : -1;
  c.caixa.classList.toggle("aberto", aberto);
  const partes = [txp("abasNoGrupo", vivos.length), LAYOUTS[g.layout]?.rotulo || g.layout];
  if (n.aguarda) partes.push(txp("aguardando", n.aguarda));
  if (n.erro) partes.push(txp("erros", n.erro));
  if (n.pronto) partes.push(txp("prontas", n.pronto));
  if (fora) partes.push(tx("emOutraJanela"));
  c.chip.title = `${g.nome} — ${partes.join(" · ")}`;
  c.chip.setAttribute("aria-label", `${tx("grupo")} ${g.nome}, ${partes.join(", ")}`);
}

/** Monta a faixa: abas soltas e caixas de grupo (chip + membros), sem tirar do lugar o que já está certo. */
function renderFaixa() {
  const faixa = $("#abas-terminais");
  if (!faixa) return;
  const nos = [];
  const usados = new Set();
  for (const e of entradasFaixa()) {
    if (e.tid) { nos.push(estado.terminais.get(e.tid).aba); continue; }
    const g = estado.gruposAbas.get(e.gid);
    const c = caixaDoGrupo(g.id);
    usados.add(g.id);
    pintarChipGrupo(c, g);
    // membros na ordem dos painéis (a pilha de um painel na ordem em que entrou)
    distribuir(g).pilhas.flat().forEach((tid, i) => {
      const a = estado.terminais.get(tid)?.aba;
      if (a && c.membros.children[i] !== a) c.membros.insertBefore(a, c.membros.children[i] || null);
    });
    nos.push(c.caixa);
  }
  nos.forEach((n, i) => { if (faixa.children[i] !== n) faixa.insertBefore(n, faixa.children[i] || null); });
  for (const [gid, c] of caixasGrupo) {
    if (usados.has(gid)) continue;
    for (const a of [...c.membros.children]) faixa.append(a); // aba que ainda estava aqui volta para a faixa
    c.caixa.remove();
    caixasGrupo.delete(gid);
  }
  faixa.classList.toggle("com-grupos", usados.size > 0);
  atualizarAbasOcultas();
}

// ---- mudanças (otimistas; o servidor confirma) ------------------------------------------------------

/** PUT /membros com debounce por grupo (vários arrastes seguidos viram uma escrita só). */
function salvarMembros(g) {
  if (!g) return;
  marcarGrupos();
  clearTimeout(gruposPendentes.timers.get(g.id));
  gruposPendentes.timers.set(g.id, setTimeout(async () => {
    gruposPendentes.timers.delete(g.id);
    const atual = estado.gruposAbas.get(g.id);
    if (!atual) return;
    const corpo = membrosVivos(atual).map((m) => ({ tid: m.tid, posicao: Math.max(0, m.posicao ?? 0) }));
    try {
      const dto = await comGrupos(() => api("PUT", `/api/grupos-abas/${atual.id}/membros`, corpo));
      if (estado.gruposAbas.has(atual.id) && !gruposPendentes.timers.has(atual.id)) guardarGrupo(dto);
    } catch (e) {
      toast(tx("grupoNaoSalvo", { message: e.message }), "erro");
    }
  }, 200));
}

function mudarLayoutLocal(g, layout) {
  g.layout = layout;
  comGrupos(() => api("PUT", `/api/grupos-abas/${g.id}`, { layout })).catch((e) => toast(tx("grupoNaoSalvo", { message: e.message }), "erro"));
}

/** Aplica a regra de vida: grupo vazio (ou uma aba só no layout "1") some; senão grava a composição. */
function limparGrupo(g, { persistir = true } = {}) {
  if (!estado.gruposAbas.has(g.id)) return;
  const vivos = membrosVivos(g);
  if (!vivos.length || (vivos.length === 1 && g.layout === "1")) {
    estado.gruposAbas.delete(g.id);
    clearTimeout(gruposPendentes.timers.get(g.id));
    gruposPendentes.timers.delete(g.id);
    if (grade.gid === g.id) grade.gid = null;
    if (g.destacado && !MODO_JANELA) fecharRefJanela(g.janela_id);
    comGrupos(() => api("DELETE", `/api/grupos-abas/${g.id}`)).catch(() => {});
  } else if (persistir) salvarMembros(g);
}

/** Tira a aba do grupo (só o espelho; `persistir` grava no servidor). Devolve o grupo de onde saiu. */
function tirarDoGrupoLocal(tid, { persistir = true } = {}) {
  const g = grupoDaAba(tid);
  if (!g) return null;
  g.membros = g.membros.filter((m) => m.tid !== tid);
  for (const p of Object.keys(g.topo)) if (g.topo[p] === tid) delete g.topo[p];
  if (g.ultima === tid) g.ultima = null;
  marcarGrupos();
  limparGrupo(g, { persistir });
  return g;
}

/** "Tirar do grupo": a aba volta a ser solta (grupo de um). */
function soltarDoGrupo(tid) {
  if (!tirarDoGrupoLocal(tid)) return;
  if (estado.abaAtiva === tid) ativarAba(tid);
  else { sincronizarGrade(); aplicarGrade(); renderFaixa(); renderPartidas(); }
}

/** Primeiro painel livre do grupo (o layout cresce se precisar); null = cheio. */
function painelLivre(g, { crescer = true } = {}) {
  let livre = distribuir(g).pilhas.findIndex((p) => !p.length);
  if (livre < 0 && crescer && CRESCER[g.layout]) {
    mudarLayoutLocal(g, CRESCER[g.layout]);
    livre = distribuir(g).pilhas.findIndex((p) => !p.length);
  }
  return livre >= 0 ? livre : null;
}

/** Destino de uma conversa nova "no grupo atual": painel livre (ou o grupo pode crescer); senão, aba solta. */
function destinoNoGrupo(g) {
  if (!g || (g.destacado && !MODO_JANELA)) return null;
  const livre = distribuir(g).pilhas.findIndex((p) => !p.length);
  if (livre >= 0) return { gid: g.id, posicao: livre };
  return CRESCER[g.layout] ? { gid: g.id, posicao: null } : null;
}

/** Põe a aba no grupo (no painel pedido — empilha se ocupado — ou no 1º livre). Sai do grupo antigo. */
function moverParaGrupo(tid, gid, posicao = null, { ativar = true } = {}) {
  const g = estado.gruposAbas.get(gid);
  if (!g || !estado.terminais.has(tid)) return false;
  let m = g.membros.find((x) => x.tid === tid);
  if (!m) {
    if (posicao == null) posicao = painelLivre(g);
    if (posicao == null) { toast(tx("grupoCheio", { nome: g.nome }), "info"); return false; }
    // o servidor tira a aba do grupo antigo sozinho no PUT; aqui o espelho (e apaga o antigo se esvaziou)
    const velho = grupoDaAba(tid);
    if (velho) { velho.membros = velho.membros.filter((x) => x.tid !== tid); limparGrupo(velho, { persistir: false }); }
    m = { tid, posicao };
    g.membros.push(m);
  } else if (posicao != null) m.posicao = posicao;
  g.topo[m.posicao ?? 0] = tid;
  salvarMembros(g);
  if (ativar) ativarAba(tid);
  else { sincronizarGrade(); renderFaixa(); renderPartidas(); }
  return true;
}

const layoutPara = (n) => (n <= 2 ? "2" : n <= 4 ? "2x2" : "2x3");

/** Novo grupo com estas abas (Ctrl+\, "Novo grupo", aba sobre aba). Uma aba só nasce em "lado a lado" com um painel livre. */
let criandoGrupo = false; // Ctrl+\ duas vezes rápido não cria dois grupos
async function novoGrupoCom(tids, opcoes = {}) {
  if (criandoGrupo) return null;
  criandoGrupo = true;
  try { return await novoGrupoComAgora(tids, opcoes); } finally { criandoGrupo = false; }
}
async function novoGrupoComAgora(tids, { layout = null, foco = null, nome = "" } = {}) {
  if (MODO_JANELA) return null;
  let lista = [...new Set(tids)].filter((x) => estado.terminais.has(x));
  if (!lista.length) return null;
  const lay = layout || layoutPara(lista.length);
  lista = lista.slice(0, capacidade(lay));
  const antigos = new Set(lista.map(grupoDaAba).filter(Boolean));
  let dto;
  try {
    dto = await comGrupos(() => api("POST", "/api/grupos-abas", { ...(nome ? { nome } : {}), layout: lay, membros: lista.map((tid, i) => ({ tid, posicao: i })) }));
  } catch (e) {
    toast(tx("grupoNaoCriado", { message: e.message }), "erro");
    return null;
  }
  for (const v of antigos) v.membros = v.membros.filter((m) => !lista.includes(m.tid));
  const g = guardarGrupo(dto);
  for (const v of antigos) limparGrupo(v, { persistir: false });
  ativarAba(foco && lista.includes(foco) ? foco : lista[0]);
  return g;
}

/** Desagrupar: as abas ficam abertas e soltas (a janela destacada do grupo, se houver, fecha). */
async function desagrupar(gid) {
  const g = estado.gruposAbas.get(gid);
  if (!g) return;
  const tids = membrosVivos(g).map((m) => m.tid);
  estado.gruposAbas.delete(gid);
  clearTimeout(gruposPendentes.timers.get(gid));
  gruposPendentes.timers.delete(gid);
  if (grade.gid === gid) grade.gid = null;
  try {
    await comGrupos(() => api("DELETE", `/api/grupos-abas/${gid}`));
  } catch (e) {
    if (e.status !== 404) toast(e.message, "erro");
  }
  if (g.destacado && !MODO_JANELA) { fecharRefJanela(g.janela_id); for (const tid of tids) reconectarAba(tid); }
  if (MODO_JANELA) return;
  if (estado.terminais.has(estado.abaAtiva)) ativarAba(estado.abaAtiva);
  else { sincronizarGrade(); aplicarGrade(); renderFaixa(); renderPartidas(); }
}

function mudarLayout(gid, layout) {
  const g = estado.gruposAbas.get(gid);
  if (!g || g.layout === layout || !LAYOUTS[layout]) return;
  mudarLayoutLocal(g, layout);
  if (grade.gid === gid) {
    if (estado.terminais.has(estado.abaAtiva) && grupoDaAba(estado.abaAtiva) === g) mostrarGrupoDaAba(estado.abaAtiva); else sincronizarGrade();
    aplicarGrade();
    for (const t of terminaisVisiveis()) pintarPasse(t);
  }
  renderFaixa();
  renderPartidas();
}

/** Ctrl+\ (lado a lado) / Ctrl+Shift+\ (2×2): a aba solta vira um grupo com as abas soltas mais urgentes; num grupo, troca o layout (o mesmo de novo: desagrupa). */
function dividir(layout, { alternar = true } = {}) {
  if (estado.abaAtiva === "painel") {
    const volta = grade.paineis[grade.foco] || partidasOrdenadas()[0]?.t.info.tid;
    if (!volta) return toast(tx("abraAbaParaDividir"), "info");
    ativarAba(volta);
  }
  const g = grupoDaVista();
  if (g) {
    if (alternar && g.layout === layout) return MODO_JANELA ? mudarLayout(g.id, "1") : desagrupar(g.id);
    return mudarLayout(g.id, layout);
  }
  const t = estado.terminais.get(estado.abaAtiva);
  if (!t || MODO_JANELA) return;
  const n = capacidade(layout);
  const lista = [t.info.tid];
  for (const { t: x } of partidasOrdenadas()) {
    if (lista.length >= n) break;
    const tid = x.info.tid;
    if (!lista.includes(tid) && !grupoDaAba(tid) && !x.info.janela_id) lista.push(tid);
  }
  return novoGrupoCom(lista, { layout, foco: t.info.tid });
}

function renomearGrupoAba(gid) {
  const g = estado.gruposAbas.get(gid);
  if (!g) return;
  if (grade.gid !== gid && !MODO_JANELA) ativarGrupo(gid, { focarTerminal: false });
  const c = caixasGrupo.get(gid);
  if (!c) return;
  editarInline(c.nome, {
    linha: c.chip, valor: g.nome, rotulo: tx("nomeGrupo"), placeholder: tx("nomeGrupo"), vazioPermitido: false, dica: false,
    aoSalvar: async (novo) => {
      g.nome = novo;
      c.chip.dataset.sig = "";
      renderFaixa();
      const dto = await comGrupos(() => api("PUT", `/api/grupos-abas/${gid}`, { nome: novo }));
      if (estado.gruposAbas.has(gid)) guardarGrupo(dto);
      renderFaixa();
      renderPartidas();
      atualizarTituloJanela();
    },
  });
}

// ---- menus e itens de grupo -----------------------------------------------------------------------

function itensLayout(g) {
  return ORDEM_LAYOUTS.map((k) => ({
    rotulo: LAYOUTS[k].rotulo, icone: LAYOUTS[k].icone, marcado: (g ? g.layout : "1") === k,
    atalho: k === "2" ? "Ctrl \\" : k === "2x2" ? "Ctrl Shift \\" : null,
    acao: () => (g ? mudarLayout(g.id, k) : k !== "1" ? dividir(k, { alternar: false }) : null),
  }));
}

/** Menu do chip do grupo (▾ e botão direito). */
function itensMenuGrupoAba(g) {
  const h = hubDoGrupo(g);
  const vivos = membrosVivos(g).map((m) => estado.terminais.get(m.tid));
  const fora = g.destacado && !MODO_JANELA;
  return [
    h && !fora ? { rotulo: tx("novaConversaNesteGrupo"), icone: "plus", filhos: itensMenuAgentes(h.id, { destino: destinoNoGrupo(g), preferidoPrimeiro: true }) } : null,
    MODO_JANELA ? null : { rotulo: tx("renomearGrupo"), icone: "edit", atalho: "F2", acao: () => renomearGrupoAba(g.id), restaurarFoco: false },
    { rotulo: tx("mudarLayout"), icone: LAYOUTS[g.layout]?.icone || "grid", filhos: itensLayout(g) },
    { separador: true },
    ...itensJanelaDoGrupo(g),
    MODO_JANELA ? null : { separador: true },
    MODO_JANELA ? null : { rotulo: tx("desagrupar"), icone: "ungroup", dica: tx("desagruparDica"), acao: () => desagrupar(g.id), restaurarFoco: false },
    { rotulo: tx("fecharAbasGrupo"), icone: "x", perigo: true, desabilitado: !vivos.length, acao: () => fecharVarias(vivos), restaurarFoco: false },
  ];
}

/** Destacar / focar / trazer de volta (grupo). */
function itensJanelaDoGrupo(g) {
  if (MODO_JANELA) return [{ rotulo: tx("trazerDeVolta"), icone: "trazer", atalho: "Ctrl Shift D", dica: tx("trazerDeVoltaDica"), acao: () => trazerDeVolta(MODO_JANELA.id) }];
  if (g.destacado) {
    return [
      { rotulo: tx("focarJanela"), icone: "external", acao: () => focarJanela({ gid: g.id }) },
      { rotulo: tx("trazerDeVolta"), icone: "trazer", dica: tx("trazerDeVoltaDica"), acao: () => trazerDeVolta(g.janela_id) },
    ];
  }
  return [{ rotulo: tx("destacarNovaJanela"), icone: "external", atalho: "Ctrl Shift D", dica: tx("destacarDica"), acao: () => destacar({ gid: g.id }) }];
}

/** Itens de grupo no menu da aba: Novo grupo, Mover para o grupo…, layout, desagrupar, destacar. */
function itensGrupoDaAba(t) {
  const tid = t.info.tid;
  const g = grupoDaAba(tid);
  if (MODO_JANELA) return g ? [{ rotulo: tx("mudarLayout"), icone: LAYOUTS[g.layout]?.icone || "grid", filhos: itensLayout(g) }, ...itensJanelaDoGrupo(g)] : itensJanelaDoGrupo(null);
  const outros = gruposOrdenados().filter((x) => x !== g && membrosVivos(x).length);
  const mover = [
    ...outros.map((x) => ({
      rotulo: `${x.nome} ×${membrosVivos(x).length}`, icone: "folder-move", dica: x.destacado ? tx("emOutraJanela") : undefined,
      acao: () => moverParaGrupo(tid, x.id), restaurarFoco: false,
    })),
    outros.length ? { separador: true } : null,
    { rotulo: tx("novoGrupo"), icone: "plus", acao: () => novoGrupoCom([tid], { foco: tid }), restaurarFoco: false },
    g ? { rotulo: tx("tirarDoGrupo"), icone: "ungroup", acao: () => soltarDoGrupo(tid), restaurarFoco: false } : null,
  ];
  const janela = t.info.janela_id
    ? [{ rotulo: tx("trazerDeVolta"), icone: "trazer", acao: () => trazerDeVolta(t.info.janela_id) }]
    : g ? itensJanelaDoGrupo(g)
      : [{ rotulo: tx("destacarNovaJanela"), icone: "external", atalho: "Ctrl Shift D", dica: tx("destacarDica"), acao: () => destacar({ tid }) }];
  return [
    g ? null : { rotulo: tx("novoGrupo"), icone: "columns", dica: tx("novoGrupoDica"), acao: () => novoGrupoCom([tid], { foco: tid }), restaurarFoco: false },
    { rotulo: tx("moverParaGrupo"), icone: "folder-move", filhos: mover },
    g ? { rotulo: tx("renomearGrupoNome", { nome: g.nome }), icone: "edit", acao: () => renomearGrupoAba(g.id), restaurarFoco: false } : null,
    g ? { rotulo: tx("mudarLayout"), icone: LAYOUTS[g.layout]?.icone || "grid", filhos: itensLayout(g) } : null,
    g ? { rotulo: tx("desagrupar"), icone: "ungroup", dica: tx("desagruparDica"), acao: () => desagrupar(g.id), restaurarFoco: false } : null,
    ...janela,
  ];
}

// ---- "Nova conversa" no grupo à vista ("+" da faixa, Ctrl+T, Ctrl+Shift+T) ------------------------

function novaConversaAqui({ cli = null } = {}) {
  const h = hubAlvo();
  if (!h) { toast(tx("adicioneProjetoPrimeiro"), "info"); abrirDialogoHub(null); return; }
  const destino = estado.abaAtiva === "painel" ? null : destinoNoGrupo(grupoDaVista());
  abrirTerminal("novo", null, h.id, { cli: cli || cliPreferido(h.id), ...(destino ? { destino } : {}) });
}

function itensNovaAba() {
  const h = hubAlvo();
  if (!h) return [{ rotulo: tx("adicionarProjeto"), icone: "plus", acao: () => abrirDialogoHub(null) }];
  const g = estado.abaAtiva === "painel" ? null : grupoDaVista();
  const destino = destinoNoGrupo(g);
  const outros = MODO_JANELA ? [] : estado.hubs.filter((x) => x.id !== h.id);
  return [
    { titulo: destino ? tx("noGrupoProjeto", { grupo: g.nome, projeto: h.nome }) : h.nome },
    ...itensMenuAgentes(h.id, { destino, preferidoPrimeiro: true, atalho: true }),
    outros.length ? { separador: true } : null,
    outros.length ? {
      rotulo: tx("outroProjeto"), icone: "folder",
      filhos: outros.map((o) => ({ rotulo: o.nome, icone: "folder", filhos: itensMenuAgentes(o.id, { destino }) })),
    } : null,
  ];
}

/** Ctrl+Shift+T: o menu do "+" da faixa (o agente de sempre em foco). */
function abrirMenuNovaAba() {
  const b = $("#btn-nova-aba-menu");
  if (b && b.offsetParent !== null) { b.click(); return; }
  const r = $("#conteudo").getBoundingClientRect();
  abrirMenuContexto(r.left + r.width / 2 - 120, r.top + 40, itensNovaAba(), { titulo: tx("novaConversa2") });
}

// ---- janelas destacadas (snap-out) --------------------------------------------------------------
//   POST /api/janelas abre (nativo: o servidor cria a janela pywebview; navegador: window.open aqui).
//   Os terminais nunca morrem: destacar e trazer de volta só mudam quem mostra a aba.

const refsJanelas = new Map(); // janela_id -> Window (modo navegador)
let janelaEncerrando = false;

/** A janela destacada viva com esse id (window.name = "cais-<id>"), sem navegar nela; null se bloqueado. */
function adotarJanela(jid) {
  try { return window.open("", `cais-${jid}`, "popup=yes,width=1200,height=800"); } catch { return null; }
}

/** Janela recém-criada por adotarJanela (o nome não existia): about:blank, ainda sem a página do Cais. */
function janelaEmBranco(w) {
  try { return !w.location.href || w.location.href === "about:blank"; } catch { return false; }
}

function fecharRefJanela(jid) {
  const w = jid && refsJanelas.get(jid);
  refsJanelas.delete(jid);
  try { if (w && !w.closed) w.close(); } catch {}
}

let destacando = false;
async function destacar(alvo = {}) {
  if (destacando) return;
  destacando = true;
  try { await destacarAgora(alvo); } finally { destacando = false; }
}
async function destacarAgora({ gid = null, tid = null } = {}) {
  if (MODO_JANELA) return;
  if (gid == null && tid) gid = grupoDaAba(tid)?.id ?? null; // aba de um grupo: destaca o grupo inteiro
  const g = gid != null ? estado.gruposAbas.get(gid) : null;
  const t = tid ? estado.terminais.get(tid) : null;
  const nome = g ? g.nome : t ? tituloPartida(t) : "";
  // modo navegador: a janela abre já, no clique (depois do await o navegador trata como pop-up e bloqueia);
  // o endereço vem quando o servidor responder
  const jaConhecida = (gid != null ? g?.janela_id : t?.info.janela_id) || null;
  let refAntes = jaConhecida && refsJanelas.get(jaConhecida);
  let previa = null;
  if (estado.janelaNativa === false && jaConhecida && !(refAntes && !refAntes.closed)) {
    // principal recarregada: a janela destacada continua viva, só a referência se perdeu. Ainda no clique,
    // window.open("", nome) devolve a janela com esse nome sem recarregá-la; se ela não existe mais, abre uma
    // em branco, que serve de prévia (recebe o endereço quando o servidor responder)
    refAntes = adotarJanela(jaConhecida);
    if (refAntes && !refAntes.closed && !janelaEmBranco(refAntes)) refsJanelas.set(jaConhecida, refAntes);
    else { previa = refAntes; refAntes = null; }
  }
  if (estado.janelaNativa === false && !previa && !(refAntes && !refAntes.closed)) {
    try { previa = window.open("about:blank", "", "popup=yes,width=1200,height=800"); } catch { previa = null; }
  }
  let r;
  try {
    r = await api("POST", "/api/janelas", gid != null ? { grupo_aba_id: gid } : { tid });
  } catch (e) {
    try { previa?.close(); } catch {}
    return toast(tx("naoFoiPossivelDestacar", { message: e.message }), "erro");
  }
  const jid = r.janela?.id;
  if (r.modo !== "navegador") { try { previa?.close(); } catch {} }
  if (r.modo === "navegador") {
    let w = refsJanelas.get(jid);
    if (w && !w.closed) { try { previa?.close(); } catch {} }
    else if (previa && !previa.closed) { previa.location.href = r.url; w = previa; refsJanelas.set(jid, w); }
    else {
      w = window.open(r.url, `cais-${jid}`, "popup=yes,width=1200,height=800");
      if (!w) {
        // "trazer de volta" é imediato; o beacon "fechada" esperaria a carência do F5 com o grupo marcado destacado
        api("DELETE", `/api/janelas/${encodeURIComponent(jid)}`).catch(() => {});
        return toast(tx("janelaBloqueada"), "erro");
      }
      refsJanelas.set(jid, w);
    }
    try { w.focus(); } catch {}
  }
  // espelho local (a próxima sincronização confirma): a principal para de mostrar esses terminais
  if (g) { g.destacado = true; g.janela_id = jid; } else if (t) t.info = { ...t.info, janela_id: jid };
  marcarGrupos();
  aplicarGrade();
  renderFaixa();
  renderPartidas();
  if (t) atualizarAba(t);
  if (!r.ja_aberta) toast(tx("destacadoEmJanela", { nome }), "ok", { acao: { rotulo: tx("trazerDeVolta"), icone: "trazer", fn: () => trazerDeVolta(jid) } });
}

/** Foca a janela do grupo/aba (sem a referência, pede de novo: o servidor foca a nativa). */
function focarJanela({ gid = null, tid = null } = {}) {
  const jid = gid != null ? estado.gruposAbas.get(gid)?.janela_id : estado.terminais.get(tid)?.info.janela_id;
  const w = jid && refsJanelas.get(jid);
  if (w && !w.closed) { try { w.focus(); return; } catch {} }
  destacar({ gid, tid });
}

/** "Trazer de volta": fecha a janela externa e a aba/grupo volta para a principal; terminais seguem vivos. */
async function trazerDeVolta(jid) {
  if (!jid) return;
  try {
    await api("DELETE", `/api/janelas/${encodeURIComponent(jid)}`);
  } catch (e) {
    if (e.status !== 404) return toast(e.message, "erro");
  }
  fecharRefJanela(jid);
  if (MODO_JANELA) { janelaEncerrando = true; try { window.close(); } catch {} return; }
  const tids = [];
  for (const g of estado.gruposAbas.values()) {
    if (g.janela_id === jid || (g.destacado && !g.janela_id)) { g.destacado = false; g.janela_id = null; tids.push(...membrosVivos(g).map((m) => m.tid)); }
  }
  for (const t of estado.terminais.values()) if (t.info.janela_id === jid) { t.info = { ...t.info, janela_id: null }; tids.push(t.info.tid); atualizarAba(t); }
  marcarGrupos();
  aplicarGrade();
  renderFaixa();
  renderPartidas();
  for (const tid of tids) reconectarAba(tid);
}

/** Ctrl+Shift+D: destaca a vista (grupo ou aba solta); já destacada, foca a janela. Na janela destacada: traz de volta. */
function destacarVistaAtual() {
  if (MODO_JANELA) return trazerDeVolta(MODO_JANELA.id);
  if (estado.abaAtiva === "painel") return;
  const g = grupoDaVista();
  if (g) return g.destacado ? focarJanela({ gid: g.id }) : destacar({ gid: g.id });
  const t = estado.terminais.get(estado.abaAtiva);
  if (t) return t.info.janela_id ? focarJanela({ tid: t.info.tid }) : destacar({ tid: t.info.tid });
}

/** Reconecta o WebSocket da aba: o histórico vem de novo e o tamanho daqui vai ao PTY (a outra janela pode ter mudado). */
function reconectarAba(tid) {
  const t = estado.terminais.get(tid);
  if (!t || !t.info.vivo) return;
  const velho = t.ws;
  t.ws = null;
  clearTimeout(t.timerReconexao);
  try { velho?.close(); } catch {}
  t.resizeEnviado = null;
  conectar(t);
}

// janela destacada: só as abas do grupo (ou a aba) dela
function pertenceAJanela(info) {
  if (!MODO_JANELA) return true;
  if (MODO_JANELA.aba) return info.tid === MODO_JANELA.aba;
  const g = estado.gruposAbas.get(MODO_JANELA.grupo);
  return !!g && g.membros.some((m) => m.tid === info.tid);
}

function primeiraAbaDaJanela() {
  if (!MODO_JANELA) return null;
  if (MODO_JANELA.aba) return estado.terminais.has(MODO_JANELA.aba) ? MODO_JANELA.aba : null;
  const g = estado.gruposAbas.get(MODO_JANELA.grupo);
  if (!g) return null;
  return (g.ultima && estado.terminais.has(g.ultima) ? g.ultima : null) || distribuir(g).paineis.find(Boolean) || membrosVivos(g)[0]?.tid || null;
}

/** Tira a aba desta janela SEM encerrar o terminal (saiu do grupo destacado). */
function desmontarLocal(t) {
  const tid = t.info.tid;
  estado.terminais.delete(tid);
  if (typeof Compositor !== "undefined") Compositor.aoFechar(t);
  desligarWebgl(t);
  clearTimeout(t.timerReconexao);
  clearTimeout(t.timerResize);
  if (t.rafAjuste) cancelAnimationFrame(t.rafAjuste);
  try { t.obs?.disconnect(); } catch {}
  const ws = t.ws;
  t.ws = null;
  try { ws?.close(); } catch {}
  t.host.remove();
  t.aba.remove();
  requestAnimationFrame(() => requestAnimationFrame(() => { try { t.term.dispose(); } catch {} }));
  if (estado.abaAtiva === tid) ativarAba(primeiraAbaDaJanela());
}

/** Na janela destacada: o grupo voltou para a principal (ou foi desfeito) — esta janela fecha. */
function verificarJanelaViva(lista) {
  if (!MODO_JANELA || janelaEncerrando) return;
  let viva;
  if (MODO_JANELA.aba) viva = lista.some((x) => x.tid === MODO_JANELA.aba && x.janela_id === MODO_JANELA.id);
  else {
    const g = estado.gruposAbas.get(MODO_JANELA.grupo);
    viva = !!g && !!g.destacado && (!g.janela_id || g.janela_id === MODO_JANELA.id);
  }
  if (viva) return;
  janelaEncerrando = true;
  pintarJanelaEncerrada();
  setTimeout(() => { try { window.close(); } catch {} }, 1500);
}

function pintarJanelaEncerrada() {
  const c = $("#conteudo");
  let n = $("#janela-encerrada");
  if (!n) {
    n = el("div", { class: "grade-destacado ativo", id: "janela-encerrada", role: "status" },
      icone("trazer", "ic ic-grande"),
      el("strong", {}, tx("janelaVoltouPrincipal")),
      el("span", {}, tx("terminaisSeguemNaPrincipal")),
      el("button", { class: "btn btn-sm", type: "button", onclick: () => { try { window.close(); } catch {} } }, icone("x"), tx("fecharJanela")));
    c.append(n);
  }
}

if (MODO_JANELA) {
  // fechar esta janela (modo navegador) devolve o grupo à principal; nativo: o servidor também sabe pelo closed
  window.addEventListener("pagehide", () => {
    try { navigator.sendBeacon(`/api/janelas/${encodeURIComponent(MODO_JANELA.id)}/fechada?token=${encodeURIComponent(TOKEN)}`); } catch {}
  });
}

// ---- aviso no lugar da grade quando o grupo/aba está em outra janela (só na principal) ----------------
function pintarDestacado(x) {
  const c = $("#conteudo");
  let n = $("#grade-destacado");
  if (!x) { if (n) n.classList.remove("ativo"); return; }
  const { g, t } = x;
  const nome = g ? g.nome : tituloPartida(t);
  const sig = JSON.stringify([g?.id ?? null, t?.info.tid ?? null, nome, idiomaAtual()]);
  if (!n) { n = el("div", { class: "grade-destacado", id: "grade-destacado", role: "region" }); c.append(n); }
  n.classList.add("ativo");
  if (n.dataset.sig === sig) return;
  n.dataset.sig = sig;
  const alvo = g ? { gid: g.id } : { tid: t.info.tid };
  const jid = g ? g.janela_id : t.info.janela_id;
  n.setAttribute("aria-label", tx("emOutraJanelaNome", { nome }));
  n.replaceChildren(
    icone("external", "ic ic-grande"),
    el("strong", {}, tx("emOutraJanelaNome", { nome })),
    el("span", {}, tx("terminaisSeguemLa")),
    el("div", { class: "gd-acoes" },
      el("button", { class: "btn btn-sm primario", type: "button", onclick: () => focarJanela(alvo) }, icone("external"), tx("focarJanela")),
      el("button", { class: "btn btn-sm", type: "button", onclick: () => trazerDeVolta(jid) }, icone("trazer"), tx("trazerDeVolta"))));
}

// =========================================================================
// grade de agentes: a vista do grupo à vista (1, 2, 3, 2×2 ou 2×3 painéis)
//   Os hosts continuam filhos diretos de #conteudo (o xterm nunca muda de pai); a grade só posiciona
//   (grid-area) e liga .ativo nos que estão num painel. estado.abaAtiva = a aba do painel em foco.
//   O Início ocupa a área toda e suspende a grade sem desfazê-la. Abas fora da grade seguem vivas.
// =========================================================================
function terminaisVisiveis() {
  return [...estado.terminais.values()].filter((t) => t.host.classList.contains("ativo"));
}

/** Ctrl+1…6: foca o painel N (vazio: só marca o foco — o botão "Nova conversa aqui" abre nele). */
function focarPainel(n) {
  if (!emGrade() || n > grade.modo) return;
  const tid = grade.paineis[n - 1];
  grade.foco = n - 1;
  if (tid && estado.terminais.has(tid)) return ativarAba(tid);
  aplicarGrade();
  $(`#conteudo .grade-vazio[data-painel="${n}"] .grade-vazio-nova .btn`)?.focus();
}

/** Uma linha das Partidas (ou uma aba) solta no painel i do grupo à vista: entra no grupo nesse painel (troca de lugar se já era dele). */
function colocarNoPainel(tid, i) {
  if (!estado.terminais.has(tid)) return;
  const g = grupoDaVista();
  if (!g || !emGrade() || i < 0) return ativarAba(tid);
  const m = g.membros.find((x) => x.tid === tid);
  if (!m) { moverParaGrupo(tid, g.id, i); return; }
  const d = distribuir(g);
  const de = d.painel.get(tid);
  if (de !== i) {
    for (const x of d.pilhas[i]) { const mm = g.membros.find((y) => y.tid === x); if (mm) mm.posicao = de; }
    if (d.paineis[i]) g.topo[de] = d.paineis[i];
    m.posicao = i;
  }
  g.topo[i] = tid;
  salvarMembros(g);
  ativarAba(tid);
}

/** Itens "Dividir" do cartão: os layouts do grupo à vista (aba solta: cria o grupo). */
function itensGrade() {
  const g = grupoDaVista();
  const itens = itensLayout(g);
  if (g && !MODO_JANELA) itens.push({ separador: true }, { rotulo: tx("desagrupar"), icone: "ungroup", acao: () => desagrupar(g.id) });
  return itens;
}

function painelVazio(i) {
  const g = grupoDaVista();
  const h = hubDoGrupo(g) || hubAlvo();
  const destino = g ? { gid: g.id, posicao: i } : null;
  const principal = el("button", {
    class: "btn btn-sm escrita", type: "button", title: h ? tx("novaConversaAquiDica", { nome: h.nome }) : tx("adicioneProjetoAbrirConversas"),
    onclick: () => (h ? abrirTerminal("novo", null, h.id, { cli: cliPreferido(h.id), destino }) : abrirDialogoHub(null)),
  }, icone("plus"), tx("novaConversaAqui"));
  const seta = el("button", { class: "btn btn-sm btn-dividido-seta escrita", type: "button", "aria-label": tx("escolherAgenteOuProjeto"), title: tx("escolherAgenteOuProjeto") }, icone("chevron-down"));
  ligarBotaoMenu(seta, () => ({ itens: h ? itensMenuAgentes(h.id, { destino, preferidoPrimeiro: true }) : [{ rotulo: tx("adicionarProjeto"), icone: "plus", acao: () => abrirDialogoHub(null) }], titulo: h?.nome }));
  const n = el("div", { class: "grade-vazio", tabindex: "-1", "data-painel": String(i + 1), style: `grid-area: p${i}`, "aria-label": tx("painelVazio", { v: i + 1 }) },
    el("strong", {}, tx("painel2", { v: i + 1 })),
    el("div", { class: "btn-dividido grade-vazio-nova", role: "group", "aria-label": tx("novaConversaAqui") }, principal, seta),
    el("span", {}, MODO_JANELA ? tx("ouArrasteAbaAqui") : tx("ouArrasteLinhaPartidas")));
  if (conexao.fora) pintarOffline(n);
  n.addEventListener("pointerdown", (ev) => { if (ev.target.closest("button")) return; grade.foco = i; aplicarGrade(); });
  n.addEventListener("dragover", (ev) => { if (!temAbaNoArraste(ev)) return; ev.preventDefault(); ev.dataTransfer.dropEffect = "move"; n.classList.add("alvo-aba"); });
  n.addEventListener("dragleave", (ev) => { if (!n.contains(ev.relatedTarget)) n.classList.remove("alvo-aba"); });
  n.addEventListener("drop", (ev) => {
    const tid = ev.dataTransfer.getData("application/x-co-aba");
    n.classList.remove("alvo-aba");
    if (!tid) return;
    ev.preventDefault();
    colocarNoPainel(tid, i);
  });
  return n;
}

/** Aplica o layout: quem fica visível, em que painel, quem tem o foco. Chamado por ativarAba e ao mudar a grade. */
function aplicarGrade() {
  if (tunel.gaveta.aberta && tunel.gaveta.canal == null) renderGavetaTunel(); // a gaveta sem canal segue a aba ativa
  const c = $("#conteudo");
  const g = grupoDaVista();
  const noPainel = estado.abaAtiva === "painel";
  const tAtiva = estado.terminais.get(estado.abaAtiva);
  // em outra janela (só na principal): no lugar dos terminais, o aviso com "Focar janela" e "Trazer de volta"
  const fora = !MODO_JANELA && !noPainel && !!((g && g.destacado) || (!g && tAtiva?.info.janela_id));
  const mostrar = emGrade() && !noPainel && !fora;
  c.classList.toggle("em-grade", mostrar);
  if (mostrar) c.dataset.grade = grade.layout; else delete c.dataset.grade;
  $("#painel").classList.toggle("ativo", noPainel);
  for (const t of estado.terminais.values()) {
    const i = mostrar ? grade.paineis.indexOf(t.info.tid) : -1;
    const visivel = !fora && (mostrar ? i >= 0 : estado.abaAtiva === t.info.tid);
    t.host.classList.toggle("ativo", visivel);
    t.host.classList.toggle("foco", mostrar && i === grade.foco);
    t.host.style.gridArea = i >= 0 ? `p${i}` : "";
    if (i >= 0) t.host.dataset.painel = String(i + 1); else delete t.host.dataset.painel;
  }
  const vazios = mostrar ? grade.paineis.map((tid, i) => (tid && estado.terminais.has(tid) ? -1 : i)).filter((i) => i >= 0) : [];
  const sig = `${grade.gid}|${grade.layout}|${vazios.join(",")}`;
  if (c.dataset.vazios !== sig) {
    c.dataset.vazios = sig;
    for (const v of $$(".grade-vazio", c)) v.remove();
    for (const i of vazios) c.append(painelVazio(i));
  }
  for (const v of $$(".grade-vazio", c)) v.classList.toggle("foco", Number(v.dataset.painel) - 1 === grade.foco);
  pintarDestacado(fora ? { g, t: tAtiva } : null);
  for (const t of terminaisVisiveis()) agendarAjuste(t);
  agendarWebgl();
}

/** Clique num painel foca a aba dele; uma linha das Partidas (ou uma aba) solta aqui ocupa o painel. */
function ligarPainelDaGrade(t) {
  const host = t.host;
  host.addEventListener("pointerdown", (ev) => {
    if (ev.target.closest?.(".ps-porta, .tun-n, .tun-selo")) return;
    if (emGrade() && estado.abaAtiva !== t.info.tid && host.classList.contains("ativo")) ativarAba(t.info.tid, { focarTerminal: true });
  }, true);
  host.addEventListener("dragover", (ev) => {
    if (!temAbaNoArraste(ev) || !emGrade()) return;
    ev.preventDefault();
    ev.dataTransfer.dropEffect = "move";
    host.classList.add("alvo-aba");
  });
  host.addEventListener("dragleave", (ev) => { if (!host.contains(ev.relatedTarget)) host.classList.remove("alvo-aba"); });
  host.addEventListener("drop", (ev) => {
    if (!temAbaNoArraste(ev) || !emGrade()) return;
    ev.preventDefault();
    host.classList.remove("alvo-aba");
    const tid = ev.dataTransfer.getData("application/x-co-aba");
    if (tid && tid !== t.info.tid) colocarNoPainel(tid, painelDe(t.info.tid));
  });
}

// =========================================================================
// renderizador WebGL (@xterm/addon-webgl 0.18, casado com o xterm 5.5 vendorizado)
//   Liga nos terminais à vista (painéis da grade, janela destacada); no máximo 8 contextos — o menos
//   recente fora de vista devolve o seu. Contexto perdido (GPU, driver, WebView2): descarta e o xterm
//   volta ao renderizador DOM; o cartão mostra "DOM". Preferência: "Aceleração de GPU (WebGL)".
// =========================================================================
const WEBGL_MAX = 8;
const webglLru = []; // tids; o mais recente no fim
const webglLigado = () => armazenamento.ler("co-webgl") !== "0";
let rafWebgl = 0;

function agendarWebgl() {
  if (rafWebgl) return;
  rafWebgl = requestAnimationFrame(() => {
    rafWebgl = 0;
    for (const t of terminaisVisiveis()) ligarWebgl(t);
  });
}

function ligarWebgl(t) {
  const tid = t.info.tid;
  const i = webglLru.indexOf(tid);
  if (i >= 0) webglLru.splice(i, 1);
  webglLru.push(tid);
  if (!t.webgl && !t.webglFalhou && webglLigado()) {
    const Addon = window.WebglAddon?.WebglAddon;
    if (!Addon) t.webglFalhou = "ausente";
    else {
      try {
        const w = new Addon();
        w.onContextLoss(() => desligarWebgl(t, { falhou: true }));
        t.term.loadAddon(w);
        t.webgl = w;
      } catch (e) {
        t.webgl = null;
        t.webglFalhou = String(e?.message || e || true); // sem WebGL2 (ou contexto recusado): fica no DOM
      }
    }
    pintarPasse(t);
  }
  podarWebgl();
}

function podarWebgl() {
  let ativos = webglLru.filter((tid) => estado.terminais.get(tid)?.webgl);
  while (ativos.length > WEBGL_MAX) {
    const tid = ativos.find((x) => !estado.terminais.get(x).host.classList.contains("ativo"));
    if (!tid) break;
    desligarWebgl(estado.terminais.get(tid));
    ativos = ativos.filter((x) => x !== tid);
  }
}

function desligarWebgl(t, { falhou = false } = {}) {
  if (!t) return;
  const w = t.webgl;
  t.webgl = null;
  if (falhou) t.webglFalhou = true;
  if (w) { try { w.dispose(); } catch {} }
  if (!estado.terminais.has(t.info.tid)) {
    const i = webglLru.indexOf(t.info.tid);
    if (i >= 0) webglLru.splice(i, 1);
    return;
  }
  if (w) { try { t.term.refresh(0, t.term.rows - 1); } catch {} }
  if (w || falhou) pintarPasse(t);
}

function definirWebgl(sim) {
  armazenamento.gravar("co-webgl", sim ? "1" : "0");
  for (const t of estado.terminais.values()) { if (sim) t.webglFalhou = false; else desligarWebgl(t); }
  if (sim) agendarWebgl();
  for (const t of estado.terminais.values()) pintarPasse(t);
  toast(sim ? tx("webglLigado") : tx("webglDesligado"), "ok", { duracao: 2200 });
}

// =========================================================================
// cartão de embarque: a barra de 32px acima de cada terminal
//   AGENTE | PROJETO | BRANCH | MODELO | CUSTO | DURAÇÃO | ARQUIVOS — perfuração — ações.
//   Dados de /api/terminais e de GET /api/sessoes/{sid}/arquivos (contexto do transcript), buscados
//   na sincronização e ao ativar a aba — nunca no caminho de saída do PTY.
// =========================================================================
/** Duração desde o início da conversa: 12 min, 1 h 05, 2 d 3 h. */
function duracaoCurta(iso) {
  const ms = Date.now() - (Date.parse(iso || "") || NaN);
  if (!(ms >= 0)) return null;
  const m = Math.floor(ms / 60000);
  if (m < 1) return tx("n1Min");
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} h ${String(m % 60).padStart(2, "0")}`;
  return tx("dH", { d: Math.floor(h / 24), h: h % 24 });
}

async function carregarContextoAba(t, { forcar = false } = {}) {
  window.Distribuir?.acompanhar(t); // a aba que acabou de ficar à vista
  if (gaveta.aberta && estado.abaAtiva === t.info.tid) return carregarBordo(t, { forcar }); // uma requisição por ciclo
  return carregarArquivosAba(t, { forcar });
}

/** GET /arquivos: o cartão da aba (arquivos, contexto, custo) fora do Bordo, ou quando o /bordo não trouxe `card`. */
async function carregarArquivosAba(t, { forcar = false } = {}) {
  const i = t.info;
  if (!i.session_id || i.modo === "shell" || t.ctxVoo || conexao.fora) return;
  const limite = gaveta.aberta && estado.abaAtiva === i.tid ? 4000 : 15000;
  if (!forcar && t.ctxEm && t.ctxSid === i.session_id && t.ctxDesde === i.estado_desde && Date.now() - t.ctxEm < limite) return;
  t.ctxVoo = true;
  let r = null;
  try {
    r = await api("GET", `/api/sessoes/${encodeURIComponent(i.session_id)}/arquivos?hub_id=${encodeURIComponent(i.hub_id)}`);
  } catch {
    r = null; // conversa sem transcript ainda, ou agente sem conversa legível: o cartão fica com o que tem
  } finally {
    t.ctxVoo = false;
    t.ctxEm = Date.now();
    t.ctxSid = i.session_id;
    t.ctxDesde = i.estado_desde;
  }
  if (estado.terminais.get(i.tid) !== t) return;
  if (r) t.ctx = r;
  else if (t.ctx?.session_id !== i.session_id) t.ctx = null;
  pintarPasse(t);
  if (estado.abaAtiva === i.tid) renderGaveta();
}

function botaoPasse(nomeIcone, rotulo, fn, extra = {}) {
  const b = el("button", { class: "btn-icone btn-icone-xs ps-acao", type: "button", "aria-label": rotulo, title: rotulo, ...extra }, icone(nomeIcone));
  if (fn) b.addEventListener("click", fn);
  return b;
}

/** O estado da aba cabe sempre inteiro: os botões do canhoto é que cedem, um degrau por vez (data-aperto, em app.css). O resumo da
 *  lista encurta antes, assim que tiraria espaço de um campo; e o campo que não cabe inteiro sai, em vez de ficar cortado. Em ERRO o
 *  "Dispensar" também fica, se der só com os ícones que já estão no ⋯ e os nomes dos botões. Lê tudo de uma vez e escreve no fim. */
const DEGRAUS = [".ps-dist-n", ".ps-sec", ".ps-sec2", ".ps-fila-rot", ".ps-dist-rot", ".ps-painel", ".ps-chat span", ".ps-porta"];
function encaixarPasse(p) {
  const segs = $(".ps-segs", p), cod = $(".ps-status", p)?.firstElementChild;
  if (!cod || !p.clientWidth) return;
  let n = 0;
  const apertar = () => { const v = DEGRAUS.slice(0, n).map((_, i) => i + 1).join(" "); if ((p.dataset.aperto || "") !== v) p.dataset.aperto = v; };
  const sobra = () => segs.scrollWidth - segs.clientWidth;
  apertar();
  for (const x of $$(".ps-fora", segs)) x.classList.remove("ps-fora");
  if ($(".ps-dist-n", p)?.offsetWidth) {
    segs.classList.add("medindo"); // sem encolher nenhum campo
    if (sobra() > 1) n = 1;
    segs.classList.remove("medindo");
    apertar();
  }
  const ganho = DEGRAUS.map((s, i) => (i < n ? 0 : $$(s, p).reduce((x, y) => x + (y.offsetWidth ? y.offsetWidth + 4 : 0), 0)));
  const borda = segs.getBoundingClientRect().right - 2, pedido = $(".ps-dispensar", segs)?.closest(".ps-pedido");
  /** Até que degrau descer para ganhar `falta` px; null se nem em `ate` dá. */
  const degrau = (falta, ate) => { let k = n; while (falta > 0 && k < ate) falta -= ganho[k++]; return falta > 0 ? null : k; };
  const doPedido = pedido ? degrau(pedido.getBoundingClientRect().left + parseFloat(getComputedStyle(pedido).minWidth) - borda, 5) : null;
  const k = doPedido ?? degrau(cod.getBoundingClientRect().right - borda, DEGRAUS.length) ?? DEGRAUS.length;
  let falta = sobra() - ganho.slice(n, k).reduce((x, y) => x + y, 0);
  const campos = [...segs.children].filter((x) => !x.matches(".ps-porta, .ps-status") && !(doPedido !== null && x === pedido));
  const tirar = () => { const x = campos.pop(); falta -= x.offsetWidth; return x; }, fora = [];
  while (campos.length && falta > 1) fora.push(tirar());
  for (const x of fora) x.classList.add("ps-fora");
  n = k;
  apertar();
  // a conta é aproximada: confere o que ficou (o layout que isto pede é o mesmo que a tela vai usar)
  while (campos.length && sobra() > 1) tirar().classList.add("ps-fora");
  while (n < DEGRAUS.length && cod.getBoundingClientRect().right > segs.getBoundingClientRect().right - 2) { n++; apertar(); }
}
// roda depois do layout e antes de pintar na tela: nem lê a página à toa, nem pisca
const observadorPasse = new ResizeObserver((ents) => {
  for (const e of ents) { encaixarPasse(e.target); window.Compositor?.encaixarFila(e.target); }
});

function pintarPasse(t) {
  const p = t.passe;
  if (!p) return;
  const i = t.info;
  const shell = i.modo === "shell";
  const hub = estado.hubs.find((h) => h.id === i.hub_id);
  const s = i.session_id ? (acharSessao(i.session_id) || estado.cacheSessoes.get(i.session_id)) : null;
  const ctx = t.ctx?.session_id === i.session_id ? t.ctx : null;
  const c = ctx?.contexto || {};
  const branch = c.git_branch ?? s?.git_branch ?? null;
  const modelo = (c.modelo ?? s?.modelo ?? "").replace(/^claude-/, "") || null;
  const custo = c.custo_usd ?? s?.custo_usd ?? null;
  const nArq = ctx ? ctx.arquivos.length : null;
  const inicio = ctx?.inicio || s?.iniciada_em || t.desdeLocal;
  const duracao = duracaoCurta(inicio);
  const k = codigoPartida(t);
  const caps = capsDaAba(t);
  const ler = !shell && i.session_id && caps.ler_conversa;
  const g = grupoDaAba(i.tid);
  const semGpu = webglLigado() && !!t.webglFalhou;
  const podeChat = typeof Chat !== "undefined" && (Chat.pode(t) || Chat.ligado(t));
  const chatOn = podeChat && Chat.ligado(t);
  const rotEst = rotuloEstado(t, k);
  const detN1 = ehN1(k) ? detalheCurto(t, 140) : "";
  const sp = i.segundo_plano || null;
  const sig = JSON.stringify([k, rotEst, detN1, sp?.subagentes || 0, sp?.shells || 0, textoSegundoPlano(t), shell, i.cli, i.cli_nome, hub?.nome, hub?.pasta, branch, modelo, custo, duracao, nArq, ler, bordo.aberto, g?.layout ?? "1", g?.id ?? null, semGpu, idiomaAtual(), sigSubagentes(t), sigTunel(t), abaLigavel(t), podeChat, chatOn, window.BotsAba?.sig(t), (i.fila || []).length, window.Distribuir?.sigDoTopo(t)]);
  if (p.dataset.sig === sig) return;
  p.dataset.sig = sig;

  const seg = (rotulo, valor, { mono = false, titulo, classe = "" } = {}) => el("span", { class: `ps-seg ${classe}`.trim(), title: titulo },
    el("span", { class: "ps-rot" }, rotulo), el("span", { class: "ps-val" + (mono ? " mono" : "") }, valor));
  // N1: o que pedem, ao lado do código (num grid de seis painéis, sem precisar focar o painel); ERRO ganha "Dispensar"
  const segN1 = ehN1(k) && (detN1 || k === "erro")
    ? el("span", { class: "ps-seg ps-pedido", title: detalheDe(i) || rotEst },
      detN1 ? el("span", { class: "ps-pedido-txt" }, detN1) : null,
      k === "erro" ? el("button", { class: "btn btn-sm ps-dispensar", type: "button", title: tx("dispensarErroDica"), onclick: () => dispensarErro(estado.terminais.get(i.tid)) }, tx("dispensar")) : null)
    : null;
  // subagentes: em qualquer aba de Claude; em SUBAG o rótulo vira "AGUARDANDO" (sem a lista ainda, "↳ n" do Stop)
  const chipsSub = chipsSubagentes(t) || (k === "subag" && sp?.subagentes
    ? el("span", { class: "sub-chips" }, el("span", { class: "sub-chip neutro" }, el("span", { class: "sub-seta", "aria-hidden": "true" }, "↳"), el("span", { class: "sub-nome" }, String(sp.subagentes))))
    : null);
  const segSub = chipsSub ? seg(k === "subag" ? tx("rotAguardandoSub") : tx("rotSubagente"), chipsSub, { titulo: textoSubagentes(t) || rotEst, classe: "ps-sub" }) : null;
  const segPlano = sp?.shells ? seg(tx("rotSegundoPlano"), seloSegundoPlano(t, "ps-plano-n"), { mono: true, titulo: textoSegundoPlano(t), classe: "ps-plano" }) : null;
  // conector do túnel: segurar e arrastar até outros terminais liga um canal ("ligar com linha")
  const porta = !shell ? el("button", {
    class: "ps-porta" + (canaisDaAba(t).length ? " ligada" : ""), type: "button", disabled: !abaLigavel(t),
    "aria-label": tx("tunelPortaRotulo"), title: tx("tunelPortaDica"),
  }, el("span", { class: "ps-porta-anel", "aria-hidden": "true" })) : null;
  if (porta) ligarPortaTunel(porta, i.tid);
  const segs = [
    porta,
    el("span", { class: "ps-seg ps-status", title: rotEst }, celulaCodigo(k, { attrs: { role: "img", "aria-label": rotEst } })),
    segN1,
    seg(tx("rotAgente"), [shell ? icone("terminal") : glifoAgente({ cli: i.cli, nome: i.cli_nome }), el("span", { class: "ps-nome" }, shell ? tx("terminal") : nomeAgente(t))], { classe: "ps-agente" }),
    // logo depois do agente: o cartão corta pelo fim quando o painel estreita, e quem roda agora não pode sumir
    segSub,
    window.BotsAba?.segmento(t) || null,
    segPlano,
    hub ? seg(tx("rotProjeto"), el("span", { class: "ps-trunc" }, hub.nome), { titulo: hub.pasta, classe: "ps-projeto" }) : null,
    // branch e arquivos levam ícone: no cartão compacto (grade) os rótulos somem e o valor precisa se explicar
    branch ? seg(tx("rotBranch"), [icone("branch"), el("span", { class: "ps-trunc" }, branch)], { mono: true, titulo: tx("branch2", { branch }), classe: "ps-branch" }) : null,
    modelo ? seg(tx("rotModelo"), modelo, { mono: true, classe: "ps-modelo" }) : null,
    typeof custo === "number" && custo > 0 ? seg(tx("rotCusto"), fmtUsd.format(custo), { mono: true, titulo: dicaCusto(), classe: "ps-custo" }) : null,
    duracao ? seg(tx("duracao"), duracao, { mono: true, titulo: tx("desdeInicioConversa"), classe: "ps-duracao" }) : null,
    !shell && i.session_id && nArq !== null ? seg(tx("rotArquivos"), [icone("files"), String(nArq)], { mono: true, titulo: tx("arquivosAgenteEditouOuCriou"), classe: "ps-arquivos" }) : null,
  ];
  const segArq = segs[segs.length - 1];
  if (segArq) {
    // alvo de clique (abre o Bordo em Arquivos): também com Enter/Espaço
    segArq.setAttribute("role", "button");
    segArq.setAttribute("tabindex", "0");
    segArq.setAttribute("aria-label", tx("arquivosAbrirNoBordo", { n: nArq }));
    segArq.addEventListener("click", () => abrirBordoEm("arquivos"));
    segArq.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      ev.preventDefault();
      abrirBordoEm("arquivos");
    });
  }
  const layout = g?.layout && g.layout !== "1" ? g.layout : "2";
  const btnDividir = botaoPasse(LAYOUTS[layout].icone, tx("dividirLayoutGrupo"), null, { class: "btn-icone btn-icone-xs ps-acao ps-sec2" });
  ligarBotaoMenu(btnDividir, () => ({ itens: itensGrade(), titulo: tx("layoutGrupo") }));
  // destacar em nova janela (o grupo da aba, ou ela sozinha); na janela destacada, trazer de volta
  const btnJanela = MODO_JANELA
    ? botaoPasse("trazer", tx("trazerDeVoltaCtrlShiftD"), () => trazerDeVolta(MODO_JANELA.id))
    : botaoPasse("external", g ? tx("destacarGrupoCtrlShiftD") : tx("destacarAbaCtrlShiftD"), () => destacar(g ? { gid: g.id } : { tid: i.tid }), { class: "btn-icone btn-icone-xs ps-acao ps-sec2" });
  const btnMais = botaoPasse("more", tx("maisAcoesAba"), null);
  ligarBotaoMenu(btnMais, () => (estado.terminais.get(i.tid) ? { itens: itensMenuAba(estado.terminais.get(i.tid)), titulo: rotuloAba(t) } : null));
  const acoes = el("div", { class: "ps-acoes" },
    // sem GPU: o terminal caiu para o renderizador DOM (mais lento com muita saída); discreto, com a explicação no título
    // túnel: fila desta aba e selos dos canais — no canhoto, que nunca é cortado quando o painel estreita
    !shell && (pendentesDaAba(t) || canaisDaAba(t).length)
      ? el("span", { class: "ps-tunel" }, contadorTunel(t, "ps-tun-n"), ...canaisDaAba(t).map((c) => seloCanal(t, c))) : null,
    // o que esta aba tem para você ver sem abrir o Chat: pedidos na fila e a lista da última resposta
    typeof Compositor !== "undefined" ? Compositor.botaoDaFila(t) : null,
    window.Distribuir?.botaoDoTopo(t),
    semGpu ? el("span", { class: "ps-dom", title: tx("gpuIndisponivelDom"), "aria-label": tx("gpuIndisponivelDom") }, "DOM") : null,
    hub ? botaoPasse("code", tx("abrirProjetoVsCode"), () => abrirExterno("vscode", hub.pasta), { class: "btn-icone btn-icone-xs ps-acao ps-sec" }) : null,
    hub ? botaoPasse("folder", tx("abrirPastaExplorer"), () => abrirExterno("pasta", hub.pasta), { class: "btn-icone btn-icone-xs ps-acao ps-sec" }) : null,
    // modo Chat: a conversa como chat por cima do terminal, com a caixa de mensagem (sem precisar do atalho)
    podeChat ? (() => {
      const b = el("button", {
        class: "btn btn-sm ps-chat", type: "button", "aria-label": tx("cmpChat"), "aria-pressed": chatOn ? "true" : "false",
        title: chatOn ? `${tx("chatPaletaDesligar")} (Ctrl+Shift+M)` : tx("chatBotaoDica"),
      }, icone("text-search"), el("span", {}, tx("cmpChat")));
      b.addEventListener("click", () => { const tt = estado.terminais.get(i.tid); if (tt) { Compositor.montar(tt); Chat.alternar(tt); } });
      return b;
    })() : null,
    ler ? botaoPasse("eye", tx("lerConversa"), () => abrirLeitor(i.session_id, i.hub_id), { class: "btn-icone btn-icone-xs ps-acao ps-sec" }) : null,
    btnDividir,
    btnJanela,
    botaoPasse("sidebar", tx("painelArquivosCtrlShift"), () => alternarGaveta(), { class: "btn-icone btn-icone-xs ps-acao ps-painel", "aria-pressed": bordo.aberto ? "true" : "false" }),
    btnMais);
  const foco = p.contains(document.activeElement) ? document.activeElement : null;
  p.replaceChildren(el("div", { class: "ps-segs" }, ...segs), el("span", { class: "ps-perf", "aria-hidden": "true" }), acoes);
  if (foco) { // refeito com o foco dentro: ele continua no mesmo botão
    const c = ["ps-dist", "ps-fila", "ps-chat", "ps-arquivos", "ps-porta"].find((x) => foco.classList.contains(x));
    (c ? $(`.${c}`, p) : $$("button", p).find((b) => b.title === foco.title))?.focus({ preventScroll: true });
  }
  observadorPasse.unobserve(p); // observar de novo mede o que acabou de entrar
  observadorPasse.observe(p);
  if (conexao.fora) pintarOffline(p);
  if (tunel.hover && tunel.hover.dono !== "criado" && !tunel.hover.dono?.isConnected) esconderLinhasCanal();
}

// duração e "tempo desde a mudança" andam sozinhos: repinta o que está à vista a cada 30 s
setInterval(() => {
  if (document.visibilityState !== "visible") return;
  for (const t of terminaisVisiveis()) pintarPasse(t);
  renderPartidas();
}, 30000);

// =========================================================================
// Bordo: o painel à direita do terminal (Ctrl+Shift+E), da aba ativa ou do painel em foco da grade.
//   Seções por urgência: Agora, Tripulação, Recap, Arquivos, Anexos, Contexto e custo, Túnel (as vazias
//   de Tripulação, Anexos e Túnel somem). Uma chamada (GET /api/terminais/{tid}/bordo) por ciclo e só com
//   o painel aberto: ela também alimenta o cartão da aba, no lugar de /arquivos e /subagentes. Cada seção
//   tem a sua assinatura (o Agora não repinta os Arquivos). A vista Túnel mora no mesmo contêiner: abrir
//   e fechar mudam a largura do terminal uma vez (um fit, um resize do PTY); trocar de vista não muda nada;
//   abaixo de 1100 px de área o Bordo vira sobreposição e não mexe no terminal.
//   Âmbar só na célula do Agora quando a aba está em AGUARDA ou ERRO (a do cabeçalho fica apagada).
// =========================================================================
const BORDO_LARG = { min: 280, max: 440, padrao: 320 };
const BORDO_SOBREPOR_ABAIXO = 900; // com o Bordo ao lado ainda sobram ~580 px (umas 70 colunas) de terminal
const BORDO_CICLO_MS = 4000;
const BORDO_SECOES = ["agora", "openbot", "grupo", "tripulacao", "recap", "provas", "arquivos", "git", "anexos", "contexto", "tunel"];
// estado por janela: a destacada guarda o seu (o localStorage é o mesmo da principal)
const chaveBordo = (k) => (MODO_JANELA ? `${k}:janela` : k);
const fmtHoraCurta = formatadorIntl((l) => new Intl.DateTimeFormat(l, { hour: "2-digit", minute: "2-digit" }));
const limitarLargura = (w) => Math.min(BORDO_LARG.max, Math.max(BORDO_LARG.min, Math.round(Number(w) || BORDO_LARG.padrao)));

function bordoInicial() {
  const salvo = armazenamento.ler(chaveBordo("co-bordo"));
  // migração das duas gavetas (arquivos e túnel): quem as deixava abertas encontra o Bordo aberto
  const tunelAntigo = armazenamento.ler("co-gaveta-tunel") === "1";
  const aberto = salvo === "1" || (salvo == null && !MODO_JANELA && (armazenamento.ler("co-gaveta-arquivos") === "1" || tunelAntigo));
  const vistaSalva = armazenamento.ler(chaveBordo("co-bordo-vista"));
  let recolhidas = [];
  try { recolhidas = JSON.parse(armazenamento.ler(chaveBordo("co-bordo-recolhidas")) || "[]"); } catch { recolhidas = []; }
  return {
    aberto,
    vista: vistaSalva === "tunel" || (salvo == null && tunelAntigo) ? "tunel" : vistaSalva === "torre" ? "torre" : "bordo",
    largura: limitarLargura(armazenamento.ler(chaveBordo("co-bordo-largura")) || BORDO_LARG.padrao),
    recolhidas: new Set(Array.isArray(recolhidas) ? recolhidas.filter((x) => BORDO_SECOES.includes(x)) : []),
    filtroArq: armazenamento.ler(chaveBordo("co-bordo-arquivos")) === "turno" ? "turno" : "conversa",
    histAberto: false,
    sigs: {},
    sigCab: "",
    sobreposto: false,
  };
}
const bordo = bordoInicial();
// o resto do app pergunta pela "gaveta" de arquivos (cartão, cadência do contexto, idioma): é o Bordo na vista Bordo
const gaveta = {
  get aberta() { return bordo.aberto && bordo.vista === "bordo"; },
  get sig() { return bordo.sigCab; },
  set sig(_v) { bordo.sigs = {}; bordo.sigCab = ""; },
};

function aplicarLarguraBordo() {
  $("#bordo").style.setProperty("--bordo-w", `${bordo.largura}px`);
  $("#bordo-alca").setAttribute("aria-valuenow", String(bordo.largura));
}
function definirLarguraBordo(w, gravar = true) {
  bordo.largura = limitarLargura(w);
  aplicarLarguraBordo();
  if (gravar) armazenamento.gravar(chaveBordo("co-bordo-largura"), String(bordo.largura));
}

const VISTAS_DO_PAINEL = { bordo: "#bordo-vista", torre: "#torre-vista", tunel: "#gaveta-tunel" };
function mostrarVistaDoPainel() {
  for (const [v, sel] of Object.entries(VISTAS_DO_PAINEL)) $(sel).hidden = v !== bordo.vista;
  $("#bo-cab").hidden = bordo.vista === "tunel"; // o Túnel é de um canal, não de uma conversa: tem o cabeçalho dele
  for (const b of $$("#bo-abas .bo-aba")) {
    const ativa = b.dataset.vista === bordo.vista;
    b.setAttribute("aria-selected", ativa ? "true" : "false");
    b.tabIndex = ativa ? 0 : -1;
  }
}
/** Abas do painel (Bordo, Torre, Túnel). O Túnel precisa escolher o canal da conversa antes de aparecer. */
function irParaVista(vista) {
  if (vista === "tunel") abrirGavetaTunel(null, { focar: false });
  else mostrarBordo(vista);
}
/** O número na aba Torre: o que espera você nesta conversa. Com ela aberta some: os cartões já dizem. */
function pintarSeloDaTorre() {
  const n = bordo.aberto && bordo.vista !== "torre" ? window.TorrePainel?.contar(estado.terminais.get(estado.abaAtiva)) || 0 : 0;
  const selo = $("#bo-aba-torre-n");
  if (selo.hidden === !n && selo.textContent === String(n || "")) return;
  selo.hidden = !n;
  selo.textContent = String(n || "");
  selo.title = n ? txp("tpEsperandoN", n) : "";
}

/** Abre o contêiner na vista pedida ("bordo" | "torre" | "tunel"). Trocar de vista com ele aberto não muda a largura. */
function mostrarBordo(vista = "bordo") {
  const abriu = $("#bordo").hidden;
  bordo.vista = vista;
  bordo.aberto = true;
  armazenamento.gravar(chaveBordo("co-bordo"), "1");
  armazenamento.gravar(chaveBordo("co-bordo-vista"), vista);
  if (vista !== "tunel") tunel.gaveta.aberta = false;
  mostrarVistaDoPainel();
  $("#bordo").hidden = false;
  if (abriu) ajustarJa();
  if (abriu) chegar($(VISTAS_DO_PAINEL[vista]), { x: 16 }); // só o conteúdo: a largura do terminal muda uma vez
  bordo.sigs = {};
  bordo.sigCab = "";
  for (const t of estado.terminais.values()) pintarPasse(t); // botão do Bordo no canhoto (aria-pressed)
  sincronizarBotaoBordo();
  renderBordo();
  const t = estado.terminais.get(estado.abaAtiva);
  if (vista === "bordo" && t) carregarBordo(t, { forcar: true });
}

function fecharBordo({ focarTerminal = true } = {}) {
  if (!bordo.aberto) return;
  bordo.aberto = false;
  tunel.gaveta.aberta = false;
  armazenamento.gravar(chaveBordo("co-bordo"), "0");
  $("#bordo").hidden = true;
  ajustarJa();
  for (const t of estado.terminais.values()) pintarPasse(t);
  sincronizarBotaoBordo();
  const t = estado.terminais.get(estado.abaAtiva);
  if (focarTerminal && t) requestAnimationFrame(() => t.term.focus());
}

/** Ctrl+Shift+E: mostra/oculta o painel, na vista em que ele estava (as abas dele trocam de vista). */
function alternarGaveta(abrir = !bordo.aberto) {
  if (abrir) irParaVista(bordo.vista);
  else fecharBordo();
  sincronizarBotaoBordo();
}

/** Botão "Bordo" da barra de abas: mostra o estado (aberto/fechado) e some sem aba de terminal ativa. */
function sincronizarBotaoBordo() {
  const b = $("#btn-bordo");
  if (!b) return;
  b.setAttribute("aria-pressed", bordo.aberto ? "true" : "false");
  b.hidden = !estado.terminais.get(estado.abaAtiva);
}
$("#btn-bordo")?.addEventListener("click", () => alternarGaveta());
$("#bo-abas").addEventListener("click", (ev) => { const b = ev.target.closest(".bo-aba"); if (b) irParaVista(b.dataset.vista); });
$("#bo-abas").addEventListener("keydown", (ev) => {
  const abas = $$("#bo-abas .bo-aba"), i = abas.indexOf(document.activeElement);
  const j = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: abas.length - 1 }[ev.key];
  if (i < 0 || j === undefined) return;
  ev.preventDefault();
  const alvo = abas[(j + abas.length) % abas.length];
  irParaVista(alvo.dataset.vista);
  alvo.focus();
});

/** Abre o Bordo rolado até uma seção (paleta, valor ARQUIVOS do cartão). Ação do usuário: o foco vai junto. */
function abrirBordoEm(nome) {
  // a seção pode estar oculta até o GET /bordo voltar (primeira abertura, anexos): fica pendente
  bordo.irPara = { nome, em: Date.now() };
  if (!gaveta.aberta) mostrarBordo("bordo");
  else carregarBordo(estado.terminais.get(estado.abaAtiva), { forcar: true }); // resposta nova decide "vazia" já
  if (bordo.recolhidas.has(nome)) alternarSecaoBordo(nome);
  requestAnimationFrame(() => irParaSecaoPendente());
}

/** Rola e foca a seção pedida por abrirBordoEm quando ela fica visível; sem conteúdo depois da resposta, avisa. */
function irParaSecaoPendente() {
  const alvo = bordo.irPara;
  if (!alvo || !gaveta.aberta) return;
  const sec = $(`#bo-sec-${alvo.nome}`);
  if (sec && !sec.hidden) {
    bordo.irPara = null;
    sec.scrollIntoView({ block: "start", behavior: "auto" });
    $(".bo-sec-btn", sec)?.focus();
    return;
  }
  const t = estado.terminais.get(estado.abaAtiva);
  const b = t?.bordo;
  const respondeu = !t || (b && b.em >= alvo.em && b.sid === t.info.session_id && b.r && !b.r.lendo);
  if (!respondeu) return; // ainda esperando o GET /bordo (ou "Lendo a conversa…")
  bordo.irPara = null;
  toast(alvo.nome === "anexos" ? tx("bordoNenhumAnexo") : tx("bordoSecaoVazia"), "info");
}

function alternarSecaoBordo(nome) {
  if (bordo.recolhidas.has(nome)) bordo.recolhidas.delete(nome);
  else bordo.recolhidas.add(nome);
  armazenamento.gravar(chaveBordo("co-bordo-recolhidas"), JSON.stringify([...bordo.recolhidas]));
  const sec = $(`#bo-sec-${nome}`);
  if (!sec) return;
  const recolhida = bordo.recolhidas.has(nome);
  $(".bo-sec-btn", sec).setAttribute("aria-expanded", recolhida ? "false" : "true");
  $(".bo-sec-corpo", sec).hidden = recolhida;
}

/** GET /bordo da aba (só com o painel aberto na vista Bordo); a cada BORDO_CICLO_MS ou na mudança de estado. */
async function carregarBordo(t, { forcar = false } = {}) {
  if (!t || !gaveta.aberta || conexao.fora) return;
  if (t.bordoVoo) { // a resposta em voo pode ter saído antes do que motivou o pedido (um anexo novo): repete no fim
    if (forcar) t.bordoDeNovo = true;
    return;
  }
  const i = t.info;
  const b = t.bordo;
  const fresco = b && b.sid === i.session_id && b.desde === i.estado_desde && Date.now() - b.em < (b.r?.lendo ? 1000 : BORDO_CICLO_MS - 500); // folga: o relógio do ciclo não pode pular uma volta
  if (!forcar && fresco) return;
  t.bordoVoo = true;
  let r = null;
  try {
    r = await api("GET", `/api/terminais/${encodeURIComponent(i.tid)}/bordo`);
  } catch {
    r = null; // fica o último conteúdo (com "desatualizado" se o servidor caiu)
  } finally {
    t.bordoVoo = false;
  }
  if (estado.terminais.get(i.tid) !== t) return;
  if (t.bordoDeNovo) {
    t.bordoDeNovo = false;
    queueMicrotask(() => carregarBordo(t, { forcar: true }));
  }
  const mesmaConversa = b && b.sid === i.session_id;
  t.bordo = { r: r || (mesmaConversa ? b.r : null), em: Date.now(), sid: i.session_id, desde: i.estado_desde };
  if (r?.card) { // o cartão lê daqui enquanto o Bordo está aberto (uma requisição por ciclo)
    t.ctx = r.card;
    t.ctxEm = Date.now();
    t.ctxSid = i.session_id;
    t.ctxDesde = i.estado_desde;
    pintarPasse(t);
  } else if (r && !r.lendo && i.session_id && i.modo !== "shell") {
    carregarArquivosAba(t); // o /bordo não achou a conversa: o cartão não pode ficar sem dados com o painel aberto
  }
  if (estado.abaAtiva === i.tid) renderBordo();
  if (r?.lendo) setTimeout(() => { if (estado.abaAtiva === i.tid) carregarBordo(t, { forcar: true }); }, 1000);
}

function montarSecoesBordo(corpo) {
  corpo.append(el("p", { class: "bo-nota", id: "bo-nota", hidden: true }));
  for (const nome of BORDO_SECOES) {
    const id = `bo-sec-${nome}`;
    const recolhida = bordo.recolhidas.has(nome);
    corpo.append(el("section", { class: "bo-sec", id, "data-sec": nome, hidden: true, "aria-labelledby": `${id}-t` },
      el("div", { class: "bo-sec-cab" },
        el("h3", { class: "bo-sec-h" },
          el("button", { class: "bo-sec-btn", id: `${id}-t`, type: "button", "aria-expanded": recolhida ? "false" : "true", "aria-controls": `${id}-c`, onclick: () => alternarSecaoBordo(nome) },
            icone("chevron", "ic bo-sec-seta"), el("span", { class: "bo-sec-titulo" }), el("span", { class: "bo-sec-sub" }))),
        el("span", { class: "bo-sec-extra" }),
        el("span", { class: "bo-sec-n" })),
      el("div", { class: "bo-sec-corpo", id: `${id}-c`, hidden: recolhida })));
  }
  corpo.append(el("p", { class: "bo-dica", id: "bo-dica", hidden: true }));
}

function pintarSecaoBordo(nome, res) {
  const sec = $(`#bo-sec-${nome}`);
  const oculta = !res || res.vazia;
  sec.hidden = oculta;
  if (oculta) { bordo.sigs[nome] = null; return; }
  const sig = JSON.stringify([idiomaAtual(), res.sig]);
  if (bordo.sigs[nome] === sig) return;
  bordo.sigs[nome] = sig;
  $(".bo-sec-titulo", sec).textContent = res.titulo;
  $(".bo-sec-sub", sec).textContent = res.sub || "";
  $(".bo-sec-n", sec).textContent = res.contador || "";
  $(".bo-sec-extra", sec).replaceChildren(...(res.extra ? [res.extra] : []));
  const corpo = $(".bo-sec-corpo", sec);
  const foco = corpo.contains(document.activeElement) ? document.activeElement : null; // o campo é o mesmo nó: não perde o foco
  corpo.replaceChildren(...res.nos.filter(Boolean));
  if (foco && corpo.contains(foco)) foco.focus({ preventScroll: true });
}

const vazioBordo = (msg) => el("p", { class: "bo-vazio" }, msg);
const fmtK = (n) => (n >= 1000 ? `${fmtInteiro.format(Math.round(n / 1000))}k` : fmtInteiro.format(n || 0));
const horaDe = (iso) => (iso ? fmtHoraCurta.format(new Date(iso)) : "");
const cortarTexto = (s, max) => { const x = String(s || "").replace(/\s+/g, " ").trim(); return x.length > max ? `${x.slice(0, max - 1).trimEnd()}…` : x; };
const conversaLegivel = (t) => !!t && t.info.modo !== "shell" && !!capsDaAba(t).ler_conversa;
function focarTerminalDe(t) {
  if (!t) return;
  if (estado.abaAtiva !== t.info.tid) ativarAba(t.info.tid);
  else requestAnimationFrame(() => t.term.focus());
}

// ---- seções -----------------------------------------------------------------------------------
function secaoAgora({ t, r }) {
  if (!t || t.info.modo === "shell") return null;
  const k = codigoPartida(t);
  const rot = rotuloEstado(t, k);
  const a = r?.agora || {};
  const det = ehN1(k) ? (detalheDe(t.info) || rot) : "";
  const nos = [el("div", { class: "bo-estado" }, celulaCodigo(k, { attrs: { role: "img", "aria-label": rot } }),
    // "ATIVO trabalhando" e "LIVRE livre" dizem o mesmo duas vezes: a frase só entra quando acrescenta algo
    (k === "ativo" || k === "livre") && rot === tx(ESTADOS[k].rotulo) ? null : el("span", { class: "bo-estado-rot" }, rot))];
  if (ehN1(k)) {
    // o único âmbar do Bordo: a mesma célula do estado, com o pedido inteiro ao lado
    nos.push(el("div", { class: "bo-pedido" },
      el("p", { class: "bo-pedido-txt" }, det),
      el("div", { class: "bo-pedido-acoes" },
        el("button", { class: "btn btn-sm", type: "button", onclick: () => focarTerminalDe(t) }, icone("terminal"), tx("bordoIrTerminal")),
        k === "erro" ? el("button", { class: "btn btn-sm", type: "button", title: tx("dispensarErroDica"), onclick: () => dispensarErro(t) }, tx("dispensar")) : null)));
  } else if ((k === "ativo" || k === "subag") && a.ultima_acao) {
    nos.push(el("p", { class: "bo-linha", title: tx("bordoUltimaAcaoDica") },
      el("span", { class: "bo-rot" }, tx("bordoUltimaAcao")), el("span", { class: "bo-mono" }, a.ultima_acao.resumo),
      a.ultima_acao.ts ? el("time", { class: "bo-hora", datetime: a.ultima_acao.ts }, horaDe(a.ultima_acao.ts)) : null));
  } else if ((k === "pronto" || k === "livre") && a.ultima_resposta) {
    nos.push(el("p", { class: "bo-resposta" }, resumoResposta(a.ultima_resposta, 280)));
  }
  if (a.ultimo_prompt) nos.push(el("p", { class: "bo-voce", title: a.ultimo_prompt }, el("span", { class: "bo-rot" }, pedidoDe(a.ultimo_prompt).rot), ` “${pedidoDe(a.ultimo_prompt).texto}”`));
  const tempo = tempoCurto(desdeDaAba(t));
  return { titulo: tx("bordoAgora"), contador: tempo, nos, sig: [k, rot, det, a, tempo] };
}

/** Visão do grupo: uma linha com o estado de cada aba do grupo (as formas da tabela ESTADOS, em tinta: o
 *  âmbar do Bordo é só o do Agora). Vem do estado que o push já mantém; nenhuma requisição. Clique leva à aba. */
function secaoGrupo({ t }) {
  if (!t) return null;
  const g = grupoDaAba(t.info.tid);
  const membros = g ? membrosVivos(g).map((m) => estado.terminais.get(m.tid)).filter(Boolean) : [];
  if (membros.length < 2) return { vazia: true };
  const dados = membros.map((x) => { const k = codigoPartida(x); return { x, k, rot: rotuloEstado(x, k), titulo: tituloPartida(x) }; });
  const nos = [el("ul", { class: "bo-grupo", "aria-label": tx("bordoGrupoAbas", { nome: g.nome || "" }) }, ...dados.map(({ x, k, rot, titulo }) => {
    const atual = x === t;
    return el("li", {}, el("button", {
      class: "bo-gm", type: "button", "aria-current": atual ? "true" : undefined,
      title: `${titulo}\n${rot}${atual ? "" : `\n${tx("bordoIrParaAba", { titulo })}`}`,
      onclick: () => focarTerminalDe(x),
    }, glifoEstado(k, rot), el("span", { class: "bo-gm-t" }, titulo)));
  }))];
  return {
    titulo: tx("bordoGrupo"), sub: g.nome || "", contador: String(membros.length), nos,
    sig: [g.id, g.nome, t.info.tid, dados.map((d) => [d.x.info.tid, d.k, d.rot, d.titulo])],
  };
}

function linhaSubagente(t, s, { ativo }) {
  const r = resolverSubagente(t.info.hub_id, s);
  const dur = ativo ? duracaoCurta(s.desde) : duracaoSubagente(s);
  const dica = [rotuloSubagente(r), s.descricao, r.pasta, ativo ? tx("subRodando") : dur ? tx("subDuracao", { dur }) : null].filter(Boolean).join("\n");
  return el("li", { class: "bo-trip" + (ativo ? " ativo" : ""), title: dica },
    chipSubagente(t, s, { pulsar: ativo && !!t.subPulsar?.has(chaveSubagente(s)) }),
    el("span", { class: "bo-trip-desc" }, s.descricao || ""),
    el("span", { class: "bo-tempo" }, dur || (s.desde ? horaDe(s.desde) : "")));
}

function secaoTripulacao({ t, r }) {
  if (!t || t.info.modo === "shell") return null;
  const ativos = subagentesDaAba(t);
  const sp = t.info.segundo_plano || null;
  const shells = (sp?.itens || []).filter((x) => x && x.type !== "subagent");
  const hist = (r?.tripulacao || []).filter((s) => !s.ativo);
  const nShells = sp?.shells || shells.length;
  if (!ativos.length && !nShells && !hist.length) return { vazia: true };
  const nos = [];
  if (ativos.length) nos.push(el("ul", { class: "bo-lista" }, ...ativos.map((s) => linhaSubagente(t, s, { ativo: true }))));
  if (nShells) {
    const itens = shells.length ? shells : [{ description: tx("comandoAoFundo") }]; // sabe-se que há um, não qual
    nos.push(el("ul", { class: "bo-lista" }, ...itens.map((x) => el("li", { class: "bo-trip bo-plano", title: textoSegundoPlano(t) },
      el("span", { class: "bo-plano-ic", "aria-hidden": "true" }, "⧉"),
      el("span", { class: "bo-trip-desc bo-mono" }, x.command || x.description || x.type || ""),
      el("span", { class: "bo-tempo" }, tx("bordoSegundoPlano"))))));
  }
  if (hist.length) {
    const det = el("details", { class: "bo-hist", open: bordo.histAberto || undefined },
      el("summary", {}, txp("bordoHistoricoN", hist.length)),
      el("ul", { class: "bo-lista" }, ...hist.map((s) => linhaSubagente(t, s, { ativo: false }))));
    det.addEventListener("toggle", () => { bordo.histAberto = det.open; });
    nos.push(det);
  }
  return {
    titulo: tx("bordoTripulacao"), contador: String(ativos.length + nShells), nos,
    sig: [sigSubagentes(t), ativos.map((s) => [s.desde, s.descricao, duracaoCurta(s.desde)]), shells, nShells, hist.map((s) => [s.id, s.fim, s.cor]), bordo.histAberto],
  };
}

function secaoRecap({ t, r }) {
  if (!conversaLegivel(t)) return null;
  const rc = r?.recap || null;
  const nos = [];
  if (rc?.nativo?.texto) {
    nos.push(el("div", { class: "bo-camada" },
      el("p", { class: "bo-origem" }, tx("bordoRecapNativo", { hora: horaDe(rc.nativo.ts) })),
      el("p", { class: "bo-camada-txt" }, rc.nativo.texto)));
  }
  if (rc?.compactacao?.texto) {
    nos.push(el("details", { class: "bo-camada bo-compact" },
      el("summary", { class: "bo-origem" }, tx("bordoResumoCompactacao", { hora: horaDe(rc.compactacao.ts) })),
      el("p", { class: "bo-camada-txt" }, rc.compactacao.texto)));
  }
  if (rc?.turnos?.length) {
    nos.push(el("ol", { class: "bo-fio" }, ...rc.turnos.map((x) => {
      const pedido = x.compactacao ? tx("bordoTurnoCompactacao") : cortarTexto(x.prompt, 60);
      const resp = x.resposta ? resumoResposta(x.resposta, 90) : "…";
      const meta = [x.arquivos ? txp("bordoNArquivos", x.arquivos) : null, x.comandos ? txp("bordoNComandos", x.comandos) : null, x.interrompido ? tx("bordoInterrompido") : null].filter(Boolean).join(" · ");
      return el("li", { class: "bo-fio-l", title: [x.prompt, x.resposta].filter(Boolean).join("\n→ ") },
        el("span", { class: "bo-fio-n" }, String(x.n)),
        el("span", { class: "bo-fio-txt" }, el("span", { class: "bo-fio-p" }, pedido), el("span", { class: "bo-fio-seta", "aria-hidden": "true" }, " → "), resp),
        meta ? el("span", { class: "bo-fio-meta" }, meta) : null);
    })));
    if (rc.total_turnos > rc.turnos.length && t.info.session_id) {
      nos.push(el("button", { class: "btn btn-sm bo-ver-todos", type: "button", onclick: () => abrirLeitor(t.info.session_id, t.info.hub_id) }, icone("eye"), tx("bordoVerConversa")));
    }
  } else {
    nos.push(vazioBordo(r?.lendo || (!r && t.bordoVoo) ? tx("lendoConversa") : tx("bordoNadaAinda")));
  }
  return { titulo: tx("bordoRecap"), sub: tx("bordoUltimosTurnos"), contador: rc?.total_turnos ? String(rc.total_turnos) : "", nos, sig: [rc, r?.lendo, !r] };
}

// diff de um arquivo do Bordo (clique na linha): a mesma rota segura do "Conferir com o git", com o caminho
// absoluto (o servidor só aceita arquivos que o agente desta aba editou). Só no clique; nunca no ciclo.
function diffsArquivosDaAba(t) {
  const sid = t.info.session_id || null;
  if (!t.arqDiffs || t.arqDiffs.sid !== sid) t.arqDiffs = { sid, mapa: new Map(), ver: 0 };
  return t.arqDiffs;
}

async function alternarDiffArquivo(t, x) {
  const dif = diffsArquivosDaAba(t);
  const tid = t.info.tid;
  const secao = () => $("#bo-sec-arquivos");
  const focoNaSecao = !!secao()?.contains(document.activeElement); // antes da espera: o usuário pode ter ido ao terminal
  let atual = dif.mapa.get(x.caminho);
  if (atual && (atual.edicoes !== x.edicoes || (!atual.voo && atual.d?.ok === false && !["fora_do_repo", "nao_repo", "sem_git", "diretorio"].includes(atual.d.motivo)))) {
    dif.mapa.delete(x.caminho); // nova edição desde o diff, ou falha passageira: o clique busca de novo
    atual = null;
  }
  if (atual?.voo) return;
  if (atual) {
    atual.aberto = !atual.aberto;
  } else {
    const st = { voo: true, aberto: true, edicoes: x.edicoes };
    dif.mapa.set(x.caminho, st);
    dif.ver++;
    renderBordo();
    let d;
    try {
      d = await api("GET", `/api/terminais/${encodeURIComponent(t.info.tid)}/git/diff?arquivo=${encodeURIComponent(x.caminho)}`);
    } catch (e) {
      d = { ok: false, motivo: e.desconectado ? "desconectado" : e.status === 403 ? "so_tocados" : "falha", detalhe: e.message || null };
    }
    if (diffsArquivosDaAba(t) !== dif || dif.mapa.get(x.caminho) !== st) return; // outra conversa ou outro clique
    st.voo = false;
    st.d = d;
  }
  dif.ver++;
  renderBordo();
  // a seção foi redesenhada: devolve o foco à mesma linha (pelo caminho, não pela posição), mas só se ele
  // estava ali, a aba ainda é a mesma e o usuário não foi para outro lugar (terminal, outra aba) durante a espera
  requestAnimationFrame(() => {
    if (!focoNaSecao || estado.abaAtiva !== tid) return;
    const ativo = document.activeElement;
    if (ativo && ativo !== document.body && !secao()?.contains(ativo)) return;
    [...document.querySelectorAll("#bo-sec-arquivos .ga-arq")].find((b) => b.dataset.caminho === x.caminho)?.focus();
  });
}

function linhasArquivo(x) {
  const mais = x.adicionadas || 0;
  const menos = x.removidas || 0;
  if (!mais && !menos) return null;
  const pre = x.linhas_aprox ? "~" : "";
  return el("span", { class: "ga-linhas" }, el("span", { class: "ga-mais" }, `${pre}+${fmtInteiro.format(mais)}`), " ", `−${fmtInteiro.format(menos)}`);
}

/** Outras abas abertas (mesmo Projeto) que também editaram o arquivo; título da aba como o painel mostra. */
function outrasAbasDoArquivo(x) {
  return (x.outras || []).map((o) => {
    const ot = estado.terminais.get(o.tid);
    return { tid: o.tid, t: ot || null, titulo: (ot && tituloPartida(ot)) || o.titulo || o.tid };
  });
}

function gruposArquivos(t, lista) {
  // agrupados por pasta; a pasta com a edição mais recente primeiro (a lista já vem do mais recente)
  const grupos = new Map();
  for (const x of lista) {
    const chave = x.pasta || "";
    if (!grupos.has(chave)) grupos.set(chave, []);
    grupos.get(chave).push(x);
  }
  const dif = diffsArquivosDaAba(t);
  return [...grupos].map(([pasta, itens]) => el("section", { class: "ga-grupo" },
    el("h4", { class: "ga-pasta", title: pasta || tx("raizProjeto") }, icone("folder"), el("span", { class: "ga-pasta-nome" }, pasta ? pastaCurta(pasta) : tx("raizProjeto")), el("span", { class: "contador" }, String(itens.length))),
    el("ul", { class: "ga-lista" }, ...itens.map((x) => {
      const hora = horaDe(x.ultimo_em);
      let st = dif.mapa.get(x.caminho);
      if (st && !st.voo && st.edicoes !== x.edicoes) { dif.mapa.delete(x.caminho); st = null; } // diff velho: fecha
      const aberto = !!st?.aberto;
      const outras = outrasAbasDoArquivo(x);
      const linhas = linhasArquivo(x);
      const dica = `${x.caminho}\n${txp("edicoes", x.edicoes)} (${x.ferramentas.join(", ")})${x.ultimo_em ? tx("ultimaAs", { hora }) : ""}`
        + (linhas ? `\n${tx("bordoLinhasDica", { mais: x.adicionadas || 0, menos: x.removidas || 0 })}${x.linhas_aprox ? ` ${tx("bordoLinhasAprox")}` : ""}` : "")
        + (outras.length ? `\n${tx("bordoTambemEmDica", { abas: outras.map((o) => o.titulo).join(", ") })}` : "")
        + tx("bordoCliqueDiff");
      const corpo = [];
      if (aberto) {
        if (st.voo) corpo.push(vazioBordo(tx("gitCarregandoDiff")));
        else if (!st.d?.ok) corpo.push(vazioBordo(st.d?.motivo === "fora_do_repo" ? tx("bordoDiffForaRepo") : st.d?.motivo === "so_tocados" ? tx("bordoDiffSoTocados") : motivoGit(st.d)));
        else if (!st.d.diff) corpo.push(vazioBordo(tx("bordoDiffVazio")));
        else {
          if (st.nosIdioma !== idiomaAtual()) { st.nos = linhasDiff(st.d.diff, st.d.cortado); st.nosIdioma = idiomaAtual(); }
          corpo.push(...st.nos);
        }
      }
      return el("li", { class: "ga-li" },
        el("div", { class: "ga-linha" },
          el("button", { class: "ga-arq", type: "button", title: dica, "data-caminho": x.caminho, "aria-expanded": aberto ? "true" : "false", onclick: () => alternarDiffArquivo(t, x) },
            el("span", { class: "ga-nome" }, x.nome),
            x.criado ? el("span", { class: "ga-novo", title: tx("primeiraOperacaoFoiWriteCriado") }, tx("novo")) : null,
            outras.length ? el("span", { class: "ga-outra-ic", "aria-hidden": "true" }) : null,
            el("span", { class: "ga-meta" }, linhas, el("span", { class: "ga-n" }, `${x.edicoes}×`), el("time", { datetime: x.ultimo_em || "" }, hora))),
          el("button", {
            class: "btn-icone btn-icone-xs ga-vscode", type: "button", "aria-label": tx("bordoAbrirVsCode", { nome: x.nome }),
            title: x.dentro_do_projeto ? tx("bordoAbrirVsCode", { nome: x.nome }) : tx("esteArquivoEstaForaPasta"), "aria-disabled": x.dentro_do_projeto ? undefined : "true",
            onclick: () => { if (x.dentro_do_projeto) abrirExterno("vscode_arquivo", x.caminho); else toast(tx("esteArquivoEstaForaPasta"), "info"); },
          }, icone("external"))),
        outras.length ? el("p", { class: "ga-outra" }, el("span", { class: "ga-outra-ic", "aria-hidden": "true" }), el("span", {}, tx("bordoTambemEm")),
          ...outras.map((o, j) => [j ? ", " : " ", o.t
            ? el("button", { class: "ga-outra-aba", type: "button", title: tx("bordoIrParaAba", { titulo: o.titulo }), onclick: () => focarTerminalDe(o.t) }, o.titulo)
            : el("span", {}, o.titulo)]).flat()) : null,
        ...corpo);
    }))));
}

function definirFiltroArquivos(f) {
  bordo.filtroArq = f;
  armazenamento.gravar(chaveBordo("co-bordo-arquivos"), f);
  renderBordo();
}

function secaoArquivos({ t, r }) {
  if (!conversaLegivel(t)) return null;
  const a = r?.arquivos || null;
  const itens = a?.itens || [];
  const noTurno = bordo.filtroArq === "turno";
  const lista = noTurno ? itens.filter((x) => a.turno > 0 && x.turno === a.turno) : itens;
  const dif = diffsArquivosDaAba(t);
  const sig = [bordo.filtroArq, a?.turno, itens.map((x) => [x.caminho, x.edicoes, x.ultimo_em, x.turno, x.criado, x.adicionadas, x.removidas, x.linhas_aprox,
    outrasAbasDoArquivo(x).map((o) => [o.tid, o.titulo, !!o.t])]), r?.lendo, !r, !r && !!t.bordoVoo, t.info.session_id, dif.ver];
  // mesmo resultado enquanto nada mudou: os nós do diff aberto ficam guardados no estado e não podem ser
  // anexados a uma árvore descartada (o renderBordo chama a seção a cada ciclo, e só repinta se a sig mudar)
  const chave = JSON.stringify([idiomaAtual(), sig]);
  if (dif.cache?.chave === chave) return dif.cache.res;
  const nos = [];
  if (!a) nos.push(vazioBordo(r?.lendo || (!r && t.bordoVoo) ? tx("lendoConversa") : tx("nenhumArquivoEditadoAindaNesta")));
  else if (!lista.length) nos.push(vazioBordo(noTurno && itens.length ? tx("bordoNenhumArquivoTurno") : tx("nenhumArquivoEditadoAindaNesta")));
  else nos.push(...gruposArquivos(t, lista));
  nos.push(el("p", { class: "bo-rodape" }, tx("bordoArquivosBash")));
  const botao = (f, rotulo) => el("button", { type: "button", "aria-pressed": bordo.filtroArq === f ? "true" : "false", onclick: () => definirFiltroArquivos(f) }, rotulo);
  const extra = el("span", { class: "bo-filtro", role: "group", "aria-label": tx("bordoFiltroArquivos") }, botao("turno", tx("bordoNesteTurno")), botao("conversa", tx("bordoNaConversa")));
  const res = { titulo: tx("bordoArquivos"), contador: a ? String(lista.length) : "", nos, extra, sig };
  dif.cache = { chave, res };
  return res;
}

// ---- Conferir com o git: só quando o usuário pede (botão ou paleta); nunca no ciclo do Bordo ----------
const GIT_MAX_LINHAS = 400; // linhas de diff desenhadas por arquivo (o servidor já corta em 256 KB)
const gitDaAba = (t) => (t?.git && t.git.sid === (t.info.session_id || null) ? t.git : null);

async function conferirGit(t) {
  if (!t || gitDaAba(t)?.voo) return;
  const ant = gitDaAba(t);
  const sid = t.info.session_id || null;
  t.git = { sid, voo: true, r: ant?.r || null, diffs: new Map(), ver: (ant?.ver || 0) + 1 };
  renderBordo();
  let r;
  try {
    r = await api("GET", `/api/terminais/${encodeURIComponent(t.info.tid)}/git`);
  } catch (e) {
    r = { ok: false, motivo: e.desconectado ? "desconectado" : "falha", detalhe: e.message || null };
  }
  if (estado.terminais.get(t.info.tid) !== t || (t.info.session_id || null) !== sid) return; // outra conversa: descarta
  t.git = { sid, voo: false, r, diffs: new Map(), ver: t.git.ver + 1, em: Date.now() };
  renderBordo();
}

async function alternarDiffGit(t, m, idx) {
  const g = gitDaAba(t);
  if (!g) return;
  const fica = ondeEstou();
  if (m.dir) return; // repositório aninhado ou submódulo: não há diff de arquivo
  let atual = g.diffs.get(m.caminho);
  if (atual && !atual.voo && atual.d?.ok === false && atual.d.motivo !== "diretorio") {
    g.diffs.delete(m.caminho); // falhou (desconexão, tempo): o clique tenta de novo em vez de reabrir o erro
    atual = null;
  }
  if (atual && !atual.voo) {
    atual.aberto = !atual.aberto;
  } else if (!atual) {
    g.diffs.set(m.caminho, { voo: true, aberto: true });
    g.ver++;
    renderBordo();
    let d;
    try {
      d = await api("GET", `/api/terminais/${encodeURIComponent(t.info.tid)}/git/diff?caminho=${encodeURIComponent(m.caminho)}`);
    } catch (e) {
      d = { ok: false, motivo: e.desconectado ? "desconectado" : "falha", detalhe: e.message || null };
    }
    if (gitDaAba(t) !== g) return;
    g.diffs.set(m.caminho, { voo: false, aberto: true, d });
  } else {
    return; // diff ainda em voo
  }
  g.ver++;
  renderBordo();
  requestAnimationFrame(() => { if (fica()) $(`#bo-sec-git .bo-git-arq[data-i="${idx}"]`)?.focus(); }); // a seção foi redesenhada
}

function motivoGit(r) {
  const chave = { sem_git: "gitSemGit", git_antigo: "gitAntigo", filtro: "gitFiltro", nao_repo: "gitNaoRepo", sem_pasta: "gitSemPasta", tempo: "gitTempo", desconectado: "gitDesconectado", diretorio: "gitDiretorio" }[r?.motivo];
  return chave ? tx(chave, { versao: r?.detalhe || "?" }) : tx("gitFalha", { detalhe: r?.detalhe || "?" });
}

// cabeçalho ("m") só antes do primeiro @@ de cada bloco "diff --git": depois dele, uma linha de conteúdo
// "-- comentário SQL" sai no diff como "--- comentário SQL" e é remoção, não cabeçalho
function classesDiff(linhas) {
  let cab = true;
  return linhas.map((l) => {
    if (l.startsWith("diff ")) { cab = true; return "m"; }
    if (l.startsWith("@@")) { cab = false; return "h"; }
    if (cab) return "m";
    return l[0] === "+" ? "a" : l[0] === "-" ? "r" : "";
  });
}

function linhasDiff(texto, cortadoServidor) {
  const linhas = String(texto || "").replace(/\r\n?/g, "\n").replace(/\n$/, "").split("\n"); // CRLF do Windows
  const mostrar = linhas.slice(0, GIT_MAX_LINHAS);
  const pre = el("pre", { class: "bo-diff", tabindex: "0", "aria-label": tx("gitDiffRotulo") },
    ...classesDiff(mostrar).map((c, i) =>
      el("span", { class: c ? `bo-dl bo-dl-${c}` : "bo-dl" }, `${mostrar[i]}\n`))); // texto puro: o diff nunca vira HTML
  const notas = [];
  if (linhas.length > GIT_MAX_LINHAS) notas.push(tx("gitDiffMaisLinhas", { n: fmtInteiro.format(linhas.length - GIT_MAX_LINHAS) }));
  if (cortadoServidor) notas.push(tx("gitDiffCortado"));
  return [pre, notas.length ? el("p", { class: "bo-rodape bo-git-nota" }, notas.join(" ")) : null];
}

function linhaMudancaGit(t, g, m, idx) {
  const st = g.diffs.get(m.caminho);
  const aberto = !m.dir && !!st?.aberto;
  const caminho = m.caminho.replace(/\/+$/, ""); // repositório aninhado vem como "sub/"
  const corte = caminho.lastIndexOf("/");
  const pasta = corte < 0 ? "" : caminho.slice(0, corte);
  const nome = corte < 0 ? caminho : caminho.slice(corte + 1);
  const cod = m.status === "??" ? tx("gitNovo") : m.status;
  const dicaCod = { M: tx("gitStModificado"), T: tx("gitStModificado"), A: tx("gitStAdicionado"), D: tx("gitStApagado"), U: tx("gitStConflito") }[m.status]
    || (m.status === "??" ? tx("gitStNaoRastreado") : m.status);
  const nums = m.binario ? tx("gitBinario") : m.adicionadas != null ? `+${m.adicionadas} −${m.removidas}` : "";
  const quando = m.quando === "turno" ? tx("bordoNesteTurno") : m.quando === "antes" ? tx("gitAntesDaConversa") : "";
  const corpo = [];
  if (aberto) {
    if (st.voo) corpo.push(vazioBordo(tx("gitCarregandoDiff")));
    else if (!st.d?.ok) corpo.push(vazioBordo(motivoGit(st.d)));
    else if (!st.d.diff) corpo.push(vazioBordo(tx("gitDiffVazio")));
    else {
      // nós do diff guardados no estado: o split e os spans não se refazem a cada redesenho da seção
      if (st.nosIdioma !== idiomaAtual()) { st.nos = linhasDiff(st.d.diff, st.d.cortado); st.nosIdioma = idiomaAtual(); }
      corpo.push(...st.nos);
    }
  }
  const dica = `${m.caminho}\n${dicaCod}${m.staged ? ` · ${tx("gitStaged")}` : ""}${quando ? ` · ${quando}` : ""}\n${tx(m.dir ? "gitDiretorio" : "gitCliqueDiff")}`;
  return el("li", { class: "bo-git-li" },
    el(m.dir ? "div" : "button", m.dir ? { class: "bo-git-arq bo-git-dir", title: dica } : {
      class: "bo-git-arq", type: "button", "data-i": String(idx), "aria-expanded": aberto ? "true" : "false",
      title: dica, onclick: () => alternarDiffGit(t, m, idx),
    },
      el("span", { class: "bo-git-st" + (m.status === "??" || m.status === "A" ? " novo" : "") }, cod),
      el("span", { class: "bo-git-nome" }, nome, pasta ? el("span", { class: "bo-git-pasta" }, ` ${pastaCurta(pasta)}`) : null),
      quando ? el("span", { class: "bo-git-quando" }, quando) : null,
      el("span", { class: "bo-git-num" }, nums)),
    ...corpo);
}

function grupoGit(titulo, dica, n, itens) {
  if (!n) return null;
  return el("section", { class: "bo-git-grupo" },
    el("h4", { class: "bo-git-h", title: dica || undefined }, el("span", {}, titulo), el("span", { class: "contador" }, String(n))),
    el("ul", { class: "bo-lista" }, ...itens));
}

// renderBordo roda a cada 4 s: a seção só se remonta quando a assinatura muda (até 500 linhas e diffs abertos)
function secaoGit({ t }) {
  if (!t) return null;
  const g = gitDaAba(t);
  const chave = JSON.stringify([idiomaAtual(), g?.ver ?? 0, !!g?.voo, t.info.tid, t.info.session_id, t.info.modo]);
  if (g?.cache?.chave === chave) return g.cache.res;
  const res = montarSecaoGit(t, g);
  if (g) g.cache = { chave, res };
  return res;
}

function montarSecaoGit(t, g) {
  const r = g?.r || null;
  const botao = (rotulo) => el("button", { class: "btn btn-sm", type: "button", disabled: g?.voo || undefined, onclick: () => conferirGit(t) },
    icone(r ? "refresh" : "branch"), rotulo);
  const nos = [];
  if (!r) {
    nos.push(el("p", { class: "bo-vazio" }, g?.voo ? tx("gitConferindo") : tx("gitExplica")));
    if (!g?.voo) nos.push(el("div", { class: "bo-git-acoes" }, botao(tx("gitConferir"))));
  } else if (!r.ok) {
    nos.push(el("p", { class: "bo-vazio" }, motivoGit(r)));
    nos.push(el("div", { class: "bo-git-acoes" }, botao(g.voo ? tx("gitConferindo") : tx("gitConferirDeNovo"))));
  } else {
    // ramo e "conferido às" empilhados à esquerda; o botão à direita (a 280 px não cabe tudo numa linha)
    nos.push(el("div", { class: "bo-git-cab" },
      el("span", { class: "bo-git-id" },
        el("span", { class: "bo-git-ref bo-mono", title: r.raiz }, icone("branch"),
          el("span", {}, r.branch || (r.head ? tx("gitHeadDestacado", { sha: r.head }) : tx("gitSemCommits")))),
        el("span", { class: "bo-tempo" }, g.voo ? tx("gitConferindo") : tx("gitConferidoAs", { hora: horaDe(r.conferido_em) }))),
      botao(tx("gitConferirDeNovo"))));
    const mud = r.mudados || [];
    const doAgente = r.cruzado ? mud.filter((m) => m.tocado) : [];
    const porFora = r.cruzado ? mud.filter((m) => !m.tocado) : mud;
    let i = 0;
    const linhas = (lista) => lista.map((m) => linhaMudancaGit(t, g, m, i++));
    if (!mud.length) nos.push(el("p", { class: "bo-vazio" }, r.sem_commits ? tx("gitSemCommits") : tx("gitNadaMudou")));
    nos.push(grupoGit(tx("gitTocadoEMudou"), tx("gitTocadoEMudouDica"), doAgente.length, linhas(doAgente)));
    nos.push(grupoGit(r.cruzado ? tx("gitMudouPorFora") : tx("gitMudancas"), r.cruzado ? tx("gitMudouPorForaDica") : "", porFora.length, linhas(porFora)));
    const limpos = r.tocados_limpos || [];
    nos.push(grupoGit(tx("gitTocadoSemMudanca"), tx("gitTocadoSemMudancaDica"), limpos.length, limpos.map((x) =>
      el("li", { class: "bo-git-limpo", title: x.caminho },
        el("span", { class: "bo-git-nome bo-mono" }, x.caminho),
        el("span", { class: "bo-git-quando" }, x.commitado ? tx("gitCommitado") : x.existe ? tx("gitSemMudanca") : tx("gitNaoExiste"))))));
    const commits = r.commits || [];
    nos.push(grupoGit(tx("gitCommitsDesde"), r.sessao_desde ? tx("gitCommitsDesdeDica", { hora: horaDe(r.sessao_desde) }) : "", commits.length, commits.map((c) =>
      el("li", { class: "bo-git-commit", title: `${c.sha} · ${c.quando}\n${c.assunto}` },
        el("span", { class: "bo-git-sha bo-mono" }, c.sha),
        el("span", { class: "bo-git-assunto" }, c.assunto),
        el("span", { class: "bo-tempo" }, horaDe(c.quando))))));
    const notas = [];
    if (r.truncado) notas.push(tx("gitTruncado"));
    if (r.sem_filtro) notas.push(tx("gitSemFiltro"));
    if (r.submodulos) notas.push(tx("gitSubmodulos"));
    if (r.tocados_fora) notas.push(txp("gitTocadosFora", r.tocados_fora));
    if (!r.cruzado && t.info.modo !== "shell") notas.push(tx("gitSemCruzar"));
    if (notas.length) nos.push(el("p", { class: "bo-rodape" }, notas.join(" ")));
  }
  nos.push(el("p", { class: "bo-rodape" }, tx("gitSoLeitura")));
  return {
    titulo: tx("gitTitulo"), contador: r?.ok ? String((r.mudados || []).length) : "", nos,
    sig: [g?.ver ?? 0, !!g?.voo, t.info.tid, t.info.session_id],
  };
}

const urlAnexo = (x) => `/api/anexos/${encodeURIComponent(x.id)}/arquivo?token=${encodeURIComponent(TOKEN)}`;

function colarAnexoDeNovo(t, x) {
  if (!t || !x?.texto) return;
  t.term.paste(x.texto); // bracketed paste, como no anexar: o caminho vai para o prompt sem enviar
  focarTerminalDe(t);
}

function acoesAnexo(t, x, { rotulos = false } = {}) {
  // `explica`: desligado só de aparência (aria-disabled), segue focável e o clique mostra o porquê (no title/descrição)
  const b = (nome, rotulo, fn, desligado, explica = null) => el("button", {
    class: rotulos ? "btn btn-sm" : "btn-icone btn-icone-xs", type: "button", "aria-label": rotulo, title: explica || rotulo,
    "aria-description": explica || undefined, "aria-disabled": explica ? "true" : undefined, disabled: desligado || undefined,
    onclick: (ev) => { ev.stopPropagation(); fn(); },
  }, icone(nome), rotulos ? rotulo : null);
  const recusa = x.abrir === "recusar" && x.existe !== false;
  return [
    b("send", tx("bordoColarDeNovo"), () => { $("#dlg-anexo").open && $("#dlg-anexo").close(); colarAnexoDeNovo(t, x); }, !t || x.existe === false),
    b("external", tx("bordoAbrirAnexo"), () => abrirAnexoFora(x), x.existe === false, recusa ? tx("bordoAbrirAnexoRecusado") : null),
    b("folder", tx("mostrarPasta"), () => abrirExterno("pasta_do_arquivo", x.caminho), x.existe === false),
    b("copy", tx("copiarCaminho"), () => navigator.clipboard.writeText(x.caminho).then(() => toast(tx("caminhoCopiado"), "ok", { duracao: 1800 })).catch(() => toast(x.caminho, "info"))),
  ];
}

/** Abre o anexo com o app padrão do Windows (POST só com o id: o caminho é o do registro). O servidor decide o
 *  nível: "direto" abre; "confirmar" (html, svg, zip, macro...) pede confirmação; "recusar" (executável) nunca abre. */
async function abrirAnexoFora(x, { confirmado = false } = {}) {
  if (!x || x.abrir === "recusar") { toast(tx("bordoAbrirAnexoRecusado"), "aviso"); return; }
  if (x.abrir === "confirmar" && !confirmado) {
    const ok = await confirmar({ titulo: tx("bordoConfirmarAbrirTitulo", { nome: x.nome }), mensagem: tx("bordoConfirmarAbrirMsg"), ok: tx("bordoAbrir") });
    if (!ok) return;
    confirmado = true;
  }
  try {
    await api("POST", `/api/anexos/${encodeURIComponent(x.id)}/abrir`, { confirmado });
    toast(tx("bordoAbrindoAnexo", { nome: x.nome }), "ok", { duracao: 2200 });
  } catch (e) {
    if (e.status === 409 && !confirmado) return abrirAnexoFora({ ...x, abrir: "confirmar" }); // o servidor pede confirmação
    toast(e.status === 403 ? tx("bordoAbrirAnexoRecusado") : tx("bordoAbrirFalhou", { message: e.message }), e.status === 403 ? "aviso" : "erro");
  }
}

function verAnexo(t, x) {
  const d = $("#dlg-anexo");
  $("#dlg-anexo-nome").textContent = x.nome;
  const img = $("#dlg-anexo-img");
  img.src = urlAnexo(x);
  img.alt = x.nome;
  $("#dlg-anexo-acoes").replaceChildren(el("span", { class: "dlg-anexo-meta" }, `${tamanho(x.bytes)} · ${horaDe(x.criado_em)}`), ...acoesAnexo(t, x, { rotulos: true }));
  if (!d.open) d.showModal();
}
$("#dlg-anexo-fechar").addEventListener("click", () => $("#dlg-anexo").close());
$("#dlg-anexo").addEventListener("close", () => { $("#dlg-anexo-img").removeAttribute("src"); });

function secaoAnexos({ t, r }) {
  if (!t) return null;
  const lista = r?.anexos || [];
  if (!lista.length) return { vazia: true };
  armazenamento.gravar("co-bordo-dica-anexos", "1"); // a dica do rodapé já cumpriu o papel
  const imagens = lista.filter((x) => x.miniatura);
  const outros = lista.filter((x) => !x.miniatura);
  const nos = [];
  if (imagens.length) {
    nos.push(el("ul", { class: "bo-minis" }, ...imagens.map((x) => el("li", {},
      el("button", { class: "bo-mini", type: "button", title: `${x.nome}\n${tamanho(x.bytes)} · ${horaDe(x.criado_em)}`, "aria-label": tx("bordoVerMaior", { nome: x.nome }), onclick: () => verAnexo(t, x) },
        el("img", { src: urlAnexo(x), alt: "", loading: "lazy", decoding: "async", width: "56", height: "56" }))))));
  }
  if (outros.length) {
    nos.push(el("ul", { class: "bo-lista" }, ...outros.map((x) => el("li", { class: "bo-anexo" + (x.existe === false ? " sumiu" : ""), title: x.existe === false ? tx("bordoAnexoSumiu") : x.caminho },
      icone(x.imagem ? "eye" : "files"),
      el("span", { class: "bo-anexo-nome bo-mono" }, x.nome),
      el("span", { class: "bo-tempo" }, `${tamanho(x.bytes)} · ${horaDe(x.criado_em)}`),
      el("span", { class: "bo-anexo-acoes" }, ...acoesAnexo(t, x))))));
  }
  return { titulo: tx("bordoAnexos"), contador: String(lista.length), nos, sig: [lista.map((x) => [x.id, x.existe, x.miniatura, x.abrir]), t.info.tid] };
}

function medidorContexto(pct) {
  const cheios = Math.max(0, Math.min(10, Math.round(pct / 10)));
  const alto = pct >= 85;
  return el("span", { class: "bo-medidor" + (alto ? " alto" : ""), "aria-hidden": "true" },
    ...Array.from({ length: 10 }, (_, i) => el("span", { class: "bo-seg" + (i < cheios ? " cheio" : "") })));
}

function secaoContexto({ t, r }) {
  if (!conversaLegivel(t)) return null;
  const c = r?.contexto || null;
  const card = t.ctx?.session_id === t.info.session_id ? t.ctx.contexto : null;
  const custo = c?.custo_usd ?? card?.custo_usd ?? null;
  const modelo = String(c?.modelo || card?.modelo || "").replace(/^claude-/, "") || "—";
  const campo = (rotulo, valor, { dica, classe = "" } = {}) => el("div", { class: `bo-campo ${classe}`.trim(), title: dica },
    el("span", { class: "bo-campo-rot" }, rotulo), el("span", { class: "bo-campo-val" }, valor));
  let valorCtx = "—";
  let dicaCtx = tx("bordoContextoDica");
  if (c?.tokens) {
    valorCtx = c.pct != null
      ? [medidorContexto(c.pct), el("span", {}, tx("bordoPctDe", { pct: fmtInteiro.format(Math.round(c.pct)), janela: fmtK(c.janela) }))]
      : el("span", {}, tx("bordoTokens", { qtd: fmtK(c.tokens) }));
    dicaCtx = `${tx("bordoContextoDica")}\n${tx("bordoTokens", { qtd: fmtInteiro.format(c.tokens) })}`;
  }
  const comp = c?.compactacoes
    ? (c.ultima_compactacao?.antes && c.ultima_compactacao?.depois
      ? tx("bordoCompactacoesCorte", { n: c.compactacoes, antes: fmtK(c.ultima_compactacao.antes), depois: fmtK(c.ultima_compactacao.depois) })
      : String(c.compactacoes))
    : "0";
  const nos = [
    el("div", { class: "bo-campos" },
      campo(tx("bordoRotContexto"), valorCtx, { dica: dicaCtx, classe: "bo-campo-ctx" }),
      campo(tx("rotCusto"), typeof custo === "number" ? fmtUsd.format(custo) : "—", { dica: dicaCusto() }),
      campo(tx("rotModelo"), modelo),
      campo(tx("bordoRotCompactacoes"), comp, { classe: "bo-campo-comp" })),
  ];
  if (c?.tokens) {
    nos.push(el("p", { class: "bo-linha bo-tokens" }, el("span", { class: "bo-rot" }, tx("bordoUltimaResposta")),
      el("span", { class: "bo-mono" }, tx("bordoEntradaSaida", { entrada: fmtK(c.tokens), saida: fmtK(c.saida || 0) }))));
  }
  if (c?.pct >= 85) nos.push(el("p", { class: "bo-aviso" }, icone("alert"), tx(c.janela_certa ? "bordoPertoCompactar" : "bordoPertoCompactarTalvez", { janela: fmtK(c.janela) })));
  if (!c && (r?.lendo || (!r && t.bordoVoo))) nos.push(vazioBordo(tx("lendoConversa")));
  return { titulo: tx("bordoContextoCusto"), nos, sig: [c, custo, modelo, r?.lendo] };
}

function secaoTunel({ t }) {
  if (!t || t.info.modo === "shell") return null;
  const canais = canaisDaAba(t);
  if (!canais.length) return { vazia: true };
  const fila = pendentesDaAba(t);
  const ultimaDe = (c) => (tunel.gaveta.canal === c.id && tunel.gaveta.msgs.length ? tunel.gaveta.msgs[tunel.gaveta.msgs.length - 1] : null);
  const nos = [el("ul", { class: "bo-lista" }, ...canais.map((c) => {
    const ult = ultimaDe(c);
    const marca = el("span", { class: "bo-tun-marca", "aria-hidden": "true" });
    const b = el("button", { class: "bo-tun" + (c.pausado ? " pausado" : ""), type: "button", title: tx("tunelAbrirConversaDe", { nome: c.nome }), onclick: () => abrirGavetaTunel(c.id, { tid: t.info.tid }) },
      marca,
      el("span", { class: "bo-tun-nome" }, c.nome),
      c.pausado ? icone("pause") : null,
      el("span", { class: "bo-tempo" }, txp("tunelNAbas", c.n_membros)),
      ult ? el("span", { class: "bo-tun-ult" }, cortarTexto(ult.texto, 80)) : null);
    pintarCorCanal(b, c);
    return el("li", {}, b);
  }))];
  return {
    titulo: tx("tunel"), contador: fila ? txp("bordoNaFila", fila) : String(canais.length), nos,
    sig: [sigTunel(t), canais.map((c) => ultimaDe(c)?.id ?? null)],
  };
}

const SECOES_BORDO = { openbot: (c) => window.BotsAba?.secaoBots(c), provas: (c) => window.BotsAba?.secaoProvas(c), agora: secaoAgora, grupo: secaoGrupo, tripulacao: secaoTripulacao, recap: secaoRecap, arquivos: secaoArquivos, git: secaoGit, anexos: secaoAnexos, contexto: secaoContexto, tunel: secaoTunel };

function pintarCabBordo(t) {
  const k = t ? codigoPartida(t) : null;
  const sig = JSON.stringify([t?.info.tid, k, t ? tituloPartida(t) : "", t?.info.cli, t?.info.modo, conexao.fora, idiomaAtual()]);
  if (sig === bordo.sigCab) return;
  bordo.sigCab = sig;
  if (t) {
    const c = celulaCodigo(k, { attrs: { role: "img", "aria-label": rotuloEstado(t, k) } });
    c.classList.remove("acesa"); // One Lamp: o âmbar do Bordo é só o do Agora
    $("#bo-cel").replaceChildren(c);
  } else {
    $("#bo-cel").replaceChildren();
  }
  $("#bo-ag").replaceChildren(...(t ? [t.info.modo === "shell" ? icone("terminal") : glifoAgente({ cli: t.info.cli, nome: t.info.cli_nome })] : []));
  $("#bo-de").textContent = t ? tituloPartida(t) : "";
  $("#bo-de").title = t ? tituloPartida(t) : "";
  $("#bo-desat").hidden = !conexao.fora;
}

function renderBordo() {
  if (!bordo.aberto) return;
  const t = estado.terminais.get(estado.abaAtiva) || null;
  pintarSeloDaTorre();
  if (bordo.vista !== "tunel") pintarCabBordo(t);
  if (bordo.vista === "torre") window.TorrePainel?.render(t);
  if (!gaveta.aberta) return;
  if (t) carregarBordo(t); // respeita o ciclo: só pede se o que há ficou velho ou o estado mudou
  const corpo = $("#bo-corpo");
  if (!corpo.firstChild) montarSecoesBordo(corpo);
  // conteúdo de outra conversa (fork, /clear) nunca aparece: fica o vazio até a próxima resposta
  const r = t && t.bordo && t.bordo.sid === t.info.session_id ? t.bordo.r : null;
  const ctx = { t, r };
  const nota = $("#bo-nota");
  let msgNota = "";
  if (!t) msgNota = tx("bordoSemAba");
  else if (t.info.modo === "shell") msgNota = tx("bordoTerminalSimples");
  else if (!capsDaAba(t).ler_conversa) msgNota = tx("bordoNaoGrava", { nomeAgente: nomeAgente(t) });
  nota.textContent = msgNota;
  nota.hidden = !msgNota;
  for (const nome of BORDO_SECOES) pintarSecaoBordo(nome, SECOES_BORDO[nome](ctx));
  const dica = $("#bo-dica");
  const semAnexos = !!t && !(r?.anexos || []).length;
  dica.hidden = !(semAnexos && armazenamento.ler("co-bordo-dica-anexos") !== "1");
  if (!dica.hidden) dica.textContent = tx("bordoDicaAnexos");
  if (bordo.irPara) irParaSecaoPendente();
}
/** Nome antigo (a gaveta de arquivos): várias partes do app repintam "a gaveta" quando algo muda. */
const renderGaveta = () => renderBordo();

$("#bo-fechar").addEventListener("click", () => fecharBordo());
// Esc devolve o foco ao terminal; o painel nunca rouba o foco sozinho
for (const sel of ["#bordo-vista", "#torre-vista"]) $(sel).addEventListener("keydown", (ev) => {
  if (ev.key !== "Escape" || ev.defaultPrevented) return;
  const t = estado.terminais.get(estado.abaAtiva);
  if (!t) return;
  ev.preventDefault();
  focarTerminalDe(t);
});
(() => { // borda esquerda: arrastar (ou setas) muda a largura entre 280 e 440 px
  const alca = $("#bordo-alca");
  let ini = null;
  alca.addEventListener("pointerdown", (ev) => {
    if (ev.button !== 0) return;
    ini = { x: ev.clientX, w: bordo.largura };
    alca.setPointerCapture(ev.pointerId);
    ev.preventDefault();
  });
  alca.addEventListener("pointermove", (ev) => { if (ini) definirLarguraBordo(ini.w + (ini.x - ev.clientX), false); });
  const soltar = () => { if (!ini) return; ini = null; definirLarguraBordo(bordo.largura, true); };
  alca.addEventListener("pointerup", soltar);
  alca.addEventListener("pointercancel", soltar);
  alca.addEventListener("keydown", (ev) => {
    const d = ev.key === "ArrowLeft" ? 16 : ev.key === "ArrowRight" ? -16 : 0;
    if (!d) return;
    ev.preventDefault();
    definirLarguraBordo(bordo.largura + d, true);
  });
})();
// área estreita: o Bordo vira sobreposição e não redimensiona o terminal
new ResizeObserver((ents) => {
  const w = ents[0]?.contentRect?.width || 0;
  const sobre = w > 0 && w < BORDO_SOBREPOR_ABAIXO;
  if (sobre === bordo.sobreposto) return;
  bordo.sobreposto = sobre;
  $("#bordo").classList.toggle("sobreposto", sobre);
}).observe($("#bordo").parentElement);
// ao vivo: a cada ciclo com o painel aberto e a janela à vista (o servidor só relê o que o transcript cresceu)
setInterval(() => {
  if (document.visibilityState !== "visible" || !gaveta.aberta) return;
  const t = estado.terminais.get(estado.abaAtiva);
  if (t) carregarBordo(t);
  renderBordo(); // tempos do Agora e da Tripulação
}, BORDO_CICLO_MS);
function aplicarBordoNaTela() {
  aplicarLarguraBordo();
  $("#bordo").hidden = !bordo.aberto;
  if (bordo.aberto) {
    mostrarVistaDoPainel();
    if (bordo.vista === "tunel") tunel.gaveta.reabrir = true; // a vista Túnel reabre quando as abas chegarem
  }
}
aplicarBordoNaTela();

/** Partida da janela principal: o estado da interface salvo no servidor volta ao localStorage e ao Bordo. */
async function semearEstadoUi() {
  let ui;
  try { ui = await api("GET", "/api/preferencias/estado-ui"); } catch { return null; } // backend antigo
  if (!ui || typeof ui !== "object") return null;
  for (const k of CHAVES_ESPELHO_UI) if (typeof ui[k] === "string") { try { localStorage.setItem(k, ui[k]); } catch {} }
  const b = bordoInicial();
  Object.assign(bordo, { aberto: b.aberto, vista: b.vista, largura: b.largura, recolhidas: b.recolhidas, filtroArq: b.filtroArq });
  aplicarBordoNaTela();
  return ui;
}

/** Pasta para o cabeçalho do grupo: home vira "~" e, se longa, fica o fim ("…/co/clis/"), que é o que identifica. */
function pastaCurta(pasta, max = 34) {
  const p = String(pasta).replace(/^[A-Za-z]:\/Users\/[^/]+/i, "~");
  if (p.length + 1 <= max) return `${p}/`;
  const partes = p.split("/");
  let fim = "";
  for (let i = partes.length - 1; i >= 0; i--) {
    const prox = `${partes[i]}/${fim}`;
    if (prox.length + 2 > max && fim) break;
    fim = prox;
  }
  return `…/${fim}`;
}

// =========================================================================
// túnel entre abas (backend: co/tunel.py; rotas /api/tunel/*)
//   Canais: o de cada grupo de abas (implícito, segue o grupo) e os manuais (gesto "ligar com linha" no
//   conector do cartão, ou "Conectar a…" no menu da aba e no Ctrl+K). Fila: mensagens que a aba ainda não
//   leu nem recebeu digitadas (tunel_pendentes no resumo do terminal). O front NUNCA manda X-CO-Tid: sem
//   ele, quem escreve é "você". O túnel tem cor (lavanda; cada canal com a sua da paleta) e ícone próprios:
//   âmbar continua sendo só "precisa de você".
// =========================================================================
const ID_CURTO = 6; // co/tunel.py TAM_ID_CURTO
const idCurto = (tid) => String(tid || "").slice(0, ID_CURTO);
const ESTADO_TUNEL = {
  get pendente() { return tx("tunelEstPendente"); },
  get entregue() { return tx("tunelEstEntregue"); },
  get lida() { return tx("tunelEstLida"); },
};
const svgEl = (tag, attrs = {}) => {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  return n;
};
const pendentesDaAba = (t) => Number(t?.info?.tunel_pendentes) || 0;
const canaisDaAba = (t) => (Array.isArray(t?.info?.tunel_canais) ? t.info.tunel_canais : []);
/** Contador "quieto": o usuário escolheu "Aguardar consulta" e nada novo chegou desde então. */
const filaQuieta = (t) => { const n = pendentesDaAba(t); return n > 0 && (tunel.aguardando.get(t.info.tid) || 0) >= n; };
const sigTunelInfo = (i) => JSON.stringify([Number(i?.tunel_pendentes) || 0, (Array.isArray(i?.tunel_canais) ? i.tunel_canais : []).map((c) => [c.id, c.nome, c.n_membros, c.pausado, c.cor, c.cor_claro])]);
const sigTunel = (t) => `${sigTunelInfo(t.info)}|${filaQuieta(t) ? 1 : 0}`;
/** Aba que pode entrar num canal: viva e de agente (no Terminal ninguém lê o túnel). */
const abaLigavel = (t) => !!t && !!t.info.vivo && t.info.modo !== "shell" && !claudeSaiu(t);
/** Claude recebe sozinho (hook Stop + contexto no próximo prompt); os outros esperam consultar o túnel. */
const entregaAutomatica = (t) => (t?.info?.cli || CLI_PADRAO) === CLI_PADRAO && capsDaAba(t).hooks === "completo";
const ORIGEM_CANAL = { get grupo() { return tx("tunelOrigemGrupo"); }, get manual() { return tx("tunelOrigemManual"); } };

/** --tc-e / --tc-c no elemento; o CSS escolhe pelo tema (.tem-cor-canal { --tc }). */
function pintarCorCanal(n, c) {
  if (!n) return;
  if (c?.cor) {
    n.style.setProperty("--tc-e", c.cor);
    n.style.setProperty("--tc-c", c.cor_claro || c.cor);
    n.classList.add("tem-cor-canal");
  } else {
    n.style.removeProperty("--tc-e");
    n.style.removeProperty("--tc-c");
    n.classList.remove("tem-cor-canal");
  }
}

/** Canal pelo id: o cache de GET /api/tunel/canais; senão, o resumo de alguma aba (sem membros). */
function canalPorId(id) {
  const c = tunel.canais.get(Number(id));
  if (c) return c;
  for (const t of estado.terminais.values()) {
    const x = canaisDaAba(t).find((y) => y.id === Number(id));
    if (x) return { ...x, membros: [...estado.terminais.values()].filter((z) => canaisDaAba(z).some((w) => w.id === x.id)).map((z) => z.info.tid) };
  }
  return null;
}
const membrosVivosCanal = (c) => (c?.membros || []).filter((tid) => estado.terminais.has(tid));
function rotuloMembro(tid) {
  const t = estado.terminais.get(tid);
  return t ? `${idCurto(tid)} · ${tituloPartida(t)}` : idCurto(tid);
}
const agenteDaAba = (tid) => { const t = estado.terminais.get(tid); return t && t.info.modo !== "shell" ? { cli: t.info.cli, nome: t.info.cli_nome } : null; };

async function carregarCanaisTunel() {
  try {
    const lista = await api("GET", "/api/tunel/canais");
    tunel.canais = new Map((Array.isArray(lista) ? lista : []).map((c) => [c.id, c]));
    tunel.semBackend = false;
  } catch (e) {
    if (e.rotaAusente) tunel.semBackend = true;
  }
}

/** Depois de cada GET /api/terminais: cache de canais, gaveta, popover e contadores quietos. */
function tunelAposSincronizar() {
  const sig = JSON.stringify([...estado.terminais.values()].map((t) => [t.info.tid, canaisDaAba(t).map((c) => [c.id, c.n_membros, c.pausado, c.nome])]));
  if (sig !== tunel.sigCanais) {
    tunel.sigCanais = sig;
    carregarCanaisTunel().then(() => { if (tunel.gaveta.aberta) renderGavetaTunel(); });
  }
  for (const [tid, n] of [...tunel.aguardando]) {
    const t = estado.terminais.get(tid);
    const agora = t ? pendentesDaAba(t) : 0;
    if (!agora) tunel.aguardando.delete(tid);
    else if (agora < n) tunel.aguardando.set(tid, agora);
  }
  if (tunel.gaveta.aberta) carregarThreadTunel();
  const p = tunel.pop;
  if (p) {
    const t = estado.terminais.get(p.tid);
    if (!t) fecharPopTunel(false);
    else if (pendentesDaAba(t) !== p.n) carregarPopTunel();
  }
}

/** Repinta o que mostra a fila de uma aba (aba, linha das Partidas, cartão). */
function repintarTunelDaAba(tid) {
  const t = estado.terminais.get(tid);
  if (!t) return;
  atualizarAba(t);
  renderPartidas();
}

// ---- contador da fila (aba, Partidas, cartão) ---------------------------------------------------------
function contadorTunel(t, classe = "") {
  const n = pendentesDaAba(t);
  if (!n) return null;
  const rot = txp("tunelNaFila", n);
  const dica = entregaAutomatica(t) ? tx("tunelEntregaAutoDica") : tx("tunelEntregaFilaDica");
  const b = el("button", {
    class: `tun-n${filaQuieta(t) ? " quieto" : ""}${classe ? ` ${classe}` : ""}`, type: "button", tabindex: classe === "aba-tun-n" ? "-1" : undefined,
    "aria-haspopup": "dialog", "aria-label": `${rot}. ${tx("tunelAbrirFila")}`, title: `${rot} — ${tx("tunelAbrirFila")}\n${dica}`,
  }, icone("tunel-msg"), el("span", { class: "tun-n-num" }, String(n)));
  b.addEventListener("click", (ev) => { ev.stopPropagation(); ev.preventDefault(); abrirPopTunel(t.info.tid, b); });
  b.addEventListener("mousedown", (ev) => ev.stopPropagation());
  b.addEventListener("dragstart", (ev) => { ev.preventDefault(); ev.stopPropagation(); });
  b.draggable = false;
  return b;
}

/** Linha das Partidas: o contador é irmão do botão da linha (botão dentro de botão não vale). */
function pintarTunelPartida(li, t) {
  const velho = li.querySelector(":scope > .tun-n");
  const novo = contadorTunel(t, "pt-tun");
  if (velho) velho.remove();
  if (novo) li.append(novo);
  li.classList.toggle("com-tun", !!novo);
}

/** Aba da faixa: o slot .aba-tun recebe o contador (fora do clique que ativa a aba). */
function pintarTunelAba(t) {
  let slot = $(".aba-tun", t.aba);
  if (!slot) {
    slot = el("span", { class: "aba-tun" });
    $(".fechar", t.aba)?.before(slot);
  }
  const sig = sigTunel(t) + idiomaAtual();
  if (slot.dataset.sig === sig) return;
  slot.dataset.sig = sig;
  const b = contadorTunel(t, "aba-tun-n");
  slot.replaceChildren(...(b ? [b] : []));
  slot.hidden = !b;
}

// ---- selo do canal no cartão ("⟷ n"): passa o mouse = linhas do canal; clique = gaveta; menu = editar ----
function seloCanal(t, c) {
  const rot = tx("tunelSeloRotulo", { nome: c.nome, n: c.n_membros }) + (c.pausado ? ` · ${tx("tunelPausado")}` : "");
  const b = el("button", {
    class: "tun-selo" + (c.pausado ? " pausado" : ""), type: "button", "data-canal": String(c.id), "data-tid": t.info.tid,
    "aria-label": rot, title: `${rot}\n${tx("tunelSeloDica")}`,
  },
    el("span", { class: "tun-selo-marca", "aria-hidden": "true" }),
    c.pausado ? icone("pause", "ic tun-selo-ic") : icone("tunel", "ic tun-selo-ic"),
    el("span", { class: "tun-selo-rot" }, tx("tunel")),
    el("span", { class: "tun-selo-n" }, String(c.n_membros)));
  pintarCorCanal(b, c);
  b.addEventListener("click", () => abrirGavetaTunel(c.id, { tid: t.info.tid }));
  b.addEventListener("pointerenter", () => mostrarLinhasCanal(c.id, b));
  b.addEventListener("pointerleave", () => esconderLinhasCanal(b));
  b.addEventListener("focus", () => mostrarLinhasCanal(c.id, b));
  b.addEventListener("blur", () => esconderLinhasCanal(b));
  b.addEventListener("keydown", (ev) => {
    if (ev.key === "ArrowDown") { ev.preventDefault(); abrirMenuCanal(b); }
  });
  return b;
}

function abrirMenuCanal(selo, pos = null) {
  const c = canalPorId(selo.dataset.canal);
  if (!c) return;
  esconderLinhasCanal();
  const r = selo.getBoundingClientRect();
  const p = pos || { x: r.left, y: r.bottom + 4 };
  abrirMenuContexto(p.x, p.y, itensMenuCanal(c, selo.dataset.tid), { gatilho: selo, titulo: c.nome });
}

function itensMenuCanal(c, tid = null) {
  const canal = canalPorId(c.id) || c;
  const manual = canal.origem === "manual";
  const membros = membrosVivosCanal(canal);
  const poucos = membros.length < 3;
  return [
    { rotulo: tx("tunelAbrirConversa"), icone: "tunel-msg", atalho: "Ctrl Shift U", acao: () => abrirGavetaTunel(canal.id, { tid }), restaurarFoco: false },
    { rotulo: canal.pausado ? tx("tunelRetomar") : tx("tunelPausar"), icone: canal.pausado ? "play" : "pause", acao: () => pausarCanal(canal.id, !canal.pausado) },
    manual ? { rotulo: tx("tunelRenomearCanal"), icone: "edit", acao: () => renomearCanalTunel(canal.id), restaurarFoco: false } : null,
    { separador: true },
    manual
      ? {
        rotulo: tx("tunelRemoverMembro"), icone: "x", desabilitado: poucos, dica: poucos ? tx("tunelMinimoDois") : undefined,
        filhos: poucos ? undefined : membros.map((x) => ({ rotulo: rotuloMembro(x), agente: agenteDaAba(x), acao: () => removerMembroCanal(canal.id, x) })),
      }
      : { rotulo: tx("tunelCanalDoGrupo"), icone: "info", desabilitado: true, dica: tx("tunelCanalDoGrupoDica") },
    manual ? { rotulo: tx("tunelDesfazerCanal"), icone: "trash", perigo: true, acao: () => desfazerCanalTunel(canal.id), restaurarFoco: false } : null,
  ];
}

async function mutarCanal(fn) {
  let r;
  try {
    r = await fn();
  } catch (e) {
    toast(e.message, "erro");
    return null;
  }
  await carregarCanaisTunel();
  tunel.sigCanais = "";
  sincronizarTerminais();
  if (tunel.gaveta.aberta) { tunel.gaveta.sig = ""; renderGavetaTunel(); }
  return r ?? true;
}

async function pausarCanal(id, pausar) {
  const r = await mutarCanal(() => api("PUT", `/api/tunel/canais/${id}`, { pausado: !!pausar }));
  if (r) toast(pausar ? tx("tunelPausadoToast", { nome: r.nome }) : tx("tunelRetomadoToast", { nome: r.nome }), "ok", { duracao: 2600 });
}

async function removerMembroCanal(id, tid) {
  const c = canalPorId(id);
  if (!c) return;
  // do canal inteiro (c.membros), não só das abas montadas aqui: a janela destacada não vê as outras
  const membros = (c.membros || []).filter((x) => x !== tid);
  const r = await mutarCanal(() => api("PUT", `/api/tunel/canais/${id}`, { membros }));
  if (r) toast(tx("tunelMembroRemovido", { aba: rotuloMembro(tid), nome: r.nome }), "ok", { duracao: 2600 });
}

async function desfazerCanalTunel(id) {
  const c = canalPorId(id);
  if (!c) return;
  const ok = await confirmar({ titulo: tx("tunelDesfazerTitulo", { nome: c.nome }), mensagem: tx("tunelDesfazerMsg"), ok: tx("tunelDesfazerCanal"), perigo: true });
  if (!ok) return;
  const r = await mutarCanal(() => api("DELETE", `/api/tunel/canais/${id}`));
  if (!r) return;
  if (tunel.gaveta.canal === Number(id)) { tunel.gaveta.canal = null; tunel.gaveta.msgs = []; renderGavetaTunel(); }
  toast(tx("tunelCanalDesfeito", { nome: c.nome }), "ok", { duracao: 2600 });
}

function renomearCanalTunel(id) {
  const c = canalPorId(id);
  if (!c || c.origem !== "manual") return;
  if (!tunel.gaveta.aberta || tunel.gaveta.canal !== c.id) abrirGavetaTunel(c.id, { focar: false });
  const titulo = $("#tu-titulo");
  editarInline(titulo, {
    linha: titulo.parentElement, valor: c.nome, rotulo: tx("tunelNomeCanal"), placeholder: tx("tunelNomeCanal"), vazioPermitido: false, dica: false,
    aoSalvar: async (novo) => { await mutarCanal(() => api("PUT", `/api/tunel/canais/${c.id}`, { nome: novo })); },
  });
}

// ---- linhas do canal sobre a grade (hover/foco no selo) ------------------------------------------------
/** Ponto de um membro na tela: o conector do cartão (painel à vista) ou a linha das Partidas (lateral à vista). */
function ancoraDaAba(tid) {
  const t = estado.terminais.get(tid);
  if (!t) return null;
  if (t.host.classList.contains("ativo")) {
    const p = $(".ps-porta", t.passe);
    const r = (p || t.passe).getBoundingClientRect();
    if (r.width && r.height) return { x: r.left + r.width / 2, y: r.top + r.height / 2, tid };
  }
  const li = $(`#partidas-lista li[data-tid="${CSS.escape(tid)}"]`);
  if (li && li.offsetParent !== null) {
    const caixa = $("#partidas-lista").getBoundingClientRect();
    const r = li.getBoundingClientRect();
    if (r.bottom > caixa.top + 4 && r.top < caixa.bottom - 4) return { x: r.left + 7, y: r.top + r.height / 2, tid };
  }
  return null;
}

/** Curva suave entre pontos (horizontal primeiro: lê como cabo, não como raio). */
function caminhoCurvo(pts) {
  if (!pts.length) return "";
  let d = `M${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  for (let i = 1; i < pts.length; i++) {
    const a = pts[i - 1], b = pts[i];
    const dist = Math.hypot(b.x - a.x, b.y - a.y);
    if (Math.abs(b.y - a.y) < 40) {
      // mesma altura (cartões lado a lado): o cabo desce num arco, para não riscar por cima do cartão
      const sag = Math.min(90, 26 + dist * 0.14);
      const t = (b.x - a.x) / 3;
      d += ` C${(a.x + t).toFixed(1)} ${(a.y + sag).toFixed(1)} ${(b.x - t).toFixed(1)} ${(b.y + sag).toFixed(1)} ${b.x.toFixed(1)} ${b.y.toFixed(1)}`;
      continue;
    }
    const dx = Math.max(24, Math.abs(b.x - a.x) / 2);
    const s = b.x >= a.x ? 1 : -1;
    d += ` C${(a.x + dx * s).toFixed(1)} ${a.y.toFixed(1)} ${(b.x - dx * s).toFixed(1)} ${b.y.toFixed(1)} ${b.x.toFixed(1)} ${b.y.toFixed(1)}`;
  }
  return d;
}

function mostrarLinhasCanal(id, dono) {
  if (tunel.arraste) return;
  esconderLinhasCanal();
  const c = canalPorId(id);
  if (!c) return;
  const pts = membrosVivosCanal(c).map(ancoraDaAba).filter(Boolean).sort((a, b) => a.x - b.x || a.y - b.y);
  const camada = $("#tunel-camada");
  const g = svgEl("g", { class: "tun-linhas" + (c.pausado ? " pausado" : "") });
  pintarCorCanal(g, c);
  if (pts.length > 1) {
    const path = svgEl("path", { class: "tun-cabo", d: caminhoCurvo(pts), pathLength: "1" });
    g.append(path);
  }
  for (const p of pts) g.append(svgEl("circle", { class: "tun-no", cx: p.x.toFixed(1), cy: p.y.toFixed(1), r: 4.5 }));
  camada.append(g);
  for (const tid of membrosVivosCanal(c)) estado.terminais.get(tid)?.host.classList.add("tun-membro");
  tunel.hover = { g, dono, id: c.id };
}

function esconderLinhasCanal(dono = null) {
  const h = tunel.hover;
  if (!h || (dono && h.dono !== dono)) return;
  h.g.remove();
  for (const x of $$(".terminal-host.tun-membro")) x.classList.remove("tun-membro");
  tunel.hover = null;
}
// a rolagem do xterm seguindo a saída não apaga as linhas (só a da lateral, da página etc.)
window.addEventListener("scroll", (ev) => { if (!ev.target.closest?.(".terminal-host")) esconderLinhasCanal(); }, true);
window.addEventListener("resize", () => esconderLinhasCanal());

// ---- gesto "ligar com linha": segurar no conector e passar sobre outros terminais --------------------
//   Captura no próprio overlay (o cartão é refeito pelo polling e o conector pode sumir no meio do arraste);
//   o alvo sob o cursor sai de elementsFromPoint, amostrado ao longo do segmento (arraste rápido não pula linha).
function ligarPortaTunel(porta, tid) {
  porta.addEventListener("pointerdown", (ev) => iniciarLigacao(ev, tid, porta));
  porta.addEventListener("click", (ev) => { if (ev.detail === 0) { ev.preventDefault(); abrirConectarTunel(tid); } }); // Enter/Espaço
}

function alvoNoPonto(x, y) {
  for (const n of document.elementsFromPoint(x, y)) {
    if (n.id === "tunel-camada" || n.closest?.("#tunel-camada")) continue;
    const host = n.closest?.(".terminal-host.ativo[data-conteudo]");
    if (host) return host.dataset.conteudo;
    const li = n.closest?.("#partidas-lista li[data-tid]");
    if (li) return li.dataset.tid;
    return null; // o primeiro elemento de verdade decide (vazio, cabeçalho, lateral…)
  }
  return null;
}

function acenderLigacao(tid, sim) {
  const t = estado.terminais.get(tid);
  t?.host.classList.toggle("tun-aceso", sim);
  $(`#partidas-lista li[data-tid="${CSS.escape(tid)}"]`)?.classList.toggle("tun-aceso", sim);
}

function iniciarLigacao(ev, tid, porta) {
  if (ev.button !== 0 || tunel.arraste) return;
  ev.preventDefault();
  ev.stopPropagation();
  const t = estado.terminais.get(tid);
  if (conexao.fora) return toast(tx("appPerdeuConexaoInternaAcao"), "aviso");
  if (!abaLigavel(t)) return toast(tx("tunelSoAbasAgente"), "info");
  fecharMenuContexto(false);
  fecharPopTunel(false);
  esconderLinhasCanal();
  const r = porta.getBoundingClientRect();
  const o = { x: r.left + r.width / 2, y: r.top + r.height / 2 };
  const camada = $("#tunel-camada");
  camada.classList.add("arrastando");
  try { camada.setPointerCapture(ev.pointerId); } catch {}
  const g = svgEl("g", { class: "tun-gesto" });
  const linha = svgEl("path", { class: "tun-linha" });
  const ponta = svgEl("circle", { class: "tun-ponta", r: 3.5, cx: o.x, cy: o.y });
  g.append(linha, svgEl("circle", { class: "tun-no origem", cx: o.x.toFixed(1), cy: o.y.toFixed(1), r: 5 }), ponta);
  camada.append(g);
  const a = {
    tid, pid: ev.pointerId, inicio: { x: ev.clientX, y: ev.clientY }, moveu: false,
    cadeia: [{ tid, x: o.x, y: o.y }], alvo: { x: ev.clientX, y: ev.clientY }, fim: { ...o }, ultimo: { x: ev.clientX, y: ev.clientY },
    g, linha, ponta, raf: 0,
  };
  tunel.arraste = a;
  acenderLigacao(tid, true);
  document.body.classList.add("tun-ligando");
  camada.addEventListener("pointermove", moverLigacao);
  camada.addEventListener("pointerup", soltarLigacao);
  camada.addEventListener("pointercancel", cancelarLigacaoEv);
  camada.addEventListener("lostpointercapture", cancelarLigacaoEv);
  window.addEventListener("keydown", teclaLigacao, true);
  a.raf = requestAnimationFrame(passoLigacao);
}

function moverLigacao(ev) {
  const a = tunel.arraste;
  if (!a || ev.pointerId !== a.pid) return;
  const cur = { x: ev.clientX, y: ev.clientY };
  if (!a.moveu && Math.hypot(cur.x - a.inicio.x, cur.y - a.inicio.y) > 4) a.moveu = true;
  a.alvo = cur;
  // amostra o segmento desde o último ponto: cada terminal cruzado entra na corrente, com o nó onde cruzou
  const d = Math.hypot(cur.x - a.ultimo.x, cur.y - a.ultimo.y);
  const passos = Math.max(1, Math.ceil(d / 10));
  for (let i = 1; i <= passos; i++) {
    const x = a.ultimo.x + ((cur.x - a.ultimo.x) * i) / passos;
    const y = a.ultimo.y + ((cur.y - a.ultimo.y) * i) / passos;
    const tid = alvoNoPonto(x, y);
    if (!tid || a.cadeia.some((n) => n.tid === tid)) continue;
    const t = estado.terminais.get(tid);
    if (!abaLigavel(t)) continue;
    a.cadeia.push({ tid, x, y });
    acenderLigacao(tid, true);
    const no = svgEl("circle", { class: "tun-no novo", cx: x.toFixed(1), cy: y.toFixed(1), r: 5 });
    a.g.insertBefore(no, a.ponta);
    if (!reduzMovimento.matches) {
      const pulso = svgEl("circle", { class: "tun-pulso", cx: x.toFixed(1), cy: y.toFixed(1), r: 5 });
      a.g.insertBefore(pulso, no);
      setTimeout(() => pulso.remove(), 600);
    }
  }
  a.ultimo = cur;
}

/** A ponta solta persegue o cursor com ease-out (sem movimento: vai direto). */
function passoLigacao() {
  const a = tunel.arraste;
  if (!a) return;
  const k = reduzMovimento.matches ? 1 : 0.34;
  a.fim.x += (a.alvo.x - a.fim.x) * k;
  a.fim.y += (a.alvo.y - a.fim.y) * k;
  const pts = [...a.cadeia, a.fim];
  a.linha.setAttribute("d", pts.map((p, i) => `${i ? "L" : "M"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(" "));
  a.ponta.setAttribute("cx", a.fim.x.toFixed(1));
  a.ponta.setAttribute("cy", a.fim.y.toFixed(1));
  a.raf = requestAnimationFrame(passoLigacao);
}

function encerrarLigacao() {
  const a = tunel.arraste;
  if (!a) return null;
  tunel.arraste = null;
  cancelAnimationFrame(a.raf);
  const camada = $("#tunel-camada");
  camada.removeEventListener("pointermove", moverLigacao);
  camada.removeEventListener("pointerup", soltarLigacao);
  camada.removeEventListener("pointercancel", cancelarLigacaoEv);
  camada.removeEventListener("lostpointercapture", cancelarLigacaoEv);
  window.removeEventListener("keydown", teclaLigacao, true);
  try { if (camada.hasPointerCapture(a.pid)) camada.releasePointerCapture(a.pid); } catch {}
  camada.classList.remove("arrastando");
  document.body.classList.remove("tun-ligando");
  for (const n of a.cadeia) acenderLigacao(n.tid, false);
  a.g.classList.add("saindo");
  setTimeout(() => a.g.remove(), reduzMovimento.matches ? 0 : 180);
  return a;
}

function soltarLigacao(ev) {
  const a = tunel.arraste;
  if (!a || ev.pointerId !== a.pid) return;
  moverLigacao(ev);
  const sobre = alvoNoPonto(ev.clientX, ev.clientY);
  encerrarLigacao();
  const membros = a.cadeia.map((n) => n.tid);
  if (!a.moveu) return abrirConectarTunel(a.tid); // clique simples no conector: o seletor
  if (membros.length < 2) return toast(tx("tunelLigacaoDica"), "info", { duracao: 4200 });
  if (!sobre) return toast(tx("tunelLigacaoCancelada"), "info", { duracao: 2600 });
  criarCanalTunel(membros);
}

function cancelarLigacaoEv() {
  if (encerrarLigacao()) toast(tx("tunelLigacaoCancelada"), "info", { duracao: 2200 });
}

function teclaLigacao(ev) {
  if (ev.key !== "Escape") return;
  // captura na janela: no terminal o Esc iria para o agente
  ev.preventDefault();
  ev.stopPropagation();
  ev.stopImmediatePropagation();
  cancelarLigacaoEv();
}

async function criarCanalTunel(membros, nome = "") {
  let c;
  try {
    c = await api("POST", "/api/tunel/canais", nome ? { nome, membros } : { membros });
  } catch (e) {
    toast(e.message, "erro");
    return null;
  }
  await carregarCanaisTunel();
  tunel.sigCanais = "";
  await sincronizarTerminais();
  toast(tx("tunelCanalCriado", { nome: c.nome, n: c.n_membros }), "ok", {
    acao: { rotulo: tx("tunelAbrirCurto"), dica: tx("tunelAbrirConversa"), fn: () => abrirGavetaTunel(c.id) },
  });
  // confirmação visual: o cabo do canal novo aparece por um instante ligando os membros à vista
  requestAnimationFrame(() => {
    mostrarLinhasCanal(c.id, "criado");
    setTimeout(() => esconderLinhasCanal("criado"), 1400);
  });
  return c;
}

// ---- "Conectar a…": a mesma coisa pelo teclado (lista com caixas de marcar) ----------------------------
const conectarTunel = { origem: null };

function abrirConectarTunel(origem = null) {
  const abas = partidasOrdenadas().map(({ t }) => t).filter(abaLigavel);
  if (abas.length < 2) return toast(tx("tunelPrecisaDuasAbas"), "info", { duracao: 3600 });
  fecharMenuContexto(false);
  fecharPopTunel(false);
  const o = origem && abaLigavel(estado.terminais.get(origem)) ? origem : null;
  conectarTunel.origem = o;
  const f = $("#form-tunel-conectar");
  f.reset();
  $("#tc-erro").hidden = true;
  $("#tc-sub").textContent = o ? tx("tunelConectarSub", { nome: tituloPartida(estado.terminais.get(o)) }) : tx("tunelConectarSubSem");
  $("#tc-lista").replaceChildren(...abas.map((t) => {
    const i = t.info;
    const eu = i.tid === o;
    const g = grupoDaAba(i.tid);
    const cor = el("span", { class: "pt-cor", "aria-hidden": "true" });
    const item = el("label", { class: "tc-item" + (eu ? " origem" : "") },
      el("input", { type: "checkbox", name: "membro", value: i.tid, checked: eu, disabled: eu }),
      glifoAgente({ cli: i.cli, nome: i.cli_nome }),
      el("span", { class: "tc-textos" },
        el("span", { class: "tc-titulo" }, tituloPartida(t), eu ? el("span", { class: "tc-eu" }, tx("tunelEstaAba")) : null),
        el("span", { class: "tc-meta" }, cor, el("span", {}, [i.hub_nome, g?.nome].filter(Boolean).join(" · ")), el("span", { class: "tc-id" }, idCurto(i.tid)))));
    pintarCorProjeto(item, corDaAba(t));
    return el("li", {}, item);
  }));
  if (conexao.fora) pintarOffline($("#dlg-tunel-conectar"));
  $("#dlg-tunel-conectar").showModal();
  $("#tc-lista input:not(:disabled)")?.focus();
}

$("#form-tunel-conectar").addEventListener("change", () => { $("#tc-erro").hidden = true; });
$("#form-tunel-conectar").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  const membros = $$("#tc-lista input[name=membro]").filter((x) => x.checked).map((x) => x.value);
  const erro = $("#tc-erro");
  if (membros.length < 2) {
    erro.textContent = tx("tunelEscolhaOutraAba");
    erro.hidden = false;
    $("#tc-lista input:not(:disabled)")?.focus();
    return;
  }
  const btn = $("#tc-criar");
  btn.disabled = true;
  let c;
  try {
    c = await api("POST", "/api/tunel/canais", f.nome.value.trim() ? { nome: f.nome.value.trim(), membros } : { membros });
  } catch (e) {
    erro.textContent = e.message;
    erro.hidden = false;
    return;
  } finally {
    btn.disabled = false;
  }
  $("#dlg-tunel-conectar").close("ok");
  await carregarCanaisTunel();
  tunel.sigCanais = "";
  await sincronizarTerminais();
  toast(tx("tunelCanalCriado", { nome: c.nome, n: c.n_membros }), "ok", { acao: { rotulo: tx("tunelAbrirCurto"), dica: tx("tunelAbrirConversa"), fn: () => abrirGavetaTunel(c.id) } });
});

// ---- popover da fila: "Entregar agora" ou "Aguardar consulta" -----------------------------------------
async function pendentesDe(tid) {
  const canais = await api("GET", `/api/tunel/canais?tid=${encodeURIComponent(tid)}`);
  const listas = await Promise.all((canais || []).map((c) => api("GET", `/api/tunel/canais/${c.id}/mensagens`)
    .then((ms) => ms.map((m) => ({ ...m, _canal: c }))).catch(() => [])));
  // o mesmo critério de tunel_pendentes: nem lida nem entregue para esta aba
  return listas.flat().filter((m) => (m.destinos || []).some((d) => d.tid === tid && !d.entregue_em && !d.lida_em)).sort((a, b) => a.id - b.id);
}

function abrirPopTunel(tid, ancora = null) {
  const t = estado.terminais.get(tid);
  if (!t) return;
  fecharMenuContexto(false);
  if (tunel.pop?.tid === tid) { $("#tun-pop").focus(); return; }
  fecharPopTunel(false);
  tunel.pop = { tid, ancora, gatilho: ancora || document.activeElement, msgs: null, n: pendentesDaAba(t), voo: 0, erro: null };
  const pop = $("#tun-pop");
  pop.hidden = false;
  pintarPopTunel();
  carregarPopTunel();
  pop.focus({ preventScroll: true });
}

async function carregarPopTunel() {
  const p = tunel.pop;
  if (!p) return;
  const voo = ++p.voo;
  let msgs = null, erro = null;
  try { msgs = await pendentesDe(p.tid); } catch (e) { erro = e.message; }
  if (tunel.pop !== p || voo !== p.voo) return;
  p.msgs = msgs;
  p.erro = erro;
  p.n = pendentesDaAba(estado.terminais.get(p.tid));
  pintarPopTunel();
}

function posicionarPopTunel() {
  const p = tunel.pop;
  const pop = $("#tun-pop");
  if (!p) return;
  let r = p.ancora?.isConnected ? p.ancora.getBoundingClientRect() : null;
  if (!r) {
    const t = estado.terminais.get(p.tid);
    const alvo = t && ($(".tun-n", t.passe) || (t.host.classList.contains("ativo") ? t.passe : null) || $(`#partidas-lista li[data-tid="${CSS.escape(p.tid)}"]`));
    r = alvo?.getBoundingClientRect() || { left: innerWidth / 2 - 180, right: innerWidth / 2 + 180, top: 120, bottom: 120 };
  }
  encaixarPop(pop, r);
}

/** Painel solto embaixo de `alvo` (um nó ou o retângulo dele), sem sair da janela. */
function encaixarPop(pop, alvo) {
  const r = alvo.getBoundingClientRect ? alvo.getBoundingClientRect() : alvo;
  const w = pop.offsetWidth, h = pop.offsetHeight, m = 8;
  let x = r.left, y = r.bottom + 6;
  if (x + w > innerWidth - m) x = Math.max(m, r.right - w);
  if (y + h > innerHeight - m) y = Math.max(m, r.top - h - 6);
  pop.style.left = `${Math.round(Math.max(m, Math.min(x, innerWidth - w - m)))}px`;
  pop.style.top = `${Math.round(Math.max(m, Math.min(y, innerHeight - h - m)))}px`;
}

function pintarPopTunel() {
  const p = tunel.pop;
  if (!p) return;
  const t = estado.terminais.get(p.tid);
  if (!t) return fecharPopTunel(false);
  const auto = entregaAutomatica(t);
  const n = p.msgs ? p.msgs.length : pendentesDaAba(t);
  const lista = p.erro
    ? el("p", { class: "tp-vazio" }, p.erro)
    : !p.msgs
      ? el("p", { class: "tp-vazio" }, tx("tunelCarregandoFila"))
      : !p.msgs.length
        ? el("p", { class: "tp-vazio" }, tx("tunelFilaVazia"))
        : el("ol", { class: "tp-lista" }, ...p.msgs.map((m) => {
          const marca = el("span", { class: "tun-selo-marca", "aria-hidden": "true" });
          const li = el("li", { class: "tp-msg" },
            el("div", { class: "tp-de" }, marca,
              el("span", { class: "tp-quem" }, m.de_rotulo || m.de),
              el("span", { class: "tp-canal" }, m._canal?.nome || ""),
              el("time", { datetime: m.criada_em || "" }, m.criada_em ? fmtHoraCurta.format(new Date(m.criada_em)) : "")),
            el("p", { class: "tp-texto" }, m.texto),
            el("div", { class: "tp-acoes" },
              el("button", { class: "btn btn-sm escrita", type: "button", onclick: () => entregarTunel(m.id, p.tid) }, icone("send"), tx("tunelEntregarAgora"))));
          pintarCorCanal(li, m._canal);
          return li;
        }));
  const pop = $("#tun-pop");
  pop.replaceChildren(
    el("header", { class: "tp-cab" },
      icone("tunel-msg", "ic tp-ic"),
      el("h2", { id: "tun-pop-titulo" }, tx("tunelFilaTitulo"), el("span", { class: "contador" }, String(n))),
      el("button", { class: "btn-icone btn-icone-sm", type: "button", "aria-label": tx("fechar2"), title: tx("fechar2"), onclick: () => fecharPopTunel(true) }, icone("x"))),
    el("p", { class: "tp-para" }, tx("tunelFilaPara", { aba: rotuloMembro(p.tid) })),
    el("p", { class: "tp-nota" + (auto ? " auto" : "") }, icone(auto ? "check-circle" : "inbox"), el("span", {}, auto ? tx("tunelEntregaAuto") : tx("tunelEntregaFila"))),
    lista,
    el("footer", { class: "tp-rodape" },
      el("button", { class: "btn btn-sm", type: "button", onclick: () => aguardarConsultaTunel(p.tid) }, tx("tunelAguardarConsulta")),
      p.msgs && p.msgs.length > 1
        ? el("button", { class: "btn btn-sm primario escrita", type: "button", onclick: () => entregarTodasTunel(p.tid) }, tx("tunelEntregarTodas"))
        : null));
  if (conexao.fora) pintarOffline(pop);
  posicionarPopTunel();
}

function fecharPopTunel(restaurarFoco = true) {
  const p = tunel.pop;
  if (!p) return;
  tunel.pop = null;
  const pop = $("#tun-pop");
  pop.hidden = true;
  pop.replaceChildren();
  if (restaurarFoco && p.gatilho?.isConnected) p.gatilho.focus({ preventScroll: true });
}

function aguardarConsultaTunel(tid) {
  const t = estado.terminais.get(tid);
  if (t) tunel.aguardando.set(tid, pendentesDaAba(t));
  fecharPopTunel(true);
  repintarTunelDaAba(tid);
  toast(entregaAutomatica(t) ? tx("tunelAguardaAuto") : tx("tunelAguardaFila"), "info", { duracao: 2600 });
}

/** "Entregar agora": o Cais digita "[Túnel] Mensagem de X: …" + Enter no terminal (só para esta aba). */
async function entregarTunel(mid, tid = null, { silencioso = false, mesmoComPergunta = false } = {}) {
  let r;
  try {
    r = await api("POST", `/api/tunel/mensagens/${mid}/entregar`, { ...(tid ? { tid } : {}), ...(mesmoComPergunta ? { mesmo_com_pergunta: true } : {}) });
  } catch (e) {
    if (!silencioso && e.dados?.pergunta) {
      const sim = await confirmar({ titulo: tx("tunelPerguntaTitulo"), mensagem: tx("tunelPerguntaCorpo"), ok: tx("tunelEntregarMesmo") });
      return sim ? entregarTunel(mid, tid, { mesmoComPergunta: true }) : null;
    }
    if (!silencioso) toast(e.status === 409 ? tx("tunelNaoEntregue", { erro: e.message }) : e.message, e.status === 409 ? "aviso" : "erro", { duracao: 5000 });
    return null;
  }
  if (!silencioso) {
    const quem = r.entregues.map(rotuloMembro).join(", ");
    toast(tx("tunelEntregue", { aba: quem }), "ok", { duracao: 2600, sub: r.na_fila?.length ? txp("tunelFicaramNaFila", r.na_fila.length) : null });
  }
  await sincronizarTerminais();
  if (tunel.pop) carregarPopTunel();
  if (tunel.gaveta.aberta) { tunel.gaveta.sig = ""; carregarThreadTunel(); }
  return r;
}

async function entregarTodasTunel(tid) {
  const p = tunel.pop;
  const ids = (p?.msgs || []).map((m) => m.id);
  let ok = 0;
  for (const [i, id] of ids.entries()) {
    if (i) await new Promise((res) => setTimeout(res, 450)); // o Enter vai 0,25 s depois do texto: uma linha por vez
    if (await entregarTunel(id, tid, { silencioso: true })) ok++;
  }
  toast(ok ? txp("tunelEntreguesN", ok, { aba: rotuloMembro(tid) }) : tx("tunelNenhumaEntregue"), ok ? "ok" : "aviso", { duracao: 3200 });
}

$("#tun-pop").addEventListener("keydown", (ev) => teclasDoPop(ev, fecharPopTunel));
/** Esc fecha; Tab dá a volta dentro do painel. */
function teclasDoPop(ev, fechar) {
  if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); fechar(true); return; }
  if (ev.key === "Tab") {
    const focaveis = $$("button:not([disabled]), [href], input, textarea, [tabindex='0']", ev.currentTarget).filter((x) => x.offsetParent !== null);
    if (!focaveis.length) return;
    const i = focaveis.indexOf(document.activeElement);
    if (ev.shiftKey && i <= 0) { ev.preventDefault(); focaveis[focaveis.length - 1].focus(); }
    else if (!ev.shiftKey && i === focaveis.length - 1) { ev.preventDefault(); focaveis[0].focus(); }
  }
}
document.addEventListener("pointerdown", (ev) => {
  if (!tunel.pop || ev.target.closest?.("#tun-pop, .tun-n, .menu, dialog")) return;
  fecharPopTunel(false);
}, true);
window.addEventListener("resize", () => posicionarPopTunel());

// ---- gaveta Túnel: a conversa de um canal ------------------------------------------------------------
function abrirGavetaTunel(canalId = null, { tid = null, focar = true } = {}) {
  const ctx = tid || (estado.terminais.has(estado.abaAtiva) ? estado.abaAtiva : tunel.gaveta.tid);
  let id = canalId != null ? Number(canalId) : null;
  if (id == null) id = canaisDaAba(estado.terminais.get(ctx))[0]?.id ?? null;
  fecharPopTunel(false);
  const g = tunel.gaveta;
  if (g.canal !== id) { g.msgs = []; g.sig = ""; g.erro = null; }
  g.aberta = true;
  g.canal = id;
  g.tid = ctx;
  mostrarBordo("tunel"); // mesmo contêiner do Bordo: trocar de vista não redimensiona o terminal
  renderGavetaTunel();
  if (id != null) carregarThreadTunel();
  for (const t of terminaisVisiveis()) agendarAjuste(t);
  if (focar) requestAnimationFrame(() => ($("#tu-texto").disabled ? $("#bo-fechar") : $("#tu-texto")).focus());
}

function fecharGavetaTunel({ focarTerminal = true } = {}) {
  if (!tunel.gaveta.aberta) return;
  fecharBordo({ focarTerminal }); // fecha o contêiner (um resize só)
}

function alternarGavetaTunel() {
  if (tunel.gaveta.aberta) fecharGavetaTunel();
  else abrirGavetaTunel(null);
}

async function carregarThreadTunel() {
  const g = tunel.gaveta;
  if (!g.aberta || g.canal == null || g.carregando) return;
  const id = g.canal;
  g.carregando = true;
  try {
    const ms = await api("GET", `/api/tunel/canais/${id}/mensagens`);
    if (g.canal !== id) return;
    g.msgs = Array.isArray(ms) ? ms : [];
    g.erro = null;
  } catch (e) {
    if (g.canal !== id) return;
    if (e.status === 404) { g.canal = null; g.msgs = []; g.erro = null; }
    else g.erro = e.message;
  } finally {
    g.carregando = false;
  }
  if (g.canal != null && !tunel.canais.has(g.canal)) await carregarCanaisTunel();
  renderGavetaTunel();
}

/** Destino de uma mensagem em palavras: "todos" ou "abc123 · Título". */
function rotuloDestino(m) {
  if (!m.para_tid) return tx("tunelTodos");
  return rotuloMembro(m.para_tid);
}

function marcaEstadoTunel(e) {
  return el("span", { class: "tu-estado", "data-e": e }, el("span", { class: "tu-estado-marca", "aria-hidden": "true" }), ESTADO_TUNEL[e] || e);
}

function linhaMensagemTunel(m) {
  const voce = m.de_tid === "voce";
  const t = voce ? null : estado.terminais.get(m.de_tid);
  const cor = el("span", { class: "pt-cor", "aria-hidden": "true" });
  const de = el("span", { class: "tu-de" },
    voce ? el("span", { class: "tu-voce", "aria-hidden": "true" }, icone("keyboard")) : (t && t.info.modo !== "shell" ? glifoAgente({ cli: t.info.cli, nome: t.info.cli_nome }) : icone("terminal")),
    voce ? null : cor,
    el("span", { class: "tu-de-nome" }, voce ? tx("tunelVoce") : (m.de_rotulo || m.de)));
  if (t) pintarCorProjeto(de, corDaAba(t));
  const destinos = m.destinos || [];
  const pend = destinos.filter((d) => !d.entregue_em && !d.lida_em);
  const hora = m.criada_em ? fmtHoraCurta.format(new Date(m.criada_em)) : "";
  return el("li", { class: "tu-msg" + (voce ? " de-voce" : ""), "data-id": String(m.id) },
    el("div", { class: "tu-msg-cab" },
      de,
      el("span", { class: "tu-seta", "aria-label": tx("tunelParaAria") }, "→"),
      el("span", { class: "tu-dest" }, rotuloDestino(m)),
      el("time", { class: "tu-hora", datetime: m.criada_em || "", title: m.criada_em ? dataAbsoluta(m.criada_em) : "" }, hora)),
    el("p", { class: "tu-texto" }, m.texto),
    el("div", { class: "tu-msg-pe" },
      marcaEstadoTunel(m.estado || "pendente"),
      destinos.length > 1
        ? el("span", { class: "tu-destinos" }, ...destinos.map((d) => el("span", { class: "tu-destino", title: `${rotuloMembro(d.tid)} — ${ESTADO_TUNEL[d.lida_em ? "lida" : d.entregue_em ? "entregue" : "pendente"]}` },
          el("span", { class: "tu-estado-marca", "data-e": d.lida_em ? "lida" : d.entregue_em ? "entregue" : "pendente", "aria-hidden": "true" }), idCurto(d.tid))))
        : null,
      m.saltos > 1 ? el("span", { class: "tu-saltos", title: tx("tunelSaltosDica") }, txp("tunelSaltos", m.saltos)) : null,
      pend.length ? el("button", { class: "btn btn-sm tu-entregar escrita", type: "button", title: tx("tunelEntregarAgoraDica"), onclick: () => entregarTunel(m.id) }, icone("send"), tx("tunelEntregarAgora")) : null));
}

function renderGavetaTunel() {
  const g = tunel.gaveta;
  if (!g.aberta) return;
  // sem canal escolhido (aberta pelo atalho, ou reaberta na partida): segue a aba ativa quando ela tem canal
  if (g.canal == null && !g.carregando) {
    const at = estado.terminais.get(estado.abaAtiva);
    const c0 = canaisDaAba(at).find((x) => !tunel.canais.size || tunel.canais.has(x.id)); // nunca um canal já desfeito
    if (c0) { g.tid = at.info.tid; g.canal = c0.id; g.sig = ""; g.msgs = []; carregarThreadTunel(); }
  }
  const c = g.canal != null ? canalPorId(g.canal) : null;
  if (g.canal != null && !c && !g.carregando) { g.canal = null; g.msgs = []; }
  const ctxT = estado.terminais.get(g.tid);
  // abas de canais da aba de contexto (quando ela está em mais de um)
  const canaisCtx = canaisDaAba(ctxT);
  const abasCanais = $("#tu-canais");
  const sigCanais = JSON.stringify([canaisCtx.map((x) => [x.id, x.nome, x.cor, x.pausado]), g.canal, idiomaAtual()]);
  if (abasCanais.dataset.sig !== sigCanais) {
    abasCanais.dataset.sig = sigCanais;
    abasCanais.replaceChildren(...canaisCtx.map((x) => {
      const b = el("button", { class: "tu-canal", type: "button", role: "tab", "aria-selected": x.id === g.canal ? "true" : "false", tabindex: x.id === g.canal ? "0" : "-1", onclick: () => abrirGavetaTunel(x.id, { tid: g.tid, focar: false }) },
        el("span", { class: "tun-selo-marca", "aria-hidden": "true" }), el("span", { class: "tu-canal-nome" }, x.nome), x.pausado ? icone("pause") : null);
      pintarCorCanal(b, x);
      return b;
    }));
    abasCanais.hidden = canaisCtx.length < 2;
  }
  pintarCorCanal($("#tu-marca"), c);
  $("#tu-marca").hidden = !c;
  if (!estado.editando || estado.editando.input?.parentElement !== $("#tu-titulo").parentElement) {
    $("#tu-titulo").textContent = c ? c.nome : tx("tunel");
  }
  const membros = membrosVivosCanal(c);
  $("#tu-sub").textContent = c ? `${[txp("tunelNAbas", membros.length || c.n_membros || 0), ORIGEM_CANAL[c.origem], c.pausado ? tx("tunelPausado") : ""].filter(Boolean).join(" · ")}` : (ctxT ? tituloPartida(ctxT) : "");
  const pausar = $("#tu-pausar");
  pausar.hidden = !c;
  pausar.setAttribute("aria-pressed", c?.pausado ? "true" : "false");
  const rotPausa = c?.pausado ? tx("tunelRetomar") : tx("tunelPausar");
  pausar.setAttribute("aria-label", rotPausa);
  pausar.title = rotPausa;
  pausar.replaceChildren(icone(c?.pausado ? "play" : "pause"));
  $("#tu-mais").hidden = !c;
  $("#tu-pausado").hidden = !c?.pausado;
  $("#gaveta-tunel").classList.toggle("pausado", !!c?.pausado);
  pintarCorCanal($("#gaveta-tunel"), c);

  // thread: só refaz quando muda (o polling chama a cada 5 s)
  const lista = $("#tu-thread");
  const sig = JSON.stringify([g.canal, g.erro, g.carregando && !g.msgs.length, (g.msgs || []).map((m) => [m.id, m.estado, m.de_rotulo, (m.destinos || []).map((d) => [d.tid, d.entregue_em, d.lida_em])]),
    membros.map((x) => rotuloMembro(x)), idiomaAtual(), !!ctxT && abaLigavel(ctxT)]);
  if (sig !== g.sig) {
    g.sig = sig;
    const perto = lista.scrollHeight - lista.scrollTop - lista.clientHeight < 60;
    if (!c) {
      const btn = ctxT && abaLigavel(ctxT) ? el("button", { class: "btn btn-sm", type: "button", onclick: () => abrirConectarTunel(ctxT.info.tid) }, icone("tunel"), tx("tunelConectarA")) : null;
      lista.replaceChildren(el("li", { class: "tu-vazio" }, el("p", {}, tx("tunelSemCanal")), el("p", { class: "tu-vazio-sub" }, tx("tunelSemCanalDica")), btn));
    } else if (g.erro) {
      lista.replaceChildren(el("li", { class: "tu-vazio" }, el("p", {}, g.erro)));
    } else if (!g.msgs.length) {
      lista.replaceChildren(el("li", { class: "tu-vazio" }, el("p", {}, g.carregando ? tx("tunelCarregando") : tx("tunelSemMensagens")), el("p", { class: "tu-vazio-sub" }, tx("tunelSemMensagensDica"))));
    } else {
      lista.replaceChildren(...g.msgs.map(linhaMensagemTunel));
      if (perto || !lista.dataset.rolou) { lista.scrollTop = lista.scrollHeight; lista.dataset.rolou = "1"; }
    }
    if (conexao.fora) pintarOffline(lista);
  }

  // destino do campo: refeito só quando os membros mudam (mantém a escolha)
  const sel = $("#tu-para");
  const sigSel = JSON.stringify([g.canal, membros.map((x) => rotuloMembro(x)), idiomaAtual()]);
  if (sel.dataset.sig !== sigSel) {
    const antes = sel.value;
    sel.dataset.sig = sigSel;
    sel.replaceChildren(el("option", { value: "todos" }, tx("tunelTodosDoCanal")), ...membros.map((x) => el("option", { value: x }, rotuloMembro(x))));
    sel.value = [...sel.options].some((o) => o.value === antes) ? antes : "todos";
  }
  const semCanal = !c;
  for (const n of [sel, $("#tu-texto"), $("#tu-enviar")]) n.disabled = semCanal || conexao.fora;
}

async function enviarTunel() {
  const g = tunel.gaveta;
  const campo = $("#tu-texto");
  const erro = $("#tu-erro");
  const texto = campo.value.trim();
  if (!texto || g.canal == null) { campo.focus(); return; }
  const para = $("#tu-para").value;
  const btn = $("#tu-enviar"), fica = ondeEstou();
  btn.disabled = true;
  erro.hidden = true;
  try {
    await api("POST", "/api/tunel/mensagens", { canal_id: g.canal, para: para === "todos" ? null : para, texto });
  } catch (e) {
    erro.textContent = e.message;
    erro.hidden = false;
    btn.disabled = false;
    if (fica()) campo.focus();
    return;
  }
  btn.disabled = false;
  campo.value = "";
  if (fica()) campo.focus();
  g.sig = "";
  await carregarThreadTunel();
  $("#tu-thread").scrollTop = $("#tu-thread").scrollHeight;
  sincronizarTerminais();
}

$("#tu-form").addEventListener("submit", (ev) => { ev.preventDefault(); enviarTunel(); });
$("#tu-texto").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey && !ev.ctrlKey && !ev.altKey && !ev.isComposing) { ev.preventDefault(); enviarTunel(); }
  else if (ev.key === "Escape") { ev.preventDefault(); fecharGavetaTunel(); }
});
$("#tu-texto").addEventListener("input", () => { $("#tu-erro").hidden = true; });
$("#tu-pausar").addEventListener("click", () => { const c = canalPorId(tunel.gaveta.canal); if (c) pausarCanal(c.id, !c.pausado); });
ligarBotaoMenu($("#tu-mais"), () => {
  const c = canalPorId(tunel.gaveta.canal);
  return c ? { itens: itensMenuCanal(c, tunel.gaveta.tid), titulo: c.nome } : null;
});
$("#tu-canais").addEventListener("keydown", (ev) => {
  const bs = $$(".tu-canal", ev.currentTarget);
  const i = bs.indexOf(document.activeElement);
  if (i < 0 || (ev.key !== "ArrowRight" && ev.key !== "ArrowLeft")) return;
  ev.preventDefault();
  const alvo = bs[(i + (ev.key === "ArrowRight" ? 1 : -1) + bs.length) % bs.length];
  alvo.click();
  requestAnimationFrame(() => $(".tu-canal[aria-selected='true']")?.focus());
});

// ---- itens no menu da aba e no Ctrl+K -----------------------------------------------------------------
function itensTunelDaAba(t) {
  if (t.info.modo === "shell") return [];
  const canais = canaisDaAba(t);
  const n = pendentesDaAba(t);
  const tid = t.info.tid;
  return [
    { separador: true },
    { rotulo: tx("tunelConectarA"), icone: "tunel", desabilitado: !abaLigavel(t), acao: () => abrirConectarTunel(tid), restaurarFoco: false },
    canais.length === 1 ? { rotulo: tx("tunelAbrirConversaDe", { nome: canais[0].nome }), icone: "tunel-msg", atalho: "Ctrl Shift U", acao: () => abrirGavetaTunel(canais[0].id, { tid }), restaurarFoco: false } : null,
    canais.length > 1 ? { rotulo: tx("tunelAbrirConversa"), icone: "tunel-msg", filhos: canais.map((c) => ({ rotulo: c.nome, icone: "tunel", acao: () => abrirGavetaTunel(c.id, { tid }), restaurarFoco: false })) } : null,
    n ? { rotulo: txp("tunelVerFila", n), icone: "inbox", acao: () => abrirPopTunel(tid, null), restaurarFoco: false } : null,
  ];
}

function acoesTunelPaleta() {
  const t = estado.terminais.get(estado.abaAtiva);
  const itens = [];
  const busca = tx("tunelBusca");
  if (t && abaLigavel(t)) itens.push({ rotulo: tx("tunelConectarA"), sub: tituloPartida(t), icone: "tunel", busca, acao: () => abrirConectarTunel(t.info.tid) });
  itens.push({ rotulo: tunel.gaveta.aberta ? tx("tunelEsconderGaveta") : tx("tunelMostrarGaveta"), icone: "tunel-msg", atalho: "Ctrl Shift U", busca, acao: () => alternarGavetaTunel() });
  for (const c of tunel.canais.values()) {
    if (!membrosVivosCanal(c).length) continue;
    itens.push({ rotulo: tx("tunelCanalPaleta", { nome: c.nome }), sub: txp("tunelNAbas", c.n_membros), icone: "tunel", busca, acao: () => abrirGavetaTunel(c.id) });
  }
  for (const x of estado.terminais.values()) {
    const n = pendentesDaAba(x);
    if (n) itens.push({ rotulo: txp("tunelFilaDe", n, { aba: tituloPartida(x) }), icone: "inbox", busca, acao: () => { ativarAba(x.info.tid, { focarTerminal: false }); requestAnimationFrame(() => abrirPopTunel(x.info.tid, null)); } });
  }
  return itens;
}

// ---- Preferências › Túnel: registro global no Cursor Agent e no Gemini CLI ----------------------------
const REGISTROS_TUNEL = [{ cli: "cursor", nome: "Cursor Agent" }, { cli: "gemini", nome: "Gemini CLI" }];

async function carregarRegistrosTunel() {
  await Promise.all(REGISTROS_TUNEL.map(async ({ cli }) => {
    try {
      tunel.registros[cli] = await api("GET", `/api/tunel/${cli}`);
    } catch (e) {
      tunel.registros[cli] = e.status === 404 || e.rotaAusente ? { ausente: true } : { erro: e.message };
    }
  }));
}

function itensTunelPreferencias() {
  const itens = [];
  for (const { cli, nome } of REGISTROS_TUNEL) {
    const r = tunel.registros[cli];
    if (r?.ausente) continue;
    if (!r) { itens.push({ rotulo: tx("tunelRegistrarEm", { nome }), icone: "plug", desabilitado: true, selo: { texto: tx("tunelVerificando") } }); continue; }
    if (r.erro) { itens.push({ rotulo: tx("tunelRegistrarEm", { nome }), icone: "plug", desabilitado: true, selo: { texto: tx("tunelIndisponivel"), tom: "erro", dica: r.erro }, dica: r.erro }); continue; }
    if (r.invalido) { itens.push({ rotulo: tx("tunelRegistrarEm", { nome }), icone: "plug", desabilitado: true, selo: { texto: tx("tunelJsonInvalido"), tom: "erro" }, dica: tx("tunelJsonInvalidoDica", { caminho: r.caminho }) }); continue; }
    const dica = tx("tunelRegistroDica", { caminho: r.caminho });
    if (r.registrado && r.atualizado) {
      itens.push({ rotulo: tx("tunelRemoverDe", { nome }), icone: "trash", selo: { texto: tx("tunelRegistrado"), tom: "ok", icone: "check" }, dica, acao: () => registrarTunel(cli, nome, false) });
    } else if (r.registrado) {
      itens.push({ rotulo: tx("tunelAtualizarEm", { nome }), icone: "refresh", selo: { texto: tx("tunelDesatualizado") }, dica, acao: () => registrarTunel(cli, nome, true) });
      itens.push({ rotulo: tx("tunelRemoverDe", { nome }), icone: "trash", dica, acao: () => registrarTunel(cli, nome, false) });
    } else {
      itens.push({ rotulo: tx("tunelRegistrarEm", { nome }), icone: "plug", selo: { texto: tx("tunelNaoRegistrado") }, dica, acao: () => registrarTunel(cli, nome, true) });
    }
  }
  return itens.length ? [{ separador: true }, { titulo: tx("tunel") }, ...itens] : [];
}

async function registrarTunel(cli, nome, registrar) {
  let r;
  try {
    r = await api(registrar ? "POST" : "DELETE", `/api/tunel/${cli}`);
  } catch (e) {
    toast(e.message, "erro", { duracao: 7000 });
    carregarRegistrosTunel();
    return;
  }
  tunel.registros[cli] = r;
  const sub = r.backup ? tx("tunelCopiaEm", { caminho: r.backup }) : r.mudou === false ? tx("tunelNadaMudou") : r.caminho;
  toast(registrar ? tx("tunelRegistradoEm", { nome }) : tx("tunelRemovidoDe", { nome }), "ok", { duracao: 5200, sub });
}


/** Idioma novo: a thread vem de novo (de_rotulo é traduzido pelo servidor), popover e seletor repintam. */
function tunelAoMudarIdioma() {
  const g = tunel.gaveta;
  g.sig = "";
  $("#tu-canais").dataset.sig = "";
  $("#tu-para").dataset.sig = "";
  for (const s of $$(".aba-tun")) delete s.dataset.sig;
  if (g.aberta) { renderGavetaTunel(); carregarThreadTunel(); }
  if (tunel.pop) { pintarPopTunel(); carregarPopTunel(); }
  if ($("#dlg-tunel-conectar").open) abrirConectarTunel(conectarTunel.origem);
}

// =========================================================================
// paleta de comandos (Ctrl+K): Projetos, abas abertas, conversas recentes e ações numa caixa só
// =========================================================================
const dlgPaleta = $("#dlg-paleta");
const campoPaleta = $("#paleta-q");
const paleta = { itens: [], ativo: 0, conversasEm: 0, carregando: false };

function abrirPaleta(q = "") {
  if (dlgPaleta.open) { campoPaleta.focus(); campoPaleta.select(); return; }
  fecharMenuContexto(false);
  campoPaleta.value = q;
  paleta.ativo = 0;
  dlgPaleta.showModal();
  renderPaleta();
  campoPaleta.focus();
  carregarConversasPaleta();
}
$("#btn-paleta").addEventListener("click", () => abrirPaleta());

/** Conversas de todos os Projetos para a paleta (no máximo uma vez por minuto; o polling cuida do atual). */
async function carregarConversasPaleta() {
  if (paleta.carregando || Date.now() - paleta.conversasEm < 60000) return;
  paleta.carregando = true;
  try {
    for (const h of estado.hubs) {
      try {
        const lista = await api("GET", `/api/hubs/${h.id}/sessoes?externas=true&arquivadas=false`);
        for (const s of lista) { s._hub = h.id; estado.cacheSessoes.set(s.session_id, s); }
      } catch {}
    }
    paleta.conversasEm = Date.now();
  } finally {
    paleta.carregando = false;
  }
  if (dlgPaleta.open) renderPaleta({ manterAtivo: true });
}

function acoesPaleta() {
  const h = hubAlvo();
  const itens = [];
  if (h) {
    const lista = estado.clis.length ? estado.clis : [{ id: CLI_PADRAO, nome: "Claude Code", disponivel: true }];
    for (const c of lista) {
      if (c.disponivel === false) continue;
      itens.push({ rotulo: tx("novaConversa3", { nome: c.nome }), sub: h.nome, glifo: { cli: c.id, nome: c.nome }, busca: tx("novaConversaAgente", { nome: c.nome, v: c.comando || "" }),
        atalho: c.id === cliPreferido(h.id) ? "Ctrl T" : null, acao: () => abrirTerminal("novo", null, h.id, { cli: c.id }) });
    }
    itens.push({ rotulo: tx("terminalPastaProjeto"), sub: h.nome, icone: "terminal", busca: tx("shellPowershell"), acao: () => abrirTerminal("shell", null, h.id) });
  }
  itens.push(...acoesGrupoPaleta());
  itens.push(...acoesTunelPaleta());
  if (window.Torre) itens.push(...window.Torre.acoesPaleta());
  if (estado.terminais.has(estado.abaAtiva)) itens.push({ rotulo: tx("tpPaleta"), icone: "torre", busca: tx("twPaletaBusca"), acao: () => mostrarBordo("torre") });
  if (window.OpenBot) itens.push(...window.OpenBot.acoesPaleta());
  if (window.Distribuir) itens.push(...window.Distribuir.acoesPaleta());
  itens.push(
    { rotulo: bordo.aberto ? tx("bordoOcultar") : tx("bordoMostrar"), icone: "files", atalho: "Ctrl Shift E", busca: tx("bordoBusca"), acao: () => alternarGaveta() },
    ...((() => {
      const t = estado.terminais.get(estado.abaAtiva);
      if (typeof Chat === "undefined" || !t || !(Chat.pode(t) || Chat.ligado(t))) return [];
      return [{ rotulo: Chat.ligado(t) ? tx("chatPaletaDesligar") : tx("chatPaletaLigar"), icone: "text-search", atalho: "Ctrl Shift M",
        busca: tx("chatPaletaBusca"), acao: () => { Compositor.montar(t); Chat.alternar(t); } }];
    })()),
    { rotulo: tx("bordoIrAnexos"), icone: "files", busca: tx("bordoBusca"), acao: () => abrirBordoEm("anexos") },
    { rotulo: tx("bordoIrRecap"), icone: "files", busca: tx("bordoBusca"), acao: () => abrirBordoEm("recap") },
    { rotulo: tx("gitPaleta"), icone: "branch", busca: `${tx("bordoBusca")} git diff status`, acao: () => { const t = estado.terminais.get(estado.abaAtiva); abrirBordoEm("git"); if (t) conferirGit(t); } },
    ...(vozApp.st ? [{
      rotulo: vozLigada() ? tx("vozPaletaDesligar") : tx("vozPaletaLigar"), icone: "mic", busca: tx("vozPaletaBusca"),
      atalho: vozLigada() ? rotuloTeclaVoz() : null, acao: () => vozDefinirLigada(!vozLigada()),
    }] : []),
    { rotulo: tx("buscarConversas"), icone: "text-search", atalho: "Ctrl Shift F", busca: tx("procurarTexto"), acao: (q) => { if (q) campoBusca.value = q; abrirBusca(); } },
    { rotulo: tx("proximaAbaAguardandoVoce"), icone: "arrow-right", atalho: "Ctrl Shift A", busca: `${tx("filaEsperando")} ${tx("buscaAtencao")}`, acao: () => irParaProximaAguardando() },
    ...(contarEstados(estado.terminais.values()).pronto
      ? [{ rotulo: tx("marcarTodasVistas"), icone: "check-circle", busca: tx("marcarTodasVistasBusca"), acao: () => marcarTodasVistas() }] : []),
    ...(estado.terminais.has(estado.abaAtiva) && codigoPartida(estado.terminais.get(estado.abaAtiva)) === "erro"
      ? [{ rotulo: tx("dispensarErro"), icone: "check", busca: tx("dispensarErroDica"), acao: () => dispensarErro(estado.terminais.get(estado.abaAtiva)) }] : []),
    { rotulo: temaAtual() === "claro" ? tx("temaEscuro") : tx("temaClaro"), icone: temaAtual() === "claro" ? "moon" : "sun", busca: tx("alternarTemaAparencia"), acao: () => aplicarTema(temaAtual() === "claro" ? "escuro" : "claro", true) },
    { rotulo: tx("adicionarProjeto"), icone: "folder-plus", busca: tx("novoProjetoPasta"), acao: () => abrirDialogoHub(null) },
    { rotulo: tx("preferencias"), icone: "gear", busca: tx("preferenciasBusca"), acao: () => { const recolhida = lateralRecolhida(); if (recolhida) recolherLateral(false, { focar: false }); setTimeout(() => $("#btn-preferencias").click(), recolhida ? 300 : 0); } },
    { rotulo: tx("atalhosTeclado"), icone: "keyboard", busca: tx("teclasAjuda"), acao: () => $("#dlg-atalhos").showModal() },
  );
  return itens;
}

/** Ações de grupo na paleta: layouts, novo grupo, mover, renomear, desagrupar, destacar/trazer de volta. */
function acoesGrupoPaleta() {
  const g = estado.abaAtiva === "painel" ? null : grupoDaVista();
  const t = estado.terminais.get(estado.abaAtiva);
  const itens = [];
  const cmd = (rotulo, icone, busca, acao, atalho = null) => itens.push({ rotulo, icone, busca, acao, atalho });
  for (const k of ORDEM_LAYOUTS) {
    if ((g ? g.layout : "1") === k || (!g && k === "1") || (!t && !g)) continue;
    cmd(tx("layoutNome", { nome: LAYOUTS[k].rotulo }), LAYOUTS[k].icone, tx("buscaLayout"),
      () => (g ? mudarLayout(g.id, k) : dividir(k, { alternar: false })), k === "2" ? "Ctrl \\" : k === "2x2" ? "Ctrl Shift \\" : null);
  }
  if (t && !MODO_JANELA) {
    if (!g) cmd(tx("novoGrupoComEstaAba"), "columns", tx("buscaGrupo"), () => novoGrupoCom([t.info.tid], { foco: t.info.tid }));
    for (const x of gruposOrdenados()) {
      if (x === grupoDaAba(t.info.tid) || !membrosVivos(x).length) continue;
      cmd(tx("moverAbaParaGrupo", { nome: x.nome }), "folder-move", tx("buscaGrupo"), () => moverParaGrupo(t.info.tid, x.id));
    }
  }
  if (g && !MODO_JANELA) {
    cmd(tx("renomearGrupoNome", { nome: g.nome }), "edit", tx("buscaGrupo"), () => renomearGrupoAba(g.id));
    cmd(tx("desagruparNome", { nome: g.nome }), "ungroup", tx("buscaGrupo"), () => desagrupar(g.id));
  }
  if (MODO_JANELA) cmd(tx("trazerDeVolta"), "trazer", tx("buscaJanela"), () => trazerDeVolta(MODO_JANELA.id), "Ctrl Shift D");
  else if (g?.destacado) {
    cmd(tx("focarJanela"), "external", tx("buscaJanela"), () => focarJanela({ gid: g.id }));
    cmd(tx("trazerDeVolta"), "trazer", tx("buscaJanela"), () => trazerDeVolta(g.janela_id));
  } else if (g || t) {
    cmd(tx("destacarNovaJanela"), "external", tx("buscaJanela"), () => destacarVistaAtual(), "Ctrl Shift D");
  }
  return itens;
}

/** Nota de casamento: 0 começa o rótulo, 1 começa uma palavra, 2 contém; null = não casa. */
function notaPaleta(item, termos) {
  if (!termos.length) return 3;
  const rot = normalizar(item.rotulo);
  const tudo = `${rot} ${normalizar(item.sub || "")} ${normalizar(item.busca || "")}`;
  if (!termos.every((x) => tudo.includes(x))) return null;
  const q = termos.join(" ");
  if (rot.startsWith(q)) return 0;
  if (rot.includes(` ${q}`) || rot.includes(`▸ ${q}`)) return 1;
  return 2;
}

function fontesPaleta() {
  const abertas = new Set([...estado.terminais.values()].map((t) => t.info.session_id).filter(Boolean));
  const abas = partidasOrdenadas().map(({ t, k }) => ({
    secao: tx("abasAbertas2"), rotulo: tituloPartida(t), sub: [t.info.hub_nome, grupoDaAba(t.info.tid)?.nome].filter(Boolean).join(" · "), codigo: k, acesa: ehN1(k),
    // busca por código, rótulo e nível ("atenção" acha N1 e N2; "prontas" acha PRONTO)
    busca: `${ESTADOS[k].codigo} ${ESTADOS[k].rotulo} ${nivelDe(k) <= 2 ? tx("buscaAtencao") : ""} ${k === "pronto" ? tx("buscaProntas") : ""} ${nomeAgente(t)}`, acao: () => ativarAba(t.info.tid),
  }));
  const projetos = estado.hubs.map((h) => ({ secao: tx("projetos2"), rotulo: h.nome, sub: caminhoCurto(h.pasta), icone: "folder", busca: h.pasta, acao: () => selecionarHub(h.id) }));
  const vistos = new Set();
  const conversas = [...estado.cacheSessoes.values()]
    .filter((s) => s._hub != null && s.titulo && !s.arquivada && !abertas.has(s.session_id) && !vistos.has(s.session_id) && vistos.add(s.session_id))
    .sort((a, b) => String(b.ultimo_evento_em || "").localeCompare(String(a.ultimo_evento_em || "")))
    .map((s) => {
      const h = estado.hubs.find((x) => x.id === s._hub);
      return {
        secao: tx("conversasRecentes"), rotulo: s.titulo, sub: h?.nome || "", glifo: { cli: s.cli || CLI_PADRAO }, quando: s.ultimo_evento_em,
        busca: s.session_id, acao: async () => { if (estado.hubAtual?.id !== s._hub) await selecionarHub(s._hub); abrirLeitor(s.session_id, s._hub); },
      };
    });
  const acoes = acoesPaleta().map((a) => ({ ...a, secao: tx("acoes") }));
  // grupos de abas: ir ao grupo (a aba de um grupo já leva a ele; aqui o grupo como um todo)
  const grupos = gruposOrdenados().filter((g) => membrosVivos(g).length).map((g) => {
    const ts = membrosVivos(g).map((m) => estado.terminais.get(m.tid));
    const pior = piorCodigo(ts);
    const k = nivelDe(pior) <= 2 ? pior : null;
    const resumo = resumoGrupo(ts, " · ");
    return {
      secao: tx("gruposAbas"), rotulo: `${g.nome} ×${ts.length}`, sub: [g.destacado ? tx("emOutraJanela") : LAYOUTS[g.layout]?.rotulo || "", resumo].filter(Boolean).join(" · "),
      ...(k ? { codigo: k } : { icone: LAYOUTS[g.layout]?.icone || "grid" }), busca: tx("buscaGrupo"), acao: () => ativarGrupo(g.id),
    };
  });
  if (MODO_JANELA) return { abas, grupos: [], acoes, projetos: [], conversas: [] };
  return { abas, grupos, acoes, projetos, conversas };
}

function renderPaleta({ manterAtivo = false } = {}) {
  const q = campoPaleta.value.trim();
  const termos = normalizar(q).split(/\s+/).filter(Boolean);
  const f = fontesPaleta();
  const limite = termos.length ? { abas: 8, grupos: 6, acoes: 8, projetos: 6, conversas: 10 } : { abas: 12, grupos: 6, acoes: 8, projetos: 8, conversas: 6 };
  const ordem = termos.length ? ["abas", "grupos", "projetos", "conversas", "acoes"] : ["abas", "grupos", "acoes", "projetos", "conversas"];
  const itens = [];
  for (const chave of ordem) {
    const casados = f[chave].map((x) => ({ x, n: notaPaleta(x, termos) })).filter((y) => y.n !== null);
    if (termos.length) casados.sort((a, b) => a.n - b.n);
    for (const { x } of casados.slice(0, limite[chave])) itens.push(x);
  }
  if (q) itens.push({ secao: tx("buscar"), rotulo: tx("buscarTodasConversas", { q }), icone: "text-search", atalho: "Ctrl Shift F", acao: () => { campoBusca.value = q; pesquisa.escopo = "todos"; abrirBusca(); } });
  paleta.itens = itens;
  if (!manterAtivo || paleta.ativo >= itens.length) paleta.ativo = 0;
  const lista = $("#paleta-lista");
  const nos = [];
  let secao = null;
  itens.forEach((x, i) => {
    if (x.secao !== secao) {
      secao = x.secao;
      nos.push(el("div", { class: "paleta-secao", role: "presentation" }, secao));
    }
    const lead = x.lead ? x.lead() : x.codigo ? celulaCodigo(x.codigo)
      : x.glifo ? glifoAgente(x.glifo) : icone(x.icone || "arrow-right");
    const op = el("div", {
      class: "paleta-op" + (x.secao === tx("conversasRecentes") ? " ag-mono" : ""), role: "option", id: `paleta-op-${i}`, "aria-selected": i === paleta.ativo ? "true" : "false", "data-i": String(i),
    },
      el("span", { class: "paleta-lead" }, lead),
      el("span", { class: "paleta-rot" }, x.rotulo),
      x.sub ? el("span", { class: "paleta-sub" }, x.sub) : null,
      x.quando ? el("span", { class: "paleta-quando" }, tempoCurto(x.quando)) : null,
      x.atalho ? el("kbd", {}, CO_MAC.tecla(x.atalho)) : null);
    op.addEventListener("pointermove", () => { if (paleta.ativo !== i) marcarPaleta(i, false); });
    op.addEventListener("click", () => executarPaleta(i));
    nos.push(op);
  });
  if (!itens.length) nos.push(el("p", { class: "paleta-vazia" }, tx("digiteBuscarProjetosAbasConversas")));
  lista.replaceChildren(...nos);
  marcarPaleta(paleta.ativo, true);
}

function marcarPaleta(i, rolar = true) {
  paleta.ativo = i;
  for (const op of $$(".paleta-op", dlgPaleta)) op.setAttribute("aria-selected", Number(op.dataset.i) === i ? "true" : "false");
  const atual = $(`#paleta-op-${i}`);
  if (atual) {
    campoPaleta.setAttribute("aria-activedescendant", atual.id);
    if (rolar) atual.scrollIntoView({ block: "nearest" });
  } else campoPaleta.removeAttribute("aria-activedescendant");
}

function executarPaleta(i) {
  const x = paleta.itens[i];
  if (!x) return;
  const q = campoPaleta.value.trim();
  dlgPaleta.close();
  x.acao(q);
}

campoPaleta.addEventListener("input", () => renderPaleta());
campoPaleta.addEventListener("keydown", (ev) => {
  const n = paleta.itens.length;
  if (ev.key === "ArrowDown") { ev.preventDefault(); if (n) marcarPaleta((paleta.ativo + 1) % n); }
  else if (ev.key === "ArrowUp") { ev.preventDefault(); if (n) marcarPaleta((paleta.ativo - 1 + n) % n); }
  else if (ev.key === "Enter") { ev.preventDefault(); executarPaleta(paleta.ativo); }
});
dlgPaleta.addEventListener("click", (ev) => { if (foraDaCaixa(dlgPaleta, ev)) dlgPaleta.close(); });

// =========================================================================
// partida
// =========================================================================
ligarBotaoMenu($("#btn-preferencias"), () => ({ itens: itensPreferencias(), titulo: tx("preferencias") }));
// status do registro no Cursor/Gemini: relido quando o mouse ou o foco chegam ao botão (o menu é montado na hora)
$("#btn-preferencias").addEventListener("pointerenter", () => carregarRegistrosTunel());
$("#btn-preferencias").addEventListener("focus", () => carregarRegistrosTunel());
$("#conexao-tentar").addEventListener("click", () => { conexao.tentativa = 0; conexao.verificar(); });

// =========================================================================
// avisos fora do app: ponte nativa (pywebview js_api), notificação do navegador e som próprio
//   fable-estados §4. A janela que HOSPEDA a aba relata a transição (notificarTransicao); quem decide
//   se avisa é o Python (co/avisos.py: foco em qualquer janela do Cais, flash da barra de tarefas, toast
//   agrupado). No modo navegador, a Notification API (se o usuário permitiu) faz o papel do toast.
// =========================================================================
const nativo = {
  tituloEnviado: "",
  seloEnviado: "", // `${n}|${descrição}` aceito pelo Python
  seloForcar: false,
  vistos: new Map(), // tid -> chave do N1 já relatado como visto (um POST de ponte por episódio)
  api() { return window.pywebview?.api || null; },
  /** Chamada à ponte sem nunca lançar (método ausente, janela fechando, ponte ainda não pronta). */
  chamar(metodo, ...args) {
    const a = this.api();
    if (!a || typeof a[metodo] !== "function") return null;
    try {
      const r = a[metodo](...args);
      return r && typeof r.then === "function" ? r.catch(() => null) : Promise.resolve(r);
    } catch { return null; }
  },
  /** O pywebview não espelha document.title na janela nativa: vai por set_title (título, Alt+Tab, barra). */
  titulo(texto) {
    if (!texto || texto === this.tituloEnviado) return;
    if (this.chamar("titulo", texto)) this.tituloEnviado = texto;
  },
  /** Selo numérico no botão da barra de tarefas (co/selo.py). Modo navegador: sem ponte, não faz nada.
   * Dedup por número + descrição (a frase acessível acompanha o idioma). Só fica "enviado" se o Python
   * aceitou ("ok"/"repetido"); "" (sem hwnd, botão ainda não criado, TaskbarList indisponível) pede de novo
   * na próxima pintura. `seloForcar` (foco da janela): reaplica mesmo repetido, porque o overlay se perde
   * quando o Explorer reinicia ou quando a aplicação na thread do selo falhou depois do "ok". */
  selo(n) {
    const desc = n ? txp("seloPrecisam", n) : "";
    const chave = `${n}|${desc}`;
    if (chave === this.seloEnviado && !this.seloForcar) return;
    const r = this.chamar("selo", n, desc, this.seloForcar);
    if (!r) return;
    this.seloForcar = false;
    this.seloEnviado = chave; // otimista enquanto a resposta não chega
    r.then((ok) => { if (!ok && this.seloEnviado === chave) this.seloEnviado = ""; });
  },
};
window.addEventListener("pywebviewready", () => {
  nativo.tituloEnviado = ""; nativo.seloEnviado = "";
  nativo.titulo(document.title); atualizarTituloJanela();
});

/** Alguma janela do Cais em primeiro plano? Nativo: pergunta ao Python (vale para as destacadas também). */
async function appEmFoco() {
  const r = nativo.chamar("foco");
  if (r) {
    const v = await Promise.race([r, new Promise((ok) => setTimeout(() => ok(null), 400))]);
    if (typeof v === "boolean") return v;
  }
  return document.hasFocus();
}

/** Forma plural "other" crua de uma chave ("{n} conversas terminaram"): o Python troca o {n} ao agrupar. */
function modeloPlural(chave) {
  const d = I18N.dicionario(idiomaAtual())?.[chave] ?? I18N.dicionario(I18N.PADRAO)?.[chave];
  return d && typeof d === "object" ? (d.other ?? Object.values(d).pop()) : (d || "");
}

function dadosAviso(t, tipo) {
  const rot = tituloPartida(t);
  const det = detalheCurto(t, 160);
  return {
    tipo, tid: t.info.tid, chave: chaveAvisoN1(t),
    titulo: tipo === "n1" ? fraseN1(t) : tx("terminouAnuncio", { rot }),
    corpo: [t.info.hub_nome, tipo === "n1" ? det : ""].filter(Boolean).join(" · "),
    varios: modeloPlural(tipo === "n1" ? "conversasAguardamVoce" : "conversasTerminaram"),
    ...(tipo === "n1" ? { lembrete: tx("aindaPrecisaVoce", { rot }), varios_lembrete: modeloPlural("conversasAindaPrecisam") } : {}),
  };
}

/** Transição relatada por notificarTransicao (a aba não está à vista). Som e aviso fora do app. */
function avisarFora(t, tipo) {
  som.aoTransitar(tipo === "n1" ? "precisa" : "terminou");
  const dados = dadosAviso(t, tipo);
  // janela nativa: o Python decide (foco, junção, teto e o lembrete único de 5 min)
  if (nativo.chamar("avisar", dados)) { nativo.vistos.delete(t.info.tid); return; }
  notificacaoNavegador.avisar(dados);
  if (tipo === "n1") lembreteNavegador.armar(t, dados);
}

/** N1 que segue no mesmo episódio e ninguém visitou (o toast fixo dele ainda está de pé). */
function n1SemVisita(tid, chave) {
  const t = estado.terminais.get(tid);
  return !!t && ehN1(codigoPartida(t)) && chaveAvisoN1(t) === chave && estado.avisoN1.get(tid) === chave;
}

/** O lembrete de N1 saiu (Python, co/avisos.py): a janela que hospeda a aba toca o som, pela preferência. */
window.caisLembrete = (tid) => {
  const t = estado.terminais.get(tid);
  if (t && ehN1(codigoPartida(t))) som.aoTransitar("precisa");
};

/** O Python pergunta, na hora do lembrete, se o episódio `chave` segue de pé nesta janela (a que relatou): mesma
 * aba, mesmo N1 e nenhuma visita/resolução registrada. False cancela toast, flash e som (cancelamento perdido no
 * caminho da ponte). Não exige o toast fixo: o grupo pode ter sido destacado depois do aviso. */
window.caisN1Pendente = (tid, chave) => {
  const t = estado.terminais.get(tid);
  return !!t && ehN1(codigoPartida(t)) && chaveAvisoN1(t) === chave && nativo.vistos.get(tid) !== chave;
};

// ---- modo navegador: o mesmo lembrete único de 5 min (no nativo é o Python, sem estrangulamento de timer) ---
const LEMBRETE_N1_MS = 5 * 60 * 1000;
const lembreteNavegador = {
  timers: new Map(), // tid -> {chave, timer}
  lembrados: new Map(), // tid -> chave do episódio já lembrado ou visto
  armar(t, dados) {
    const tid = t.info.tid;
    const chave = dados.chave;
    if (this.lembrados.get(tid) === chave || this.timers.get(tid)?.chave === chave) return;
    this.cancelar(tid, false);
    const timer = setTimeout(() => {
      this.timers.delete(tid);
      this.lembrados.set(tid, chave);
      if (!n1SemVisita(tid, chave) || document.hasFocus()) return;
      som.aoTransitar("precisa");
      if (notificacaoNavegador.permitida()) {
        notificacaoNavegador.alvo = tid;
        notificacaoNavegador.mostrar(dados.lembrete || dados.titulo, dados.corpo, "cais-lembrete");
      }
    }, LEMBRETE_N1_MS);
    this.timers.set(tid, { chave, timer });
  },
  /** Visto (marca o episódio) ou saiu de N1 (`marcar` false: o próximo episódio lembra de novo). */
  cancelar(tid, marcar = true) {
    const r = this.timers.get(tid);
    if (r) { clearTimeout(r.timer); this.timers.delete(tid); if (marcar) this.lembrados.set(tid, r.chave); }
  },
  esquecer(tid) { this.cancelar(tid, false); this.lembrados.delete(tid); },
};

// ---- modo navegador: Notification API (só com permissão dada num gesto, nas preferências) ------------
const notificacaoNavegador = {
  pronto: [], timer: 0, ult: 0,
  disponivel: () => typeof window.Notification === "function" && !window.pywebview,
  permitida() { return this.disponivel() && Notification.permission === "granted"; },
  async pedir() {
    if (!this.disponivel()) return;
    try { await Notification.requestPermission(); } catch { /* bloqueado pelo navegador */ }
    toast(this.permitida() ? tx("notifNavegadorLigadas") : tx("notifNavegadorNegadas"), this.permitida() ? "ok" : "aviso", { duracao: 4000 });
  },
  mostrar(titulo, corpo, tag) {
    try {
      const n = new Notification(titulo, { body: corpo || "", tag, silent: true });
      n.onclick = () => { window.focus(); if (this.alvo && estado.terminais.has(this.alvo)) ativarAba(this.alvo); n.close(); };
    } catch { /* sem suporte */ }
  },
  avisar(d) {
    if (!this.permitida() || document.hasFocus()) return;
    if (d.tipo === "n1") { this.alvo = d.tid; this.mostrar(d.titulo, d.corpo, "cais-n1"); return; }
    // PRONTO: agrupa 10 s, no máximo uma a cada 30 s (fable-estados §4.4)
    this.pronto.push(d);
    if (this.timer) return;
    const espera = Math.max(10000, this.ult + 30000 - Date.now());
    this.timer = setTimeout(() => {
      this.timer = 0;
      const itens = this.pronto.filter((x) => codigoPartida(estado.terminais.get(x.tid) || { info: {} }) === "pronto");
      this.pronto = [];
      if (!itens.length || document.hasFocus()) return;
      this.ult = Date.now();
      this.alvo = itens[0].tid;
      if (itens.length === 1) this.mostrar(itens[0].titulo, itens[0].corpo, "cais-pronto");
      else this.mostrar(txp("conversasTerminaram", itens.length), itens.map((x) => tituloPartida(estado.terminais.get(x.tid))).join(" · "), "cais-pronto");
    }, espera);
  },
};

// ---- som próprio (WebAudio, sintetizado; nenhum arquivo) ------------------------------------------------
//   Identidade: cais/porto — o sino de embarque de um painel de portões, tocado de leve. Desenho em
//   DESIGN.md (seção Som). Parciais = [razão da frequência, ganho relativo, fração do decaimento].
//   (a) "Precisa de você": duas batidas de sino suave subindo uma quinta justa (Mi5 → Si5). Os parciais
//       2,76 e 5,40 são os de uma barra/sino livre (inarmônicos leves: dão o "metal" sem estridência) e
//       somem antes da fundamental; um passa-baixa a 3,2 kHz tira o brilho. Ataque 8 ms, cauda ~0,6 s.
//   (b) "Terminou": um "toc" só, uma oitava abaixo da 1ª nota do sino (Mi4), curto como uma tecla de
//       marimba: parcial 3,93 (o da barra de madeira afinada) que morre em ~40 ms, ataque 4 ms, cauda 0,22 s.
const SOM_PRECISA = Object.freeze({
  notas: [{ f: 659.25, em: 0 }, { f: 987.77, em: 0.15 }], // Mi5 → Si5 (quinta justa ascendente)
  parciais: [[1, 1, 1], [2.756, 0.22, 0.45], [5.404, 0.07, 0.25]],
  ataque: 0.008, decaimento: 0.6, ganho: 0.30, passaBaixa: 3200,
});
const SOM_TERMINOU = Object.freeze({
  notas: [{ f: 329.63, em: 0 }], // Mi4
  parciais: [[1, 1, 1], [3.932, 0.28, 0.18], [9.538, 0.05, 0.08]],
  ataque: 0.004, decaimento: 0.22, ganho: 0.34, passaBaixa: 2400,
});
const SOM_INTERVALO_MS = 4000;          // anti-spam: no máximo 1 som a cada 4 s (entre janelas: localStorage)
const SOM_VOLUMES = { baixo: 0.35, medio: 0.6, alto: 0.9 };
const CHAVE_SOM = "cais-som";           // preferências (por aparelho): {precisa, terminou, volume}
const CHAVE_SOM_ULT = "cais-som-ult";   // instante do último som tocado por qualquer janela

const som = {
  ctx: null, pendente: null, timer: 0, ult: 0,
  // fonte: o servidor (GET/PUT /api/preferencias/som). A janela nativa roda em modo privado e muda de porta
  // a cada início, então o localStorage é só o espelho entre as janelas abertas desta execução.
  prefs() {
    let p = {};
    try { p = JSON.parse(armazenamento.ler(CHAVE_SOM) || "{}") || {}; } catch {}
    const modo = (v, padrao) => (["desligado", "semFoco", "sempre"].includes(v) ? v : padrao);
    // padrão: "precisa de você" só com o app sem foco; "terminou" desligado
    return { precisa: modo(p.precisa, "semFoco"), terminou: modo(p.terminou, "desligado"), volume: SOM_VOLUMES[p.volume] ? p.volume : "medio" };
  },
  definir(campo, valor) {
    const p = this.prefs();
    p[campo] = valor;
    armazenamento.gravar(CHAVE_SOM, JSON.stringify(p));
    api("PUT", "/api/preferencias/som", { [campo]: valor }).catch((e) => toast(e.message, "erro"));
  },
  async carregar() {
    try {
      const r = await api("GET", "/api/preferencias/som");
      if (r && typeof r === "object") armazenamento.gravar(CHAVE_SOM, JSON.stringify(r));
    } catch { /* backend antigo: fica o local */ }
  },
  contexto() {
    const C = window.AudioContext || window.webkitAudioContext;
    if (!C) return null;
    if (!this.ctx) { try { this.ctx = new C(); } catch { return null; } }
    if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
    return this.ctx;
  },
  /** Desenha um som (SOM_PRECISA/SOM_TERMINOU) agora. */
  tocar(desenho) {
    const ctx = this.contexto();
    // ainda "suspended" (nenhum gesto desde que abriu): agendar agora empilharia tudo para o primeiro clique
    if (!ctx || ctx.state !== "running") return false;
    const vol = SOM_VOLUMES[this.prefs().volume];
    const t0 = ctx.currentTime + 0.02;
    const filtro = ctx.createBiquadFilter();
    filtro.type = "lowpass";
    filtro.frequency.value = desenho.passaBaixa;
    filtro.Q.value = 0.5;
    filtro.connect(ctx.destination);
    let fim = t0;
    for (const nota of desenho.notas) {
      for (const [razao, ganho, fracao] of desenho.parciais) {
        const ini = t0 + nota.em;
        const dur = desenho.decaimento * fracao;
        const osc = ctx.createOscillator();
        const g = ctx.createGain();
        osc.type = "sine";
        osc.frequency.value = nota.f * razao;
        g.gain.setValueAtTime(0.0001, ini);
        g.gain.linearRampToValueAtTime(desenho.ganho * ganho * vol, ini + desenho.ataque);
        g.gain.exponentialRampToValueAtTime(0.0001, ini + desenho.ataque + dur);
        osc.connect(g).connect(filtro);
        osc.start(ini);
        osc.stop(ini + desenho.ataque + dur + 0.05);
        fim = Math.max(fim, ini + desenho.ataque + dur + 0.05);
      }
    }
    setTimeout(() => { try { filtro.disconnect(); } catch {} }, (fim - ctx.currentTime + 0.2) * 1000);
    return true;
  },
  /** Prévia ("Ouvir"): ignora preferências e anti-spam. */
  ouvir(qual) { this.tocar(qual === "terminou" ? SOM_TERMINOU : SOM_PRECISA); },
  /** Transição relatada: respeita a preferência, o foco e o intervalo mínimo (o mais urgente espera a vez). */
  async aoTransitar(qual) {
    const modo = this.prefs()[qual];
    if (modo === "desligado") return;
    if (modo === "semFoco" && await appEmFoco()) return;
    // daqui até o disparo é síncrono: numa rajada, as chamadas que voltaram do await passam aqui uma de cada
    // vez, e a primeira que toca já deixa this.ult (e o storage) marcado para as seguintes
    const falta = this.falta();
    if (falta <= 0) { this.disparar(qual); return; }
    // agrupa: dentro do intervalo, um só toca depois — "precisa de você" vence "terminou"
    if (this.pendente !== "precisa") this.pendente = qual;
    this.agendarPendente(falta);
  },
  /** ms até poder tocar de novo: o último som desta janela (memória: vale sem storage) ou de qualquer outra. */
  falta() {
    const ult = Math.max(Number(armazenamento.ler(CHAVE_SOM_ULT)) || 0, this.ult || 0);
    return ult + SOM_INTERVALO_MS - Date.now();
  },
  agendarPendente(falta) {
    if (this.timer) return;
    this.timer = setTimeout(() => {
      this.timer = 0;
      const resta = this.falta(); // outra janela pode ter tocado no intervalo: espera de novo
      if (resta > 0) { this.agendarPendente(resta); return; }
      const q = this.pendente;
      this.pendente = null;
      if (q) this.disparar(q);
    }, falta + 30);
  },
  disparar(qual) {
    if (!this.tocar(qual === "terminou" ? SOM_TERMINOU : SOM_PRECISA)) return;
    this.ult = Date.now();
    armazenamento.gravar(CHAVE_SOM_ULT, String(this.ult));
  },
};
// o AudioContext só sai de "suspended" num gesto: o primeiro clique ou tecla destrava (depois, toca sem gesto)
for (const ev of ["pointerdown", "keydown"]) window.addEventListener(ev, () => som.contexto(), { once: true, capture: true });

function itensSomPreferencias() {
  const p = som.prefs();
  const modos = (campo, qual) => [
    ...[["desligado", tx("somDesligado")], ["semFoco", tx("somSemFoco")], ["sempre", tx("somSempre")]].map(([v, r]) => ({
      rotulo: r, local: true, marcado: p[campo] === v, acao: () => som.definir(campo, v),
    })),
    { separador: true },
    { rotulo: tx("somOuvir"), icone: "play", local: true, acao: () => som.ouvir(qual) },
  ];
  const rotModo = (v) => ({ desligado: tx("somDesligado"), semFoco: tx("somSemFoco"), sempre: tx("somSempre") })[v];
  const itens = [
    { separador: true },
    { titulo: tx("somEAvisos") },
    { rotulo: tx("somPrecisa"), icone: "bell", local: true, dica: tx("somPrecisaDica"), selo: { texto: rotModo(p.precisa) }, filhos: modos("precisa", "precisa") },
    { rotulo: tx("somTerminou"), icone: "check", local: true, dica: tx("somTerminouDica"), selo: { texto: rotModo(p.terminou) }, filhos: modos("terminou", "terminou") },
    {
      rotulo: tx("somVolume"), icone: "volume", local: true, selo: { texto: tx(`somVolume_${p.volume}`) },
      filhos: Object.keys(SOM_VOLUMES).map((v) => ({
        rotulo: tx(`somVolume_${v}`), local: true, marcado: p.volume === v, acao: () => { som.definir("volume", v); som.ouvir("precisa"); },
      })),
    },
  ];
  if (notificacaoNavegador.disponivel() && estado.janelaNativa === false) {
    const st = Notification.permission;
    itens.push({
      rotulo: tx("notifNavegador"), icone: "monitor", local: true, dica: tx("notifNavegadorDica"),
      selo: { texto: st === "granted" ? tx("ligado") : st === "denied" ? tx("notifNavegadorBloqueadas") : tx("desligado"), tom: st === "granted" ? "ok" : undefined },
      desabilitado: st !== "default", acao: () => notificacaoNavegador.pedir(),
    });
  }
  return itens;
}

// =========================================================================
// voz (MVP): segurar uma tecla para falar → transcrição no próprio PC → comando ou ditado. Sem LLM.
//   Desligada (padrão) não custa nada: nenhuma chamada além do GET /api/voz da partida, e a tecla passa
//   direto para o terminal. Ligar instala sob demanda os pacotes e o modelo (progresso + Cancelar), e o
//   servidor captura o microfone (co/voz.py) enquanto a tecla está segurada. Quem decide o comando é o
//   parser do servidor (co/voz_parser.py) contra os nomes que o usuário vê agora (vozVivos).
//   Política: navegar executa com aviso; enviar a outra aba e fechar sempre passam pela prévia (Enter
//   confirma, Esc cancela); ditado sem "Cais" é colado sem Enter na aba em foco.
// =========================================================================
const VOZ_POLL_MS = 500;
const VOZ_TETO_MS = 30000; // segurar mais que isso solta sozinho (30 s é a janela do Whisper)
const VOZ_TECLAS_ROTULO = { F9: "F9", F8: "F8", F4: "F4", Pause: "Pause", ScrollLock: "Scroll Lock" };
const vozApp = {
  st: null,          // GET /api/voz: {ligada, tecla, teclas, fase, progresso, erro, ouvindo, instalada, tamanhos_mb}
  segurando: false,  // a tecla está apertada
  abrindo: null,     // promessa do POST /api/voz/ouvir em voo (a tecla pode soltar antes de ele voltar)
  ocupado: false,    // transcrevendo a fala anterior
  inicio: 0,
  relogio: 0,
  teto: 0,
  poll: 0,
  toastProg: null,
  progOculto: false, // o usuário dispensou o aviso de progresso (a instalação continua; o menu mostra o andamento)
  anunciar: false,   // avisar "pronta" ao terminar (o usuário acabou de ligar), não a cada abertura do app
  previa: null,      // {modo, c, ouvido} da prévia aberta
};

const vozLigada = () => !!vozApp.st?.ligada;
const vozFase = () => vozApp.st?.fase || "desligada";
const vozPreparando = () => ["instalando", "baixando", "carregando"].includes(vozFase());
const vozTecla = () => vozApp.st?.tecla || "F9";
const rotuloTeclaVoz = (k = vozTecla()) => VOZ_TECLAS_ROTULO[k] || k;
const pintarTeclaVoz = () => { const k = $("#at-voz-tecla"); if (k) k.textContent = rotuloTeclaVoz(); };

/** Partida: lê o estado; com a preferência ligada, pede para preparar (carrega o modelo já instalado). */
async function vozCarregar() {
  try { vozApp.st = await api("GET", "/api/voz"); } catch { return; } // backend antigo: sem voz
  if (vozApp.st.ligada && vozApp.st.fase === "desligada") {
    const inst = vozApp.st.instalada || {};
    if (inst.pacotes && inst.modelo) {
      try { vozApp.st = await api("POST", "/api/voz/ligar"); } catch { /* fica como está */ }
    } else {
      toast(tx("vozFaltaInstalar"), "aviso", { duracao: 12000, acao: { rotulo: tx("vozInstalar"), fn: () => vozDefinirLigada(true) } });
    }
  }
  pintarTeclaVoz();
  vozAcompanhar();
}

/** Texto curto do andamento (aviso de progresso e selo do menu). */
function vozTextoProgresso(st = vozApp.st) {
  const p = st?.progresso || {};
  if (st?.fase === "instalando") {
    const pct = Math.round((p.fracao || 0) * 100);
    return p.fracao >= 0.97 ? tx("vozInstalandoArquivos") : tx("vozInstalandoPacotes", { pct, item: p.item || "…" });
  }
  if (st?.fase === "baixando") {
    const mb = (n) => (n / 1e6).toFixed(0);
    const pct = p.total ? Math.round((p.feito / p.total) * 100) : 0;
    return tx("vozBaixandoModelo", { feito: mb(p.feito || 0), total: mb(p.total || 0), pct });
  }
  if (st?.fase === "carregando") return tx("vozCarregando");
  return "";
}

function vozFracao(st = vozApp.st) {
  const p = st?.progresso || {};
  if (st?.fase === "instalando") return 0.5 * (p.fracao || 0);
  if (st?.fase === "baixando") return 0.5 + 0.5 * (p.total ? p.feito / p.total : 0);
  return st?.fase === "carregando" ? 1 : 0;
}

/** Reage ao estado: aviso de progresso com Cancelar enquanto prepara, "pronta" ou erro ao terminar. */
function vozAcompanhar() {
  const st = vozApp.st;
  clearTimeout(vozApp.poll);
  if (!st) return;
  const instalando = st.fase === "instalando" || st.fase === "baixando";
  if (instalando) vozApp.anunciar = true;
  if (vozPreparando()) {
    if ((instalando || vozApp.anunciar) && !vozApp.progOculto) vozPintarProgresso();
    vozApp.poll = setTimeout(async () => {
      try { vozApp.st = await api("GET", "/api/voz"); } catch { /* servidor fora: tenta de novo */ }
      vozAcompanhar();
    }, VOZ_POLL_MS);
    return;
  }
  vozFecharProgresso();
  if (st.fase === "pronta" && vozApp.anunciar) {
    vozApp.anunciar = false;
    toast(tx("vozPronta", { tecla: rotuloTeclaVoz() }), "ok", { duracao: 6000 });
  } else if (st.fase === "erro" && vozApp.anunciar) {
    vozApp.anunciar = false;
    vozMostrarErro();
  }
}

function vozPintarProgresso() {
  const texto = vozTextoProgresso();
  const passo = vozFase() === "instalando" ? 1 : 2;
  // o aviso não anuncia (semAnuncio, barra aria-hidden): o leitor de tela ouve só a troca de fase, não cada %
  if (vozApp.faseAnunciada !== vozFase()) {
    vozApp.faseAnunciada = vozFase();
    const frases = { instalando: "vozAnuncioInstalando", baixando: "vozAnuncioBaixando", carregando: "vozAnuncioCarregando" };
    if (frases[vozFase()]) anunciar(tx(frases[vozFase()]));
  }
  let t = vozApp.toastProg;
  if (!t || !t.isConnected) {
    t = toast(texto, "info", {
      fixo: true, semAnuncio: true,
      acao: { rotulo: tx("cancelar"), fn: () => vozCancelarPreparo() },
      aoDispensar: () => { vozApp.progOculto = true; vozApp.toastProg = null; },
    });
    $(".toast-msg", t).append(el("span", { class: "voz-barra", "aria-hidden": "true" }, el("span")),
      el("span", { class: "toast-sub voz-passo" }));
    vozApp.toastProg = t;
  }
  $(".toast-txt", t).textContent = texto;
  $(".voz-passo", t).textContent = tx("vozPasso", { passo });
  $(".voz-barra > span", t).style.transform = `scaleX(${Math.min(1, Math.max(0, vozFracao())).toFixed(3)})`;
}

function vozFecharProgresso() {
  vozApp.toastProg?._sair?.();
  vozApp.toastProg = null;
  vozApp.faseAnunciada = null;
}

function vozMostrarErro() {
  const msg = vozApp.st?.erro?.mensagem || tx("vozFalhou");
  toast(msg, "erro", { duracao: 12000, acao: { rotulo: tx("vozTentarDeNovo"), fn: () => vozDefinirLigada(true) } });
}

async function vozCancelarPreparo() {
  try { vozApp.st = await api("POST", "/api/voz/cancelar"); } catch (e) { toast(e.message, "erro"); }
  vozApp.anunciar = false;
  vozFecharProgresso();
  toast(tx("vozCancelada"), "info", { duracao: 3000 });
  vozAcompanhar();
}

/** Interruptor das Preferências. Ligar pela 1ª vez avisa o tamanho do download antes de começar. */
async function vozDefinirLigada(ligar) {
  if (ligar) {
    const inst = vozApp.st?.instalada || {};
    if (!inst.pacotes || !inst.modelo) {
      const mb = vozApp.st?.tamanhos_mb || { pacotes: 310, modelo: 148 };
      const itens = [!inst.pacotes && tx("vozItemPacotes", { mb: mb.pacotes }), !inst.modelo && tx("vozItemModelo", { mb: mb.modelo })].filter(Boolean);
      const ok = await confirmar({ titulo: tx("vozLigarTitulo"), mensagem: tx("vozLigarMsg", { itens: itens.join(" + ") }), ok: tx("vozLigarOk") });
      if (!ok) return;
    }
    vozApp.anunciar = true;
    vozApp.progOculto = false;
  }
  try {
    vozApp.st = await api("PUT", "/api/preferencias/voz", { ligada: ligar });
  } catch (e) { toast(e.message, "erro"); return; }
  if (!ligar) {
    vozApp.anunciar = false;
    vozCancelarEscuta();
    toast(tx("vozDesligadaAviso"), "info", { duracao: 2500 });
  }
  vozAcompanhar();
}

async function vozDefinirTecla(tecla) {
  try { vozApp.st = await api("PUT", "/api/preferencias/voz", { tecla }); } catch (e) { toast(e.message, "erro"); }
  pintarTeclaVoz();
}

function itensVozPreferencias() {
  const st = vozApp.st;
  if (!st) return []; // backend sem voz
  const fase = vozFase();
  const selo = vozPreparando() ? { texto: `${Math.round(vozFracao() * 100)}%` }
    : fase === "erro" ? { texto: tx("vozSeloErro") }
    : st.ligada && fase === "pronta" ? { texto: tx("vozSeloPronta"), tom: "ok" } : undefined;
  return [
    { separador: true },
    { titulo: tx("vozTitulo") },
    {
      rotulo: tx("vozInterruptor"), icone: "mic", interruptor: true, local: true, marcado: st.ligada, selo,
      dica: tx("vozInterruptorDica", { tecla: rotuloTeclaVoz() }), acao: () => vozDefinirLigada(!st.ligada),
    },
    vozPreparando() ? { rotulo: tx("vozCancelarInstalacao"), icone: "x", local: true, dica: vozTextoProgresso(), acao: () => vozCancelarPreparo() } : null,
    {
      rotulo: tx("vozTeclaFalar"), icone: "keyboard", local: true, selo: { texto: rotuloTeclaVoz() },
      filhos: (st.teclas || Object.keys(VOZ_TECLAS_ROTULO)).map((k) => ({
        rotulo: rotuloTeclaVoz(k), local: true, marcado: vozTecla() === k, acao: () => vozDefinirTecla(k),
      })),
    },
  ].filter(Boolean);
}

// ---- tecla de segurar para falar: captura antes do xterm (fase de captura na janela) ----------------

const vozEhTecla = (ev) => vozLigada() && ev.code === vozTecla();

window.addEventListener("keydown", (ev) => {
  if (!vozEhTecla(ev) || ev.ctrlKey || ev.altKey || ev.metaKey || ev.shiftKey) return; // desligada: a tecla segue o caminho normal
  ev.preventDefault();
  ev.stopPropagation(); // nem o terminal nem os atalhos do app veem a tecla
  if (ev.repeat || vozApp.segurando || $("#dlg-voz")?.open) return;
  vozComecar();
}, true);
window.addEventListener("keyup", (ev) => {
  if (!vozEhTecla(ev)) return;
  ev.preventDefault();
  ev.stopPropagation();
  if (vozApp.segurando) vozSoltar();
}, true);
// soltar a tecla com outra janela em foco nunca chega aqui: perder o foco descarta o que estava ouvindo
window.addEventListener("blur", () => { if (vozApp.segurando) vozCancelarEscuta(); });

function vozComecar() {
  if (vozFase() !== "pronta") {
    if (vozPreparando()) toast(vozTextoProgresso() || tx("vozCarregando"), "info", { duracao: 2500 });
    else if (vozFase() === "erro") vozMostrarErro();
    else vozAvisarDesligada(); // a tecla foi engolida: nunca em silêncio
    return;
  }
  if (vozApp.ocupado) return; // ainda transcrevendo a fala anterior
  vozApp.segurando = true;
  vozApp.inicio = Date.now();
  // "Ouvindo" só com o microfone aberto: antes disso, o que se fala se perde (e o "Cais" é a 1ª palavra)
  vozIndicador("abrindo");
  clearTimeout(vozApp.teto);
  vozApp.teto = setTimeout(() => { if (vozApp.segurando) vozSoltar(); }, VOZ_TETO_MS); // a janela do Whisper
  const abrindo = api("POST", "/api/voz/ouvir");
  vozApp.abrindo = abrindo;
  abrindo.then(() => {
    if (vozApp.abrindo === abrindo && vozApp.segurando) { vozApp.inicio = Date.now(); vozIndicador("ouvindo"); }
  }, (e) => {
    if (vozApp.abrindo === abrindo) { vozApp.abrindo = null; vozApp.segurando = false; vozIndicador(null); }
    toast(e.message, "erro");
  });
}

/** F9 com a voz desligada no servidor (instalação incompleta na partida, ou desligada em outra janela). */
async function vozAvisarDesligada() {
  try { vozApp.st = await api("GET", "/api/voz"); } catch { /* fica o estado que havia */ }
  pintarTeclaVoz();
  const inst = vozApp.st?.instalada || {};
  if (!vozLigada()) return toast(tx("vozDesligadaAviso"), "info", { duracao: 2500 }); // outra janela desligou
  if (!inst.pacotes || !inst.modelo) {
    return toast(tx("vozFaltaInstalar"), "aviso", { duracao: 12000, acao: { rotulo: tx("vozInstalar"), fn: () => vozDefinirLigada(true) } });
  }
  toast(tx("vozDesligadaTecla"), "info", { duracao: 6000, acao: { rotulo: tx("vozLigar"), fn: () => vozDefinirLigada(true) } });
}

async function vozSoltar() {
  vozApp.segurando = false;
  clearTimeout(vozApp.teto);
  const abrindo = vozApp.abrindo;
  vozApp.abrindo = null;
  if (!abrindo || !(await abrindo.then(() => true, () => false))) return;
  vozApp.ocupado = true;
  vozIndicador("transcrevendo");
  let r = null;
  try {
    r = await api("POST", "/api/voz/parar", vozVivos());
  } catch (e) {
    toast(e.message, "erro");
  } finally {
    vozApp.ocupado = false;
    vozIndicador(null);
  }
  if (r) await vozExecutar(r);
}

function vozCancelarEscuta() {
  const abrindo = vozApp.abrindo;
  vozApp.segurando = false;
  clearTimeout(vozApp.teto);
  vozApp.abrindo = null;
  vozIndicador(null);
  abrindo?.then(() => api("POST", "/api/voz/cancelar-escuta").catch(() => {}), () => {});
}

/** "● Ouvindo… 0:03" / "Transcrevendo…": texto e forma, nunca só cor; nada pisca (só o arco de trabalho gira). */
function vozIndicador(modo) {
  let n = $("#voz-indicador");
  if (!n) {
    n = el("div", { id: "voz-indicador", class: "voz-ind", role: "status", "aria-live": "polite" });
    n.hidden = true;
    document.body.append(n);
  }
  clearInterval(vozApp.relogio);
  if (!modo) { n.hidden = true; n.replaceChildren(); delete n.dataset.modo; return; }
  n.hidden = false;
  n.dataset.modo = modo;
  if (modo === "ouvindo") {
    const tempo = el("span", { class: "voz-tempo", "aria-hidden": "true" }, "0:00");
    n.replaceChildren(
      el("span", { class: "voz-marca", "aria-hidden": "true" }, icone("mic")),
      el("span", { class: "voz-rot" }, tx("vozOuvindo")),
      tempo,
      el("span", { class: "voz-dica" }, tx("vozSolteParaEnviar", { tecla: rotuloTeclaVoz() })),
    );
    vozApp.relogio = setInterval(() => {
      const s = Math.floor((Date.now() - vozApp.inicio) / 1000);
      tempo.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    }, 250);
  } else {
    const rot = modo === "abrindo" ? tx("vozAbrindoMicrofone") : tx("vozTranscrevendo");
    n.replaceChildren(el("span", { class: "voz-arco", "aria-hidden": "true" }), el("span", { class: "voz-rot" }, rot));
  }
}

/** Os nomes que o usuário vê agora: viram o prompt do Whisper e os alvos do parser. */
function vozVivos() {
  return {
    projetos: estado.hubs.map((h) => ({ id: h.id, nome: h.nome })),
    abas: [...estado.terminais.values()].map((t) => ({ tid: t.info.tid, titulo: rotuloAba(t), hub_id: t.info.hub_id })),
    grupos: gruposOrdenados().filter((g) => g.nome).map((g) => ({ id: g.id, nome: g.nome })),
    // "Claude Code" → "Claude": é como se fala o nome do agente
    agentes: (estado.clis || []).filter((c) => c.disponivel !== false).map((c) => ({ id: c.id, nome: String(c.nome || c.id).split(/\s+/)[0] })),
    aba_ativa: estado.terminais.has(estado.abaAtiva) ? estado.abaAtiva : null,
  };
}

/** Decide o que fazer com o resultado. Ordem importa: nome não reconhecido e confirmação antes da intenção. */
async function vozExecutar(r) {
  const c = r.comando || {};
  const ouvido = (r.texto || "").trim();
  const sub = ouvido ? `“${ouvido}”` : undefined;
  if (!ouvido || c.intencao === "vazio") return toast(tx("vozNaoOuvi"), "info", { duracao: 2500 });
  // "projeto/aba X" com um nome que não existe: nunca vira o Projeto ou a aba atual
  if (c.nao_reconhecido) return toast(tx("vozNaoReconheci", { nome: c.nao_reconhecido }), "aviso", { sub, duracao: 6000 });
  if (c.intencao === "desconhecido") {
    return toast(tx("vozNaoEntendi"), "aviso", { sub, acao: { rotulo: tx("vozColarComoDitado"), fn: () => vozDitar(ouvido) } });
  }
  if (c.intencao === "ditado") return vozDitar(c.texto || ouvido);
  if (c.intencao === "enviar_aba") return vozAbrirPrevia({ modo: "enviar", c, ouvido });
  if (c.intencao === "fechar_aba") return vozAbrirPrevia({ modo: "fechar", c, ouvido });
  if (c.precisa_confirmar || (c.alvos || []).length > 1) return vozAbrirPrevia({ modo: "navegar", c, ouvido });
  vozNavegar(c, ouvido);
}

/** Ditado: cola na aba em foco, sem Enter (o usuário revisa e envia). */
async function vozDitar(texto) {
  const t = estado.terminais.get(estado.abaAtiva);
  const copiar = (msg) => toast(msg, "aviso", { sub: `“${texto}”`, acao: { rotulo: tx("copiar"), fn: () => navigator.clipboard.writeText(texto) } });
  if (!t || !t.info.vivo) return copiar(tx("vozSemAbaParaDitado"));
  // menu de permissão na tela: as teclas escolheriam uma opção; não cola (o servidor confere de novo)
  if (t.info.estado === "aguardando_permissao") return copiar(tx("vozDitadoPermissao"));
  let r;
  try {
    r = await api("POST", "/api/voz/enviar", { tid: t.info.tid, texto, enter: false });
  } catch (e) { toast(e.message, "erro"); return; }
  if (r && r.ok === false) return copiar(tx(r.motivo === "abrindo" ? "vozDitadoAbrindo" : "vozDitadoPermissao"));
  focarTerminalDe(t);
}

function vozNavegar(c, ouvido, id = c.alvo_id) {
  const sub = `“${ouvido}”`;
  const aviso = (msg) => toast(msg, "info", { sub, duracao: 2500 });
  switch (c.intencao) {
    case "ir_projeto": {
      const h = estado.hubs.find((x) => x.id === id);
      if (!h) break;
      if (MODO_JANELA) return toast(tx("vozSoNaJanelaPrincipal"), "info", { sub });
      selecionarHub(h.id);
      return aviso(tx("vozFoiProjeto", { nome: h.nome }));
    }
    case "ir_aba": {
      const t = estado.terminais.get(id);
      if (!t) break;
      ativarAba(id);
      return aviso(tx("vozFoiAba", { nome: rotuloAba(t) }));
    }
    case "alternar_grupo": {
      const g = estado.gruposAbas.get(id);
      if (!g) break;
      ativarGrupo(id);
      return aviso(tx("vozFoiGrupo", { nome: g.nome }));
    }
    case "nova_conversa": {
      const h = estado.hubs.find((x) => x.id === (id ?? hubAlvo()?.id));
      if (!h) return toast(tx("adicioneProjetoPrimeiro"), "info");
      const cli = c.agente_id && (!estado.clis.length || cliUtilizavel(c.agente_id)) ? c.agente_id : cliPreferido(h.id);
      abrirTerminal("novo", null, h.id, { cli });
      return aviso(tx("vozNovaConversa", { projeto: h.nome, agente: cliPorId(cli)?.nome || cli }));
    }
    case "proxima_atencao":
      return irParaProximaAguardando();
    case "bordo":
      if (c.alvo === "abrir") mostrarBordo("bordo");
      else if (c.alvo === "fechar") fecharBordo();
      else alternarGaveta();
      return;
    default:
      break;
  }
  toast(tx("vozNaoEntendi"), "aviso", { sub });
}

// ---- prévia: enviar a outra aba, fechar, ou navegação com confirmação (Enter confirma, Esc cancela) ----

const VOZ_COM_ALVO = new Set(["ir_projeto", "ir_aba", "alternar_grupo", "nova_conversa", "enviar_aba", "fechar_aba"]);

/** Candidatos do seletor de alvo da prévia, conforme a intenção. */
function vozCandidatos(c) {
  if (["ir_aba", "enviar_aba", "fechar_aba"].includes(c.intencao)) {
    return [...estado.terminais.values()].filter((t) => t.info.vivo || c.intencao !== "enviar_aba")
      .map((t) => ({ id: t.info.tid, nome: rotuloAba(t), sub: estado.hubs.find((h) => h.id === t.info.hub_id)?.nome || "" }));
  }
  if (["ir_projeto", "nova_conversa"].includes(c.intencao)) return estado.hubs.map((h) => ({ id: h.id, nome: h.nome, sub: "" }));
  if (c.intencao === "alternar_grupo") return gruposOrdenados().map((g) => ({ id: g.id, nome: g.nome || "", sub: "" }));
  return [];
}

function vozAbrirPrevia(p) {
  const dlg = $("#dlg-voz");
  const { modo, c, ouvido } = p;
  vozApp.previa = p;
  fecharMenuContexto(false);
  const cands = vozCandidatos(c);
  // alvo: o casado já vem escolhido; nome repetido lista os empatados primeiro (o 1º escolhido); sem alvo, o
  // usuário escolhe ("Escolha…"), exceto "nova conversa" sem nome, que é no Projeto atual. Intenção sem alvo
  // (bordo, próxima que precisa de mim) não mostra seletor nenhum.
  const temAlvo = VOZ_COM_ALVO.has(c.intencao);
  const preferidos = (c.alvos || []).length > 1 ? c.alvos : [];
  let escolhido = c.alvo_id ?? preferidos[0] ?? null;
  if (escolhido == null && c.intencao === "nova_conversa") escolhido = hubAlvo()?.id ?? null;
  const sel = $("#voz-alvo");
  sel.replaceChildren();
  if (escolhido == null) sel.append(el("option", { value: "" }, tx("vozEscolha")));
  const ordenados = [...cands.filter((x) => preferidos.includes(x.id)), ...cands.filter((x) => !preferidos.includes(x.id))];
  for (const x of ordenados) {
    sel.append(el("option", { value: String(x.id), selected: x.id === escolhido }, x.sub ? `${x.nome} · ${x.sub}` : x.nome));
  }
  $("#voz-campo-alvo").hidden = !temAlvo;
  $("#voz-rot-alvo").textContent = ["ir_projeto", "nova_conversa"].includes(c.intencao) ? tx("projeto") : c.intencao === "alternar_grupo" ? tx("vozGrupo") : tx("vozAba");
  $("#voz-campo-texto").hidden = modo !== "enviar";
  $("#voz-texto").value = modo === "enviar" ? (c.texto || "") : "";
  $("#voz-ouvido").textContent = `${tx("vozOuvi")} “${ouvido}”`;
  const titulos = { enviar: tx("vozPreviaEnviar"), fechar: tx("vozPreviaFechar"), navegar: tx("vozPreviaConfirmar") };
  $("#voz-titulo").textContent = titulos[modo];
  const ok = $("#voz-ok");
  ok.textContent = modo === "enviar" ? tx("vozEnviar") : modo === "fechar" ? tx("vozFechar") : tx("vozIr");
  ok.className = "btn " + (modo === "fechar" ? "perigo" : "primario");
  $("#voz-nota").textContent = modo === "enviar" ? tx("vozNotaEnviar") : modo === "fechar" ? tx("vozNotaFechar") : vozDescricao(c);
  vozAtualizarOk();
  dlg.returnValue = "";
  dlg.showModal();
  (modo === "enviar" ? $("#voz-texto") : !temAlvo || sel.value ? ok : sel).focus();
}

/** O que a navegação confirmada vai fazer (linha da prévia; o alvo, quando há, está no seletor acima). */
function vozDescricao(c) {
  if (c.intencao === "bordo") return c.alvo === "abrir" ? tx("bordoMostrar") : c.alvo === "fechar" ? tx("bordoOcultar") : tx("vozDescBordo");
  if (c.intencao === "nova_conversa") {
    const ag = c.agente_id && cliPorId(c.agente_id)?.nome;
    return ag ? tx("vozDescNovaCom", { agente: ag }) : tx("vozDescNova");
  }
  const nomes = { ir_projeto: tx("vozDescProjeto"), ir_aba: tx("vozDescAba"), alternar_grupo: tx("vozDescGrupo"),
    proxima_atencao: tx("proximaAbaAguardandoVoce") };
  return nomes[c.intencao] || "";
}

function vozAtualizarOk() {
  const p = vozApp.previa;
  if (!p) return;
  const alvoOk = $("#voz-campo-alvo").hidden || !!$("#voz-alvo").value;
  const textoOk = p.modo !== "enviar" || !!$("#voz-texto").value.trim();
  $("#voz-ok").disabled = !(alvoOk && textoOk);
}

async function vozConfirmarPrevia() {
  const p = vozApp.previa;
  if (!p || $("#voz-ok").disabled) return;
  const bruto = $("#voz-alvo").value;
  const cands = vozCandidatos(p.c);
  const alvo = $("#voz-campo-alvo").hidden ? p.c.alvo_id : (cands.find((x) => String(x.id) === bruto)?.id ?? null);
  const texto = $("#voz-texto").value.trim();
  $("#dlg-voz").close("sim");
  vozApp.previa = null;
  if (p.modo === "enviar") {
    const t = estado.terminais.get(alvo);
    if (!t) return toast(tx("vozAbaFechou"), "aviso");
    try {
      const r = await api("POST", "/api/voz/enviar", { tid: alvo, texto, enter: true });
      const nome = rotuloAba(t);
      if (r.ok === false) {
        // pedido de permissão na aba: nada foi escrito (o Enter aprovaria a opção destacada)
        return toast(tx(r.motivo === "abrindo" ? "vozNaoEnviadoAbrindo" : "vozNaoEnviadoPermissao", { nome }), "aviso", { sub: `“${texto}”`, duracao: 8000,
          acao: { rotulo: tx("copiar"), fn: () => navigator.clipboard.writeText(texto) } });
      }
      const msg = r.enter ? tx("vozEnviado", { nome }) : r.motivo === "rascunho" ? tx("vozColadoComRascunho", { nome }) : tx("vozColadoSemEnter", { nome });
      toast(msg, r.enter ? "ok" : "info", { duracao: r.motivo ? 6000 : 3000 });
    } catch (e) { toast(e.message, "erro"); }
    return;
  }
  if (p.modo === "fechar") {
    if (!estado.terminais.has(alvo)) return toast(tx("vozAbaFechou"), "aviso");
    return fecharTerminal(alvo, { confirmar: false }); // a prévia foi a confirmação
  }
  vozNavegar(p.c, p.ouvido, alvo);
}

$("#voz-alvo").addEventListener("change", vozAtualizarOk);
$("#voz-texto").addEventListener("input", (ev) => {
  // o envio é uma linha só (o servidor junta as quebras): o que aparece na prévia é o que vai (colar texto
  // com quebras também vira espaço)
  const c = ev.target;
  if (/[\r\n]/.test(c.value)) {
    const pos = c.selectionStart;
    c.value = c.value.replace(/\r\n?|\n/g, " ");
    c.setSelectionRange(pos, pos);
  }
  vozAtualizarOk();
});
$("#form-voz").addEventListener("submit", (ev) => { ev.preventDefault(); vozConfirmarPrevia(); });
$("#dlg-voz").addEventListener("keydown", (ev) => {
  // Enter (com ou sem Shift) confirma de qualquer controle da prévia (texto, seletor, botões): o texto é de uma
  // linha só, não há quebra a fazer; no botão Cancelar, Enter cancela
  if (ev.key !== "Enter" || ev.isComposing || ev.target.id === "voz-cancelar") return;
  ev.preventDefault();
  vozConfirmarPrevia();
});
$("#voz-cancelar").addEventListener("click", () => $("#dlg-voz").close("nao"));
$("#dlg-voz").addEventListener("close", () => {
  if ($("#dlg-voz").returnValue !== "sim" && vozApp.previa) toast(tx("vozCanceladoPrevia"), "info", { duracao: 2000 });
  vozApp.previa = null;
  const t = estado.terminais.get(estado.abaAtiva);
  if (t) requestAnimationFrame(() => t.term.focus());
});

// ---- push (WebSocket): /ws/eventos → sincroniza na hora; o polling vira rede de segurança ----------------
//   Qualquer mensagem (evento, subagente, aba aberta/fechada, visto, dispensado, túnel, ressincronizar, olá)
//   → /api/terminais na hora; o que chega nos 150 ms seguintes vira uma consulta só, no fim. Janela oculta: sincroniza direto (o WebView estrangula
//   setTimeout em janela minimizada — exatamente o caso do N1 sem foco). Sem mensagem por 45 s (o ping vem
//   a cada ~20 s), erro ou fechamento: o polling volta ao ritmo normal e o socket é refeito com espera crescente.
//   WebSocket e não SSE: todas as janelas do app dividem o mesmo perfil do WebView2, e um EventSource aberto
//   por janela come o limite de 6 conexões HTTP/1.1 por host (com 6 janelas, todo fetch ficaria pendente).
//   WebSocket não entra nessa conta. /api/eventos/stream (SSE) continua no servidor só como alternativa.
const PUSH_DEBOUNCE_MS = 150;
const PUSH_SILENCIO_MS = 45000;
const POLLING_COM_PUSH_MS = 20000;
const POLLING_COM_PUSH_TRABALHANDO_MS = 8000; // transições só por tempo (Esc, teto do SUBAG) e queda do agente não vêm pelo push
const push = { es: null, ok: false, timer: 0, vigia: 0, tentativas: 0, religar: 0, sessoes: false };

function ligarPush() {
  if (typeof window.WebSocket !== "function" || !TOKEN || push.es) return;
  let es;
  const proto = location.protocol === "https:" ? "wss" : "ws";
  try { es = new WebSocket(`${proto}://${location.host}/ws/eventos?token=${encodeURIComponent(TOKEN)}`); } catch { return; }
  push.es = es;
  es.onmessage = (ev) => {
    let m = null;
    try { m = JSON.parse(ev.data); } catch { return; }
    const voltou = !push.ok;
    push.ok = true;
    push.tentativas = 0;
    vigiarPush();
    if (voltou) agendarPolling(); // ritmo de rede de segurança
    if (!m || m.tipo === "ping") return;
    if (m.tipo === "openbot") { window.OpenBot?.aoPush(m); return; } // Equipe OpenBot: contador e aviso, sem sincronizar abas
    if (m.tipo === "ativar_aba") ativarAbaPeloProtocolo(m);
    window.Torre?.aoPush(m);
    window.TorrePainel?.aoPush();
    if (m.tipo === "bots") window.BotsAba?.aoPush(m); // e segue: a sincronização das abas traz quem está em cada uma
    if (["aba_aberta", "aba_fechada", "fim_do_turno", "ola", "ressincronizar"].includes(m.tipo)
      || (m.tipo === "evento" && ["SessionStart", "SessionEnd", "Stop", "UserPromptSubmit"].includes(m.evento))) push.sessoes = true;
    sincronizarPeloPush();
  };
  // erro sempre vem seguido de close; o close (token recusado, servidor caiu ou reiniciou) refaz com espera
  es.onclose = () => { if (push.es === es) derrubarPush(); };
}

/**
 * Clique no toast do Windows (cais://aba/<tid> → POST /api/protocolo/focar): o servidor já trouxe a janela que
 * hospeda a aba para a frente; só ela ativa (`janela` ausente = a principal). Aba ainda não montada aqui:
 * sincroniza antes.
 */
function ativarAbaPeloProtocolo(m) {
  if ((m.janela || null) !== (MODO_JANELA?.id || null) || typeof m.tid !== "string") return;
  const ir = () => { if (estado.terminais.has(m.tid)) ativarAba(m.tid); };
  if (estado.terminais.has(m.tid)) ir();
  else sincronizarTerminais().then(ir).catch(() => {});
}

function derrubarPush() {
  const estava = push.ok;
  const velho = push.es;
  push.es = null; // antes do close: o onclose do socket velho não derruba de novo
  try { velho?.close(); } catch {}
  push.es = null;
  push.ok = false;
  clearTimeout(push.vigia);
  if (estava) agendarPolling();
  clearTimeout(push.religar);
  push.tentativas++;
  push.religar = setTimeout(ligarPush, Math.min(60000, 3000 * 2 ** Math.min(push.tentativas - 1, 4)));
}

function vigiarPush() {
  clearTimeout(push.vigia);
  push.vigia = setTimeout(() => derrubarPush(), PUSH_SILENCIO_MS);
}

function sincronizarPeloPush() {
  const rodar = () => {
    push.timer = 0;
    push.ultima = performance.now();
    const sessoes = push.sessoes;
    push.sessoes = false;
    sincronizarTerminais().then(() => {
      if (sessoes && !MODO_JANELA && document.visibilityState === "visible" && estado.abaAtiva === "painel" && estado.hubAtual) carregarSessoes();
    }).catch(() => {});
  };
  if (document.visibilityState !== "visible") { clearTimeout(push.timer); rodar(); return; } // sincronizarTerminais já junta chamadas
  if (push.timer) return;
  // o primeiro aviso depois de um silêncio não espera: só a rajada junta
  const falta = PUSH_DEBOUNCE_MS - (performance.now() - (push.ultima ?? -Infinity));
  if (falta <= 0) rodar();
  else push.timer = setTimeout(rodar, falta);
}

/** "Marcar todas como vistas" (paleta): o servidor marca todas as abertas no estado atual. */
async function marcarTodasVistas() {
  for (const t of estado.terminais.values()) estado.vistos.set(t.info.tid, t.info.estado_desde || null);
  repintarEstados();
  try { await api("POST", "/api/terminais/vistos", {}); } catch (e) { toast(e.message, "erro"); }
  sincronizarTerminais();
}

// ---- polling: setTimeout encadeado (nunca duas rodadas em voo) e pausa com a janela oculta ------------
//   Com a janela oculta as conversas param; as abas continuam num ritmo lento (o título "(N)" da janela e
//   os avisos de transição dependem delas). Ao voltar a ficar visível, roda na hora.
//   Com o push (SSE) de pé, o polling é só rede de segurança: 20 s (8 s com alguma aba trabalhando, porque
//   Esc, teto do SUBAG e queda do agente dependem de tempo e não passam pelo push).
const POLLING_MS = 5000;
const POLLING_OCULTO_MS = 15000;
const POLLING_ABRINDO_MS = 2000; // aba nova ainda sem hook: a pergunta de confiança só se vê na tela dela
const polling = { timer: null, emVoo: false };

const abaAbrindo = () => [...estado.terminais.values()].some((t) => t.info.abrindo && t.info.vivo);
function intervaloPolling() {
  if (abaAbrindo()) return POLLING_ABRINDO_MS;
  if (push.ok) {
    const trabalhando = [...estado.terminais.values()].some((t) => ehN3(codigoPartida(t)));
    return trabalhando ? POLLING_COM_PUSH_TRABALHANDO_MS : POLLING_COM_PUSH_MS;
  }
  return document.visibilityState === "visible" ? POLLING_MS : POLLING_OCULTO_MS;
}

function agendarPolling(ms = null) {
  clearTimeout(polling.timer);
  polling.timer = setTimeout(rodadaPolling, ms ?? intervaloPolling());
}

async function rodadaPolling() {
  clearTimeout(polling.timer);
  polling.timer = null;
  if (polling.emVoo) return; // a rodada em voo agenda a próxima ao terminar
  polling.emVoo = true;
  try {
    await sincronizarTerminais();
    if (document.visibilityState === "visible" && estado.abaAtiva === "painel" && estado.hubAtual) await carregarSessoes();
  } catch {
    // erro de rede já aparece no banner de conexão; o polling só continua
  } finally {
    polling.emVoo = false;
    agendarPolling();
  }
}

document.addEventListener("visibilitychange", () => {
  atualizarCursorBlink();
  if (document.visibilityState === "visible") {
    if (polling.emVoo) return;
    rodadaPolling(); // voltou: atualiza já
  } else if (!polling.emVoo) {
    agendarPolling(push.ok ? null : POLLING_OCULTO_MS);
  }
});

(async function iniciar() {
  await I18N.pronto;
  armazenamento.apagar(CHAVE_DISPENSADOS_ANTIGA); // "Dispensar" passou para o servidor
  iniciarTema();
  aplicarLarguraJanela();
  $("#chk-arquivadas").checked = armazenamento.ler("co-arquivadas") === "1";
  if (!TOKEN) {
    toast(tx("abraPeloTokenAusente", { NOME_PRODUTO }), "erro", { duracao: 60000 });
    return;
  }
  // janela destacada recarregada (F5): se apresenta já, antes da carência do pagehide devolver o grupo à
  // principal. 404 = a janela não existe mais; a primeira sincronização mostra "voltou" e fecha
  const apresentou = MODO_JANELA
    ? api("POST", `/api/janelas/${encodeURIComponent(MODO_JANELA.id)}/presente`).catch(() => null)
    : null;
  // servidor fora na partida: o banner já está tentando; espera ele voltar em vez de desistir
  for (;;) {
    try {
      await carregarHubs();
      break;
    } catch (e) {
      if (!e.desconectado) { toast(e.message, "erro", { duracao: 15000 }); return; }
      await new Promise((r) => setTimeout(r, 2500));
    }
  }
  // início do servidor: se mudar numa reconexão, ele reiniciou (backend antigo sem /api/saude: ignora)
  api("GET", "/api/saude").then((s) => { if (s?.inicio) conexao.inicio = s.inicio; conexao.versao = s?.versao || null; }).catch(() => {});
  idiomas.iniciado = true;
  // janela principal: Projeto selecionado e Bordo como estavam (o localStorage da janela nativa não sobrevive)
  if (!MODO_JANELA) await semearEstadoUi();
  await sincronizarIdiomaServidor();
  som.carregar(); // preferências de som (servidor: o localStorage da janela nativa não sobrevive a reabrir)
  vozCarregar(); // voz: desligada não faz nada; ligada, carrega o modelo já instalado
  await carregarClis().catch(() => {}); // agentes antes das abas: selo e capacidades já na primeira pintura
  carregarRegistrosTunel().catch(() => {});
  api("GET", "/api/janelas").then((r) => { estado.janelaNativa = !!r?.nativo; }).catch(() => {});
  renderPainel();
  await apresentou;
  await sincronizarTerminais();
  ligarPush(); // push (WebSocket): mudanças de estado chegam na hora (o polling vira rede de segurança)
  // janela destacada: só a grade do grupo (ou a aba); nada de Início, reabrir ou Projeto selecionado
  if (MODO_JANELA) {
    const primeira = primeiraAbaDaJanela();
    if (primeira) ativarAba(primeira); else verificarJanelaViva([]);
    agendarPolling();
    return;
  }
  carregarRetomar();
  const salvo = Number(armazenamento.ler("co-hub"));
  // com hubs cadastrados, nunca começa no estado vazio: o salvo, senão o primeiro
  // selecionarHub ativa o Início de forma síncrona e só depois espera a lista de Conversas; as abas da última
  // execução entram em levas em paralelo, com a janela já à vista (a splash sai agora)
  let hubPronto = null;
  if (salvo && estado.hubs.find((h) => h.id === salvo)) hubPronto = selecionarHub(salvo, { noInicio: true });
  else if (estado.hubs.length) hubPronto = selecionarHub(estado.hubs[0].id, { noInicio: true });
  retomarOuOferecer();
  if (hubPronto) await hubPronto;
  agendarPolling();
})().finally(() => window.dispatchEvent(new Event("cais-pronto"))); // tira a splash (static/splash.js), com erro ou não

