# Abas, grupos e grade

![Grade 2×2 com quatro abas e troca para 3 colunas](img/abas-e-grupos.gif)

## O que é

Um **grupo** junta várias abas numa **grade** de painéis, um terminal por painel. Os layouts são **1 painel**, **Lado a lado**, **3 colunas**, **Grade 2×2** e **Grade 2×3**. Na faixa de abas, o grupo vira um chip (`Grupo 1 ×4`) que resume o pior estado das abas dele. Uma aba solta é um grupo de uma aba só.

## Para que serve

Acompanhar de duas a seis conversas ao mesmo tempo sem alternar de aba: por exemplo, o agente do front e o da API lado a lado. Com vinte abas abertas, cada grupo fechado ocupa só um chip, e a faixa continua legível.

## Como usar

- **Criar um grupo:** **Ctrl+\\** divide à direita e cria um grupo lado a lado. **Ctrl+Shift+\\** cria uma Grade 2×2 com as abas soltas mais urgentes. O mesmo atalho, de novo, desagrupa. Outra forma é arrastar uma aba para o meio de outra aba ou de um chip.
- **Mudar o layout:** pela [paleta](paleta.md) (**Ctrl+K** ou **Ir para…**, digite "layout"), pelo menu **▾** do chip (**Mudar layout ▸**) ou pelo botão de layout no cartão da aba.
- **Mudar o foco:** clique num painel, ou use **Ctrl+1 … Ctrl+6** para o painel N. O painel em foco ganha uma moldura e o cartão dele fica em destaque.
- **Encher a grade:** arraste uma linha das Partidas ou uma aba para um painel vazio, ou use **Nova conversa aqui ▾** no painel.
- **Navegar entre grupos:** **Ctrl+Tab** / **Ctrl+Shift+Tab**. **Alt+1 … 9** (ou **Ctrl+Alt+1 … 9**) vai ao grupo N da faixa.
- **Menu do grupo** (▾ no chip ou clique direito): Nova conversa neste grupo, Renomear (F2), Mudar layout, Destacar em nova janela, Desagrupar e Fechar as abas do grupo.

## Detalhes e limites

- Cada painel tem uma moldura na cor do Projeto. A cor nunca indica estado: o estado continua no código, como `AGUARDA`.
- Um grupo também é um canal do [túnel](tunel.md): as abas do grupo podem conversar entre si.
- Um grupo pode ir para uma [janela própria](janela-destacada.md) e volta com a [restauração](restaurar-estado.md) quando o Cais é reaberto.
- Desagrupar não fecha nada: as abas continuam abertas, cada uma solta.
