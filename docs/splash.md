# Abertura

![A abertura animada do Cais, em tempo real](img/splash.gif)

## O que é

A tela de abertura com a marca e o lema ("Onde seus agentes de IA atracam."), mostrada enquanto o app termina de subir.

## Para que serve

Cobre os segundos em que o servidor local e a interface ficam prontos, em vez de mostrar uma janela em branco ou montando aos pedaços.

## Como funciona

- Aparece uma vez por abertura do app: não volta num F5 nem nas janelas destacadas.
- Fica pelo menos 2 s, para a animação terminar e o lema poder ser lido, e sai quando o app avisa que está pronto. Se a partida demorar ou falhar, ela sai de qualquer jeito em 6 s, para nunca prender a tela.
- Segue o idioma escolhido nas [Preferências](preferencias-e-tema.md).
- Com "reduzir movimento" ligado no Windows, mostra o quadro final parado, só com o esmaecer.

A [restauração das abas](restaurar-estado.md) começa logo depois, com a janela já à vista.
