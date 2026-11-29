# Retomar onde parei

![O Cais fecha e, ao abrir, abas, grupo, aba ativa e Bordo voltam](img/restaurar-estado.gif)

## O que é

Ao abrir, o Cais reabre sozinho as abas da última execução, com os grupos, os layouts, a aba em que você estava, o Projeto selecionado e o [Bordo](bordo.md) (aberto ou fechado, e a largura).

## Para que serve

Reiniciar o PC, atualizar o app ou uma queda não custam mais meia hora remontando o ambiente: as conversas voltam de onde pararam, cada uma no seu painel.

## Como usar

- Vem ligado. Para mudar: **Preferências › Ao abrir, retomar onde parei**.
- Ao abrir, as abas voltam em levas pequenas enquanto a janela já está à vista, e um aviso conta quantas voltaram ("3 abas voltaram de onde você parou").
- Desligado, a partida mostra a faixa **Reabrir**, com as conversas do Claude Code agrupadas por grupo ("Grupo 1 · 6 conversas", com **Reabrir grupo**) e **Agora não**.

## O que volta, e como

| Aba | Como volta |
|---|---|
| Claude Code | com `--resume` na mesma conversa (o Cais devolve a cópia de segurança antes, se o Claude Code apagou o original); aba que nunca recebeu prompt volta como conversa nova |
| Terminal | um terminal novo na mesma pasta |
| Codex, Cursor, Gemini, comando personalizado | abertos de novo na mesma pasta, **sem** retomar a conversa (eles não informam um ID de conversa); um aviso discreto diz isso |

Grupos voltam com nome, layout, ordem, painéis e o canal do [túnel](tunel.md). Um grupo que estava numa [janela destacada](janela-destacada.md) abre destacado de novo (só na janela nativa).

## Detalhes e limites

- Vale também depois de uma queda: o estado vem do que já estava gravado.
- Aba fechada no ✕ não volta.
- Uma aba que não dá para abrir (pasta sumiu, agente removido) vira um aviso e não impede as outras. Se a pasta do Projeto não existe na hora, a aba fica para a próxima partida.
- Só a última execução volta (mais as abas que ela não chegou a restaurar).
- Com outro Cais aberto na mesma pasta de dados, a restauração automática daquela partida é desligada (fica a faixa Reabrir), para as abas não abrirem duas vezes.

## Privacidade

A restauração usa só o banco local do Cais, na pasta de dados. A janela nativa perde o armazenamento do navegador a cada início, por isso a aba ativa, o Projeto e o Bordo ficam espelhados no servidor local. Nada sai da máquina.
