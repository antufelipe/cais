# Bordo

![Bordo acompanhando uma conversa: Agora, Tripulação, Recap, Arquivos, Anexos e custo](img/bordo.gif)

## O que é

O **Bordo** é o painel à direita do terminal. Ele segue a aba ativa (ou o painel em foco da grade) e mostra o que importa naquela conversa, sem abrir o leitor nem rolar o terminal.

## Para que serve

Responder de relance "o que esse agente está fazendo, o que ele já mudou e quanto isso custou?", mesmo quando a saída do terminal já rolou para longe.

## Como usar

Abra pelo botão **Bordo**, ao lado do **Ir para…**, com **Ctrl+Shift+E**, pelo botão de arquivos no cartão da aba ou pela paleta ("Bordo: mostrar" / "Bordo: ocultar"). Para mudar a largura, arraste a borda esquerda (de 280 a 440 px). **Esc** devolve o foco ao terminal.

Seções, de cima para baixo:

| Seção | O que mostra |
|---|---|
| **Agora** | o estado e há quanto tempo; o pedido inteiro quando a aba aguarda você (com **Ir para o terminal**); a última ação enquanto o agente trabalha; o começo da última resposta; o seu último prompt |
| **Grupo** | com a aba num grupo, uma linha com o estado de cada aba do grupo; o clique leva à aba |
| **Tripulação** | subagentes rodando, comandos em segundo plano e o histórico de invocações |
| **Recap** | os últimos turnos ("prompt → resposta · arquivos · comandos") e, quando o Claude Code gravou, o recap dele e o resumo da compactação |
| **Arquivos** | o que o agente editou ou criou, **neste turno** ou **na conversa**, com +/−. O clique mostra o diff contra o último commit, e o botão ao lado abre no VS Code. **também em:** marca o arquivo que outra aba do mesmo Projeto também editou |
| **Conferir com o git** | ver [Conferir com o git](conferir-git.md) |
| **Anexos** | imagens e arquivos que você mandou para a conversa, com miniatura: **colar de novo**, **abrir com o app padrão**, mostrar na pasta |
| **Contexto e custo** | quanto da janela de contexto a última resposta usou (~), custo estimado, modelo e compactações |
| **Túnel** | os canais da aba; o clique abre a vista Túnel (**Ctrl+Shift+U**) |

## Detalhes e limites

- Tudo vem do arquivo da conversa que o Claude Code grava. **Nenhum modelo é chamado** para montar o Recap nem qualquer outra seção.
- Arquivos alterados por comandos (Bash) não aparecem em Arquivos. Esses aparecem no [Conferir com o git](conferir-git.md).
- O "~" no +/− indica estimativa: um Write que pode ter reescrito um arquivo existente, ou um Edit que trocou todas as ocorrências.
- O custo é a estimativa do CLI, não a cobrança.
- Codex, Cursor, Gemini e o Terminal mostram só o que dá: estado, anexos, túnel e o Conferir com o git, sem separar o que foi do agente.

## Segurança

- **Abrir com o app padrão** tem três níveis, decididos pelo servidor a partir do nome real do arquivo. Documentos e imagens comuns abrem direto. Página, svg, zip e afins pedem confirmação. Executável, script, atalho e instalador nunca abrem: use "Mostrar na pasta".
- O diff só sai para arquivos que o agente **desta aba** editou e que estão no repositório da pasta da aba.
