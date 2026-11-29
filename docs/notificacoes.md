# Notificações e sons

*Sem GIF: os avisos do Windows e o botão da barra de tarefas não aparecem numa captura da página.*

## O que é

Os sinais que saem da janela do Cais quando uma conversa muda de estado e você **não está olhando**: o botão da barra de tarefas pisca, um selo conta as abas, um aviso do Windows aparece e um som curto toca. Dentro da janela, o sinal permanente são as Partidas e o título `(N)`.

## Para que serve

Você pode trabalhar noutro programa enquanto os agentes rodam. Quando um deles para num pedido de permissão, o Cais chama você, uma vez e sem insistir.

## Quando avisa

| Situação | O que acontece (com o app sem foco) |
|---|---|
| `AGUARDA` ou `ERRO` | o botão da janela na barra de tarefas pisca até a janela ganhar foco, e sai um aviso do Windows. Entradas a menos de 1,5 s umas das outras viram um aviso só ("3 conversas aguardam você") |
| `PRONTO` | um aviso agrupado depois de 10 s, no máximo um a cada 30 s. Nunca pisca |
| `AGUARDA`/`ERRO` sem resposta por 5 min | **um** lembrete ("Ainda precisa de você: …"), nova piscada e o som. Depois disso, silêncio |

- **Selo na barra de tarefas:** o número de abas que precisam de você (o mesmo `(N)` do título), desenhado sobre o ícone. Só na janela nativa.
- **Dentro do app:** um aviso fixo "N conversas aguardam você", com **Próxima** (**Ctrl+Shift+A**), aparece quando a aba está fora de vista.
- **Clique no aviso do Windows:** traz o Cais para a frente **na aba que avisou** (num aviso agrupado, a primeira). Para isso, o protocolo `cais://` precisa estar registrado: ver [Protocolo cais://](protocolo.md). Sem ele, o clique só fecha o aviso.

## Sons

Dois sons sintetizados na hora, sem arquivos de áudio: um sino curto de duas notas para "precisa de você" e um toque grave de madeira para "terminou". Em **Preferências › Som e avisos**, cada um pode ficar Desligado, Só com o app sem foco ou Sempre, com **Ouvir** e volume. O padrão é: "precisa de você" só com o app sem foco; "terminou" desligado. No máximo um som a cada 4 s.

## Detalhes e limites

- Cada janela [destacada](janela-destacada.md) conta e pisca só pelas abas dela.
- O aviso do Windows é sempre silencioso: o som é o do próprio Cais.
- Com as notificações desligadas no Windows, sobra só a piscada.
- No modo navegador (`-Browser`) não há aviso do Windows: em **Preferências › Som e avisos › Notificações do navegador** você autoriza as notificações do navegador, com o mesmo agrupamento.

## Privacidade e registro

- O aviso leva o título da aba e o começo do pedido do agente; o texto fica na sua máquina, na central de notificações do Windows.
- Para o Windows mostrar o nome e o ícone do Cais no aviso, o app grava, na primeira notificação e só se o Windows aceitar notificações, a chave `HKCU\Software\Classes\AppUserModelId\Cais.App` (nome e ícone, só do seu usuário, sem administrador). O Cais não apaga essa chave sozinho; para removê-la à mão, com o app fechado:

  ```powershell
  Remove-Item -Path "HKCU:\Software\Classes\AppUserModelId\Cais.App" -Recurse
  ```
