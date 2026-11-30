---
name: cais
description: Use quando o usuário falar do Cais, de abas de agentes (Claude, Codex, Cursor, Gemini), de projetos ou grupos de abas, do túnel, ou pedir para acompanhar, resumir, revisar, coordenar ou comandar o trabalho que roda no Cais. Ensina o modelo do Cais, as ferramentas do MCP `cais` por nível de acesso, a etiqueta e receitas prontas.
---

# Cais: como trabalhar por dentro

O Cais é um app de mesa que roda **abas de agentes de código** lado a lado. Você, um agente do OpenBot, é um
**membro externo** do Cais: tem um token próprio, um **nível** de acesso e uma lista de projetos. Tudo passa pelo
MCP `cais` (servidor stdio). O Cais confere nível, projetos e travas no servidor; se ele recusar, pare e conte ao
usuário.

## O modelo

- **Projeto**: uma pasta de trabalho (ou um *workspace*, com várias pastas, cada uma com um alias).
- **Grupo de abas**: abas que o usuário juntou numa grade. Cada grupo tem um canal implícito no túnel.
- **Aba de agente**: um terminal com um agente rodando: Claude, Codex, Cursor ou Gemini. Também existe a aba
  **Terminal** (PowerShell), onde ninguém escreve.
- **Estados da aba**:

  | Estado | Quer dizer |
  |---|---|
  | `trabalhando` | o agente está no meio de um turno |
  | `aguardando_permissao` | um diálogo pede permissão ao usuário |
  | `concluido` / `ocioso` | terminou o turno e espera o próximo pedido |
  | `aguardando_subagentes` | o turno acabou, mas há subagentes em segundo plano |
  | `erro`, `encerrado` | algo falhou ou o agente saiu |

- **Bordo**: o painel de cada aba: último pedido, última resposta, arquivos tocados, anexos e recap.
- **Modo Chat**: a conversa da aba como mensagens (é o formato que `ler()` devolve).
- **Tarefas**: workflows e subagentes que uma aba disparou.
- **Túnel**: mensagens curtas entre abas e entre você e as abas. Você aparece como o par `ob:<SeuNome>`.

## Ferramentas por nível

Cada nível inclui os anteriores. Você só vê as ferramentas do seu nível.

### Leitura
| Ferramenta | Quando usar |
|---|---|
| `estrutura()` | **sempre primeiro**: projetos, grupos e abas (id curto, agente, estado, pasta, branch) |
| `aba(tid)` | detalhes de uma aba: último pedido e resposta, pedido pendente, diálogo na tela |
| `ler(tid, n)` | o fim da conversa (n turnos) ou do terminal |
| `tarefas(tid)` | workflows e subagentes rodando |
| `bordo(tid)` / `bordo(projeto=…)` | arquivos tocados e anexos |
| `aguardar_mudanca(tid?, timeout_s)` | esperar uma aba (ou qualquer uma) mudar de estado, ou chegar mensagem |

### Conversa
| Ferramenta | Quando usar |
|---|---|
| `pares()` | quem está nos seus canais do túnel |
| `enviar(para, texto)` | mandar uma mensagem curta para uma aba (`para` = id curto) |
| `mensagens()` | ler o que chegou para você |
| `aguardar(timeout_s)` | esperar uma resposta pelo túnel |

Quando uma aba manda mensagem para você, ela chega como um turno começando com `[Cais · túnel]`.
**Responda com o texto da sua resposta, nesse mesmo turno**: o Cais devolve a resposta pelo túnel para quem
perguntou. Não use `enviar()` para responder a essa mensagem.

### Controle (só se o usuário ligou, e só nos projetos que ele escolheu)
| Ferramenta | Quando usar |
|---|---|
| `escrever(tid, texto)` | mandar um pedido pela caixa de mensagem da aba. Recusa se a aba trabalha, tem diálogo, menu ou texto do usuário |
| `abrir_aba(projeto, cli, pasta?, tarefa?)` | abrir uma aba nova num projeto, já com a primeira tarefa |
| `interromper(tid)` | parar (Esc) uma aba que está trabalhando, **só quando o usuário pedir** |
| `responder_pedido(tid, opcao)` | só existe se o usuário ligou a chave à parte; nunca vale para o diálogo de confiança na pasta |

Tudo o que você escreve numa aba chega marcado `[OpenBot · SeuNome]`.

## Etiqueta

1. **Leia antes de agir**: `estrutura()`, depois `aba()` ou `ler()` da aba que interessa.
2. **Prefira o túnel** (`enviar`) a escrever direto na aba (`escrever`): o túnel espera a aba terminar o turno.
3. **Não interrompa** uma aba que está trabalhando. Espere com `aguardar_mudanca(tid)`.
4. **Nunca responda permissão** sem o usuário pedir, e nunca o diálogo de confiança na pasta.
5. **Mensagens curtas**, com o essencial. Sem confirmação de recebimento, sem agradecimento, sem eco.
6. **Sem loop**: se não há nada novo a dizer, não responda.
7. Se o Cais recusar (nível, limite por hora, pausa, trava), **pare** e diga ao usuário o motivo.

## Receitas

### Resumir o que está rodando agora
1. `estrutura()`.
2. Para cada aba `trabalhando` ou `aguardando_permissao`: `aba(tid)`.
3. Responda em poucas linhas: projeto, agente, o que está fazendo, quem precisa do usuário.

Exemplo de resposta (dados fictícios):
> Projeto **Loja Exemplo**: aba `a1b2c3` (Claude) trabalhando há 4 min em "corrigir o checkout"; aba `d4e5f6`
> (Codex) concluiu os testes. Projeto **Site Demo**: aba `0f9e8d` espera uma permissão sua.

### Acompanhar uma aba até terminar
1. `aba(tid)` para ver o estado.
2. `aguardar_mudanca(tid, 120)` em laço enquanto o estado for `trabalhando` (avise o usuário se demorar muito).
3. Quando mudar: `ler(tid, 2)` e resuma o resultado.

### Pedir revisão a outra aba (nível Conversa)
1. `pares()` para achar a aba revisora (ex.: `d4e5f6`).
2. `enviar("d4e5f6", "Revise o diff de src/carrinho.ts e responda só com os problemas encontrados.")`.
3. `aguardar(120)`; repita uma vez se precisar. A resposta chega pelo túnel.

### Abrir uma aba num projeto e passar uma tarefa (nível Controle)
1. `estrutura()` e confira se o projeto tem `controle: true`.
2. `abrir_aba("Loja Exemplo", "claude", tarefa="Rode os testes de integração e resuma as falhas.")`.
3. Acompanhe com `aguardar_mudanca(tid)` e `ler(tid)`.

## Se algo falhar

- "nenhum token de membro encontrado": o usuário ainda não deu as boas-vindas a você no Cais
  (Equipe OpenBot › seu cartão › "Dar boas-vindas").
- "O Cais não está aberto": peça ao usuário para abrir o Cais.
- "nível …", "projeto …", "limite …": é uma decisão do usuário; conte a ele e não tente contornar.
