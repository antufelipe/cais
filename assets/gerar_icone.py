"""Gera o ícone do Cais (assets/cais.ico, cais.png, cais.svg) a partir do logo `#i-logo`.

O símbolo é o mesmo da marca em static/index.html: um "C" aberto à direita com um prompt
`>_` dentro (viewBox 24x24). Aqui ele vira um ícone de app: placa de painel escuro
(#12161c, borda #262d38), traço em tinta (#eef1f5) e um único detalhe de cor do sistema,
o cursor `_` em info (#6aa8ff). Nunca âmbar: âmbar é exclusivo de "precisa de você".

Pillow é dependência SÓ deste gerador, nunca do app (não vai para requirements.txt).
Como rodar (Windows, de dentro de centro-operacoes/):

    py -3 -m venv %TEMP%\\cais-iconvenv
    %TEMP%\\cais-iconvenv\\Scripts\\python.exe -m pip install pillow
    %TEMP%\\cais-iconvenv\\Scripts\\python.exe assets\\gerar_icone.py

Cada tamanho é desenhado na própria resolução (supersample 8x + redução), com o traço
ajustado ao tamanho. Em 16 e 20 px o `_` fica curto e encaixado na grade de pixels.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw

AQUI = Path(__file__).resolve().parent
TAMANHOS = [16, 20, 24, 32, 40, 48, 64, 128, 256]

FUNDO = (0x12, 0x16, 0x1C, 255)
BORDA = (0x26, 0x2D, 0x38, 255)
TINTA = (0xEE, 0xF1, 0xF5, 255)
DETALHE = (0x6A, 0xA8, 0xFF, 255)  # info: único toque de cor

SS = 8  # supersample


def _arco(cx: float, cy: float, r: float, a0: float, a1: float, passos: int = 96) -> list[tuple[float, float]]:
    return [
        (cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / passos)),
         cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / passos)))
        for i in range(passos + 1)
    ]


def _traco(d: ImageDraw.ImageDraw, pts: list[tuple[float, float]], w: float, cor) -> None:
    d.line(pts, fill=cor, width=max(1, round(w)), joint="curve")
    r = w / 2
    for x, y in (pts[0], pts[-1]):  # pontas redondas
        d.ellipse((x - r, y - r, x + r, y + r), fill=cor)


def desenhar(n: int) -> Image.Image:
    S = n * SS
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Placa: quadrado arredondado de borda a borda; borda fina só a partir de 24 px.
    raio = 0.22 * S
    d.rounded_rectangle((0, 0, S - 1, S - 1), radius=raio, fill=FUNDO)
    if n >= 24:
        bw = max(SS, round(S / 64))
        d.rounded_rectangle((0, 0, S - 1, S - 1), radius=raio, outline=BORDA, width=bw)

    pequeno = n <= 20
    # Escala do glifo (unidades do viewBox 24 -> px supersample) e espessura do traço.
    diam = 0.70 if pequeno else 0.64          # diâmetro do "C" em fração do ícone
    k = diam * S / 18.0
    traco_px = (max(1.75, n * 0.075) if not pequeno else n * 0.11) * SS
    ox = S / 2 - 11.4 * k                      # o "C" é aberto à direita: centro ótico um pouco à esquerda
    oy = S / 2 - 12.0 * k

    def P(x: float, y: float) -> tuple[float, float]:
        return (ox + x * k, oy + y * k)

    # "C": arco de raio 9 em torno de (12,12), de 40° a 320° passando pela esquerda.
    cx, cy = P(12, 12)
    _traco(d, _arco(cx, cy, 9 * k, 40, 320), traco_px, TINTA)

    if pequeno:
        # Chevron mais alto e o "_" reduzido a um toco curto, para não virar borrão.
        _traco(d, [P(9.2, 8.6), P(12.6, 12), P(9.2, 15.4)], traco_px, TINTA)
        _traco(d, [P(15.0, 15.4), P(16.4, 15.4)], traco_px, DETALHE)
    else:
        _traco(d, [P(9, 9), P(12, 12), P(9, 15)], traco_px, TINTA)
        _traco(d, [P(14, 15), P(18, 15)], traco_px, DETALHE)

    return img.resize((n, n), Image.LANCZOS)


SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">
  <title>Cais</title>
  <rect x="1" y="1" width="254" height="254" rx="56" fill="#12161c" stroke="#262d38" stroke-width="4"/>
  <g transform="translate({tx:.2f} {ty:.2f}) scale({k:.4f})" fill="none" stroke-linecap="round" stroke-linejoin="round" stroke-width="{sw:.3f}">
    <path d="M18.9 6.2A9 9 0 1 0 18.9 17.8" stroke="#eef1f5"/>
    <path d="m9 9 3 3-3 3" stroke="#eef1f5"/>
    <path d="M14 15h4" stroke="#6aa8ff"/>
  </g>
</svg>
"""


def main() -> None:
    imagens = {n: desenhar(n) for n in TAMANHOS}
    imagens[256].save(AQUI / "cais.png")
    # O ICO leva cada tamanho desenhado à mão (não reduzido do 256).
    grande = imagens[256]
    grande.save(
        AQUI / "cais.ico",
        format="ICO",
        sizes=[(n, n) for n in TAMANHOS],
        append_images=[imagens[n] for n in TAMANHOS if n != 256],
    )
    k = 0.64 * 256 / 18.0
    (AQUI / "cais.svg").write_text(
        SVG.format(tx=128 - 11.4 * k, ty=128 - 12 * k, k=k, sw=(256 * 0.075) / k), encoding="utf-8"
    )
    # Opcional: `gerar_icone.py --previa caminho.png` grava os tamanhos pequenos ampliados 8x
    # (vizinho mais próximo), para conferir a nitidez. Fica fora de assets/.
    if len(sys.argv) == 3 and sys.argv[1] == "--previa":
        pequenos = TAMANHOS[:6]
        prev = Image.new("RGBA", (sum(n * 8 + 16 for n in pequenos), 48 * 8), (60, 60, 60, 255))
        x = 0
        for n in pequenos:
            prev.paste(imagens[n].resize((n * 8, n * 8), Image.NEAREST), (x, 0))
            x += n * 8 + 16
        prev.save(sys.argv[2])
    print("ok:", ", ".join(str(n) for n in TAMANHOS))


if __name__ == "__main__":
    main()
