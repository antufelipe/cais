# Janela destacada

![Destacar o grupo Checkout numa janela própria e trazer de volta](img/janela-destacada.gif)

## O que é

Um grupo (ou uma aba) pode sair da janela principal e ir para uma **janela própria**, só com a grade dele. Os terminais não reiniciam: continuam rodando no mesmo servidor.

## Para que serve

Usar um segundo monitor: o grupo "Checkout" fica aberto ao lado enquanto a janela principal segue com as outras abas.

## Como usar

- **Destacar:** **Ctrl+Shift+D**, o botão **Destacar em nova janela** no cartão da aba, o menu ▾ do grupo ou a [paleta](paleta.md) ("destacar").
- Na janela principal, o lugar do grupo mostra **"Checkout" está numa janela separada**, com **Ir para a janela** e **Trazer de volta**. O chip do grupo ganha um ícone de janela externa.
- **Trazer de volta:** **Ctrl+Shift+D** dentro da janela destacada, ou **Trazer de volta** na principal. A janela separada fecha e os terminais continuam rodando na principal.

## Detalhes e limites

- A janela destacada tem os próprios avisos: o título dela mostra `(N)` só das abas do grupo, e o botão na barra de tarefas pisca por elas (ver [Notificações](notificacoes.md)).
- F5 na janela destacada recarrega com o mesmo grupo.
- No modo navegador (`-Browser`), a janela destacada é um pop-up: o navegador pode bloquear (o app avisa para permitir pop-ups). Fechada de verdade, o grupo volta à principal depois de 4 s. Outro navegador ou outra aba não reencontram essa janela.
- Ao reabrir o Cais, um grupo que estava destacado abre destacado de novo, só na janela nativa (ver [Retomar onde parei](restaurar-estado.md)).

> Sobre a captura: o GIF mostra o modo navegador (uma janela pop-up do navegador), não a janela nativa, com quadros-legenda entre as janelas.
