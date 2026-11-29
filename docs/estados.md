# Estados das abas

![Conversas passando por ATIVO, AGUARDA, SUBAG e PRONTO](img/estados.gif)

## O que é

Cada aba de agente completo (Claude Code) mostra o que o agente está fazendo naquele momento. O estado aparece em três lugares: na aba, na linha das **Partidas** e no cartão sobre o terminal. Os estados vêm dos hooks do Claude Code, que o Cais injeta só nas conversas que ele abre.

## Para que serve

A atenção é o recurso escasso. Uma aba parada num pedido de permissão aparece na hora, onde quer que você esteja olhando, e o agente não fica minutos esperando sem você saber.

## Os códigos

| Código | Significa |
|---|---|
| `AGUARDA` | **precisa de você**: pedido de permissão ou pergunta do agente |
| `ERRO` | a chamada falhou; **Dispensar** marca o erro como visto |
| `PRONTO` | terminou o turno (marca de "não visto" se foi enquanto você estava noutra aba) |
| `ATIVO` | trabalhando |
| `SUBAG` | o turno principal acabou, mas um subagente segue em segundo plano |
| `LIVRE` | ocioso, esperando o próximo pedido |
| `ABERTA` | agente básico: o Cais só sabe que ele está aberto |
| `FIM` | o agente saiu ou o terminal fechou |

As Partidas ordenam por urgência: `AGUARDA` e `ERRO` primeiro, depois `PRONTO`, `ATIVO`/`SUBAG`, `LIVRE`, `ABERTA` e `FIM`. Cada estado tem também uma forma (losango, triângulo, check, arco girando…): a cor nunca é o único sinal.

## Como usar

- **Ctrl+Shift+A** vai para a próxima aba que aguarda você.
- No cartão de uma aba em `AGUARDA`, o trecho do pedido aparece ao lado do código. A resposta é dada no próprio terminal: no GIF, a permissão aprovada no terminal leva a aba de volta a `ATIVO` e, ao fim, a `PRONTO`.
- O topo da lateral resume a janela ("1 aguardando · 2 ativas"), e o título da janela mostra `(N)` com as abas que precisam de você, por exemplo `(1) loja-online · Cais`.
- Com o app sem foco, `AGUARDA` e `ERRO` também saem da janela: ver [Notificações](notificacoes.md).

## Detalhes e limites

- "Precisa de você" vale **só** para `AGUARDA` e `ERRO`. Uma conversa concluída, parada ou encerrada fica neutra.
- Ao ver Enter com texto numa aba, o Cais marca `ATIVO` na hora; o primeiro hook confirma ou corrige, e sem hook em 15 s a aba volta ao estado anterior.
- Depois de aprovar uma permissão, nenhum hook chega até o fim do turno. Por isso o Cais volta a aba a `ATIVO` quando o arquivo da conversa muda.
- Agentes básicos (Codex, Cursor, Gemini, comando personalizado) não têm esses estados. O Codex tem uma versão reduzida (trabalhando / concluído / aprovação), lida do terminal. Ver o [`README.md`](../README.md#estado-completo--básico).
- Um `claude` digitado à mão na aba roda sem os hooks do Cais. Use **Retomar aqui** para voltar com hooks.
