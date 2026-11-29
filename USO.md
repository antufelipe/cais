# Cais — guia de uso

> Onde seus agentes de IA atracam.

O Cais é um app desktop para Windows que organiza, numa janela só, as conversas que você tem com agentes de IA de terminal enquanto desenvolve:

- **abre conversas** com o agente que você escolher (Claude Code, Codex CLI, Cursor Agent, Gemini CLI ou um comando seu), cada uma numa aba com um terminal de verdade, já na pasta do Projeto — várias abas ao mesmo tempo, de Projetos diferentes;
- mostra o **estado de cada aba** (trabalhando, concluído, precisa de você) e avisa quando uma aba em segundo plano pede atenção;
- guarda o **histórico** de cada Projeto, com leitura da conversa, Retomar, Duplicar e uma Linha do tempo por turno;
- **organiza as conversas em Tópicos**, com arrastar e soltar e menu de contexto;
- **busca** em tudo que foi conversado;
- guarda uma **cópia de segurança** de cada conversa.

Referência técnica (API, dados, módulos, limitações): [`README.md`](./README.md).

## 1. Palavras que o app usa

| Termo | Significa |
|---|---|
| **Projeto** | um nome + uma pasta. É onde as conversas nascem. |
| **conversa** | uma sessão com um agente de IA, com título, turnos e estado. |
| **aba** | um terminal aberto na janela: uma conversa com um agente, ou um Terminal simples. |
| **agente** | o programa de IA que roda na aba (Claude Code, Codex CLI…). |
| **Tópico** | um agrupamento de conversas do Projeto ("Login novo", "Incidente da fila"). |
| **Duplicar** | criar uma conversa nova a partir de outra, do fim ou de um turno; a original não muda. |
| **cópia de segurança** | cópia automática de cada conversa, feita a cada turno; o app a devolve se o agente apagar a original. |
| **Linha do tempo** | os marcos de uma conversa, um por turno. |

## 2. Agentes suportados

| Agente | Nível |
|---|---|
| **Claude Code** | **completo** |
| Codex CLI | básico |
| Cursor Agent | básico |
| Gemini CLI | básico |
| Comando personalizado (qualquer CLI: `aider`, um script seu…) | básico |

**Completo** quer dizer que o app sabe o que o agente está fazendo: a aba mostra trabalhando, concluído, precisa de você ou erro; a conversa entra no histórico, com leitor, Retomar, Duplicar, Linha do tempo, busca, título pelo assunto, cópia de segurança e reabrir depois de reiniciar o app.

**Básico** quer dizer que o app abre o agente na pasta do Projeto, numa aba, e sabe quando ele encerrou — e só. A aba mostra "aberto (estado básico)" e, no fim, "{agente} encerrou — o terminal segue aberto". A conversa não entra no histórico do app (o próprio agente pode ter o histórico dele).

## 3. Requisitos

| O quê | Para quê | Como conferir |
|---|---|---|
| Windows 10/11 com WebView2 (já vem no Windows 11 e no Edge) | janela do app e terminal embutido (ConPTY) | — |
| Python 3.12 ou mais novo no `PATH` (`python` ou `py`) | rodar o app | `python --version` |
| Pelo menos um agente no `PATH` | abrir conversas | `claude --version`, `codex --version`, `cursor-agent --version`, `gemini --version` |

Nada mais é necessário: o app não usa `gh` nem navegador externo. O `git` é **opcional**: só a seção **Conferir com o git** do Bordo usa, e só quando você clica (só leitura: `status`, `diff`, `log`). Sem ele, essa seção avisa e o resto funciona igual.

## 4. Instalar e abrir

Na pasta que contém `centro-operacoes\`, num PowerShell:

```powershell
.\centro-operacoes\iniciar.ps1
```

Na primeira vez o script cria `centro-operacoes\.venv` e instala as dependências (`requirements.txt`); nas próximas, só abre. Ele avisa se não encontrar nenhum agente conhecido no `PATH`. Opções:

| Comando | Efeito |
|---|---|
| `.\centro-operacoes\iniciar.ps1` | janela nativa |
| `.\centro-operacoes\iniciar.ps1 -Browser` | abre no navegador padrão (útil para depurar com F12) |
| `.\centro-operacoes\iniciar.ps1 -Port 8765` | porta fixa (o padrão é uma porta livre qualquer) |
| `.\centro-operacoes\iniciar.ps1 -Testes` | roda a suíte de testes e sai |

Se o PowerShell bloquear o script (`execution policy`), rode uma vez: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

**Atalho e clique no aviso.** `Iniciar-Cais.ps1 -Atalho` cria o atalho "Cais" na Área de Trabalho e registra o protocolo `cais://` só para o seu usuário (`HKCU\Software\Classes\cais`, sem pedir administrador): é ele que faz o clique no aviso do Windows abrir a aba certa. Para desfazer: `Iniciar-Cais.ps1 -RemoverProtocolo` (apaga só esse registro e não abre o app). Se você mover a pasta do app, rode `-Atalho` de novo.

O app só escuta em `127.0.0.1` e exige um token gerado a cada partida; fechar a janela encerra o servidor e pede a cada agente para sair antes de fechar o terminal.

## 5. Primeiros passos

1. **Cadastre um Projeto**: botão **＋** na lateral → nome + pasta (o botão **Escolher…** abre o seletor de pastas; no modo `-Browser`, digite o caminho absoluto). Quer **vários Projetos sob a mesma pasta** (ex.: tudo em `C:\Projetos`)? Ligue **Criar uma subpasta com o nome do Projeto**: o Projeto "Loja" passa a morar em `C:\Projetos\Loja`, o "Site" em `C:\Projetos\Site`, e cada um tem as próprias conversas. Se você escolher uma pasta que já é de outro Projeto, a opção vem ligada; renomear o Projeto depois não move a pasta.
2. **Escolha o agente padrão (opcional)**: no mesmo diálogo, **Agente padrão** define o que **Nova conversa** e **Ctrl+T** abrem neste Projeto. Vazio = o último agente que você abriu.
3. **Abra uma conversa**: **Nova conversa** (ou **Ctrl+T**) abre o agente padrão. A seta **▾** ao lado lista todos os agentes: os que não estão no `PATH` aparecem desabilitados como "não encontrado", os de nível básico têm o selo "básico". No fim da lista ficam **Terminal** (um terminal simples na pasta do Projeto) e **Comando personalizado…**. O **+** da barra de abas e o menu do Projeto na lateral oferecem a mesma lista. Na primeira vez numa pasta, o próprio agente pergunta se você confia nela — responda no terminal.
4. **Trabalhe normalmente**: o terminal é de verdade. Ctrl+C com texto selecionado copia; sem seleção, interrompe. **Ctrl+V**, Ctrl+Shift+V ou Shift+Insert colam — inclusive texto de várias linhas, que vai para o prompt sem enviar. Com **arquivos copiados no Explorer** ou uma **imagem** copiada (um print), Ctrl+V anexa: o app grava o arquivo em `C:\CentroOperacoes\anexos\<projeto>\<data>\` e cola o caminho no prompt, e o agente lê dali (o Claude Code anexa imagem como `[Image #1]`). Também dá para **arrastar arquivos** do Explorer para a aba.
5. **Feche a aba** no ✕ (ou Ctrl+W fora do terminal): o app pede ao agente para encerrar e fecha o terminal.

Cada aba, linha e item de menu mostra o **selo do agente** (um monograma colorido: Cl, Cx, Cu, Gm, ou as iniciais do comando personalizado).

Quando o agente termina dentro da aba (você digitou `/exit`, ele falhou ou "não achou a conversa"), aparece a faixa **"{agente} encerrou — o terminal segue aberto"**. No Claude Code ela oferece **Retomar aqui**, que volta à mesma conversa no mesmo terminal.

### Comando personalizado

**Nova conversa ▾ → Comando personalizado…** abre um diálogo com **nome** e **comando** (ex.: "Aider", `aider --model sonnet`). **Salvar e abrir** grava e já abre a conversa; os salvos aparecem na lista de agentes e podem ser **Editados**, **Removidos** ou **Abertos** pelo mesmo diálogo. Um comando personalizado é sempre de nível básico.

## 6. Histórico de conversas

O painel do Projeto lista as conversas — as abertas pelo app e as iniciadas fora dele (marcadas como **externa**) — com título, origem, última atividade, turnos e status (trabalhando, concluída, aguardando você, erro, encerrada). Cada linha mostra o agente, a branch, o modelo, as linhas +/− e o custo estimado pelo CLI, quando o arquivo da conversa traz essas informações.

As ações aparecem conforme o que o agente permite (todas valem para o Claude Code):

| Ação | Como |
|---|---|
| **Ler a conversa** sem abrir o agente | clique ou Enter na linha (ícone de olho). O leitor mostra prompts e respostas por turno, com busca (Ctrl+F), copiar mensagem e copiar a conversa em Markdown |
| **Retomar** do ponto onde parou | botão **Retomar** |
| **Duplicar** (conversa nova a partir desta) | botão/menu **Duplicar** |
| **Duplicar a partir de um turno** | no leitor, no cabeçalho do turno, ou em **Linha do tempo… → Duplicar daqui** |
| **Ver até um turno** | **Linha do tempo… → Ver até aqui** |
| **Renomear** | F2, duplo clique no título ou menu → Renomear (vazio volta ao título automático) |
| **Arquivar** | menu → Arquivar; **Mostrar arquivadas** traz de volta |
| **Retomar última** | botão no cabeçalho do Projeto |

Toda conversa do Claude Code aberta pelo app ganha um marco por turno na Linha do tempo e uma cópia de segurança. Se o Claude Code apagar a conversa antiga (limpeza automática dele), o app devolve a cópia antes de retomar.

## 7. Tópicos

Tópicos organizam as conversas de um Projeto por assunto:

- **Criar**: botão **Novo Tópico**, menu da conversa → **Mover para ▸ Novo Tópico…**, ou **Novo Tópico com a seleção…**.
- **Mover**: arraste uma ou várias conversas para o Tópico (ou para "Sem Tópico"); ou menu → **Mover para ▸**.
- **Seleção múltipla**: Ctrl+clique, Shift+clique (intervalo), Ctrl+A, Esc limpa — a barra de ações aparece embaixo.
- **Menu do Tópico** (clique direito no cabeçalho): renomear, cor, recolher, reordenar, **Nova conversa neste Tópico** (já nasce no Tópico), **Continuar assunto…** e excluir (as conversas voltam para "Sem Tópico").
- **Continuar assunto**: gera um resumo das conversas do Tópico e abre uma conversa nova do Claude Code com esse contexto — "juntar as conversas em uma só" sem mexer nas originais.
- **Desfazer**: Ctrl+Z desfaz mover, arquivar e excluir Tópico (pilha das últimas 20 ações); Ctrl+Shift+Z / Ctrl+Y refaz.

## 8. Busca

**Ctrl+Shift+F** (funciona também dentro do terminal) busca em prompts e respostas de todas as conversas do Claude Code — do Projeto atual ou de todos. Enter abre o leitor no turno encontrado; Shift+Enter vai para a aba ou retoma a conversa.

## 9. Abas e estado vivo

**Título pelo assunto.** O nome da aba (e da conversa no histórico e no próprio Claude Code) é um título curto do assunto, gerado sozinho alguns segundos depois do primeiro prompt — "Preciso adicionar campos no relkatorio de inclusao…" vira **Novos campos no relatório de inclusão (data de liquidação, taxa de cessão)**. Se o assunto mudar no meio da conversa, o título acompanha. Para pedir um título na hora, digite `/titulo-da-sessao` no Claude Code. Um nome que você der com F2 nunca é trocado. Para desligar o automático: `CO_TITULO_AUTO=0`.

Cada aba de agente completo mostra o que está acontecendo:

| Indicador | Significa |
|---|---|
| girando | o agente está trabalhando |
| marca de "não visto" | concluiu enquanto você estava em outra aba |
| âmbar pulsante | **precisa de você** (pedido de permissão ou pergunta) |
| vermelho | erro |
| cinza | o agente saiu ou o terminal fechou |

Abas de agente básico mostram o selo **estado básico**: ficam "aberto" até o agente encerrar.

O título da janela mostra `(N)` com as abas que precisam de você, e a lateral destaca o Projeto correspondente. Com o app sem foco, uma aba que precisa de você pisca o botão na barra de tarefas e mostra um aviso do Windows; **clicar no aviso traz o Cais para a frente na aba que avisou** (num aviso agrupado, a primeira), desde que o protocolo `cais://` esteja registrado (seção 4). **Ao abrir, o Cais volta onde você parou** (Preferências → "Ao abrir, retomar onde parei", ligada por padrão): as abas que estavam abertas voltam sozinhas, na mesma ordem e em levas pequenas enquanto a janela já está à vista — conversas do Claude Code com `--resume`, Terminal na mesma pasta, Codex/Cursor/Gemini abertos de novo na mesma pasta (eles não retomam a conversa; um aviso discreto diz isso). Grupos voltam com nome, layout e painéis, a aba em que você estava fica ativa, o Projeto selecionado e o Bordo (aberto, largura) também voltam, e o grupo que estava numa janela destacada abre destacado de novo. Vale também depois de uma queda: o estado vem do que já estava gravado. Aba fechada no ✕ não volta; uma aba que não dá para abrir (pasta sumiu, agente removido) vira um aviso e não impede as outras. Com a preferência desligada, a partida mostra a faixa **Reabrir** com as conversas do Claude Code, e cada grupo aparece como "Grupo 1 · 6 conversas" com **Reabrir grupo**.

### Bordo (o painel à direita)

**Ctrl+Shift+E** (ou o botão de arquivos no cartão da aba) abre o **Bordo**: um painel que segue a aba ativa (ou o painel em foco da grade) e responde, sem abrir o leitor nem rolar o terminal, ao que importa naquela conversa:

- **Agora**: o estado, há quanto tempo, o pedido inteiro quando a aba aguarda você ("Ir para o terminal"), a última ação registrada enquanto ela trabalha, o começo da última resposta e o seu último prompt.
- **Tripulação**: subagentes rodando, comandos em segundo plano e o histórico de invocações.
- **Recap**: os últimos turnos ("prompt → resposta · arquivos · comandos") e, quando o Claude Code gravou, o recap dele e o resumo da compactação. É montado só com o que está no arquivo da conversa; nenhum modelo é chamado.
- **Grupo**: quando a aba está num grupo de abas, uma linha com o estado de cada aba do grupo; clique leva à aba.
- **Arquivos**: o que o agente editou ou criou, **neste turno** ou **na conversa**, com as linhas **+/−** contadas pelo arquivo da conversa (Edit/Write; "~" quando é estimativa: um Write que não se sabe se criou o arquivo, que pode ter reescrito um existente, ou um Edit que trocou todas as ocorrências). Clique num arquivo para ver o diff contra o último commit (só arquivos que o agente desta aba editou e que estão no repositório da pasta da aba); o botão ao lado abre no VS Code. **também em:** marca o arquivo que outra aba aberta do mesmo Projeto também editou, com o nome dela (clique leva à aba). Arquivos alterados por comandos (Bash) não aparecem.
- **Conferir com o git**: só quando você clica em **Conferir com o git** (ou na paleta, "Bordo: conferir com o git"), o app roda `git` só leitura na pasta da aba e mostra: o que **o agente tocou e mudou**, o que **mudou fora dos Arquivos** (comandos Bash, você, outro agente: o que a seção Arquivos não vê), o que o agente tocou e **o git não vê mudança** (já commitado, desfeito ou ignorado) e os **commits desde o início da conversa**. "neste turno" e "antes da conversa" vêm da data de modificação do arquivo. Clique num arquivo para ver o diff contra o último commit (arquivo novo aparece inteiro; diffs enormes são cortados). Nunca roda sozinho nem fica atualizando: para ver de novo, **Conferir de novo**. Nada é escrito no repositório. Pasta fora de um repositório git, ou sem `git` instalado, mostra uma mensagem dizendo isso.
- **Anexos**: as imagens e arquivos que você mandou para esta conversa (Ctrl+V, arrastar), com miniatura; **colar de novo** põe o caminho no prompt sem enviar; **abrir com o app padrão** abre no programa do Windows (PDF, imagem, documento direto; página, svg, zip e afins pedem confirmação; executável, script e atalho nunca abrem, use "Mostrar na pasta"). Só aparecem anexos feitos a partir desta versão.
- **Contexto e custo**: quanto da janela de contexto a última resposta usou (estimado pelo modelo, por isso o "~"), custo estimado, modelo e compactações.
- **Túnel**: os canais da aba; clique abre a vista Túnel (Ctrl+Shift+U), no mesmo lugar.

Fechado por padrão; a largura se ajusta arrastando a borda esquerda. Em janela estreita ele abre por cima do terminal, sem apertá-lo. Codex, Cursor, Gemini e o Terminal mostram só o que dá (estado, anexos, túnel e o Conferir com o git, sem separar o que foi do agente).

### Voz (comando falado)

Desligada por padrão. Para ligar: **Preferências › Voz › Comando de voz**. Na primeira vez o app avisa o tamanho e baixa os pacotes de voz (~310 MB instalados) e o modelo de fala base (~148 MB) para a pasta de dados dele (`<dados>\voz\`), com o andamento num aviso e **Cancelar**. Depois disso funciona sem internet: o áudio é transcrito no seu PC, nunca sai da máquina nem vai para o disco, e nenhum modelo de linguagem é chamado. Desligada, a voz não usa nada (nem microfone, nem memória).

**Segure F9** (a tecla muda em Preferências › Voz › Tecla para falar: F9, F8, F4, Pause ou Scroll Lock), fale e solte. Ao apertar aparece "Abrindo o microfone…" e, com ele aberto, "Ouvindo…" (comece a falar aí); ao soltar, "Transcrevendo…" (menos de 1 s).

- **Começou com "Cais"** é comando: "Cais, abre o projeto Atlas", "Cais, vai para a aba API", "Cais, nova conversa com Codex", "Cais, próxima que precisa de mim", "Cais, mostra o bordo", "Cais, vai para o grupo Frontend". Navegar executa na hora, com um aviso do que foi feito.
- **"Cais, avisa a aba API que rode os testes"** abre uma **prévia**: a aba de destino e o texto, editável (a transcrição erra palavras). **Enter** envia, **Esc** cancela. Num terminal de PowerShell, ou com texto já digitado na caixa da aba de destino, o texto é colado sem Enter; com um pedido de permissão aberto na aba, nada é enviado (o Enter aprovaria a opção destacada).
- **"Cais, fecha esta aba"** (ou "a aba X") sempre pede confirmação na prévia.
- **Sem "Cais"** é ditado: o texto é colado na aba em foco, **sem Enter**, para você revisar e enviar. Com um pedido de permissão aberto nessa aba, o texto não é colado (o aviso oferece **Copiar**).
- Um nome que não existe ("Cais, abre o projeto Zebra") não faz nada além de avisar; ele nunca vira o Projeto ou a aba atual. Duas abas com o mesmo título: a prévia pergunta qual.

Sem microfone, o app avisa ao segurar a tecla. A voz entende os nomes que estão na tela agora (Projetos, títulos das abas, grupos e agentes).

## 10. Atalhos

| Atalho | Ação |
|---|---|
| Ctrl+T | nova conversa no Projeto atual, com o agente padrão do Projeto (ou o último usado) |
| Ctrl+W | fechar a aba atual (fora do terminal) |
| Ctrl+K | paleta **Ir para…**: Projeto, aba, conversa ou ação |
| Ctrl+Tab / Ctrl+Shift+Tab | próximo / anterior grupo (ou aba solta) |
| Ctrl+Shift+T / W / K | o mesmo que Ctrl+T/W/K, também de dentro do terminal |
| Alt+Shift+← / → | mover a aba |
| Ctrl+Shift+F | busca em todas as conversas |
| Ctrl+Shift+E | mostra/oculta o **Bordo** (o painel à direita da aba) |
| Ctrl+Shift+U | abre o Bordo na vista **Túnel** |
| F2 | renomear a conversa ou o Tópico em foco |
| Ctrl+Z / Ctrl+Shift+Z | desfazer / refazer |
| Shift+F10 | menu de contexto da linha em foco |
| Ctrl+V / Ctrl+Shift+V / Shift+Insert | colar no terminal (texto de várias linhas ou imagem) |
| Esc | fecha diálogo, menu ou painel |
| F9 (segurar) | com a voz ligada: fala enquanto segura, solta para enviar (tecla configurável) |

Dentro do terminal, Ctrl+C, Ctrl+R, Ctrl+T, Ctrl+K e Esc ficam com o agente ou o terminal. A lista completa está no app, em **Atalhos** (rodapé da lateral).

## 11. Onde ficam os dados

Tudo fica **fora dos seus repositórios**, em `%LOCALAPPDATA%\CentroOperacoes` (para mudar, defina `CO_DATA_DIR`): o banco (`centro.db`), as cópias de segurança, os resumos do "Continuar assunto" e, se você ligou a voz, os pacotes e o modelo dela (`voz\`; apague a pasta para liberar o espaço). O nome da pasta ficou da versão anterior, por compatibilidade. Conversas contêm seus prompts — não versione nem copie essa pasta para dentro de um repositório.

O app não altera nenhum `settings.json` seu nem dos Projetos: os hooks que acompanham as conversas do Claude Code vão só nas conversas que ele abre (`claude --settings`). Por padrão eles chegam ao app por HTTP local, sem abrir processo a cada evento (`CO_HOOK_MODO=exec` ou `powershell` trocam o caminho; veja o README).

As conversas do Claude Code abertas pelo app ficam **isoladas umas das outras**: o Claude Code permite que sessões locais troquem mensagens entre si, e o app configura as dele para recusar mensagens de outras sessões. Para mudar, defina `CO_MENSAGENS_ENTRE_SESSOES` como `hold` (segura para você revisar) ou `accept` (volta ao comportamento do Claude Code). Vale para abas abertas depois de reiniciar o app.

Para começar do zero, feche o app e apague `%LOCALAPPDATA%\CentroOperacoes`.

## 12. Problemas comuns

| Sintoma | O que fazer |
|---|---|
| O agente aparece como "não encontrado" no menu | ele não está no `PATH` do app: confira `<comando> --version` num PowerShell novo e reinicie o app. Para o Claude Code em outro lugar, defina `CO_CLAUDE_BIN` com o caminho |
| A aba abre o terminal, mas o agente não aparece | rode o comando do agente à mão no próprio terminal da aba para ver o erro; num comando personalizado, confira o comando em **Comando personalizado… → Editar** |
| A aba de Codex, Cursor ou Gemini não mostra "trabalhando" | é o esperado: esses agentes são de nível básico (ver seção 2) |
| O script não roda (`execution policy`) | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| Retomar diz "No conversation found" | a conversa foi aberta noutra conta ou pasta de configuração do Claude Code; confira `CLAUDE_CONFIG_DIR` |
| A aba do Claude Code não muda de estado | veja `%LOCALAPPDATA%\CentroOperacoes\hook.log`; como teste, reinicie o app com `CO_HOOK_MODO=exec` |
| Janela em branco | abra com `-Browser` e veja o console (F12); confira se o WebView2 está instalado |
| A aba continua com o começo do prompt | o título pelo assunto leva alguns segundos (mais com a máquina carregada); veja `%LOCALAPPDATA%\CentroOperacoes\titulo.log` — cada tentativa fica registrada |
| O anexo foi para outra pasta | sem permissão para criar `C:\CentroOperacoes`, o app usa `%LOCALAPPDATA%\CentroOperacoes\anexos`; para escolher, defina `CO_ANEXOS_DIR`. O aviso do anexo tem "Mostrar na pasta" |
| Colar não faz nada | a área de transferência não tem texto nem imagem (o app avisa); se for texto de outro app que usa formato próprio, copie de novo como texto |
| Clicar no aviso do Windows não abre a aba | o protocolo `cais://` não está registrado ou aponta para outra pasta: rode `Iniciar-Cais.ps1 -Atalho` de novo. Com o Cais fechado, o clique só abre o app |
| Aba avisa "Servidor desconectado" | o app tenta reconectar sozinho; se o servidor reiniciou, ele restaura as abas (ou oferece reabrir, com "retomar onde parei" desligado) |
