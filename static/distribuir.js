/*
 * Distribuir tarefas: uma lista da conversa (do agente ou da pessoa) vira linhas, e cada linha vai para a aba escolhida.
 *
 * Abre pelo botão "Distribuir" do cabeçalho da aba (com ou sem o Chat), pelo do fim da mensagem com lista, pelo menu "Mais"
 * do Chat e pela paleta (sem atalho próprio).
 *   - o destino é a conversa da aba (tid + session_id), nunca o título. Aba fechada ou com outra conversa: a linha fica
 *     sem destino, e linha sem destino não vai;
 *   - abas do Claude recebem pela fila do servidor (co/distribuir.py, co/fila.py) e cada linha mostra como ficou.
 *     "Repetir" manda só as que falharam; a entregue e a incerta não entram. A mesma chave é sempre o mesmo texto: se a
 *     linha ou a instrução mudou, a chave é outra, e quem barra a repetida é a posição na lista, no servidor;
 *   - o servidor lembra o que já saiu de cada lista (sem guardar o texto): recarregar a janela e reabrir mostra o andamento,
 *     e ele não aceita a mesma linha duas vezes. Mandar tudo outra vez é "Começar de novo";
 *   - outros agentes não confirmam a entrega: o texto entra na caixa deles sem Enter (onde isso foi comprovado) ou é copiado.
 * As funções de `puro` não tocam na tela: tests/test_distribuir_js.py roda o arquivo no node.
 * Usa de app.js: el, icone, tx, txp, api, toast, copiar, estado, capsDaAba, claudeSaiu, tituloPartida, rotuloEstado,
 * temEstadoDeTurno, nomeAgente, focarTerminalDe, horaDaVolta, confirmar, pintarPasse, terminaisVisiveis; e de compositor.js: Compositor.
 */
(function (raiz) {
  "use strict";
  const MAX_LINHAS = 50; // co/distribuir.py
  const POLL_MS = 1500;
  const RE_ITEM = /^(\s*)([-*+•]|\d{1,9}[.)])\s+(\S.*)$/; // até 9 algarismos, como no Markdown
  const RE_CERCA = /^\s*(`{3,}(?=[^`]*$)|~{3,})(.*)$/;

  // ---- puro ----------------------------------------------------------------------------------------
  const recuo = (s) => s.replace(/\t/g, "    ").length;

  /** As listas de um texto em Markdown, cada uma com os itens de primeiro nível. O que está recuado debaixo de um item vai
   *  junto com ele; bloco de código fora de um item não é lista. Uma lista tem pelo menos dois itens. */
  function listasDoTexto(md) {
    const listas = [];
    let lista = null, cerca = null, branco = false;
    const fechar = () => { if (lista) listas.push(lista.itens); lista = null; };
    for (const bruta of String(md || "").replace(/\r\n?/g, "\n").split("\n")) {
      const linha = bruta.trimEnd();
      const c = RE_CERCA.exec(linha);
      if (cerca || c) {
        const dentro = lista && (cerca ? cerca.dentro : recuo(/^\s*/.exec(linha)[0]) > lista.base);
        if (!dentro) fechar(); else lista.itens[lista.itens.length - 1].push(linha);
        if (!cerca) cerca = { marca: c[1], dentro };
        else if (c && !c[2] && c[1].startsWith(cerca.marca)) cerca = null; // fecha com a mesma marca, do mesmo tamanho ou maior, e mais nada
        branco = false;
        continue;
      }
      if (!linha.trim()) { branco = true; continue; }
      const m = RE_ITEM.exec(linha);
      const r = recuo(/^\s*/.exec(linha)[0]);
      const numerada = m ? /\d/.test(m[2]) : false;
      if (m && lista && r <= lista.base + 1 && numerada === lista.numerada) lista.itens.push([m[3]]);
      else if (lista && (r > lista.base + (branco ? 1 : 0) || (!branco && (m ? lista.numerada : !/^#{1,6}\s/.test(linha))))) {
        lista.itens[lista.itens.length - 1].push(linha); // subitem, continuação, ou "- detalhe" colado debaixo de um "1."
      } else {
        fechar();
        if (m) lista = { base: r, numerada, itens: [[m[3]]] };
      }
      branco = false;
    }
    fechar();
    return listas.filter((x) => x.length > 1).map((itens) => itens.map(juntar).filter(Boolean)).filter((x) => x.length > 1);
  }

  /** As linhas de um item num texto só, sem o recuo comum e sem a caixinha de tarefa. */
  function juntar([primeira, ...resto]) {
    const cheias = resto.filter((x) => x.trim());
    const menor = Math.min(...cheias.map((x) => recuo(/^\s*/.exec(x)[0])), Infinity);
    return [primeira.replace(/^\[[ xX]\]\s+/, ""), ...resto.map((x) => x.replace(/\t/g, "    ").slice(Number.isFinite(menor) ? menor : 0))].join("\n").trim();
  }

  /** O que a pessoa escreveu ou colou: as listas do texto; sem nenhuma, cada linha cheia é um item. */
  function itensEscritos(texto) {
    const listas = listasDoTexto(texto);
    if (listas.length) return listas.flat();
    return String(texto || "").split("\n").map((x) => x.trim().replace(RE_ITEM, "$3").replace(/^\[[ xX]\]\s+/, "")).filter(Boolean);
  }

  const viraComando = (texto) => /^[/!#]/.test(String(texto || "").trim());

  /** O texto exato que a aba recebe. Uma linha que começaria com "/", "!" ou "#" seria um comando para o agente: leva "- ". */
  function compor(linha, comum) {
    const corpo = String(linha || "").trim(), instrucao = String(comum || "").trim();
    if (!corpo) return "";
    return (viraComando(corpo) ? "- " : "") + corpo + (instrucao ? `\n\n${instrucao}` : "");
  }

  /** `n`: a posição na lista, que é como o servidor reconhece a linha depois de recarregar. */
  const novaLinha = (texto, n = 0) => ({ texto, original: texto, n, destino: null, sit: "", motivo: null, chave: null, aceita: false, enviado: null, textos: {} });

  const ESPERANDO = new Set(["mandando", "fila", "enviando"]);
  const FEITAS = new Set([...ESPERANDO, "entregue", "conferir", "inserida"]); // estas não mudam de destino nem de texto

  /** Escolher (ou trocar) a aba. A mensagem antiga, se ficou na fila sem destino, o servidor tira no próximo envio. */
  function escolher(l, destino) {
    Object.assign(l, { destino, chave: null, aceita: false, sit: "", motivo: null });
  }

  /** A aba do destino ainda é a mesma conversa? `abas`: Map tid → {sid, hub}. Devolve se a linha perdeu o destino. */
  function conferirDestino(l, abas, hub) {
    if (!l.destino || FEITAS.has(l.sit)) return false;
    const a = abas.get(l.destino.tid);
    const motivo = !a ? "fechada" : a.hub !== hub ? "outro_projeto" : a.sid !== l.destino.sid ? "outra_conversa" : null;
    if (!motivo) return false;
    l.destino = null;
    l.sit = "sem_destino";
    l.motivo = motivo;
    return true;
  }

  const paraEnviar = (linhas) => linhas.filter((l) => l.destino?.tipo === "fila" && l.sit === "" && l.texto.trim());
  const paraRepetir = (linhas) => linhas.filter((l) => l.destino?.tipo === "fila" && l.sit === "falhou" && l.texto.trim());

  function pedido(hub, lista, linhas, comum, novaChave) {
    return { hub_id: hub, ...lista, linhas: linhas.map((l) => {
      const texto = compor(l.texto, comum);
      if (!l.chave || l.textos[l.chave] !== texto) Object.assign(l, { chave: novaChave(), aceita: false });
      l.textos[l.chave] = l.enviado = texto;
      l.sit = "mandando";
      l.motivo = null;
      return { chave: l.chave, n: l.n, tid: l.destino.tid, session_id: l.destino.sid || "", texto: l.enviado };
    }) };
  }

  /** A resposta do servidor sobre uma linha. */
  function aplicar(l, r) {
    let { situacao: sit, motivo } = r;
    if (r.vale) { // o item já tinha saído (outra janela, antes de recarregar): é a mensagem de lá que conta, na aba dela
      Object.assign(l, { chave: r.vale, enviado: l.textos[r.vale] || null });
      if (!l.enviado) l.texto = l.original; // o que se mudou aqui não foi, e o que foi não está guardado
      if (l.destino?.tid !== r.tid) l.destino = { tid: r.tid, sid: r.session_id, tipo: sit === "inserida" ? "manual" : "fila", nome: "" };
    }
    if (sit === "desconhecida") [sit, motivo] = l.aceita ? ["conferir", "sem_registro"] : ["falhou", "nao_chegou"];
    if (["fila", "enviando", "entregue", "conferir"].includes(sit)) l.aceita = true;
    if (sit === "sem_destino") l.destino = null;
    l.sit = sit;
    l.motivo = motivo || null;
  }

  /** O andamento que o servidor guardou, numa janela que não sabe dele. Não mexe na linha que já tem o seu. */
  function restaurar(linhas, guardadas) {
    for (const r of guardadas || []) {
      const l = linhas[r.n];
      if (!l || FEITAS.has(l.sit) || (r.situacao === "sem_destino" && (l.destino || l.sit))) continue;
      const { texto } = l; // o que a pessoa já escreveu nela fica à vista, mesmo que a linha trave
      aplicar(l, { ...r, vale: r.chave });
      l.texto = texto;
    }
  }

  /** O que o campo da linha mostra: o que a aba recebeu ou, se a linha ainda pode mudar, só o corpo dela, sem a instrução. */
  const noCampo = (l) => (FEITAS.has(l.sit) && l.enviado) || l.texto;
  /** A linha já tinha saído (antes de recarregar, ou noutra janela), e a pessoa escreveu nela antes de o servidor dizer. */
  const escritaTarde = (l) => FEITAS.has(l.sit) && !l.enviado && l.texto !== l.original;

  /** "Começar de novo", já aceito: as linhas voltam ao texto da lista, sem destino. O que a pessoa escreveu ou escolheu depois do
   *  clique (`antes`: linha → como estava nele) fica. */
  function zerar(linhas, antes) {
    for (const l of linhas) {
      const a = antes.get(l) || { texto: l.original, destino: l.sit ? l.destino : null }; // trocou de lista e voltou
      Object.assign(l, novaLinha(l.original, l.n), { aviso: null, texto: l.texto === a.texto ? l.original : l.texto, destino: l.destino === a.destino ? null : l.destino });
    }
  }

  function contar(linhas) {
    const n = { total: linhas.length, destino: 0, entregue: 0, espera: 0, falhou: 0, conferir: 0, sem: 0, inserida: 0 };
    for (const l of linhas) {
      if (l.destino) n.destino++;
      if (ESPERANDO.has(l.sit)) n.espera++;
      else if (l.sit === "sem_destino") n.sem++;
      else if (l.sit in n) n[l.sit]++;
    }
    return n;
  }

  const puro = { listasDoTexto, itensEscritos, compor, novaLinha, escolher, conferirDestino, paraEnviar, paraRepetir, pedido, aplicar, restaurar, noCampo, escritaTarde, zerar, contar };

  // ---- tela ----------------------------------------------------------------------------------------
  let dlg = null, D = null, timer = 0;
  const memoria = new Map(); // mensagem → distribuição já começada: reabrir mostra o que aconteceu, não começa outra

  const itensDe = (x) => x.slice(0, MAX_LINHAS);
  const listaDe = (d) => ({ origem: d.origem, itens: itensDe(d.listas[d.i]) });
  const chaveDe = (t, listas) => JSON.stringify([t.info.tid, t.info.session_id, listas]); // a mesma lista, aberta do cabeçalho ou do Chat
  const jaFoi = (d) => d.linhas.some((l) => l.sit && l.sit !== "sem_destino");

  function abrir(t, { listas = [], fonte = "" } = {}) {
    if (!dlg) {
      dlg = el("dialog", { class: "dlg-largo dt-dlg", id: "dlg-distribuir", "aria-labelledby": "dt-titulo" });
      document.body.append(dlg);
      dlg.addEventListener("close", () => {
        clearTimeout(timer);
        timer = 0;
        const t = estado.terminais.get(D?.tid), b = t?.passe?.querySelector(".ps-dist"), a = document.activeElement;
        // o botão que abriu pode ter sido refeito com o andamento: sem para onde voltar, o foco fica no Fechar já escondido ou em lugar nenhum
        if (b && (!a || a === document.body || dlg.contains(a))) b.focus();
      });
      raiz.addEventListener("resize", () => { if (dlg.open && D?.nos && D.linhas.length) pintarNomes(); });
    }
    const chave = fonte && chaveDe(t, listas);
    D = (chave && memoria.get(chave)) || { chave, tid: t.info.tid, hub: t.info.hub_id,
      origem: t.info.session_id || t.info.tid, listas, i: Math.max(0, listas.length - 1), guardadas: [], comum: "", linhas: [], voo: false, lendo: false, mexeu: false, recomecando: null };
    if (!D.linhas.length) usarLista();
    pintar();
    if (!dlg.open) dlg.showModal();
    (dlg.querySelector(".dt-linha select:not(:disabled)") || dlg.querySelector("textarea") || dlg.querySelector("button"))?.focus();
    carregar(D);
  }

  function usarLista() {
    D.linhas = itensDe(D.listas[D.i] || []).map(novaLinha);
    restaurar(D.linhas, D.guardadas[D.i]);
  }

  const focarPrimeira = () => (dlg.querySelector(".dt-linha select:not(:disabled)") || dlg.querySelector(".dlg-cabecalho button")).focus();

  /** Pergunta ao servidor o que já saiu destas listas, e abre na que já começou. Se a pessoa já mexeu na janela ou foi para outro
   *  campo, a lista fica: só travam as linhas que já saíram. Sem resposta, segue: no envio ele confere de novo. */
  async function carregar(d) {
    if (d.listas.length) {
      const fica = ondeEstou();
      d.lendo = true;
      pintarRodape();
      try {
        const r = await api("POST", "/api/distribuir/andamento", { origem: d.origem, listas: d.listas.slice(0, 100).map(itensDe) });
        d.guardadas = r.listas;
        if (D === d && !d.mexeu && fica() && r.i != null && r.i !== d.i && d.linhas.every((l) => !l.destino && !l.sit)) {
          d.i = r.i;
          usarLista();
          pintar();
          focarPrimeira();
        } else restaurar(d.linhas, d.guardadas[d.i]); // pode travar a linha que estava com o foco
      } catch { /* o servidor recusa a repetida */ }
      d.lendo = false;
    }
    if (D !== d) return;
    const foco = document.activeElement;
    atualizar();
    if (dlg.open && foco?.disabled) { // a linha já tinha saído: quem mexia nela fica nela, no texto
      const campo = d.mexeu && foco.closest(".dt-linha")?.querySelector("textarea");
      if (campo) campo.focus(); else focarPrimeira();
    }
    agendar(0);
  }

  /** Da paleta ou do menu: a lista que está na caixa de mensagem, a última da conversa, ou um campo para escrever uma. */
  function daAba(t) {
    if (!t) return;
    const rascunho = Compositor.visivel(t) ? t.cmp.texto.value : "";
    const falas = t.chat ? [...t.chat.lista.querySelectorAll(".lt-msg")].map((n) => n.chatTexto).filter(Boolean).reverse() : [];
    for (const fonte of [rascunho, ...falas, t.dist?.fonte]) {
      const listas = listasDoTexto(fonte);
      if (listas.length) { abrir(t, { listas, fonte }); return; }
    }
    abrir(t);
  }

  /** Botão no fim de uma mensagem que tem lista (static/chat.js). */
  function botaoDaMensagem(t, texto) {
    if (estado.terminais.get(t.info.tid) !== t) return null; // conversa de subagente (só leitura)
    const listas = listasDoTexto(texto);
    if (!listas.length) return null;
    return el("div", { class: "chat-dist" }, el("button", { class: "btn btn-sm", type: "button", title: tx("distBotaoDica"), onclick: () => abrir(t, { listas, fonte: texto }) },
      icone("columns3"), tx("distBotao")));
  }

  /** Com várias listas na conversa, só o botão da última fica à vista; os outros aparecem com o mouse ou o foco na mensagem. */
  function soAUltima(lista) {
    const com = [...lista.querySelectorAll(".lt-msg")].filter((m) => m.querySelector(".chat-dist"));
    com.forEach((m, i) => {
      const anterior = i < com.length - 1;
      m.querySelector(".chat-dist").classList.toggle("anterior", anterior);
      m.classList.toggle("com-dist-fora", anterior && m.matches(".cmp-chat-user"));
    });
  }

  const abasDoProjeto = () => [...estado.terminais.values()].filter((t) => t.info.vivo && t.info.hub_id === D.hub && t.info.modo !== "shell");
  const sidDe = (t) => t.info.session_id || null;

  /** Abas que podem receber: `fila` = o Cais entrega e confirma; `manual` = a pessoa cola ou envia. */
  function opcoes() {
    const vistos = new Map(), saida = [];
    for (const t of abasDoProjeto()) {
      if (claudeSaiu(t)) continue;
      const caps = capsDaAba(t), fila = caps.hooks === "completo";
      if (fila && !sidDe(t)) continue; // ainda abrindo: sem conversa não há a que prender a linha
      const nome = tituloPartida(t), n = (vistos.get(nome) || 0) + 1;
      vistos.set(nome, n);
      const quem = `${nome}${n > 1 ? ` (${n})` : ""}${t.info.tid === D.tid ? ` ${tx("distEstaAba")}` : ""}`;
      saida.push({ tid: t.info.tid, sid: sidDe(t), tipo: fila ? "fila" : "manual", insere: !fila && !!caps.colar_sem_enviar,
        nome: quem, rotulo: [quem, fila || nome === nomeAgente(t) ? null : nomeAgente(t), temEstadoDeTurno(caps) ? rotuloEstado(t) : tx("distSemEstado")].filter(Boolean).join(" · ") });
    }
    return saida;
  }

  function pintar() {
    const fechar = () => dlg.close();
    const cab = el("header", { class: "dlg-cabecalho" },
      el("div", {}, el("h2", { id: "dt-titulo" }, tx("distTitulo")), el("p", { class: "dlg-sub" }, tx("distSub"))),
      el("button", { class: "btn-icone", type: "button", "aria-label": tx("fechar2"), onclick: fechar }, icone("x")));
    const corpo = el("div", { class: "dlg-corpo" });
    const resumo = el("p", { class: "dt-resumo", role: "status" });
    const rodape = el("footer", { class: "dlg-rodape dt-rodape" }, resumo);
    D.nos = { resumo };
    if (!D.linhas.length) {
      const campo = el("textarea", { id: "dt-escrever", rows: "7", placeholder: tx("distVazioExemplo") });
      corpo.append(el("div", { class: "campo" }, el("label", { for: "dt-escrever" }, tx("distVazio")), campo));
      rodape.append(el("button", { class: "btn", type: "button", onclick: fechar }, tx("fechar2")),
        el("button", { class: "btn primario", type: "button", onclick: () => {
          const itens = itensEscritos(campo.value);
          if (!itens.length) { resumo.textContent = tx("distVazioNada"); campo.focus(); return; }
          D.listas = [itens];
          D.i = 0;
          usarLista();
          pintar();
          dlg.querySelector(".dt-linha select")?.focus();
          carregar(D);
        } }, tx("distAbrirLinhas")));
      dlg.replaceChildren(cab, corpo, rodape);
      return;
    }
    if (D.listas.length > 1) {
      const sel = el("select", { id: "dt-lista", disabled: jaFoi(D) || undefined, onchange: (ev) => { D.mexeu = true; D.i = Number(ev.target.value); usarLista(); pintar(); dlg.querySelector("#dt-lista")?.focus(); agendar(0); } },
        ...D.listas.map((x, i) => el("option", { value: String(i), selected: i === D.i || undefined }, txp("distListaN", x.length, { i: i + 1, texto: curto(x[0], 50) }))));
      D.nos.lista = sel;
      corpo.append(el("div", { class: "campo" }, el("label", { for: "dt-lista" }, tx("distLista")), sel));
    }
    const comum = el("input", { id: "dt-comum", type: "text", maxlength: "1000", value: D.comum, placeholder: tx("distComumExemplo"), autocomplete: "off",
      oninput: () => { D.mexeu = true; D.comum = comum.value; for (const l of D.linhas) pintarPrevia(l); } });
    D.nos.nota = el("p", { class: "dt-nota", hidden: true }, tx("distReaberta")); // junto do campo: o resto da lista iria sem a instrução
    corpo.append(el("div", { class: "campo" }, el("label", { for: "dt-comum" }, tx("distComum")), comum, D.nos.nota));
    corpo.append(el("ol", { class: "dt-linhas", "aria-label": tx("distLinhas") }, ...D.linhas.map(montarLinha)));
    const cortadas = (D.listas[D.i] || []).length - D.linhas.length;
    if (cortadas > 0) corpo.append(el("p", { class: "dt-nota" }, txp("distCortadas", cortadas, { max: MAX_LINHAS })));
    D.nos.recomecar = el("button", { class: "btn btn-fantasma", type: "button", onclick: recomecar }, tx("distRecomecar"));
    D.nos.repetir = el("button", { class: "btn", type: "button", onclick: () => mandar(paraRepetir(D.linhas)) }, icone("refresh"), el("span", {}));
    D.nos.enviar = el("button", { class: "btn primario", type: "button", onclick: () => mandar(paraEnviar(D.linhas)) }, icone("send"), el("span", {}));
    D.nos.fechar = el("button", { class: "btn", type: "button", onclick: fechar,
      onkeydown: (ev) => { if (ev.repeat) ev.preventDefault(); } }, tx("fechar2")); // o foco chega aqui com o Enter do envio ainda apertado
    rodape.append(D.nos.recomecar, D.nos.fechar, D.nos.repetir, D.nos.enviar);
    dlg.replaceChildren(cab, corpo, rodape);
    atualizar();
  }

  const curto = (s, n) => { const x = String(s).replace(/\s+/g, " "); return x.length > n ? `${x.slice(0, n - 1)}…` : x; };

  const linhasDe = (s, max) => String(Math.min(max, s.split("\n").reduce((n, x) => n + Math.max(1, Math.ceil(x.length / 62)), 0)));

  function montarLinha(l, i) {
    const n = i + 1;
    l.no = {
      texto: el("textarea", { rows: linhasDe(l.texto, 6), "aria-label": tx("distTextoN", { n }),
        oninput: () => { D.mexeu = true; l.texto = l.no.texto.value; pintarPrevia(l); pintarRodape(); } }),
      previa: el("p", { class: "dt-previa" }),
      destino: el("select", { "aria-label": tx("distDestinoN", { n, texto: curto(l.texto, 60) }), onchange: () => mudarDestino(l) }),
      nome: el("p", { class: "dt-nome", "aria-hidden": "true", hidden: true }), // o seletor já diz o nome inteiro ao leitor de tela
      estado: el("div", { class: "dt-estado" }),
      sig: "", sigOps: "",
    };
    l.no.texto.value = l.texto;
    l.no.raiz = el("li", { class: "dt-linha" }, el("span", { class: "dt-n", "aria-hidden": "true" }, String(n)),
      el("div", { class: "dt-txt" }, l.no.texto, l.no.previa), el("div", { class: "dt-para" }, l.no.destino, l.no.nome, l.no.estado));
    return l.no.raiz;
  }

  function mudarDestino(l) {
    D.mexeu = true;
    const o = opcoes().find((x) => x.tid === l.no.destino.value);
    escolher(l, o ? { tid: o.tid, sid: o.sid, tipo: o.tipo, insere: o.insere, nome: o.nome } : null);
    atualizar();
  }

  /** A instrução comum aparece debaixo de cada linha que ainda vai: o que se lê na linha é o que a aba recebe. */
  function pintarPrevia(l) {
    const p = l.no.previa, comum = D.comum.trim();
    const fixa = FEITAS.has(l.sit);
    p.replaceChildren(...(fixa ? [] : [comum ? el("span", {}, `+ ${comum}`) : null,
      viraComando(l.texto) ? el("span", { class: "dt-aviso" }, tx("distViraComando", { c: l.texto.trim()[0] })) : null].filter(Boolean)));
    p.hidden = !p.childNodes.length;
  }

  /** Pinta sem soltar o foco no vazio: se o controle em que a pessoa está for desabilitado, escondido ou trocado, o foco
   *  vai para Fechar. Quem já foi para outro campo continua nele. */
  function semPerderOFoco(pinta) {
    const antes = document.activeElement, dentro = dlg.open && antes !== dlg && dlg.contains(antes);
    pinta();
    if (dentro && (!dlg.contains(antes) || antes.disabled || antes.hidden)) D.nos.fechar.focus();
  }

  function atualizar() {
    if (D?.nos && D.linhas.length) semPerderOFoco(pintarTudo);
    const t = estado.terminais.get(D?.tid);
    if (t) pintarPasse(t);
  }

  function pintarTudo() {
    const abas = new Map(abasDoProjeto().filter((t) => !claudeSaiu(t)).map((t) => [t.info.tid, { sid: sidDe(t), hub: t.info.hub_id }]));
    for (const l of D.linhas) conferirDestino(l, abas, D.hub);
    const ops = opcoes();
    for (const l of D.linhas) { pintarDestinoDa(l, ops); pintarEstadoDa(l); }
    pintarNomes();
    pintarRodape();
  }

  function pintarDestinoDa(l, ops) {
    const s = l.no.destino, fixa = FEITAS.has(l.sit);
    s.disabled = fixa || D.voo;
    const campo = l.no.texto, texto = noCampo(l);
    if (campo.value !== texto) { campo.value = texto; campo.rows = linhasDe(texto, fixa ? 10 : 6); }
    if (campo.readOnly !== fixa) { campo.readOnly = fixa; pintarPrevia(l); }
    l.no.raiz.dataset.sit = l.sit;
    const lista = l.destino && !ops.some((o) => o.tid === l.destino.tid) ? [...ops, { ...l.destino, rotulo: l.destino.nome || tx("distForaDaJanela") }] : ops; // já mandada para uma aba que fechou
    const sig = JSON.stringify(lista.map((o) => [o.tid, o.rotulo, o.tipo]));
    if (sig !== l.no.sigOps && !(document.activeElement === s && l.destino && s.value === l.destino.tid)) { // com a lista aberta, trocar as opções a fecharia
      l.no.sigOps = sig;
      const grupo = (tipo) => { const x = lista.filter((o) => o.tipo === tipo); return x.length ? el("optgroup", { label: tx(tipo === "fila" ? "distGrupoFila" : "distGrupoManual") }, ...x.map((o) => el("option", { value: o.tid }, o.rotulo))) : null; };
      s.replaceChildren(...[el("option", { value: "" }, tx("distSemDestino")), grupo("fila"), grupo("manual")].filter(Boolean));
    }
    s.value = l.destino?.tid || "";
    l.no.escolhida = lista.find((o) => o.tid === l.destino?.tid);
  }

  let regua = null;

  /** O seletor fechado corta o nome comprido, e duas abas de começo igual ficariam iguais: o que não cabe aparece inteiro embaixo. */
  function pintarNomes() {
    const s = D.linhas[0].no.destino, espaco = s.clientWidth - 40; // recuo dos dois lados, a seta e as reticências
    regua ||= document.createElement("canvas").getContext("2d");
    regua.font = getComputedStyle(s).font;
    const cabe = (x) => regua.measureText(x).width <= espaco;
    for (const l of D.linhas) {
      const o = l.no.escolhida, nome = o && (o.nome || o.rotulo);
      l.no.destino.title = o ? o.rotulo : "";
      l.no.nome.hidden = !o || cabe(nome);
      if (o && l.no.nome.textContent !== nome) l.no.nome.textContent = nome;
    }
  }

  const ICONE = { mandando: "send", fila: "pause", enviando: "send", entregue: "check", falhou: "x", conferir: "alert", sem_destino: "info", inserida: "terminal" };

  function textoDoEstado(l) {
    if (l.sit === "fila") {
      const t = estado.terminais.get(l.destino?.tid);
      return `${tx("distSit_fila")}: ${l.motivo ? tx(`filaMotivo_${l.motivo}`, { hora: t ? horaDaVolta(t.info.limite_volta_em) : "" }) : tx("distVaiJa")}`;
    }
    const chave = { falhou: "distFalhou", conferir: "distConferir", sem_destino: "distSem" }[l.sit];
    if (!chave) return tx(`distSit_${l.sit}`);
    const porque = `${chave}_${l.motivo}`;
    return `${tx(`distSit_${l.sit}`)}: ${tx(CO_I18N.existe(porque) ? porque : `${chave}_erro`)}`;
  }

  function pintarEstadoDa(l) {
    const manual = l.destino?.tipo === "manual" && !l.sit;
    const sig = JSON.stringify([l.sit, l.motivo, manual, l.destino?.tid, l.destino?.insere, l.aviso, escritaTarde(l), l.sit === "fila" ? textoDoEstado(l) : ""]);
    if (sig === l.no.sig) return;
    l.no.sig = sig;
    const botao = (rot, ic, fn) => el("button", { class: "btn btn-sm", type: "button", onclick: fn }, icone(ic), rot);
    const ir = () => botao(tx("distIrAba"), "arrow-right", () => { const t = estado.terminais.get(l.destino?.tid); dlg.close(); if (t) focarTerminalDe(t); });
    const nos = [];
    if (l.sit) nos.push(el("p", { class: "dt-sit" }, icone(ICONE[l.sit] || "info"), el("span", {}, textoDoEstado(l))));
    if (escritaTarde(l)) nos.push(el("p", { class: "dt-sit" }, icone("info"), el("span", {}, tx("distEscritaTarde"))));
    if (manual) {
      nos.push(el("p", { class: "dt-sit" }, icone("info"), el("span", {}, l.aviso ? tx(`distInserir_${l.aviso}`) : tx(l.destino.insere ? "distManualInsere" : "distManualCopia"))));
      if (l.destino.insere) nos.push(botao(tx("distInserir"), "terminal", () => inserir(l)));
      nos.push(botao(tx("copiar"), "copy", () => copiar(compor(l.texto, D.comum), tx("copiado"))));
    }
    if (l.sit === "fila") nos.push(botao(tx("distTirar"), "x", () => cancelar(l)));
    if ((l.sit === "conferir" || l.sit === "inserida") && estado.terminais.has(l.destino?.tid)) nos.push(ir());
    l.no.estado.replaceChildren(...nos);
  }

  function pintarRodape() {
    if (D.nos.enviar) semPerderOFoco(pintarBotoes);
  }

  function pintarBotoes() {
    const n = contar(D.linhas), vai = paraEnviar(D.linhas).length, rep = paraRepetir(D.linhas).length;
    const partes = [["entregue", "distN_entregue"], ["espera", "distN_espera"], ["falhou", "distN_falhou"], ["conferir", "distN_conferir"], ["inserida", "distN_inserida"]]
      .filter(([k]) => n[k]).map(([k, c]) => txp(c, n[k]));
    const txt = partes.length ? partes.join(" · ") : opcoes().length ? tx("distN_destino", { n: n.destino, total: n.total }) : tx("distSemAbas");
    if (D.nos.resumo.textContent !== txt) D.nos.resumo.textContent = txt;
    D.nos.enviar.disabled = !vai || D.voo || D.lendo || !!D.recomecando;
    D.nos.enviar.lastChild.textContent = vai ? txp("distEnviar", vai) : tx("distEnviarNada");
    D.nos.repetir.hidden = !rep;
    D.nos.repetir.disabled = D.voo || !!D.recomecando;
    D.nos.repetir.lastChild.textContent = txp("distRepetir", rep);
    D.nos.nota.hidden = !D.linhas.some((l) => FEITAS.has(l.sit) && !l.enviado);
    D.nos.recomecar.hidden = !jaFoi(D) || n.espera > 0;
  }

  async function recomecar() {
    const d = D, talvez = contar(d.linhas).conferir;
    if (d.recomecando) return;
    if (talvez) { // pode ter chegado: esquecer isso e mandar de novo entregaria duas vezes
      const sim = confirmar({ titulo: tx("distRecomecarTitulo"), mensagem: txp("distRecomecarMsg", talvez), ok: tx("distRecomecarOk") });
      document.getElementById("cf-cancelar").focus(); // um Enter ainda apertado cancela, não confirma
      if (!(await sim) || D !== d) return;
    }
    const fica = ondeEstou(), i = d.i, antes = new Map(d.linhas.map((l) => [l, { ...l }]));
    d.recomecando = api("POST", "/api/distribuir/recomecar", listaDe(d)); // enquanto isso nada sai: iria duas vezes
    pintarRodape();
    let r = null;
    try { r = await d.recomecando; } catch (e) { toast(e.message, "erro"); }
    d.recomecando = null;
    if (!r?.ok) { if (r) carregar(d); else if (D === d) atualizar(); return; } // outra janela tem linha a caminho
    if (d.chave) memoria.delete(d.chave);
    d.guardadas[i] = [];
    if (d.i === i) zerar(d.linhas, antes);
    if (D !== d) return;
    if (d.i === i && d.nos.lista) d.nos.lista.disabled = false;
    const ali = fica(); // antes de pintar: o botão some, e o foco dele iria para Fechar
    atualizar();
    for (const l of d.linhas) pintarPrevia(l);
    if (ali && dlg.open) focarPrimeira();
  }

  // ---- envio ---------------------------------------------------------------------------------------
  const espera = (ms) => new Promise((ok) => setTimeout(ok, ms));

  async function mandar(linhas) {
    const d = D;
    if (!linhas.length || d.voo || d.recomecando) return;
    d.voo = true;
    if (d.chave) { memoria.set(d.chave, d); while (memoria.size > 20) memoria.delete(memoria.keys().next().value); }
    const corpo = pedido(d.hub, listaDe(d), linhas, d.comum, Compositor.novaChave);
    atualizar();
    try {
      receber(linhas, (await api("POST", "/api/distribuir", corpo)).linhas);
    } catch (e) {
      if (e.status >= 400 && e.status < 500) for (const l of linhas) aplicar(l, { situacao: "falhou", motivo: "recusada" });
      else await perguntar(linhas); // sem resposta: pode ter chegado. O servidor diz, pela chave de cada linha
    }
    d.voo = false;
    if (D === d) { atualizar(); agendar(); }
    sincronizarTerminais().catch(() => {});
  }

  function receber(linhas, respostas) {
    const por = new Map((respostas || []).map((r) => [r.chave, r]));
    for (const l of linhas) if (por.has(l.chave)) aplicar(l, por.get(l.chave));
  }

  const situacaoDe = async (linhas) => (await api("POST", "/api/distribuir/situacao", { chaves: linhas.map((l) => l.chave) })).linhas;

  async function perguntar(linhas) {
    for (let i = 0; i < 3; i++) {
      await espera(700);
      try { receber(linhas, await situacaoDe(linhas)); return; } catch { /* servidor ainda fora */ }
    }
    for (const l of linhas) { l.sit = "conferir"; l.motivo = "sem_resposta"; }
  }

  /** Só com a janela aberta e enquanto houver o que acompanhar. */
  function agendar(ms = POLL_MS) {
    clearTimeout(timer);
    timer = 0;
    const d = D;
    if (!dlg?.open || !abertas(d).length) return;
    timer = setTimeout(async () => {
      try { await reler(d); } catch { /* tenta na próxima */ }
      if (D === d && dlg.open) { atualizar(); agendar(); }
    }, ms);
  }

  const abertas = (d) => d.linhas.filter((l) => l.chave && (l.sit === "fila" || l.sit === "enviando" || l.sit === "conferir"));
  async function reler(d) {
    const linhas = abertas(d);
    if (d.voo || !linhas.length) return;
    const r = await situacaoDe(linhas);
    if (!d.voo) receber(linhas.filter((l) => l.chave), r);
  }

  async function cancelar(l) {
    const fica = ondeEstou();
    try { aplicar(l, await api("DELETE", `/api/distribuir/${l.chave}`)); } catch (e) { toast(e.message, "erro"); }
    const ali = fica(); // antes de pintar: o botão Tirar some, e o foco dele iria para Fechar
    atualizar();
    if (ali) l.no.destino.focus();
  }

  async function inserir(l) {
    if (D.recomecando) {
      const d = D;
      await d.recomecando.catch(() => {});
      if (D !== d || !l.destino || l.sit) return;
    }
    const t = estado.terminais.get(l.destino.tid);
    // sem a colagem entre marcas ligada no terminal, cada quebra de linha seria um Enter
    if (!t?.term.modes?.bracketedPasteMode) l.aviso = "abrindo";
    else {
      const enviado = compor(l.texto, D.comum);
      try {
        const r = await api("POST", "/api/distribuir/inserir", { hub_id: D.hub, ...listaDe(D), chave: Compositor.novaChave(), n: l.n, tid: l.destino.tid, texto: enviado });
        l.aviso = r.ok ? null : r.motivo;
        if (r.ok) Object.assign(l, { sit: "inserida", enviado });
        else if (r.motivo === "ja_foi") { await carregar(D); return; }
      } catch (e) { if (e.status >= 400 && e.status < 500) l.aviso = "erro"; else Object.assign(l, { sit: "conferir", motivo: "sem_resposta", enviado }); }
    }
    atualizar();
  }

  // ---- cabeçalho da aba -----------------------------------------------------------------------------
  // t.dist = { sid, em, fonte, listas, guardadas, filas, voo }: a última resposta com lista, no terminal e no Chat. Só das abas
  // à vista, e só no compasso da sincronização: nada aqui roda ao digitar nem quando o terminal escreve.

  /** As linhas da lista em uso: as desta janela (só ela sabe o que falhou) ou as que o servidor lembra. */
  function linhasDoTopo(t) {
    const d = memoria.get(chaveDe(t, t.dist.listas));
    if (d) return d.linhas;
    const g = t.dist.guardadas;
    if (!g || g.i == null) return null;
    const linhas = itensDe(t.dist.listas[g.i]).map(novaLinha);
    restaurar(linhas, g.listas[g.i]);
    return linhas;
  }

  /** O que o cabeçalho mostra: null (nada), ou o andamento em números. A lista de uma resposta que já não é a última só fica
   *  enquanto faltar alguma coisa nela: mandar uma linha para a própria aba faz nascer uma resposta nova. */
  function topo(t) {
    const p = t.dist;
    if (!p?.listas.length || p.sid !== t.info.session_id || t.info.hub_id == null) return null;
    const linhas = linhasDoTopo(t), n = linhas && linhas.some((l) => l.sit && l.sit !== "sem_destino") ? contar(linhas) : null;
    const falta = n ? n.total - n.entregue - n.espera - n.falhou - n.conferir - n.inserida : 0;
    if (p.em !== t.info.lista && !(n && (falta || n.espera || n.falhou || n.conferir))) return null;
    return n ? { ...n, falta } : { total: 0 };
  }

  const partesDe = (n) => [["entregue", "distN_entregue"], ["espera", "distN_espera"], ["falhou", "distN_falhou"], ["conferir", "distN_conferir"], ["inserida", "distN_inserida"], ["falta", "distN_falta"]]
    .filter(([k]) => n[k]).map(([k, c]) => txp(c, n[k]));

  /** "Distribuir" e, se a lista já começou a sair, como ela está. Conferir e falhou levam o triângulo de aviso, em tinta. */
  function botaoDoTopo(t) {
    const n = topo(t);
    if (!n) return null;
    const txt = partesDe(n).join(" · ");
    const b = el("button", { class: "btn btn-sm ps-dist", type: "button", title: [tx("distBotaoDica"), txt].filter(Boolean).join("\n"),
      "aria-label": [tx("distTitulo"), txt].filter(Boolean).join(": "), "aria-haspopup": "dialog" }, icone("columns3"), el("span", { class: "ps-dist-rot" }, tx("distBotao")));
    if (txt) b.append(...[n.falhou || n.conferir ? icone("alert", "ic ps-dist-aviso") : null, el("span", { class: "ps-dist-n" }, txt),
      el("span", { class: "ps-dist-c", "aria-hidden": "true" }, `${n.entregue}/${n.total}`)].filter(Boolean));
    b.addEventListener("click", () => { if (t.dist) abrir(t, { listas: t.dist.listas, fonte: t.dist.fonte }); });
    return b;
  }

  /** Muda quando uma mensagem entra, sai ou muda de situação em qualquer fila: é aí que o andamento de uma lista muda. */
  const sigFilas = () => JSON.stringify([...estado.terminais.values()].map((t) => [t.info.tid, t.info.vivo, (t.info.fila || []).map((m) => [m.id, m.situacao])]));

  async function acompanhar(t) {
    const i = t.info;
    if (t.dist && t.dist.sid !== i.session_id) t.dist = null;
    if (t.dist?.voo || (!t.dist && !i.lista)) return;
    const p = t.dist ||= { sid: i.session_id, em: null, fonte: "", listas: [], guardadas: null, filas: "", voo: false };
    p.voo = true;
    try {
      if (i.lista && i.lista !== p.em) {
        const r = await api("GET", `/api/terminais/${encodeURIComponent(i.tid)}/lista`), listas = listasDoTexto(r.texto);
        if (listas.length) Object.assign(p, { em: r.em, fonte: r.texto, listas, guardadas: null, filas: "" });
        else if (!topo(t)) Object.assign(p, { em: r.em, fonte: "", listas: [] });
      }
      for (let filas = sigFilas(); p.listas.length && p.filas !== filas; filas = sigFilas()) {
        p.filas = filas;
        const d = memoria.get(chaveDe(t, p.listas));
        if (!d) p.guardadas = await api("POST", "/api/distribuir/andamento", { origem: p.sid || i.tid, listas: p.listas.slice(0, 100).map(itensDe) });
        else if (!(dlg?.open && D === d)) await reler(d); // aberta, a janela acompanha por conta própria
      }
    } catch { p.filas = ""; /* na próxima sincronização */ }
    p.voo = false;
    if (estado.terminais.get(i.tid) === t) pintarPasse(t);
  }

  raiz.Distribuir = {
    puro, abrir, daAba, botaoDaMensagem, soAUltima, botaoDoTopo, acompanhar,
    sigDoTopo: (t) => { const n = topo(t); return n && partesDe(n).join("|"); },
    aoSincronizar: () => {
      if (dlg?.open && !D?.voo) atualizar();
      for (const t of terminaisVisiveis()) acompanhar(t);
    },
    acoesPaleta: () => {
      const t = estado.terminais.get(estado.abaAtiva);
      if (!t || t.info.modo === "shell" || t.info.hub_id == null) return [];
      return [{ rotulo: tx("distPaleta"), icone: "columns3", busca: tx("distPaletaBusca"), acao: () => daAba(t) }];
    },
  };
})(typeof window === "undefined" ? globalThis : window);
