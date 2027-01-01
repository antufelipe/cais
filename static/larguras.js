/*
 * Largura dos emojis no terminal. O xterm conta pela tabela do Unicode 6, em que quase todo emoji ocupa 1 coluna; o
 * terminal do Windows (ConPTY) e os agentes contam 2. Com a conta diferente, quando o agente redesenha só um pedaço da
 * linha sobram letras perto do emoji. Aqui a conta passa a ser a deles: emoji tem 2 colunas, e bandeira, tom de pele,
 * emoji composto (ZWJ) e símbolo com U+FE0F ocupam 2 colunas juntos.
 * A tabela é a East Asian Width (W e F) do Unicode 16; os ideogramas já estavam certos na do xterm.
 */
(function (raiz) {
  "use strict";
  const LARGOS = [
    [0x231a, 0x231b], [0x2329, 0x232a], [0x23e9, 0x23ec], 0x23f0, 0x23f3, [0x25fd, 0x25fe], [0x2614, 0x2615], [0x2630, 0x2637],
    [0x2648, 0x2653], 0x267f, [0x268a, 0x268f], 0x2693, 0x26a1, [0x26aa, 0x26ab], [0x26bd, 0x26be], [0x26c4, 0x26c5], 0x26ce, 0x26d4,
    0x26ea, [0x26f2, 0x26f3], 0x26f5, 0x26fa, 0x26fd, 0x2705, [0x270a, 0x270b], 0x2728, 0x274c, 0x274e, [0x2753, 0x2755], 0x2757,
    [0x2795, 0x2797], 0x27b0, 0x27bf, [0x2b1b, 0x2b1c], 0x2b50, 0x2b55, 0x1f004, 0x1f0cf, 0x1f18e, [0x1f191, 0x1f19a], [0x1f200,
    0x1f202], [0x1f210, 0x1f23b], [0x1f240, 0x1f248], [0x1f250, 0x1f251], [0x1f260, 0x1f265], [0x1f300, 0x1f320], [0x1f32d, 0x1f335],
    [0x1f337, 0x1f37c], [0x1f37e, 0x1f393], [0x1f3a0, 0x1f3ca], [0x1f3cf, 0x1f3d3], [0x1f3e0, 0x1f3f0], 0x1f3f4, [0x1f3f8, 0x1f43e],
    0x1f440, [0x1f442, 0x1f4fc], [0x1f4ff, 0x1f53d], [0x1f54b, 0x1f54e], [0x1f550, 0x1f567], 0x1f57a, [0x1f595, 0x1f596], 0x1f5a4,
    [0x1f5fb, 0x1f64f], [0x1f680, 0x1f6c5], 0x1f6cc, [0x1f6d0, 0x1f6d2], [0x1f6d5, 0x1f6d7], [0x1f6dc, 0x1f6df], [0x1f6eb, 0x1f6ec],
    [0x1f6f4, 0x1f6fc], [0x1f7e0, 0x1f7eb], 0x1f7f0, [0x1f90c, 0x1f93a], [0x1f93c, 0x1f945], [0x1f947, 0x1f9ff], [0x1fa70, 0x1fa7c],
    [0x1fa80, 0x1fa89], [0x1fa8f, 0x1fac6], [0x1face, 0x1fadc], [0x1fadf, 0x1fae9], [0x1faf0, 0x1faf8],
  ];
  const VERSAO = "cais";
  const largo = new Set(LARGOS.flatMap((x) => (Array.isArray(x) ? Array.from({ length: x[1] - x[0] + 1 }, (_n, i) => x[0] + i) : [x])));

  // o que o xterm guarda do caractere anterior: (marca << 3) | (largura << 1) | (junta com o anterior)
  const JUNTADOR = 1, METADE_DE_BANDEIRA = 2;
  const prop = (marca, largura, junta) => (marca << 3) | (largura << 1) | (junta ? 1 : 0);
  const larguraDe = (p) => (p >> 1) & 3;

  function provedor(base) {
    const wcwidth = (c) => (c >= 0x2100 && largo.has(c) ? 2 : base.wcwidth(c));
    return {
      version: VERSAO,
      wcwidth,
      charProperties(c, antes) {
        if (c < 0x300) return base.charProperties(c, antes); // texto comum: o caminho de sempre
        const marca = antes >> 3, la = larguraDe(antes);
        if (c === 0x200d) return la ? prop(JUNTADOR, la, true) : base.charProperties(c, antes);
        if (c === 0xfe0f && la) return prop(0, 2, true);
        if (marca === JUNTADOR && la === 2) return prop(0, 2, true);
        if (c >= 0x1f3fb && c <= 0x1f3ff && la) return prop(0, 2, true);
        if (c >= 0x1f1e6 && c <= 0x1f1ff) return marca === METADE_DE_BANDEIRA ? prop(0, 2, true) : prop(METADE_DE_BANDEIRA, 1, false);
        return largo.has(c) ? prop(0, 2, false) : base.charProperties(c, antes);
      },
    };
  }

  raiz.Larguras = {
    provedor,
    /** Chamar antes de escrever no terminal. Se o xterm mudar por dentro, tudo fica como ele faz. */
    usar(term) {
      const base = term._core?.unicodeService?._activeProvider;
      if (!base?.wcwidth || !base.charProperties) return false;
      term.unicode.register(provedor(base));
      term.unicode.activeVersion = VERSAO;
      return true;
    },
  };
})(typeof window === "undefined" ? globalThis : window);
