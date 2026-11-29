# Visão geral

![Do Início do Projeto a três conversas em paralelo](img/visao-geral.gif)

## O que é

O Cais é uma janela só para todas as conversas com agentes de IA de terminal (Claude Code, Codex CLI, Cursor Agent, Gemini CLI ou um comando seu). Cada conversa roda numa **aba** com um terminal de verdade, já na pasta do **Projeto**. A lateral lista as **Partidas**, uma linha por aba, com a mais urgente primeiro.

## Para que serve

Quem roda vários agentes ao mesmo tempo perde tempo trocando de janela para descobrir qual terminou, qual está parado esperando uma permissão e qual ainda trabalha. No Cais isso aparece de relance: o estado de cada aba fica nas abas, nas Partidas e no cartão sobre o terminal.

## Como usar

1. Cadastre um Projeto: botão **＋** na lateral, com nome e pasta.
2. Na página do Projeto (o **Início** dele), clique em **Nova conversa** ou use **Ctrl+T**. A seta **▾** escolhe outro agente; **Ctrl+Shift+T** abre a mesma escolha, também de dentro do terminal.
3. Escreva o pedido no terminal da aba, como faria fora do Cais.
4. Acompanhe pelas Partidas: `ATIVO` (trabalhando), `AGUARDA` (precisa de você), `PRONTO` (terminou) e os outros [estados](estados.md).
5. Troque de aba com **Ctrl+Tab** / **Ctrl+Shift+Tab** (próximo ou anterior grupo, ou aba solta), com as setas e Enter nas Partidas, ou pela [paleta](paleta.md) (**Ctrl+K**). **Alt+0** volta ao Início.

## Detalhes e limites

- O Claude Code é o agente **completo**: estado vivo, histórico, Retomar, Duplicar, busca e cópia de segurança. Os outros são **básicos**: o Cais abre o agente na pasta e sabe quando ele encerrou. A tabela completa está no [`README.md`](../README.md#estado-completo--básico).
- Histórico, Tópicos, leitor de conversa e busca estão no [guia de uso](../USO.md).
- O subagente que aparece no GIF com a aba em `ATIVO` também é mostrado nas Partidas e no cartão da aba (ver a seção Tripulação do [Bordo](bordo.md)).

Veja também: [Abas e grupos](abas-e-grupos.md) · [Estados](estados.md) · [Bordo](bordo.md)
