/*
 * Início — por onde se entra: quem espera você, quem terminou, quem está trabalhando e as conversas recentes de
 * todos os Projetos. A página de um Projeto (clicar nele na lateral) continua sendo a lista completa dele.
 *
 * A lateral já diz o estado de cada aba; aqui aparece o que ela não mostra: a pergunta, a última resposta, o que o agente
 * faz agora. "Esperando você" e "Terminou" são as mesmas listas da Torre (Torre.itensVoce): os números não divergem.
 * Dados: estado.terminais, GET /api/torre (sem `vista`: não segura permissões) e GET /api/recentes.
 * Texto de agente é dado: só entra na página por textContent (el/append).
 */
"use strict";

window.Inicio = (() => {
  const RECENTES = 8, CICLO_MS = 4500, RECENTES_MS = 15000;
  const ini = { dados: null, recentes: null, buscando: false, denovo: null, em: 0, recentesEm: 0, calmo: false, sig: "", sids: "" };
  const ativo = () => !MODO_JANELA && estado.abaAtiva === "painel" && estado.vista === "geral" && estado.hubs.length > 0;
  const sidsAbertos = () => [...estado.terminais.values()].map((t) => t.info.session_id || t.info.tid).sort().join();

  // ---- dados ----------------------------------------------------------------------------------------
  async function buscar({ recentes = false } = {}) {
    if (!ativo()) return;
    if (ini.buscando) { ini.denovo = { recentes: recentes || !!ini.denovo?.recentes }; return; }
    ini.buscando = true;
    try {
      ini.em = Date.now();
      const d = await api("GET", "/api/torre?horas=1").catch(() => null); // sem servidor: o banner de conexão já diz
      if (d) { ini.dados = d; window.Torre?.guardarPerguntas(d.assuntos); }
      render();
      const sids = sidsAbertos();
      if (recentes || !ini.recentes || sids !== ini.sids || Date.now() - ini.recentesEm > RECENTES_MS) {
        const r = await api("GET", "/api/recentes?limite=30").catch(() => null);
        if (r) { ini.recentes = r; ini.recentesEm = Date.now(); ini.sids = sids; }
        render();
      }
      ini.calmo = !!(ini.dados && ini.recentes);
    } finally {
      ini.buscando = false;
      const outra = ini.denovo;
      ini.denovo = null;
      if (outra) buscar(outra);
    }
  }
  /** O Início entrou na tela. */
  function entrar() { ini.calmo = false; render(); buscar({ recentes: true }); }
  /** Depois de cada /api/terminais: redesenha já e busca o conteúdo se alguma aba mudou (ou passou um ciclo). */
  function aoSincronizar() {
    if (!ativo()) return;
    render();
    const sig = JSON.stringify([...estado.terminais.values()].map((t) => [t.info.tid, t.info.estado, t.info.estado_desde, t.info.session_id]));
    if (sig === ini.sig && Date.now() - ini.em < CICLO_MS) return;
    ini.sig = sig;
    if (document.visibilityState === "visible") buscar();
  }

  // ---- linhas ---------------------------------------------------------------------------------------
  const verAba = (tid) => ({ rotulo: tx("twVerAba"), ic: "arrow-right", fn: () => ativarAba(tid) });
  const naTorre = () => ({ rotulo: tx("twResponder"), ic: "torre", fn: () => window.Torre?.abrir() });
  const projeto = (hubId, nome) => {
    const n = el("span", { class: "in-projeto" }, el("span", { class: "pt-cor", "aria-hidden": "true" }), nome || "");
    const h = estado.hubs.find((x) => x.id === hubId);
    if (h) pintarCorProjeto(n, corDoHub(h));
    return n;
  };

  /** Uma linha: célula (ou hora), título e projeto, o que importa, o tempo e um botão com nome (o clique na linha faz o mesmo). */
  function linha({ inicio, titulo, proj, linhas, tempo, acoes, extra }) {
    const li = el("li", { class: "in-linha" }, inicio,
      el("div", { class: "in-textos" }, el("div", { class: "in-titulo" }, extra, el("strong", { title: titulo }, titulo), proj),
        ...linhas.filter((x) => x && x.texto).map((x) => el("p", { class: x.classe || "", title: x.dica || x.texto }, x.rot ? el("span", { class: "in-rot" }, `${x.rot} `) : null, x.texto))),
      el("span", { class: "in-tempo" }, tempo || ""),
      el("div", { class: "in-acoes" }, ...acoes.map((a, i) => el("button", {
        class: `btn btn-sm${i ? " btn-fantasma" : ""}${a.escrita ? " escrita" : ""}`, type: "button", "data-acao": String(i), "aria-label": `${a.rotulo}: ${titulo}`,
        onclick: (ev) => { ev.stopPropagation(); a.fn(); } }, icone(a.ic), a.rotulo))));
    li.addEventListener("click", () => { if (!String(getSelection() || "")) acoes[0].fn(); }); // selecionar texto não é clicar
    return li;
  }

  const deAba = (t, k, linhas, acao, desde) => linha({
    inicio: celulaCodigo(k), titulo: tituloPartida(t), proj: projeto(t.info.hub_id, t.info.hub_nome), linhas,
    tempo: tempoCurto(desde || desdeDaAba(t)), acoes: [acao || verAba(t.info.tid)], extra: window.BotsAba?.rostos(t) || null });

  const ESPERANDO = {
    pedido: ({ t, p }) => deAba(t, "aguarda", [{ texto: p.resumo || p.ferramenta || detalheDe(t.info), classe: "in-mono" }], naTorre()),
    espera: ({ t, k }) => deAba(t, k, [{ texto: detalheDe(t.info) || rotuloEstado(t, k) }]),
    cortado: ({ t, k }) => deAba(t, k, [{ texto: tx("detalheCortado") }, { texto: t.info.cortado.prompt, rot: tx("bordoVoce"), classe: "in-sub" }]),
    resposta: ({ t, k }) => deAba(t, k, [{ texto: t.info.pergunta.texto }], naTorre(), t.info.pergunta.em), // um bot escrever depois não a deixa mais nova
    erro: ({ t, k }) => deAba(t, k, [{ texto: detalheDe(t.info) || rotuloEstado(t, k) }]),
    pergunta: ({ a }) => linha({
      inicio: celulaCodigo("aguarda"), titulo: a.titulo, proj: projeto(a.hub_id, [a.bot?.nome, a.projeto].filter(Boolean).join(" · ")),
      extra: a.bot ? window.BotsAba?.rosto(a.bot.agente_id, 18) : null, linhas: [{ texto: a.pergunta }], tempo: tempoCurto(a.atualizado_em), acoes: [naTorre()] }),
    bot: ({ b }) => linha({
      inicio: celulaCodigo("aguarda"), titulo: b.nome, proj: el("span", { class: "in-projeto" }, "OpenBot"), extra: window.BotsAba?.rosto(b.id, 18),
      linhas: [{ texto: txp("twBotPediu", b.pendencias) }], acoes: [{ rotulo: tx("twBotVer"), ic: "arrow-right", fn: () => window.OpenBot.abrir(b.id) }] }),
  };

  function trabalhando({ t, k }) {
    const aba = ini.dados?.abas[t.info.tid];
    const parada = k === "limite" || k === "subag";
    const acao = aba?.ultima_acao, dito = !parada && acao?.descricao;
    return deAba(t, k, [pedidoDe(aba?.ultimo_prompt),
      { texto: parada ? detalheDe(t.info) || rotuloEstado(t, k) : dito || acao?.resumo, dica: dito ? acao.resumo : null, classe: parada || dito ? "in-sub" : "in-sub in-mono" }]);
  }

  /** Conversa fechada: o pedido, como terminou, e o caminho de volta. */
  function recente(s) {
    const ler = { rotulo: tx("inLer"), ic: "eye", fn: async () => { if (estado.hubAtual?.id !== s.hub_id) await selecionarHub(s.hub_id); abrirLeitor(s.session_id, s.hub_id); } };
    const retomar = { rotulo: tx("retomar"), ic: "resume", escrita: true, fn: () => abrirTerminal("resume", s.session_id, s.hub_id) };
    const caps = capsDaSessao(s);
    const acoes = [caps.retomar ? retomar : null, caps.ler_conversa ? ler : null].filter(Boolean);
    const titulo = s.titulo || tx("conversaNova");
    const repete = String(s.ultimo_prompt || "").startsWith(titulo.replace(/…$/, "")); // conversa de um pedido só: o título já é ele
    return linha({ inicio: el("span", { class: "in-quando" }, elTempo(s.quando)), titulo, proj: projeto(s.hub_id, s.hub_nome),
      extra: glifoAgente({ cli: s.cli, nome: nomeDoCli(s.cli) }, "ag-glifo-inline"),
      linhas: [{ ...pedidoDe(repete ? "" : s.ultimo_prompt), classe: "in-sub" },
        { texto: s.parou ? tx("inParou") : resumoResposta(s.resposta, 200), classe: "in-sub" }], acoes });
  }

  // ---- desenho --------------------------------------------------------------------------------------
  /** Lista por chave: só a linha que mudou é refeita, e quem está com o foco num botão continua nele. */
  function listar(ul, itens) {
    const antes = new Map([...ul.children].map((n) => [n.dataset.chave, n]));
    itens.forEach(({ chave, sig, criar }, i) => {
      const s = JSON.stringify([sig, idiomaAtual()]);
      let n = antes.get(chave);
      antes.delete(chave);
      if (!n || n.dataset.sig !== s) {
        const foco = n?.contains(document.activeElement) ? document.activeElement.dataset.acao : null;
        const novo = criar();
        novo.dataset.chave = chave;
        novo.dataset.sig = s;
        // o texto novo costuma chegar no meio do deslize: a linha refeita continua o movimento de onde estava
        for (const a of n?.getAnimations() || []) {
          const b = novo.animate(a.effect.getKeyframes(), a.effect.getTiming());
          b.currentTime = a.currentTime;
        }
        n?.replaceWith(novo);
        n = novo;
        if (foco != null) (n.querySelector(`[data-acao="${foco}"]`) || n.querySelector("button"))?.focus({ preventScroll: true });
      }
      if (ul.children[i] !== n) ul.insertBefore(n, ul.children[i] || null);
    });
    for (const n of antes.values()) n.remove();
  }

  /** Um projeto só não toma a lista: no máximo metade das linhas, se houver outros para mostrar. A ordem é a do tempo. */
  function variar(lista) {
    const porHub = new Map(), fica = [], sobra = [];
    for (const s of lista) {
      const n = porHub.get(s.hub_id) || 0;
      porHub.set(s.hub_id, n + 1);
      (n < RECENTES / 2 ? fica : sobra).push(s);
    }
    const escolha = new Set([...fica.slice(0, RECENTES), ...sobra].slice(0, RECENTES));
    return lista.filter((s) => escolha.has(s));
  }

  function secao(id, titulo, itens, { contar = true } = {}) {
    const sec = $(`#in-${id}`);
    sec.hidden = !itens.length;
    const h = $("h2", sec), texto = contar ? `${titulo} (${itens.length})` : titulo;
    if (h.textContent !== texto) h.textContent = texto;
    listar($("ul", sec), itens);
  }

  /** O item que muda de seção desliza até a nova; na chegada à tela (e na primeira carga) nada se move. */
  function render() {
    if (!ativo()) return;
    if (!ini.calmo || window.Torre?.aberta() || window.OpenBot?.aberta()) return desenhar(); // coberto por uma sala: sem movimento
    const raiz = $("#inicio-geral");
    const chave = (n) => n.dataset.chave || n.id;
    const k = () => new Map($$(".in-linha", raiz).map((n) => [chave(n), n.firstElementChild?.dataset.k]));
    const antes = k();
    deslizar(raiz, ".in-linha, .in-sec > h2", chave, desenhar);
    for (const n of $$(".in-linha", raiz)) {
      const de = antes.get(chave(n)), cel = n.firstElementChild;
      if (de && cel.dataset.k && de !== cel.dataset.k) realcarMudanca(n, cel);
    }
  }

  function desenhar() {
    // o mesmo cuidado das outras listas: menu ou arraste em curso não é interrompido; a próxima rodada desenha
    if (interacaoAberta()) return;
    const lista = partidasOrdenadas().filter(({ t }) => t.info.modo !== "shell");
    const base = (t, k) => [k, tituloPartida(t), t.info.hub_nome, corDaAba(t), tempoCurto(desdeDaAba(t)), detalheDe(t.info), window.BotsAba?.sig(t)];
    const voce = window.Torre?.itensVoce(lista, ini.dados) || [];
    secao("voce", tx("twEsperandoVoce"), voce.map((x) => ({
      chave: `${x.tipo}|${x.p?.id ?? x.a?.id ?? x.b?.id ?? x.t.info.tid}`,
      sig: x.t ? [base(x.t, x.k), x.p?.resumo, x.t.info.cortado, x.t.info.pergunta?.texto, tempoCurto(x.t.info.pergunta?.em)] : [x.a?.titulo, x.a?.pergunta, x.a && tempoCurto(x.a.atualizado_em), x.b?.nome, x.b?.pendencias],
      criar: () => ESPERANDO[x.tipo](x) })));
    const de = (ks) => lista.filter(({ k }) => ks.includes(k));
    secao("terminou", tx("twTerminou"), de(["pronto"]).filter(({ t }) => !faltaResposta(t)).map(({ t, k }) => {
      // você acabou de responder: a pergunta antiga aqui pareceria descartada
      const resposta = t.info.respondendo && aCaminho(t) ? `${tx("twRespostaEnviada")} ${aCaminho(t).texto}` : resumoResposta(ini.dados?.abas[t.info.tid]?.ultima_resposta, 280);
      return { chave: t.info.tid, sig: [base(t, k), resposta], criar: () => deAba(t, k, [{ texto: resposta || rotuloEstado(t, k) }]) };
    }));
    secao("trabalhando", tx("inTrabalhando"), de(["ativo", "subag", "limite"]).map((x) => {
      const aba = ini.dados?.abas[x.t.info.tid];
      return { chave: x.t.info.tid, sig: [base(x.t, x.k), rotuloEstado(x.t, x.k), aba?.ultimo_prompt, aba?.ultima_acao?.resumo, aba?.ultima_acao?.descricao], criar: () => trabalhando(x) };
    }));
    // recentes: só as fechadas (as abertas já estão na lateral)
    const recentes = variar((ini.recentes || []).filter((s) => !sessaoAbertaAqui(s.session_id)));
    secao("recentes", tx("inRecentes"), recentes.map((s) => {
      return { chave: s.session_id, sig: [s, quando(s.quando), corDoHub(estado.hubs.find((h) => h.id === s.hub_id) || {})], criar: () => recente(s) };
    }), { contar: false });
    const calmo = $("#in-calmo");
    calmo.hidden = !!voce.length;
    const nada = $("#in-trabalhando").hidden && $("#in-terminou").hidden;
    const frase = ini.dados || !lista.length ? tx(nada ? "inNadaAcontece" : "inNadaEspera") : "";
    if (calmo.textContent !== frase) calmo.textContent = frase;
    $("#in-vazio").hidden = !ini.recentes || recentes.length > 0 || lista.length > 0;
  }

  // voltou ao Cais: uma conversa pode ter sido apagada ou terminada por fora
  window.addEventListener("focus", () => { if (ativo() && Date.now() - ini.recentesEm > 2000) buscar({ recentes: true }); });

  return { entrar, aoSincronizar, render, ativo, _ini: ini };
})();
