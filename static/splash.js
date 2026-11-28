/* Splash de abertura (ver static/splash.css). Carregado logo depois de <body>, antes do app.
 * Mostra uma vez por abertura do app: não em janela destacada (?janela=) nem em F5 (sessionStorage).
 * Sai quando o app dispara "cais-pronto" (app.js, fim do iniciar), respeitando um mínimo para a
 * animação terminar; teto de segurança para nunca prender a tela. */
(function () {
  var MINIMO_MS = 2000;  // a amarra fecha em ~1,16 s, o lema aparece em ~1,48 s e fica ~0,5 s para ler
  var TETO_MS = 6000;    // app lento ou erro na partida: a splash sai mesmo assim
  if (/[?&]janela=/.test(location.search)) return;
  try {
    if (sessionStorage.getItem("cais-splash") === "1") return;
    sessionStorage.setItem("cais-splash", "1");
  } catch (e) {}

  var idioma = "pt-BR";
  try { idioma = localStorage.getItem("co-idioma") || (navigator.language || "pt-BR"); } catch (e) {}
  var lema = /^en/i.test(idioma) ? "Where your AI agents dock." : "Onde seus agentes de IA atracam.";

  var el = document.createElement("div");
  el.id = "splash";
  el.setAttribute("role", "presentation");
  el.innerHTML =
    '<div class="sp-cena">' +
    '<svg class="sp-marca" viewBox="0 0 24 24" aria-hidden="true">' +
    '<path class="sp-cais" pathLength="100" d="M18.9 6.2A9 9 0 1 0 18.9 17.8"/>' +
    '<path class="sp-agente" d="m9 9 3 3-3 3"/>' +
    '<path class="sp-amarra" pathLength="100" d="M14 15h4"/>' +
    "</svg>" +
    '<div class="sp-agua"></div>' +
    '<div class="sp-nome">Cais</div>' +
    '<div class="sp-lema"></div>' +
    "</div>";
  el.querySelector(".sp-lema").textContent = lema;
  document.body.insertBefore(el, document.body.firstChild);

  var inicio = Date.now();
  var reduzido = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
  var minimo = reduzido ? 500 : MINIMO_MS;
  var saiu = false;
  function sair() {
    if (saiu) return;
    saiu = true;
    el.classList.add("saindo");
    setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 320);
  }
  function quandoPronto() { setTimeout(sair, Math.max(0, minimo - (Date.now() - inicio))); }
  window.addEventListener("cais-pronto", quandoPronto, { once: true });
  setTimeout(sair, TETO_MS);
  el.addEventListener("click", sair); // quem tem pressa clica
})();
