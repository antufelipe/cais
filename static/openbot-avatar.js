/**
 * Rostos dos agentes do OpenBot ("botzinhos") em SVG, desenhados pelo Cais.
 *
 * A API de scripts locais do OpenBot não devolve avatar (GET /v1/agents = {id, name, routines}). O OpenBot
 * sorteia o rosto padrão de cada agente a partir do id: uma silhueta macia, dois olhos em pílula e uma cor,
 * por um hash estável (FNV-1a 32 bits sobre "id:shape", "id:expression" e "id:color"). Aqui a mesma ideia é
 * reimplementada do zero (referência: OpenBot 0.81.2): mesma semente, mesmas famílias de forma, expressão e
 * cor, desenho próprio. Agente com rosto personalizado no OpenBot (cor, semente ou imagem) sai diferente.
 *
 * API (global): OpenBotAvatar.perfil(id) → {forma, expressao, cor, corNome}
 *               OpenBotAvatar.svg(id, {tamanho, humor, rotulo}) → SVGElement
 * humor: ocioso | trabalhando | aguardando | erro | respondeu | conectando | dormindo
 * Só "trabalhando" e "conectando" se movem (respiração, anéis, piscada); prefers-reduced-motion para tudo
 * (static/openbot.css).
 */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";

  // ---- sorteio: FNV-1a 32 bits sobre unidades UTF-16, como o OpenBot ----------------------------------------
  function hash(texto) {
    let h = 0x811c9dc5;
    for (let i = 0; i < texto.length; i++) {
      h ^= texto.charCodeAt(i);
      h = Math.imul(h, 0x01000193);
    }
    return h >>> 0;
  }
  const indice = (texto, n) => hash(texto) % n;

  // ordem das listas = a do OpenBot (o índice sorteado precisa cair no mesmo item)
  const FORMAS = ["cercle", "galet", "squircle", "capsule", "triangle", "hexagone", "nuage", "goutte", "carre", "losange", "pentagone"];
  const FORMA_TROCADA = "goutte"; // o OpenBot não desenha a gota: sorteia outra entre as demais
  const FORMAS_OK = FORMAS.filter((f) => f !== FORMA_TROCADA);
  // The Bot Body Rule (DESIGN.md) ainda é proposta: rouge, orange e ambre ficam perto do âmbar de AGUARDA
  // (One Lamp). CORES_FIEIS escolhe entre a fidelidade ao OpenBot (true) e a troca por lima, céu e rosa (false).
  // Os nomes e a ordem não mudam: o sorteio continua o mesmo do OpenBot, só o tom desses três muda.
  // Decisão pendente do usuário; até lá fica a fidelidade, que é o que ele pediu ("os botzinhos deles").
  const CORES_FIEIS = true;
  const ALTERNATIVAS = { rouge: "#8ece34", orange: "#38bdf8", ambre: "#f27ba5" }; // lima, céu, rosa (DESIGN.md)
  const CORES = [
    ["rouge", "#e8483f"], ["orange", "#f08a24"], ["ambre", "#f0b429"], ["vert", "#3ecf8e"],
    ["turquoise", "#2fbfa0"], ["bleu", "#3b93f0"], ["violet", "#8b5cf6"], ["rose", "#e152b0"],
  ].map(([nome, hex]) => [nome, CORES_FIEIS ? hex : ALTERNATIVAS[nome] || hex]);
  // expressão: olhar (yaw, pitch, roll em graus), afastamento dos olhos (graus) e os dois olhos
  // [largura, altura (fração do raio), inclinação°, abertura]. Proporções de referência do OpenBot.
  const par = (w, h, t = 0, a = 1) => [[w, h, t, a], [w, h, -t, a]];
  const EXPRESSOES = [
    ["neutre", [28.5, 28.6, -13], 15.5, [[0.186, 0.412, 0, 1], [0.186, 0.412, 0, 1]]],
    ["attentif", [4, 5, -4], 16, par(0.21, 0.44)],
    ["surpris", [3, -3, 0], 19, par(0.45, 0.47)],
    ["excite", [6, -14, 0], 19.5, par(0.4, 0.56, -10)],
    ["heureux", [5, 9, 0], 17, par(0.27, 0.17, 14)],
    ["hilare", [4, 14, 0], 18, par(0.34, 0.13, 20)],
    ["colere", [3, 7, 0], 17, par(0.34, 0.15, 30)],
    ["triste", [3, -13, 0], 16, par(0.22, 0.4, -28)],
    ["effraye", [2, -20, 0], 20.5, par(0.4, 0.6)],
    ["mefiant", [12, 6, -6], 16, [[0.21, 0.4, 0, 1], [0.22, 0.15, 0, 1]]],
    ["confus", [-14, 3, 8], 16.5, [[0.2, 0.44, -18, 1], [0.28, 0.17, 14, 1]]],
    ["curieux", [16, -9, -15], 16.5, [[0.24, 0.46, -8, 1], [0.2, 0.38, -8, 1]]],
    ["fier", [5, 17, 0], 17, par(0.3, 0.15, 18)],
    ["timide", [-19, -14, -7], 14, par(0.17, 0.3)],
    ["blase", [-22, 2, 0], 16, par(0.3, 0.12)],
    ["somnolent", [6, -9, -3], 16, par(0.2, 0.42, 0, 0.42)],
  ];
  const EXPR = new Map(EXPRESSOES.map((e) => [e[0], e]));
  // expressões só de humor (fora de EXPRESSOES: entrar lá mudaria o sorteio). "abatido" = o erro, que precisa se
  // ler a 96 px: olhos menores, mais baixos e olhando para baixo, com pálpebra caída na diagonal.
  EXPR.set("abatido", ["abatido", [0, -26, 0], 15, par(0.2, 0.34), { palpebra: 24 }]);

  function perfil(id) {
    const semente = String(id ?? "");
    let forma = FORMAS[indice(`${semente}:shape`, FORMAS.length)];
    if (forma === FORMA_TROCADA) forma = FORMAS_OK[indice(`${semente}:shape:replacement`, FORMAS_OK.length)];
    const expressao = EXPRESSOES[indice(`${semente}:expression`, EXPRESSOES.length)][0];
    const [corNome, cor] = CORES[indice(`${semente}:color`, CORES.length)];
    return { forma, expressao, cor, corNome };
  }

  // humor do estado (mesma ideia do OpenBot): trabalhando = atento com anéis; esperando você = curioso; ...
  const HUMORES = {
    ocioso: { expressao: null },
    trabalhando: { expressao: "attentif", aneis: true, anima: true },
    conectando: { expressao: "attentif", aneis: true, anima: true },
    aguardando: { expressao: "curieux" },
    erro: { expressao: "abatido", gota: true },
    respondeu: { expressao: "heureux" },
    dormindo: { expressao: "somnolent", zz: true },
  };

  // ---- silhuetas: contorno polar de 64 raios (ângulo 0 = direita, sentido horário na tela) --------------------
  const RAIOS = 64;
  const angulo = (i) => (i / RAIOS) * Math.PI * 2;

  /** Raio do contorno fechado `pts` (lista de {x, y}) em cada uma das 64 direções: a maior interseção. */
  function polar(pts) {
    const out = new Array(RAIOS).fill(0);
    for (let i = 0; i < RAIOS; i++) {
      const dx = Math.cos(angulo(i)), dy = Math.sin(angulo(i));
      for (let j = 0; j < pts.length; j++) {
        const a = pts[j], b = pts[(j + 1) % pts.length];
        const ex = b.x - a.x, ey = b.y - a.y;
        const den = dx * ey - dy * ex;
        if (Math.abs(den) < 1e-12) continue;
        const t = (a.x * ey - a.y * ex) / den;      // distância ao longo do raio
        const s = (a.x * dy - a.y * dx) / den;      // posição no segmento (0..1)
        if (t > out[i] && s >= 0 && s <= 1) out[i] = t;
      }
    }
    return out;
  }
  /** União de círculos [{x, y, r}] vista da origem (que precisa estar dentro de algum). */
  function circulos(lista) {
    const out = new Array(RAIOS).fill(0);
    for (let i = 0; i < RAIOS; i++) {
      const dx = Math.cos(angulo(i)), dy = Math.sin(angulo(i));
      for (const c of lista) {
        const p = dx * c.x + dy * c.y;
        const disc = p * p - (c.x * c.x + c.y * c.y) + c.r * c.r;
        if (disc < 0) continue;
        const t = p + Math.sqrt(disc);
        if (t > out[i]) out[i] = t;
      }
    }
    return out;
  }
  /** Polígono regular de n lados com cantos arredondados (raio do canto `canto`), girado `giro` graus. */
  function poligono(n, canto, giro) {
    const g = (giro * Math.PI) / 180;
    const v = Array.from({ length: n }, (_, k) => {
      const a = g + (k / n) * Math.PI * 2;
      return { x: Math.cos(a) * (1 - canto), y: Math.sin(a) * (1 - canto) };
    });
    const pts = [];
    for (let k = 0; k < n; k++) {
      const p = v[(k - 1 + n) % n], c = v[k], q = v[(k + 1) % n];
      // vértices em ângulo crescente: a normal externa da aresta (ex, ey) aponta para (ey, -ex)
      const n1 = Math.atan2(-(c.x - p.x), c.y - p.y); // normal da aresta que chega
      const n2 = Math.atan2(-(q.x - c.x), q.y - c.y); // normal da aresta que sai
      let d = n2 - n1;
      while (d <= 0) d += Math.PI * 2;
      for (let s = 0; s <= 8; s++) {
        const a = n1 + (d * s) / 8;
        pts.push({ x: c.x + Math.cos(a) * canto, y: c.y + Math.sin(a) * canto });
      }
    }
    return polar(pts);
  }
  function superelipse(n) {
    return Array.from({ length: RAIOS }, (_, i) => {
      const c = Math.abs(Math.cos(angulo(i))), s = Math.abs(Math.sin(angulo(i)));
      return Math.pow(Math.pow(c, n) + Math.pow(s, n), -1 / n);
    });
  }
  const escalar = (raios, maximo) => {
    const m = Math.max(...raios);
    return raios.map((r) => (r * maximo) / m);
  };
  const SILHUETAS = {
    cercle: () => new Array(RAIOS).fill(1),
    galet: () => escalar(Array.from({ length: RAIOS }, (_, i) => 1 + 0.07 * Math.cos(2 * angulo(i) + 0.6) + 0.03 * Math.cos(3 * angulo(i) + 2.2)), 1.03),
    squircle: () => escalar(superelipse(4.2), 1.13),
    capsule: () => escalar(circulos([-0.36, -0.18, 0, 0.18, 0.36].map((x) => ({ x, y: 0, r: 0.68 }))), 1.04),
    triangle: () => escalar(poligono(3, 0.36, -90), 1.12),
    hexagone: () => escalar(poligono(6, 0.26, 0), 1.04),
    nuage: () => escalar(circulos([
      { x: -0.44, y: 0.18, r: 0.54 }, { x: 0.45, y: 0.2, r: 0.5 }, { x: 0.02, y: 0.3, r: 0.6 },
      { x: -0.24, y: -0.3, r: 0.48 }, { x: 0.3, y: -0.25, r: 0.44 },
    ]), 1.04),
    carre: () => escalar(poligono(4, 0.26, 45), 1.16),
    losange: () => escalar(poligono(4, 0.3, -90), 1.14),
    pentagone: () => escalar(poligono(5, 0.28, -90), 1.08),
  };
  const cacheContorno = new Map();
  /** Path SVG suave (Catmull-Rom fechado → cúbicas) da silhueta, com raio `R` e centro (0, cy). */
  function contorno(forma, R, cy) {
    const chave = `${forma}|${R}|${cy}`;
    if (cacheContorno.has(chave)) return cacheContorno.get(chave);
    const raios = (SILHUETAS[forma] || SILHUETAS.cercle)();
    const p = raios.map((r, i) => ({ x: Math.cos(angulo(i)) * r * R, y: cy + Math.sin(angulo(i)) * r * R }));
    const f = (v) => v.toFixed(2);
    let d = `M${f(p[0].x)} ${f(p[0].y)}`;
    for (let i = 0; i < p.length; i++) {
      const p0 = p[(i - 1 + p.length) % p.length], p1 = p[i], p2 = p[(i + 1) % p.length], p3 = p[(i + 2) % p.length];
      d += `C${f(p1.x + (p2.x - p0.x) / 6)} ${f(p1.y + (p2.y - p0.y) / 6)} ${f(p2.x - (p3.x - p1.x) / 6)} ${f(p2.y - (p3.y - p1.y) / 6)} ${f(p2.x)} ${f(p2.y)}`;
    }
    d += "Z";
    cacheContorno.set(chave, d);
    return d;
  }

  // ---- desenho -----------------------------------------------------------------------------------------------
  let serie = 0;
  function no(tag, attrs, ...filhos) {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) n.setAttribute(k, String(v));
    for (const c of filhos) if (c) n.append(c);
    return n;
  }
  const rad = (g) => (g * Math.PI) / 180;

  /**
   * O SVG do bot. opcoes: tamanho (px, padrão 96), humor (padrão "ocioso"), rotulo (aria-label: sem ele o
   * desenho é decorativo, aria-hidden), expressao (força uma expressão), classe extra.
   */
  function svg(id, opcoes = {}) {
    const pf = perfil(id);
    const humor = HUMORES[opcoes.humor] ? opcoes.humor : "ocioso";
    const h = HUMORES[humor];
    const expr = EXPR.get(opcoes.expressao || h.expressao || pf.expressao) || EXPR.get("neutre");
    const tam = Number(opcoes.tamanho) || 96;
    const compacto = tam <= 32; // lista, paleta, lateral: sem chão nem anéis, corpo maior
    const R = compacto ? 50 : 42, cy = compacto ? 0 : -4;
    const uid = `obav${++serie}`;
    const raiz = no("svg", {
      class: `ob-av${h.anima ? " anima" : ""}${opcoes.classe ? " " + opcoes.classe : ""}`,
      viewBox: "-60 -60 120 120", width: tam, height: tam, "data-forma": pf.forma, "data-expressao": expr[0],
      "data-humor": humor, focusable: "false",
      ...(opcoes.rotulo ? { role: "img", "aria-label": opcoes.rotulo } : { "aria-hidden": "true" }),
    });
    raiz.style.setProperty("--ob-cor", pf.cor);
    const d = contorno(pf.forma, R, cy);

    // anéis de trabalho (atrás do corpo): o "pulso" do OpenBot, sem antena
    if (h.aneis && !compacto) {
      raiz.append(no("g", { class: "ob-av-aneis" },
        no("circle", { class: "ob-av-anel a1", cx: 0, cy, r: R + 7 }),
        no("circle", { class: "ob-av-anel a2", cx: 0, cy, r: R + 14 })));
    }
    // sombra no chão: parte da ilustração, não elevação
    if (!compacto) raiz.append(no("ellipse", { class: "ob-av-chao", cx: 0, cy: 51, rx: 27, ry: 4.5 }));

    const corpo = no("g", { class: "ob-av-corpo" });
    corpo.append(no("defs", {}, no("clipPath", { id: `${uid}c` }, no("path", { d }))));
    corpo.append(no("path", { class: "ob-av-pele", d, fill: pf.cor }));
    const vol = no("g", { "clip-path": `url(#${uid}c)` },
      no("ellipse", { cx: 0, cy: cy + R * 0.95, rx: R * 1.25, ry: R * 0.5, fill: "#000", "fill-opacity": 0.09 }),
      no("ellipse", { cx: -R * 0.3, cy: cy - R * 0.36, rx: R * 0.72, ry: R * 0.5, fill: "#fff", "fill-opacity": 0.13 }),
      no("ellipse", { cx: -R * 0.48, cy: cy - R * 0.55, rx: 7.5, ry: 4.6, fill: "#fff", "fill-opacity": 0.42, transform: `rotate(-32 ${-R * 0.48} ${cy - R * 0.55})` }));
    corpo.append(vol);

    // rosto: dois olhos em pílula escuros; olhar = deslocamento 2D, roll = giro do par
    const [, olhar, afast, olhos, extra = {}] = expr;
    const gx = Math.sin(rad(olhar[0])) * R * 0.42;
    const gy = -Math.sin(rad(olhar[1])) * R * 0.42;
    const ex = Math.sin(rad(afast)) * R * 1.22;
    const rosto = no("g", { class: "ob-av-rosto", transform: `translate(${gx.toFixed(2)} ${(cy + gy - 1).toFixed(2)}) rotate(${olhar[2]})` });
    const par = no("g", { class: "ob-av-olhos" });
    olhos.forEach(([w, hh, incl, aber], k) => {
      const x = k === 0 ? -ex : ex;
      const W = Math.max(3, w * R * 1.12), H = Math.max(2.4, hh * R * 1.12 * aber);
      const olho = no("g", { transform: `translate(${x.toFixed(2)} 0) rotate(${incl})` },
        no("rect", { class: "ob-av-olho", x: -W / 2, y: -H / 2, width: W, height: H, rx: Math.min(W, H) / 2 }));
      if (H > 6 && W > 4.5) {
        const rb = Math.min(W, H) * 0.2;
        olho.append(no("circle", { class: "ob-av-brilho", cx: -W * 0.16, cy: -H * 0.22, r: rb.toFixed(2) }));
      }
      if (extra.palpebra) {
        // pálpebra caída para fora (olho esquerdo desce à esquerda): um recorte diagonal no alto do olho, por
        // clipPath. Não é um retângulo na cor do corpo, que deixaria emenda sobre o brilho do volume.
        const g = k === 0 ? -extra.palpebra : extra.palpebra;
        const yl = -H * 0.08;
        const idc = `${uid}p${k}`;
        const cortado = no("g", { "clip-path": `url(#${idc})` }, ...olho.childNodes);
        olho.replaceChildren(
          no("clipPath", { id: idc }, no("rect", { x: -W * 1.5, y: yl, width: W * 3, height: H * 2, transform: `rotate(${g} 0 ${yl.toFixed(2)})` })),
          cortado);
      }
      par.append(olho);
    });
    rosto.append(par);
    if (["heureux", "hilare", "timide", "fier"].includes(expr[0])) {
      rosto.append(no("ellipse", { class: "ob-av-bochecha", cx: -ex - 6, cy: 11, rx: 5.5, ry: 3.2 }));
      rosto.append(no("ellipse", { class: "ob-av-bochecha", cx: ex + 6, cy: 11, rx: 5.5, ry: 3.2 }));
    }
    corpo.append(rosto);
    if (h.gota && !compacto) {
      // gotinha de suor (Ink 3) no alto, do lado direito do corpo
      const gx0 = R * 0.66, gy0 = cy - R * 0.5;
      corpo.append(no("path", { class: "ob-av-gota",
        d: `M${gx0.toFixed(1)} ${(gy0 - 7).toFixed(1)}C${(gx0 + 2.6).toFixed(1)} ${(gy0 - 2.6).toFixed(1)} ${(gx0 + 4.2).toFixed(1)} ${(gy0 + 0.2).toFixed(1)} ${(gx0 + 4.2).toFixed(1)} ${(gy0 + 2.2).toFixed(1)}A4.2 4.2 0 0 1 ${(gx0 - 4.2).toFixed(1)} ${(gy0 + 2.2).toFixed(1)}C${(gx0 - 4.2).toFixed(1)} ${(gy0 + 0.2).toFixed(1)} ${(gx0 - 2.6).toFixed(1)} ${(gy0 - 2.6).toFixed(1)} ${gx0.toFixed(1)} ${(gy0 - 7).toFixed(1)}Z` }));
    }
    raiz.append(corpo);

    if (h.zz) {
      raiz.append(no("g", { class: "ob-av-zz" },
        no("text", { x: 30, y: -34, "font-size": 15 }, document.createTextNode("z")),
        no("text", { x: 42, y: -46, "font-size": 11 }, document.createTextNode("z"))));
    }
    return raiz;
  }

  window.OpenBotAvatar = { perfil, svg, hash, FORMAS, FORMAS_OK, CORES, EXPRESSOES: EXPRESSOES.map((e) => e[0]), HUMORES: Object.keys(HUMORES) };
})();
