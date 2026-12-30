/*
 * i18n do Cais (sem build, script clássico).
 *
 * Cada idioma é um arquivo static/i18n/<codigo>.js que chama CO_I18N.registrar(codigo, nome, textos).
 * pt-BR é a fonte de verdade da copy e o fallback de toda chave; é carregado junto com a página.
 * Os demais são carregados sob demanda (injeção de <script>), então um idioma novo é só mais um arquivo
 * — e o servidor passa a listá-lo em GET /api/preferencias/idioma.
 *
 * Valores de texto:
 *   "Olá, {nome}"                      interpolação por nome ({{ e }} escapam chaves literais)
 *   { "=1": "...", one: "...", other: "{n} ..." }   plural: forma exata (=N) > categoria do
 *                                       Intl.PluralRules do idioma > other
 *
 * Também aplica o HTML estático: data-i18n (texto), data-i18n-title, data-i18n-aria-label,
 * data-i18n-placeholder.
 */
(function () {
  "use strict";

  var PADRAO = "pt-BR";
  var CHAVE_LOCAL = "co-idioma";
  // nomes conhecidos (o servidor manda a lista oficial; isto só cobre backend antigo / modo navegador)
  var CONHECIDOS = { "pt-BR": "Português (Brasil)", en: "English" };
  // versão do cache: a mesma do ?v= com que o index.html carregou este arquivo (o en.js sob demanda vem igual)
  var VERSAO = (function () {
    try {
      var m = /[?&]v=([^&#]+)/.exec((document.currentScript && document.currentScript.src) || "");
      if (m) return decodeURIComponent(m[1]);
    } catch (e) {}
    return "4.8.0-chat";
  })();

  var dicionarios = {};   // codigo -> { nome, textos }
  var carregando = {};    // codigo -> Promise
  var atual = PADRAO;
  var regrasPlural = {};
  var ouvintes = [];

  function ler(chave) { try { return localStorage.getItem(chave); } catch (e) { return null; } }
  function gravar(chave, valor) { try { localStorage.setItem(chave, valor); } catch (e) {} }

  function registrar(codigo, nome, textos) {
    dicionarios[codigo] = { nome: nome || CONHECIDOS[codigo] || codigo, textos: textos || {} };
    if (!CONHECIDOS[codigo]) CONHECIDOS[codigo] = nome || codigo;
  }

  /** "en-US", "EN", "pt", "pt_BR" -> código suportado (ou null). `lista` = códigos aceitos. */
  function normalizar(valor, lista) {
    if (!valor) return null;
    var aceitos = lista && lista.length ? lista : Object.keys(CONHECIDOS);
    var v = String(valor).trim().replace(/_/g, "-").toLowerCase();
    if (!v) return null;
    var i;
    for (i = 0; i < aceitos.length; i++) if (aceitos[i].toLowerCase() === v) return aceitos[i];
    var base = v.split("-")[0];
    for (i = 0; i < aceitos.length; i++) if (aceitos[i].toLowerCase() === base) return aceitos[i];
    for (i = 0; i < aceitos.length; i++) if (aceitos[i].toLowerCase().split("-")[0] === base) return aceitos[i];
    return null;
  }

  function regra(codigo) {
    if (!regrasPlural[codigo]) {
      try { regrasPlural[codigo] = new Intl.PluralRules(codigo); } catch (e) { regrasPlural[codigo] = new Intl.PluralRules(PADRAO); }
    }
    return regrasPlural[codigo];
  }

  function bruto(chave, codigo) {
    var d = dicionarios[codigo];
    if (d && Object.prototype.hasOwnProperty.call(d.textos, chave)) return d.textos[chave];
    return undefined;
  }

  /** No macOS: Cmd, Finder, /Users (static/mac.js). Nos outros, o texto como está. */
  function noSistema(chave, valor, codigo) { return window.CO_MAC ? window.CO_MAC.texto(chave, valor, codigo) : valor; }

  /** Valor cru da chave no idioma atual, com fallback pt-BR e por fim a própria chave. Devolve [valor, idioma]. */
  function resolver(chave) {
    var v = bruto(chave, atual);
    if (v !== undefined) return [noSistema(chave, v, atual), atual];
    v = bruto(chave, PADRAO);
    if (v !== undefined) return [noSistema(chave, v, PADRAO), PADRAO];
    return [chave, PADRAO];
  }

  var fmtNumero = {};
  function numero(n, codigo) {
    codigo = codigo || atual;
    if (!fmtNumero[codigo]) {
      try { fmtNumero[codigo] = new Intl.NumberFormat(codigo); } catch (e) { fmtNumero[codigo] = new Intl.NumberFormat(PADRAO); }
    }
    return fmtNumero[codigo].format(n);
  }

  function interpolar(texto, vars) {
    if (typeof texto !== "string") return String(texto);
    if (texto.indexOf("{") < 0 && texto.indexOf("}") < 0) return texto;
    return texto.replace(/\{\{|\}\}|\{([A-Za-z_$][\w$]*)\}/g, function (m, nome) {
      if (m === "{{") return "{";
      if (m === "}}") return "}";
      if (!vars || !Object.prototype.hasOwnProperty.call(vars, nome)) return m;
      var v = vars[nome];
      return v === null || v === undefined ? "" : String(v);
    });
  }

  function formaPlural(valor, n, codigo) {
    if (!valor || typeof valor !== "object") return valor;
    if (Object.prototype.hasOwnProperty.call(valor, "=" + n)) return valor["=" + n];
    var cat = regra(codigo).select(n);
    if (Object.prototype.hasOwnProperty.call(valor, cat)) return valor[cat];
    return valor.other !== undefined ? valor.other : valor[Object.keys(valor)[0]];
  }

  /** Texto da chave no idioma atual. */
  function t(chave, vars) {
    var r = resolver(chave);
    var v = r[0];
    if (v && typeof v === "object") v = formaPlural(v, vars && typeof vars.n === "number" ? vars.n : 0, r[1]);
    return interpolar(v, vars);
  }

  /** Plural: {n} vira o número formatado no idioma atual. */
  function tp(chave, n, vars) {
    var r = resolver(chave);
    var forma = formaPlural(r[0], n, r[1]);
    var todas = {};
    if (vars) for (var k in vars) if (Object.prototype.hasOwnProperty.call(vars, k)) todas[k] = vars[k];
    todas.n = numero(n, r[1]);
    return interpolar(forma, todas);
  }

  function existe(chave) { return bruto(chave, atual) !== undefined || bruto(chave, PADRAO) !== undefined; }

  // ---- HTML estático ---------------------------------------------------------------------------
  var ATRIBUTOS = [["data-i18n-title", "title"], ["data-i18n-aria-label", "aria-label"], ["data-i18n-placeholder", "placeholder"]];
  function aplicarDom(raiz) {
    raiz = raiz || document;
    var nos = raiz.querySelectorAll("[data-i18n]");
    for (var i = 0; i < nos.length; i++) nos[i].textContent = t(nos[i].getAttribute("data-i18n"));
    for (var a = 0; a < ATRIBUTOS.length; a++) {
      var sel = raiz.querySelectorAll("[" + ATRIBUTOS[a][0] + "]");
      for (var j = 0; j < sel.length; j++) {
        var no = sel[j];
        var texto = t(no.getAttribute(ATRIBUTOS[a][0]));
        // botão com dica "sem conexão" no lugar do title: guarda o novo para repor quando voltar
        if (ATRIBUTOS[a][1] === "title" && no.dataset.offline) no.dataset.tituloOnline = texto;
        else no.setAttribute(ATRIBUTOS[a][1], texto);
      }
    }
    if (raiz === document) {
      document.documentElement.lang = atual;
      var tt = document.querySelector("title[data-i18n]");
      if (tt) document.title = tt.textContent;
    }
  }

  // ---- carga e troca -------------------------------------------------------------------------
  function carregar(codigo) {
    if (dicionarios[codigo]) return Promise.resolve(true);
    if (carregando[codigo]) return carregando[codigo];
    if (!/^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/.test(codigo)) return Promise.resolve(false);
    carregando[codigo] = new Promise(function (ok) {
      var s = document.createElement("script");
      s.src = "/static/i18n/" + codigo + ".js?v=" + VERSAO;
      s.async = true;
      s.onload = function () { ok(!!dicionarios[codigo]); };
      s.onerror = function () { delete carregando[codigo]; ok(false); };
      document.head.appendChild(s);
    });
    return carregando[codigo];
  }

  /** Define o idioma (carrega o arquivo se preciso). Devolve o código efetivo. */
  function definir(codigo, opcoes) {
    opcoes = opcoes || {};
    var alvo = normalizar(codigo) || codigo || PADRAO;
    return carregar(alvo).then(function (ok) {
      if (!ok) alvo = PADRAO;
      var mudou = alvo !== atual;
      atual = alvo;
      if (opcoes.salvarLocal !== false) gravar(CHAVE_LOCAL, alvo);
      aplicarDom(document);
      if (mudou || opcoes.forcarAviso) {
        for (var i = 0; i < ouvintes.length; i++) {
          try { ouvintes[i](alvo); } catch (e) { if (window.console) console.error(e); }
        }
      }
      return alvo;
    });
  }

  function aoMudar(fn) { ouvintes.push(fn); }

  function disponiveisLocais() {
    return Object.keys(CONHECIDOS).map(function (c) { return { codigo: c, nome: CONHECIDOS[c] }; });
  }

  // idioma inicial síncrono: preferência local > navegador > padrão (o servidor confirma depois)
  function inicial() {
    var salvo = normalizar(ler(CHAVE_LOCAL));
    if (salvo) return salvo;
    var nav = (navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language]);
    for (var i = 0; i < nav.length; i++) {
      var c = normalizar(nav[i]);
      if (c) return c;
    }
    return PADRAO;
  }

  var api = {
    PADRAO: PADRAO,
    registrar: registrar,
    normalizar: normalizar,
    t: t,
    tp: tp,
    existe: existe,
    numero: function (n) { return numero(n); },
    aplicarDom: aplicarDom,
    carregar: carregar,
    definir: definir,
    aoMudar: aoMudar,
    disponiveisLocais: disponiveisLocais,
    dicionario: function (codigo) { return dicionarios[codigo] ? dicionarios[codigo].textos : null; },
    nome: function (codigo) { return CONHECIDOS[codigo] || codigo; },
    get idioma() { return atual; },
    pronto: null,
  };
  window.CO_I18N = api;

  // pt-BR vem logo depois deste arquivo (script síncrono); o idioma inicial resolve quando a página carregar
  var desejado = inicial();
  api.pronto = new Promise(function (ok) {
    function ir() { definir(desejado, { salvarLocal: false }).then(ok, function () { ok(PADRAO); }); }
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ir, { once: true });
    else ir();
  });
})();
