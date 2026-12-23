/*
 * Ferramental do Cais para os agentes do OpenBot (painel por agente; co/ferramental.py, co/membros.py).
 *
 * Um <dialog> próprio, aberto pelo botão "Ferramental do Cais" do cartão do bot (static/openbot.js) ou por
 * "Dar boas-vindas". Tudo com botão rotulado (nada só por atalho):
 *   - sem o kit: explicação + nível inicial + "Dar boas-vindas" (cria o membro, instala a skill, grava a credencial);
 *   - com o kit: nível (Leitura/Conversa/Controle), projetos do Controle, chave "pode responder pedidos",
 *     skill (Instalar), configuração do MCP com Copiar, Testar, token novo (mostrado uma vez), Atividade e Revogar;
 *   - bots novos: "Kit de boas-vindas para bots novos" (Perguntar/Automático) e o nível padrão.
 * Usa de app.js: el, icone, tx, txp, api, toast, confirmar, copiar, elTempo.
 */
(function () {
  "use strict";
  const NIVEIS = ["leitura", "conversa", "controle"];
  const ROT_NIVEL = { leitura: "fmNivelLeitura", conversa: "fmNivelConversa", controle: "fmNivelControle" };
  const DICA_NIVEL = { leitura: "fmNivelLeituraDica", conversa: "fmNivelConversaDica", controle: "fmNivelControleDica" };
  let dlg = null;
  let atual = null; // { aid, nome }

  function montar() {
    if (dlg) return;
    dlg = el("dialog", { class: "fm-dlg", id: "dlg-ferramental", "aria-labelledby": "fm-titulo" });
    document.body.append(dlg);
  }

  const secao = (titulo, ...filhos) => el("section", { class: "fm-secao" }, el("h3", { class: "fm-secao-tit" }, titulo), ...filhos);
  const linhaCopiar = (rotulo, valor, vazio) => el("div", { class: "fm-campo-copiar" },
    el("span", { class: "fm-campo-rot" }, rotulo),
    valor ? el("code", { class: "fm-campo-val mono" }, valor) : el("span", { class: "fm-campo-vazio" }, `${vazio || ""} · ${tx("fmDeixeVazio")}`),
    valor ? el("button", { class: "btn btn-sm", type: "button", onclick: () => copiar(valor) }, icone("copy"), tx("fmCopiar")) : el("span", {}));

  async function abrir(aid, nome, opcoes = {}) {
    montar();
    atual = { aid, nome: nome || aid };
    await pintar(opcoes);
    if (!dlg.open) dlg.showModal();
  }

  async function pintar(opcoes = {}) {
    if (!atual) return;
    let info, hubs = [];
    try {
      [info, hubs] = await Promise.all([api("GET", `/api/membros/agente/${encodeURIComponent(atual.aid)}`), api("GET", "/api/hubs")]);
    } catch (e) { toast(e.message, "erro"); return; }
    const m = info.membro && info.membro.ativo ? info.membro : null;
    const corpo = el("div", { class: "dlg-corpo fm-corpo" });
    const form = el("form", { method: "dialog", novalidate: true, class: "fm-form" },
      el("header", { class: "dlg-cabecalho" },
        el("div", {}, el("h2", { id: "fm-titulo" }, tx("fmTitulo", { nome: atual.nome })),
          el("p", { class: "dlg-sub" }, m ? tx("fmSubMembro", { par: m.par }) : tx("fmSubSemKit"))),
        el("button", { class: "btn-icone", type: "button", "aria-label": tx("fechar2"), onclick: () => dlg.close() }, icone("x"))),
      corpo,
      el("footer", { class: "dlg-rodape" },
        el("span", { class: "fm-folga" }),
        el("button", { class: "btn", type: "button", onclick: () => dlg.close() }, tx("fmFechar"))));
    if (!m) corpo.append(...semKit(info));
    else corpo.append(...comKit(info, m, hubs));
    corpo.append(secaoBotsNovos(info.padrao));
    dlg.replaceChildren(form);
    if (opcoes.focar) requestAnimationFrame(() => dlg.querySelector(opcoes.focar)?.focus());
  }

  // ---- sem o kit (agente novo ou revogado) ----
  function semKit(info) {
    const padrao = info.padrao?.nivel_padrao || "leitura";
    const sel = el("select", { class: "fm-select", "aria-label": tx("fmNivelInicial") },
      ...NIVEIS.map((n) => el("option", { value: n, selected: n === padrao }, tx(ROT_NIVEL[n]))));
    const apresentar = el("input", { type: "checkbox", checked: true });
    const botao = el("button", { class: "btn primario", type: "button", id: "fm-boas-vindas" }, icone("plug"), tx("fmDarBoasVindas"));
    botao.onclick = async () => {
      botao.disabled = true;
      try {
        const r = await api("POST", "/api/membros/boas-vindas", { agente_id: atual.aid, nome: atual.nome, nivel: sel.value, apresentar: apresentar.checked });
        toast(r.aviso === "falta_projetos" ? tx("fmKitFaltaProjetos", { nome: atual.nome }) : tx("fmKitAplicado", { nome: atual.nome }), r.aviso ? "aviso" : "ok");
        if (r.apresentacao_falhou) toast(tx("fmApresentacaoFalhou"), "aviso");
        window.OpenBot?.atualizarEquipe?.();
        await pintar();
      } catch (e) { botao.disabled = false; toast(e.message, "erro"); }
    };
    const revogado = info.kit?.estado === "revogado";
    return [
      el("p", { class: "fm-intro" }, tx(revogado ? "fmIntroRevogado" : "fmIntroSemKit", { nome: atual.nome })),
      el("ul", { class: "fm-lista-kit" },
        el("li", {}, tx("fmKitPasso1")), el("li", {}, tx("fmKitPasso2")),
        el("li", {}, tx("fmKitPasso3", { pasta: info.pasta || "" })), el("li", {}, tx("fmKitPasso4"))),
      info.pasta_existe ? null : el("p", { class: "alerta aviso fm-alerta" }, icone("alert"), el("span", {}, tx("fmSemPasta", { pasta: info.pasta || "" }))),
      el("div", { class: "fm-acoes" }, el("label", { class: "fm-rot-inline" }, tx("fmNivelInicial"), sel), botao),
      el("label", { class: "fm-projeto" }, apresentar, el("span", {}, tx("fmApresentar"))),
      el("p", { class: "fm-nota" }, tx("fmApresentarDica")),
      el("p", { class: "fm-nota" }, tx("fmNotaControleKit")),
    ].filter(Boolean);
  }

  // ---- com o kit ----
  function comKit(info, m, hubs) {
    const salvar = async (campos, msg) => {
      try {
        await api("PUT", `/api/membros/${m.id}`, campos);
        if (msg) toast(msg, "ok");
        window.OpenBot?.atualizarEquipe?.();
        await pintar();
      } catch (e) { toast(e.message, "erro"); await pintar(); }
    };
    const avisos = [];
    if (m.orfao) avisos.push(el("p", { class: "alerta aviso fm-alerta" }, icone("alert"), el("span", {}, tx("fmOrfao"))));
    if (m.kit_em_dia === false) {
      avisos.push(el("div", { class: "alerta aviso fm-alerta" }, icone("alert"), el("span", {}, tx("fmKitVelho")), " ",
        el("button", { class: "btn btn-sm", type: "button", onclick: async () => {
          try { await api("POST", `/api/membros/${m.id}/skill`); toast(tx("fmKitEmDia"), "ok"); await pintar(); } catch (e) { toast(e.message, "erro"); }
        } }, icone("refresh"), tx("fmAtualizarKit"))));
    }
    if (m.aviso === "falta_projetos") avisos.push(el("p", { class: "alerta aviso fm-alerta" }, icone("alert"), el("span", {}, tx("fmFaltaProjetos"))));

    // nível
    const niveis = el("div", { class: "fm-niveis", role: "radiogroup", "aria-label": tx("fmNivel") },
      ...NIVEIS.map((n) => {
        const r = el("input", { type: "radio", name: "fm-nivel", value: n, checked: m.nivel === n });
        r.onchange = () => {
          if (n === "controle" && !m.projetos_controle.length) toast(tx("fmEscolhaProjetos"), "aviso");
          salvar({ nivel: n }, tx("fmNivelSalvo", { nivel: tx(ROT_NIVEL[n]) }));
        };
        return el("label", { class: "fm-nivel" + (m.nivel === n ? " ativo" : "") }, r,
          el("span", { class: "fm-nivel-rot" }, tx(ROT_NIVEL[n])), el("span", { class: "fm-nivel-dica" }, tx(DICA_NIVEL[n])));
      }));

    // projetos do controle
    const marcados = new Set(m.projetos_controle || []);
    const projetos = el("div", { class: "fm-projetos" }, ...(hubs.length ? hubs.map((h) => {
      const cb = el("input", { type: "checkbox", checked: marcados.has(h.id) });
      cb.onchange = () => {
        cb.checked ? marcados.add(h.id) : marcados.delete(h.id);
        salvar({ projetos_controle: [...marcados] }, null);
      };
      return el("label", { class: "fm-projeto" }, cb, el("span", {}, h.nome));
    }) : [el("p", { class: "fm-nota" }, tx("fmSemProjetos"))]));

    // chave de pedidos
    const chave = el("input", { type: "checkbox", checked: !!m.responder_pedidos, disabled: m.nivel !== "controle" });
    chave.onchange = async () => {
      if (chave.checked) {
        const ok = await confirmar({ titulo: tx("fmPedidosConfirmaTitulo"), mensagem: tx("fmPedidosConfirmaMsg", { nome: m.nome }), ok: tx("fmLigar"), perigo: true });
        if (!ok) { chave.checked = false; return; }
      }
      salvar({ responder_pedidos: chave.checked }, null);
    };

    // skill
    const btSkill = el("button", { class: "btn btn-sm", type: "button" }, icone("files"), info.skill_instalada ? tx("fmReinstalarSkill") : tx("fmInstalarSkill"));
    btSkill.onclick = async () => {
      const ok = await confirmar({ titulo: tx("fmSkillConfirmaTitulo"), mensagem: tx("fmSkillConfirmaMsg", { pasta: info.pasta || "" }), ok: tx("fmInstalarSkill") });
      if (!ok) return;
      try { await api("POST", `/api/membros/${m.id}/skill`); toast(tx("fmSkillInstalada"), "ok"); await pintar(); } catch (e) { toast(e.message, "erro"); }
    };

    const btApresentar = el("button", { class: "btn btn-sm", type: "button" }, icone("send"), tx("fmReapresentar"));
    btApresentar.onclick = async () => {
      btApresentar.disabled = true;
      try { await api("POST", `/api/membros/${m.id}/apresentar`); toast(tx("fmApresentado", { nome: m.nome }), "ok"); } catch (e) { toast(e.message, "erro"); }
      btApresentar.disabled = false;
    };

    // avisos por evento que o bot ligou (avisar_me)
    const vigias = m.vigias || [];
    const secVigias = !vigias.length ? null : secao(tx("fmVigias"), el("p", { class: "fm-nota" }, tx("fmVigiasDica")),
      el("ul", { class: "fm-atividade" }, ...vigias.map((v) => el("li", { class: "fm-ativ" },
        el("span", { class: "fm-ativ-det" }, tx("fmVigiaLinha", { eventos: v.eventos.map((x) => tx(`fmEv_${x}`)).join(", "), ate: new Date(v.ate).toLocaleString(idiomaAtual(), { hour: "2-digit", minute: "2-digit" }), n: v.avisos })),
        el("button", { class: "btn btn-sm", type: "button", onclick: async () => {
          try { await api("DELETE", `/api/membros/${m.id}/vigias/${v.id}`); } catch (e) { toast(e.message, "erro"); }
          await pintar();
        } }, tx("fmVigiaParar"))))));

    // MCP
    const c = info.config || {};
    const mcp = el("div", { class: "fm-mcp" },
      el("ol", { class: "fm-passos" },
        el("li", {}, tx("fmMcpPasso1")), el("li", {}, tx("fmMcpPasso2")), el("li", {}, tx("fmMcpPasso3")), el("li", {}, tx("fmMcpPasso4"))),
      linhaCopiar(tx("fmMcpNome"), c.nome),
      linhaCopiar(tx("fmMcpTransporte"), c.transporte),
      linhaCopiar(tx("fmMcpComando"), c.command),
      linhaCopiar(tx("fmMcpArgumento"), (c.args || [])[0]),
      linhaCopiar(tx("fmMcpEnv"), "", tx("fmNenhuma")),
      linhaCopiar(tx("fmMcpPasta"), "", tx("fmVazio")),
      el("p", { class: "fm-nota" }, tx("fmMcpNota")),
      el("div", { class: "fm-acoes" },
        el("button", { class: "btn btn-sm", type: "button", onclick: () => copiar(JSON.stringify(c.json || {}, null, 2)) }, icone("copy"), tx("fmCopiarJson")),
        el("span", { class: "fm-nota" }, tx("fmCopiarJsonDica"))));

    // testar
    const resultado = el("div", { class: "fm-teste", "aria-live": "polite" });
    const testar = async () => {
      try {
        const t = await api("GET", `/api/membros/${m.id}/teste`);
        resultado.replaceChildren(
          linhaTeste(t.credencial, tx("fmTesteCredencial")),
          linhaTeste(t.skill_instalada, tx("fmTesteSkill")),
          linhaTeste(t.chamou_estrutura, t.chamou_estrutura ? tx("fmTesteEstruturaSim") : tx("fmTesteEstruturaNao")),
          t.estrutura_em ? el("p", { class: "fm-nota" }, tx("fmTesteQuando"), " ", elTempo(t.estrutura_em)) : null);
      } catch (e) { resultado.replaceChildren(el("p", { class: "alerta erro" }, e.message)); }
    };

    // token
    const tokenBox = el("div", { class: "fm-token", "aria-live": "polite" });
    const btToken = el("button", { class: "btn btn-sm", type: "button" }, icone("refresh"), tx("fmTokenNovo"));
    btToken.onclick = async () => {
      const ok = await confirmar({ titulo: tx("fmTokenConfirmaTitulo"), mensagem: tx("fmTokenConfirmaMsg"), ok: tx("fmTokenNovo"), perigo: true });
      if (!ok) return;
      try {
        const r = await api("POST", `/api/membros/${m.id}/token`);
        tokenBox.replaceChildren(el("p", { class: "fm-nota" }, tx("fmTokenUmaVez")),
          el("div", { class: "fm-campo-copiar" }, el("code", { class: "fm-campo-val mono" }, r.token),
            el("button", { class: "btn btn-sm", type: "button", onclick: () => copiar(r.token) }, icone("copy"), tx("fmCopiar"))));
      } catch (e) { toast(e.message, "erro"); }
    };

    // atividade
    const lista = el("ol", { class: "fm-atividade" }, el("li", { class: "fm-nota" }, tx("fmCarregando")));
    api("GET", `/api/membros/${m.id}/atividade?limite=25`).then((r) => {
      const itens = r.atividade || [];
      lista.replaceChildren(...(itens.length ? itens.map((a) => el("li", { class: "fm-ativ" + (a.ok ? "" : " falhou") },
        elTempo(a.ts), el("span", { class: "fm-ativ-ferr mono" }, a.ferramenta), a.tid ? el("span", { class: "fm-ativ-tid mono" }, String(a.tid).slice(0, 12)) : null,
        el("span", { class: "fm-ativ-ok" }, a.ok ? tx("fmOk") : tx("fmRecusado")), a.detalhe ? el("span", { class: "fm-ativ-det" }, a.detalhe) : null))
        : [el("li", { class: "fm-nota" }, tx("fmSemAtividade"))]));
    }).catch(() => lista.replaceChildren(el("li", { class: "fm-nota" }, tx("fmSemAtividade"))));

    // revogar
    const btRevogar = el("button", { class: "btn perigo btn-sm", type: "button" }, icone("trash"), tx("fmRevogar"));
    btRevogar.onclick = async () => {
      const ok = await confirmar({ titulo: tx("fmRevogarTitulo", { nome: m.nome }), mensagem: tx("fmRevogarMsg"), ok: tx("fmRevogar"), perigo: true });
      if (!ok) return;
      const skill = await confirmar({ titulo: tx("fmRemoverSkillTitulo"), mensagem: tx("fmRemoverSkillMsg"), ok: tx("fmRemoverSkill"), cancelar: tx("fmManterSkill"), perigo: true });
      try {
        await api("POST", `/api/membros/${m.id}/revogar`, { remover_skill: !!skill });
        toast(tx("fmRevogado", { nome: m.nome }), "ok");
        window.OpenBot?.atualizarEquipe?.();
        await pintar();
      } catch (e) { toast(e.message, "erro"); }
    };

    return [
      ...avisos,
      secao(tx("fmNivel"), niveis),
      secao(tx("fmProjetosControle"), el("p", { class: "fm-nota" }, tx("fmProjetosControleDica")), projetos),
      secao(tx("fmPedidos"), el("label", { class: "interruptor" }, chave, el("span", { class: "interruptor-trilho" }), tx("fmPedidosRotulo")),
        el("p", { class: "fm-nota" }, tx("fmPedidosDica"))),
      secao(tx("fmSkill"), el("p", { class: "fm-nota" }, info.skill_instalada ? tx("fmSkillSim") : tx("fmSkillNao")),
        info.skill_instalada ? el("p", { class: "fm-nota" }, `${m.kit_em_dia ? `${tx("fmKitEmDia")} ` : ""}${tx("fmTerminal")}`) : null, el("div", { class: "fm-acoes" }, btSkill, btApresentar)),
      secVigias,
      secao(tx("fmMcp"), mcp),
      secao(tx("fmTestar"), el("p", { class: "fm-nota" }, tx("fmTestarDica")),
        el("div", { class: "fm-acoes" }, el("button", { class: "btn btn-sm", type: "button", onclick: testar }, icone("check"), tx("fmTestar"))), resultado),
      secao(tx("fmToken"), el("p", { class: "fm-nota" }, tx("fmTokenDica")), el("div", { class: "fm-acoes" }, btToken), tokenBox),
      secao(tx("fmAtividade"), lista),
      secao(tx("fmRevogarSecao"), el("p", { class: "fm-nota" }, tx("fmRevogarDica")), el("div", { class: "fm-acoes" }, btRevogar)),
    ].filter(Boolean);
  }

  function linhaTeste(ok, texto) {
    return el("p", { class: "fm-teste-linha" + (ok ? " ok" : "") }, icone(ok ? "check" : "info"), el("span", {}, texto));
  }

  // ---- preferências globais (também em Preferências) ----
  function secaoBotsNovos(padrao) {
    const p = padrao || { modo: "perguntar", nivel_padrao: "leitura" };
    const modo = el("select", { class: "fm-select", "aria-label": tx("fmKitModo") },
      el("option", { value: "perguntar", selected: p.modo === "perguntar" }, tx("fmKitPerguntar")),
      el("option", { value: "automatico", selected: p.modo === "automatico" }, tx("fmKitAutomatico")));
    const nivel = el("select", { class: "fm-select", "aria-label": tx("fmNivelPadrao") },
      ...NIVEIS.map((n) => el("option", { value: n, selected: p.nivel_padrao === n }, tx(ROT_NIVEL[n]))));
    const salvar = async () => {
      try {
        await definirKit({ modo: modo.value, nivel_padrao: nivel.value });
        toast(tx("fmPrefSalva"), "ok");
      } catch (e) { toast(e.message, "erro"); }
    };
    modo.onchange = salvar;
    nivel.onchange = salvar;
    return el("details", { class: "fm-secao fm-bots-novos" },
      el("summary", { class: "fm-secao-tit" }, tx("fmBotsNovos")),
      el("label", { class: "fm-rot-bloco" }, tx("fmKitModo"), modo),
      el("label", { class: "fm-rot-bloco" }, tx("fmNivelPadrao"), nivel),
      el("p", { class: "fm-nota" }, tx("fmBotsNovosDica")));
  }

  async function definirKit(campos) {
    const r = await api("PUT", "/api/preferencias/membros-kit", campos);
    window.OpenBot?.definirKitPref?.(r);
    return r;
  }

  window.Ferramental = { abrir, definirKit, recarregar: () => pintar() };
})();
