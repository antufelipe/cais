/*
 * O que a interface faz diferente no macOS: a tecla dos atalhos, os rótulos e a cópia de texto. Script clássico, sem build; carrega antes
 * do i18n e do app.js. Fora do macOS só define `CO_MAC` com `eh: false`, e nada muda.
 *
 * Regras:
 *   - os atalhos do app usam Cmd no lugar de Ctrl. No terminal, Ctrl continua inteiro com o programa (Ctrl+C interrompe, Ctrl+V é dele),
 *     e Cmd+C e Cmd+V copiam e colam;
 *   - Ctrl+Tab e Ctrl+Espaço ficam como estão: Cmd+Tab e Cmd+Espaço são do sistema;
 *   - Option+dígito não é atalho: em vários teclados é assim que se digita #, @, [ e {. Os grupos ficam em Ctrl+Option+1…9 e o Início em 0.
 */
(function (raiz) {
  "use strict";

  var eh = /^Mac/.test((raiz.navigator && raiz.navigator.platform) || "");

  /** A tecla dos atalhos do app está apertada (Ctrl; no macOS, Cmd). */
  function comando(ev) { return eh ? ev.metaKey : ev.ctrlKey; }

  /** Só ela, sem a outra: no macOS um Ctrl+letra é do terminal; no Windows a tecla Windows é do sistema. */
  function soComando(ev) { return eh ? ev.metaKey && !ev.ctrlKey : ev.ctrlKey && !ev.metaKey; }

  /** Rótulo de tecla (`Ctrl Shift K`) como o macOS a chama. Ctrl+C e Ctrl+Tab são Ctrl nos dois. */
  function tecla(rotulo) {
    if (!eh || !rotulo) return rotulo;
    if (/^Alt \d$/.test(rotulo)) return rotulo.replace("Alt", "Ctrl Option");
    if (/^Ctrl (C|Tab|Shift Tab|Espaço|Space)$/.test(rotulo)) return rotulo;
    if (/^Ctrl Alt\b/.test(rotulo)) return rotulo.replace("Alt", "Option");
    return rotulo.replace(/\bCtrl\b/, "Cmd").replace(/\bAlt\b/, "Option");
  }

  // textos em que trocar a palavra não basta
  var TEXTOS = {
    "pt-BR": {
      vaiGrupoN: "Vai para o grupo N da faixa",
      textoSelecionadoCopiaSemSelecao: "Interrompe o agente. Para copiar o texto selecionado: Cmd+C"
    },
    en: {
      vaiGrupoN: "Go to group N in the strip",
      textoSelecionadoCopiaSemSelecao: "Interrupts the agent. To copy the selected text: Cmd+C"
    }
  };

  function trocar(s) {
    return s.replace(/\bAlt\+0\b/g, "Ctrl+Option+0")
      .replace(/\bCtrl\+(?!C\b|Tab\b|Espaço|Space\b|Option\b)/g, "Cmd+")
      .replace(/\bAlt\+/g, "Option+")
      .replace(/\bExplorer\b/g, "Finder")
      .replace(/\bPowerShell\b/g, "zsh")
      .replace(/\b[A-Z]:\\(Projetos|Projects)\\/g, "/Users/voce/$1/");
  }

  /** O valor de uma chave do i18n (texto ou formas do plural), já com os nomes do macOS. */
  function texto(chave, valor, idioma) {
    if (!eh) return valor;
    var proprio = TEXTOS[idioma] && TEXTOS[idioma][chave];
    if (proprio) return proprio;
    if (typeof valor === "string") return trocar(valor);
    if (!valor || typeof valor !== "object") return valor;
    var saida = {};
    for (var k in valor) saida[k] = typeof valor[k] === "string" ? trocar(valor[k]) : valor[k];
    return saida;
  }

  function rotulos(doc) {
    var nos = doc.querySelectorAll("kbd");
    for (var i = 0; i < nos.length; i++) if (!nos[i].dataset.i18n) nos[i].textContent = tecla(nos[i].textContent);
    // a linha dos grupos tem dois jeitos no Windows (Ctrl+Alt+N e Alt+N) e um só aqui
    var sobra = doc.querySelectorAll(".so-windows");
    for (var j = 0; j < sobra.length; j++) sobra[j].hidden = true;
  }

  /** O WebKit pode não dar `navigator.clipboard` a uma página http local. O jeito antigo de copiar funciona dentro de um clique ou tecla. */
  function copiarAntigo(t) {
    var campo = document.createElement("textarea"), antes = document.activeElement;
    campo.value = t;
    campo.style.cssText = "position:fixed;opacity:0;pointer-events:none";
    (document.querySelector("dialog[open]") || document.body).appendChild(campo);
    campo.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    campo.remove();
    if (antes && antes.focus) antes.focus();
    return ok ? Promise.resolve() : Promise.reject(new Error("copy"));
  }

  if (eh && raiz.document) {
    raiz.document.documentElement.dataset.sistema = "mac";
    if (!raiz.navigator.clipboard) {
      try {
        Object.defineProperty(raiz.navigator, "clipboard", {
          value: { writeText: copiarAntigo, readText: function () { return Promise.reject(new Error("paste")); } }
        });
      } catch (e) { /* sem cópia pelo botão; Cmd+C continua */ }
    }
    // O pywebview fecha a janela inteira, com os agentes, no Cmd+W que a página não trata (diálogo aberto, nenhuma aba). Aqui o Cmd+W é só da aba
    raiz.addEventListener("keydown", function (ev) {
      if (soComando(ev) && !ev.altKey && ev.key.toLowerCase() === "w") ev.preventDefault();
    }, true);
    raiz.document.addEventListener("DOMContentLoaded", function () { rotulos(raiz.document); });
  }

  raiz.CO_MAC = { eh: eh, comando: comando, soComando: soComando, tecla: tecla, texto: texto, trocar: trocar };
})(typeof window === "undefined" ? globalThis : window);
