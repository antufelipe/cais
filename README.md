# Cais

> Onde seus agentes de IA atracam.

![Visão geral do Cais: uma conversa nasce, trabalha com um subagente e as outras abas aguardam ou terminam](docs/img/visao-geral.gif)

Aplicativo desktop para Windows que organiza as sessões dos CLIs de IA usados no desenvolvimento. Você cadastra **Projetos** (nome + pasta) e, numa janela só:

- abre **conversas** com o agente de sua escolha (Claude Code, Codex CLI, Cursor Agent, Gemini CLI ou um comando seu), cada uma numa **aba** com um terminal real (ConPTY) já na pasta do Projeto;
- vê o **estado vivo** de cada aba (trabalhando, concluído, precisa de você) sem ficar trocando de janela;
- guarda o **histórico** de cada Projeto: lê qualquer conversa sem subir o agente, **Retoma**, **Duplica** do fim ou a partir de um turno, e organiza tudo em **Tópicos**;
- **busca** em tudo que foi conversado e guarda uma **cópia de segurança** de cada conversa, devolvida se o agente apagar o original.

> **Guia de uso:** [`USO.md`](./USO.md). Este README é a referência técnica.

## Funcionalidades

Uma página por funcionalidade, com GIF, em [`docs/`](./docs/README.md):

- [Visão geral](./docs/visao-geral.md) e [estados das abas](./docs/estados.md) (`ATIVO`, `AGUARDA`, `SUBAG`, `PRONTO`…)
- [Abas, grupos e grade](./docs/abas-e-grupos.md) · [Paleta "Ir para…"](./docs/paleta.md) · [Janela destacada](./docs/janela-destacada.md)
- [Bordo](./docs/bordo.md) (o painel da conversa) e [Conferir com o git](./docs/conferir-git.md) (só leitura, sob demanda)
- [Túnel entre abas](./docs/tunel.md): agentes de abas diferentes trocando mensagens
- [Retomar onde parei](./docs/restaurar-estado.md) · [Abertura](./docs/splash.md)
- [Comando de voz](./docs/voz.md) (local, sem LLM) · [Preferências, tema e idioma](./docs/preferencias-e-tema.md)
- [Notificações e sons](./docs/notificacoes.md) · [Protocolo `cais://`](./docs/protocolo.md)

![Bordo acompanhando uma conversa](docs/img/bordo.gif)

Os detalhes técnicos de cada uma estão em [Funcionalidades: detalhes técnicos](#funcionalidades-detalhes-técnicos), mais abaixo.

## Agentes suportados

| Agente | Comando | Nível | Vigia de processo | Mensagem inicial |
|---|---|---|---|---|
| **Claude Code** | `claude` (ou `CO_CLAUDE_BIN`) | **completo** | `claude.exe` | sim |
| Codex CLI | `codex --no-alt-screen` | básico + **turno** | `codex.exe` | sim (posicional) |
| Cursor Agent | `cursor-agent` | básico | desligado (roda sobre `node`) | sim (posicional) |
| Gemini CLI | `gemini` | básico | desligado (roda sobre `node`) | não |
| Comando personalizado | o que você cadastrar (ex.: `aider --model sonnet`) | básico | deduzido do executável, ou a lista de processos informada | não |

O botão **Nova conversa** abre o agente padrão do Projeto; sem padrão, o último agente usado; sem nenhum dos dois, o Claude Code. Agente fora do `PATH` aparece desabilitado como "não encontrado".

### Estado completo × básico

| Capacidade | Completo (Claude Code) | Básico (os demais) |
|---|---|---|
| Abrir conversa nova na pasta do Projeto, numa aba | sim | sim |
| Saber quando o agente encerrou (o terminal segue aberto) | sim | sim — marcador de fim e vigia de processos |
| Estado vivo: trabalhando / concluído / precisa de você / erro | sim, pelos hooks do Claude Code | Codex: trabalhando / concluído / precisa de você (aprovação), lidos do título e das notificações OSC 9 do TUI no terminal (`-c tui.notification*` só na linha da aba; sem erro; um `codex` digitado à mão na aba não tem as notificações e todo fim aparece como "concluído (interrompido)"). Os demais: não, a aba mostra só "aberto (estado básico)" e "encerrou" |
| ID da conversa conhecido antes de abrir | sim (`--session-id`) | não |
| Histórico, leitor de conversa, Linha do tempo | sim | não (a conversa não é registrada) |
| Retomar, Retomar aqui, Duplicar, Duplicar daqui | sim | não |
| Busca no conteúdo | sim | não |
| Título pelo assunto (também dentro do próprio agente) | sim | não |
| Cópia de segurança da conversa | sim | não |
| Reabrir a aba depois de reiniciar o app | sim | não |

Os perfis ficam em `co/clis/`: as capacidades (`caps`) de cada um decidem o que a interface oferece. Um agente básico com hooks próprios pode subir de nível depois sem mudar o resto do app.

## Glossário

| Termo | Significado |
|---|---|
| **Projeto** | nome + pasta. Tudo (conversas, Tópicos, agente padrão) pertence a um Projeto. |
| **conversa** | uma sessão de um agente de IA: o que o Claude Code chama de *session*. Tem título, origem (nova, retomada, duplicada, externa = iniciada fora do app), turnos e estado. |
| **aba** | um terminal aberto na janela: uma conversa com um agente, ou um Terminal simples. |
| **agente** | o CLI de IA que roda na aba (Claude Code, Codex CLI…). |
| **Tópico** | agrupamento de conversas de um Projeto, com cor, ordem e recolher. |
| **Duplicar** | conversa nova a partir de outra, do fim (`--fork-session`) ou cortada num turno; a original não muda. |
| **cópia de segurança** | cópia automática do arquivo da conversa, feita a cada turno; restaurada se o agente apagar o original. |
| **Linha do tempo** | os marcos da conversa, um por turno que mudou algo, com "ver até aqui" e "duplicar daqui". |

## Funcionalidades: detalhes técnicos

- **Tópicos**: conversas agrupadas por assunto dentro do Projeto, com cor, ordem, recolher, arrastar e soltar, seleção múltipla e desfazer (Ctrl+Z). Arquivar e renomear conversa.
- **Estado vivo por aba** (agente completo): `trabalhando`, `concluido`, `aguardando_permissao`, `ocioso`, `erro`, `claude_saiu` ou `encerrado`, com o texto da notificação ou o início da última resposta. "Precisa de você" vale **só** para `aguardando_permissao` e `erro` (contador no título da janela e destaque do Projeto na lateral); conversa concluída, parada ou encerrada fica neutra. A aba mostra o título real da conversa.
- **"Trabalhando" otimista** (só agente completo): ao ver Enter com texto numa aba ativa, o front marca `trabalhando`; o primeiro hook que chega confirma ou corrige, e sem nenhum hook em 15 s a aba volta ao estado anterior. Em agente básico o front nem tenta.
- **Agente encerrou dentro da aba**: o terminal continua vivo, mas o agente terminou. A faixa diz "{agente} encerrou — o terminal segue aberto" e, no Claude Code, oferece **Retomar aqui** (digita o `claude --resume <id> --settings …` no próprio terminal).
- **Leitor de conversa**: prompts e respostas por turno (turno = nº do prompt humano), com as ferramentas chamadas resumidas em uma linha (`Bash: dir`, `Edit: co/store.py`), paginado. Nunca traz saída de ferramenta, mensagens internas, *thinking* nem subagente. Lê o arquivo original e cai para a cópia de segurança se ele sumiu.
- **Linha do tempo**: cada marco traz o turno ao fim dele, para "ver até aqui" e "duplicar daqui".
- **Duplicar num turno**: grava uma conversa nova com o prefixo da original até o fim do turno pedido (UUID novo em toda linha) na pasta de projetos do Claude Code e abre `claude --resume <novo>`. A conversa nasce `duplicada`, filha da original, no mesmo Tópico, com título `↳ <original> (turno N)`. Vale também para conversa externa.
- **Projeto sem duplicata**: pasta já cadastrada (sem diferenciar maiúsculas, com barra final ou `..`) responde 409 com o Projeto existente; caminho relativo é recusado. Opção de criar uma subpasta com o nome do Projeto (vários Projetos sob a mesma pasta-mãe). Nome de Tópico é único no Projeto sem diferenciar maiúsculas nem acentos.
- **Agente padrão por Projeto** e **comandos personalizados** (nome + comando, com CRUD pela interface).
- **Busca full-text** em prompts e respostas de conversas do app e externas, com o termo destacado. Índice SQLite FTS5 (LIKE de reserva), incremental, atualizado a cada fim de turno; nunca indexa saída de ferramenta nem subagente.
- **Contexto por conversa**: branch, modelo, PR, custo estimado pelo CLI e linhas +/−, lidos do próprio arquivo da conversa (no mesmo passe incremental do título). Nada disso roda `git`.
- **Conferir com o git** (no Bordo): só quando você clica, o app roda `git` **só leitura** na pasta da aba (`status`, `diff`, `log`) e cruza com os Arquivos tocados pelo agente: o que o agente tocou e mudou, o que mudou por fora (comandos, você, outro agente), o que ele tocou e o git não vê mais (commitado, desfeito), os commits desde o início da conversa e o diff de um arquivo ao clicar. Nunca em polling nem em hook; timeout de 5 s; sem `git` ou fora de um repositório, uma mensagem diz isso.
- **Título pelo assunto**: o título da conversa diz o assunto, não o começo do primeiro prompt, e acompanha quando o assunto muda (detalhes em "Título pelo assunto", abaixo).
- **Colar no terminal**: Ctrl+V / Ctrl+Shift+V / Shift+Insert entregam o texto ao xterm com *bracketed paste* (texto de várias linhas vai para o prompt sem enviar). Sem texto e com imagem, manda `^V` para o agente anexar, como no Windows Terminal.
- **Anexos**: arquivos copiados no Explorer, uma imagem copiada (print) ou arquivos soltos na aba vão para uma pasta no disco e o **caminho entra no prompt** (o Claude Code anexa imagem por caminho como `[Image #N]`).
- **Abrir fora**: URL no navegador padrão, pasta no Explorer ou no VS Code (só pastas de Projetos cadastrados; a janela nunca navega).
- **Retomar onde parei (partida)**: com a preferência ligada (padrão), as abas da última execução voltam sozinhas, na ordem: Claude Code com `--resume` (restaurando a cópia de segurança se preciso; aba que nunca recebeu prompt volta como conversa nova; conversa com prompt cujo arquivo não foi achado tenta o `--resume` mesmo), Terminal na mesma pasta, agentes básicos abertos de novo na mesma pasta (sem ID de conversa não há retomar; o front avisa). O front pede levas de 3 (`POST /api/restauracao/proximos`, teto 6) depois de a janela aparecer; cada linha é resolvida antes de abrir (F5 ou duas chamadas não abrem duas vezes; falha vira aviso e não insiste, exceto pasta do Projeto ausente na hora, que adia a aba para a partida seguinte). A aba ativa salva entra assim que a leva dela chega (o grupo aparece na hora e a grade se completa a cada leva), a menos que o usuário já tenha trocado de aba. Grupos são adotados (mesma linha: nome, layout, ordem, canal do túnel) e as abas voltam aos mesmos painéis; os canais manuais trocam a aba antiga pela nova. A aba ativa, o Projeto e o Bordo vêm do espelho `estado_ui` no servidor (a janela nativa perde o localStorage a cada início). Grupo que estava destacado (marca preservada na saída pelo `encerrando`) é destacado de novo pelo front só com janela nativa. Fonte: `terminais_abertos` (crash também volta); só a última execução (mais as que ela não terminou de restaurar, `restauracao_pendente`). Outro Cais vivo na mesma pasta de dados (`instancia.json` com pid vivo e porta aceitando conexão) desliga a restauração automática daquela partida (fica a faixa). Desligada (vale o que estava na partida), volta a faixa de reabrir conversas do Claude Code, agrupada por grupo; decidir a faixa (reabrir ou "Agora não") descarta também os Terminais e agentes daquela execução. Aba fechada no ✕ não volta.
- **Continuar assunto**: a partir de um Tópico, gera um Markdown condensado das conversas (~60 KB, sem ferramentas) em `<dados>\contexto\` e abre uma conversa nova do Claude Code, já no Tópico, com a instrução de ler esse arquivo e retomar.
- **Voz (opcional, desligada por padrão)**: segurar uma tecla (F9, configurável) para falar; transcrição local com faster-whisper (modelo base int8, VAD e os nomes vivos de Projetos/abas no prompt), comando decidido por regras + busca aproximada (`co/voz_parser.py`), sem LLM. Navegar executa com aviso; enviar a outra aba e fechar passam por prévia (Enter/Esc); sem "Cais" é ditado colado sem Enter. As dependências (faster-whisper, sounddevice, rapidfuzz) **não** estão no `requirements.txt`: o app as instala sob demanda em `<dados>\voz\pacotes` (`pip install --target`) e baixa o modelo em `<dados>\voz\modelos\base`, com progresso e cancelamento.
- **Sessões isoladas entre si**: as conversas do Claude Code abertas pelo app recusam mensagens de outras sessões locais (`crossSessionInbound: "refuse"`); configurável por `CO_MENSAGENS_ENTRE_SESSOES`.

## Rodar

De qualquer pasta:

```powershell
.\centro-operacoes\iniciar.ps1            # janela nativa (WebView2)
.\centro-operacoes\iniciar.ps1 -Browser   # abre no navegador padrão
.\centro-operacoes\iniciar.ps1 -Port 8765 # porta fixa (padrão: uma livre)
.\centro-operacoes\iniciar.ps1 -Testes    # roda os testes e sai
```

O script cria `centro-operacoes\.venv`, instala `requirements.txt` e sobe o app. Requer Windows 10/11 com WebView2, Python 3.12+ e pelo menos um agente no `PATH` (o script avisa se não achar nenhum: `claude`, `codex`, `cursor-agent` ou `gemini`). Nenhum outro programa é necessário.

Testes, a partir de `centro-operacoes`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t .
```

Os testes não abrem PTY nem agente de verdade e só rodam no Windows (`pywinpty`).

### Atalho e protocolo `cais://`

`Iniciar-Cais.ps1 -Atalho` cria o atalho "Cais" na Área de Trabalho e registra o protocolo `cais://` em `HKCU\Software\Classes\cais` (`URL Protocol`, `DefaultIcon`, `shell\open\command` = `"<venv>\Scripts\pythonw.exe" "<app>\co\protocolo.py" --data-dir "<dados>" "%1"`; só HKCU, sem admin). Com ele, clicar no aviso do Windows leva à aba que avisou. `Iniciar-Cais.ps1 -RemoverProtocolo` apaga a chave inteira (com qualquer subchave) e sai sem abrir o app. Nenhum dos dois mexe num `cais://` cujo comando não tenha exatamente essa forma; toda cópia do Cais tem, então o último `-Atalho` (da fonte ou da instalação) fica com o protocolo.

O handler (`co/protocolo.py`) recebe texto de fora, então aceita só `cais://aba/<tid>` (tid = 12 hex, a URL inteira casada por regex; argumento a mais é recusado) e nada da URL vira caminho ou comando. Ele lê `<dados>\instancia.json` (porta, token e pid que o app grava ao subir e apaga ao sair), repassa o direito de primeiro plano ao Cais (`AllowSetForegroundWindow`) e chama `POST /api/protocolo/focar` em `127.0.0.1` com o token. Sem instância viva (sem arquivo, pid morto, conexão recusada, 401 ou 404), abre o Cais nessa pasta de dados, sem parâmetro; instância que aceitou a conexão e não respondeu não ganha um segundo Cais ao lado (o clique não faz nada). O toast só leva o `launch` quando o registro aponta para este handler e para a pasta de dados da instância que avisa.

## Onde ficam os dados

Fora do repositório, em `%LOCALAPPDATA%\CentroOperacoes` (override: `CO_DATA_DIR`). O nome do diretório ficou da versão anterior **por compatibilidade**: as cópias de segurança são gravadas com caminho absoluto no banco, e trocar a pasta exigiria uma migração.

| Arquivo | Conteúdo |
|---|---|
| `centro.db` | SQLite (tabelas na seção para desenvolvedores) |
| `sessoes\<projeto>\<session_id>.jsonl` | cópia de segurança de cada conversa, atualizada a cada turno que mudou algo |
| `contexto\<tópico>-<data>.md` | contexto condensado gerado por "Continuar assunto" |
| `hook-settings.json` | settings dos hooks injetado via `claude --settings` (regerado na partida, com a porta da execução) |
| `hook.log` | erros do hook (o hook nunca falha nem escreve lixo no stdout) |
| `titulo\`, `titulo.log` | pasta neutra onde roda o gerador de títulos e o registro de cada tentativa |
| `anexos\` | reserva da pasta de anexos (ver `CO_ANEXOS_DIR`) |
| `voz\pacotes\`, `voz\modelos\base\` | só com a voz ligada: os pacotes opcionais (`pip --target`, no fim do `sys.path`) e o modelo faster-whisper base de uma revisão fixa |

Anexos: `CO_ANEXOS_DIR` › `<unidade do sistema>\CentroOperacoes\anexos` › `<dados>\anexos` (se a anterior não puder ser criada); dentro, `<projeto>\<AAAA-MM-DD>\<HHMMSS>-<nome>`, com nome sem espaços nem acentos e nunca sobrescrevendo. O app não apaga anexos.

Conversas, cópias de segurança e arquivos de contexto contêm os seus prompts: **não versionar** nem copiar para dentro de um repositório.

## Hooks do Claude Code

O estado vivo, o título, a Linha do tempo, a cópia de segurança e a busca vêm de hooks que o app injeta **só nas conversas que ele abre**, via `claude --settings <dados>\hook-settings.json`. Nenhum `settings.json` seu ou dos Projetos é alterado. Eventos: `SessionStart`, `UserPromptSubmit`, `Stop`, `SessionEnd`, `Notification` (só `permission_prompt|agent_needs_input|elicitation_dialog`) e `StopFailure`.

`CO_HOOK_MODO` escolhe como o hook chega ao app:

| Modo | Como | Custo por evento |
|---|---|---|
| `http` (**padrão**) | `{"type": "http"}`: o Claude Code faz `POST http://127.0.0.1:<porta>/api/hook` com o token e a identificação da aba em headers. O servidor já está quente: não há processo novo. | ~5–15 ms **[estimado]** |
| `exec` | `{"type": "command", "command": <python base>, "args": [hook_entry.py, …]}`: o Python é chamado direto, sem shell e sem o redirecionador do venv. | ~123–129 ms **[medido]** |
| `powershell` | o comportamento da v1: `shell: "powershell"` + `& python hook_entry.py`. | ~420 ms **[medido]** |

- **No modo `http`, o `SessionStart` continua por `exec`**: o Claude Code (2.1.332, conferido no smoke real) não chama hook http nesse evento. Sem ele, Duplicar e `/clear` não ligariam o ID novo da conversa à aba.
- **`Notification` e `StopFailure` vão por http** (desde o lote Estados): o 2.1.332 só descarta hook http em `SessionStart` e `Setup`, e o `StopFailure` por http foi visto chegar num smoke local (API falsa devolvendo 400, sem modelo). Assim "aguardando você" e "erro" chegam na hora pelo push, sem esperar a conferência do banco. `CO_HOOK_ESTADO_EXEC=1` devolve os dois ao `exec`.
- **Ordem preservada**: nenhum hook é `async`. No modo http o evento é registrado no banco **dentro da requisição** e só então a resposta sai; o Claude Code espera a resposta, então a ordem no banco é a de chegada, e é ela que define o estado.
- **Trabalho pesado fora do caminho crítico**: no `Stop` e no `SessionEnd`, cópia de segurança, marco da Linha do tempo, título e busca vão para uma **fila FIFO com uma única thread**, na ordem dos eventos. Ao fechar, o app espera até 10 s a fila esvaziar.
- `http` sem porta conhecida (testes) cai para `exec`; valor inválido vira `http`.
- O hook nunca falha: erro vai para `hook.log` e a rota responde `{}`. Só o `UserPromptSubmit` do Claude Code devolve conteúdo (`hookSpecificOutput.sessionTitle`).

## Título pelo assunto

`co/titulo.py` + a skill `titulo-da-sessao` do `toolkit/` (fonte única das regras do formato).

- O hook `UserPromptSubmit` só deixa um pedido na fila (o primeiro prompt com conteúdo; depois, prompts com ≥ 40 caracteres e no mínimo 3 min entre reavaliações; `/comandos`, `!bash` e `#memória` não contam). Ele nunca espera o modelo.
- A thread `GeradorTitulos` atende os pedidos com `claude -p --model haiku --no-session-persistence --tools "" --setting-sources local --disable-slash-commands` numa pasta neutra (`<dados>\titulo`), com prioridade baixa e limite de 120 s. Os prompts vão entre `<prompt>…</prompt>` e o modelo é instruído a não seguir instruções de dentro deles; `MANTER` mantém o título atual.
- No prompt seguinte, o hook devolve `sessionTitle` e o Claude Code passa a usar o mesmo nome (inclusive no `/resume`).
- Na conversa, `/titulo-da-sessao` pede o título ao próprio Claude; o hook `Stop` aplica a linha `Título da sessão: …`.
- Título dado à mão no app nunca é trocado. Prioridade: manual › pelo assunto › `/rename` › título gerado pelo Claude › primeiro prompt.
- `CO_TITULO_AUTO=0` desliga o automático; `CO_TITULO_MODELO` troca o modelo.

## Desempenho

O que a V2 mudou, com a origem de cada número (**[medido]** nesta máquina ou **[estimado]**):

**Hooks**
- Hook HTTP no servidor já quente em vez de PowerShell + Python a cada evento: o custo por evento saiu de ~420 ms **[medido]** para ~5–15 ms **[estimado]**, e deixou de atrasar cada prompt. No modo `exec`, ~123–129 ms **[medido]**.
- Imports do hook preguiçosos: um `Notification` não carrega título, perfis, `subprocess` nem `traceback` (~15 ms de import contra ~52 ms na v1 **[medido]**).
- Trabalho pesado do `Stop` numa fila, fora da resposta ao agente.

**Arquivo da conversa**
- **Cópia de segurança incremental**: confere que a cópia é prefixo do original (âncoras nos primeiros e últimos 4 KB) e grava só a faixa nova. Antes, cada turno fazia SHA-256 e cópia do arquivo inteiro (0,7–1,4 s por turno em conversas de 157–283 MB **[medido]**).
- **Marcos da Linha do tempo sem hash do arquivo inteiro**: guardam tamanho e mtime; o caminho "nada mudou" custa um `stat`.
- **Metadados incrementais** (título, branch, modelo, custo): lê só as linhas novas, com reparse do zero se o arquivo encolheu ou a âncora não bate. Estado persistido na tabela `meta_transcripts`: partida fria com 20 arquivos (401 MB) caiu de 1,39 s para 0,012 s **[medido]**. `CO_META_SEM_CACHE=1` desliga a persistência.

**Terminal (servidor)**
- Leitura do PTY em blocos de 64 KB (4× menos pedaços **[medido]**), ponte thread→asyncio com uma chamada por rajada, caminho rápido sem regex no marcador de fim.
- Buffer de replay em `deque` limitado a 512 K caracteres, cortado só em ponto seguro (depois de `\n` ou num ESC que inicia sequência), para o replay ao reconectar não começar com lixo.
- WebSocket sem `permessage-deflate` no localhost.

**Terminal (front)**
- Resize com `fit` agrupado em `requestAnimationFrame` e envio ao PTY com debounce de 100 ms (só o último tamanho, nunca repetido): arrastar a janela não faz o agente redesenhar a tela a cada frame.
- Tamanho inicial medido pela célula real do xterm, para não haver um resize logo depois de abrir.
- xterm com `windowsPty: {backend: "conpty"}`, `scrollback: 5000`, `minimumContrastRatio: 4.5` e cursor piscando só na aba ativa.
- Polling encadeado com uma requisição em voo por vez; com a janela oculta, as conversas param e os terminais passam a cada 15 s; ao voltar, atualiza na hora. A lista de conversas não é redesenhada quando nada mudou.

**Fora desta rodada** (ainda não feito): renderer WebGL do xterm, controle de fluxo com ACK entre servidor e front, acúmulo das abas ocultas sem `term.write`, lançar o agente direto no PTY sem o PowerShell intermediário.

## Limitações

- **Agentes básicos** não registram conversa: sem histórico, leitor, retomar, duplicar, busca, título nem reabrir após reinício. O estado se resume a "aberto" e "encerrou".
- O **vigia de processos** fica desligado para Cursor Agent e Gemini CLI (rodam sobre `node`, sem nome de processo distinguível); o fim deles é visto só pelo marcador de fim, quando o agente volta ao terminal. Com o Claude Code instalado pelo npm (`claude.cmd` → `node.exe`), o vigia também se desliga; o `SessionEnd` e o marcador continuam valendo.
- **`claude` digitado à mão na aba** roda sem o `--settings` do app: sem hooks e sem marcador de fim. O vigia percebe quando ele roda e quando morre, só isso. Use "Retomar aqui" para voltar com hooks.
- **`Notification` e `StopFailure` pelo modo http** não foram exercitados de ponta a ponta (o smoke confirmou `UserPromptSubmit`, `Stop` e `SessionEnd`). Se algum não chegar, basta incluí-lo em `launcher.EVENTOS_SO_COMMAND`.
- **Duas instâncias do app no mesmo diretório de dados** sobrescrevem o `hook-settings.json` uma da outra (ele leva a porta da execução).
- **Duplicar num turno** copia só o arquivo principal da conversa: a pasta de subagentes e de saídas grandes da original não é copiada. O corte é no fim do turno; os títulos da original ficam de fora. Desfazer turnos mantendo o mesmo ID não existe: sempre nasce uma conversa nova.
- O leitor mostra o resumo do `/compact` como um prompt (a mesma regra de turno da busca).
- Pastas muito profundas (caminhos de 250+ caracteres) são lidas e gravadas com o prefixo `\\?\`. Se o Claude Code encurtar nomes de pasta ainda maiores, o app não reproduz o encurtamento (não verificado).
- Na primeira vez numa pasta, o próprio agente pergunta se você confia nela: responda no terminal.
- Seletor de pasta nativo só na janela; no modo `-Browser`, digite o caminho.
- **Janela destacada**: F5 nela recarrega com o mesmo grupo (o beacon de saída espera 4 s e a página recarregada se apresenta em `POST /api/janelas/<id>/presente`); fechada de verdade no modo navegador, o grupo volta para a principal depois desses 4 s. Principal recarregada no modo navegador reencontra a destacada pelo nome da janela (`cais-<id>`) no clique de focar ou destacar; outro navegador ou outra aba não a reencontram.
- **Títulos montados pelo app** ("Retomar: …", "↳ … (turno N)", "Continuação: …", "Duplicar: …") acompanham o idioma atual; o título que você digita fica como está. Títulos gravados antes desta versão ficam no idioma em que nasceram. A busca de conversas acha esses títulos pelo texto em português ("Continuação", "Duplicar"), mesmo quando a lista os mostra em inglês.
- No Duplicar do fim (`--fork-session`), o título gerado copiado da original pode vencer o rótulo `↳ <original>`.
- Custo por conversa é a estimativa do CLI, não cobrança.

## Variáveis

| Variável | Efeito |
|---|---|
| `CO_DATA_DIR` | pasta de dados (padrão `%LOCALAPPDATA%\CentroOperacoes`) |
| `CO_HOOK_MODO` | `http` (padrão), `exec` ou `powershell`: como os hooks do Claude Code chegam ao app |
| `CO_HOOK_ESTADO_EXEC` | `1` põe `Notification` e `StopFailure` de volta no `exec` mesmo no modo `http` (válvula) |
| `CO_CLAUDE_BIN` | executável do Claude Code (padrão `claude`); é um caminho, não uma linha com argumentos |
| `CO_USE_PWSH` | usa `pwsh.exe` (PowerShell 7) nas abas, se existir |
| `CLAUDE_CONFIG_DIR` | a do próprio Claude Code: se definida, as conversas ficam em `<CLAUDE_CONFIG_DIR>\projects` e o app lê e grava (Duplicar num turno) ali; os terminais herdam a variável. Padrão: `~/.claude/projects` |
| `CO_CLAUDE_PROJECTS` | **só para testes**: força onde o app procura e grava conversas. O Claude Code real não lê dali: retomar e duplicar de verdade quebram ("No conversation found") |
| `CO_ANEXOS_DIR` | pasta dos anexos do terminal (padrão `<unidade do sistema>\CentroOperacoes\anexos`) |
| `CO_TITULO_AUTO` | `0` desliga o título automático pelo assunto (a skill `/titulo-da-sessao` continua) |
| `CO_TITULO_MODELO` | modelo do título automático (padrão `haiku`) |
| `CO_TOOLKIT` | `0` não carrega o toolkit (`--plugin-dir`) nas conversas do Claude Code |
| `CO_MENSAGENS_ENTRE_SESSOES` | `refuse` (padrão), `hold` ou `accept`: o que as conversas do app fazem com mensagens de outras sessões locais do Claude Code (`crossSessionInbound`) |
| `CO_META_SEM_CACHE` | `1` desliga o cache persistente dos metadados das conversas (tabela `meta_transcripts`) |
| `CO_BUSCA_SEM_FTS` | força a busca por LIKE mesmo com FTS5 (testes; num banco novo) |

Postas pelo próprio app no ambiente de cada aba (não definir à mão): ver a tabela na seção para desenvolvedores.

## O que saiu na V2

A versão anterior trazia um quadro de PRs de um processo interno (lido pelo `gh`), a exportação desse quadro em PDF (Edge headless) e o status de git do Projeto (branch, arquivos sujos, ahead/behind). Os três saíram da V2, junto com as rotas, os módulos, as variáveis e as dependências deles (`gh`, Edge e `pyyaml` não são mais necessários). O que o app mostra de git sozinho é só o que o próprio arquivo da conversa registra (branch, PR, linhas +/−). Desde o lote Git, o `git` volta como dependência **opcional**: o Bordo roda `git` só leitura quando você pede ("Conferir com o git"); sem ele, só essa seção avisa. Tabelas e colunas legadas da v1 continuam no schema, sem uso, para não exigir migração destrutiva.

## Para desenvolvedores

### Nomes internos

A interface fala em Projeto, Tópico e conversa; o código e a API mantêm os nomes da v1:

| Interface | Código / API / banco |
|---|---|
| Projeto | `hub`, `hub_id`, `/api/hubs`, tabela `hubs` |
| Tópico | `grupo`, `grupo_id`, `/api/grupos`, tabela `grupos` |
| conversa | `sessao`, `session_id`, `/api/sessoes`, tabela `sessoes` |
| Duplicar | `fork`, `bifurcar`, `/bifurcar-em`, `origem: "fork"` |
| cópia de segurança | `espelho`, `espelho_path` |
| Linha do tempo | `checkpoints` |
| agente | `cli`, perfil em `co/clis/`, `cli_nome`, `caps` |
| aba | `terminal`, `tid` |

O nome visível do produto fica num lugar só: `config.NOME_PRODUTO` / `config.TAGLINE` (o front repete o nome no `index.html` e no título da janela).

### Como funciona

```
janela (pywebview) ── HTTP/WS 127.0.0.1 + token ──> FastAPI (co/server.py)
                                                     │
                     ConPTY (pywinpty) <─────────────┘  co/pty_bridge.py
                        │  env CO_TID, CO_HUB_ID, CO_ORIGEM, CO_CLI, CO_HOOK_TOKEN…
     powershell.exe -NoExit -EncodedCommand "function global:__co_fim {…}; & <linha do perfil>; __co_fim"
                        │
          (só Claude Code) hooks ── http ──> POST /api/hook ──> co/hook.processar ──> centro.db
                        │                                        └─ fila FIFO ──> hook.pos_processar (cópia, marco, título, busca)
                        └──── exec ──> hook_entry.py ──> co/hook.py (SessionStart no modo http; todos no exec/powershell)
```

- **ID conhecido antes**: conversa nova do Claude Code recebe `--session-id` gerado pelo app, então a aba sabe o ID antes do primeiro hook. No Duplicar o ID novo chega pelo `SessionStart` (`source: fork`) e é ligado à original. Agente básico sai com `session_id=None` e não registra conversa.
- **A aba segue a conversa**: cada aba tem um `tid` que vai no ambiente (`CO_TID`) e em cada evento do hook. A conversa da aba é a do último `SessionStart` com aquele `tid`, o que resolve Duplicar e `/clear` sem heurística.
- **Estado da aba** (`co/estado.py`, `calcular(..., hooks=caps.hooks)`): `UserPromptSubmit` → trabalhando; `Stop` → concluido; `Notification` permission_prompt/elicitation_dialog/agent_needs_input → aguardando_permissao; `StopFailure` → erro; `SessionEnd` → claude_saiu; terminal da aba morto → encerrado. `SessionStart` de `compact`, `SessionEnd` de `clear`/`resume` e `Notification idle_prompt` são ignorados (este nem é assinado). Depois de aprovar uma permissão nada dispara até o `Stop`: se o arquivo da conversa mudou mais de 3 s depois do pedido, a aba volta a trabalhando. Com `hooks="basico"` só contam `SessionStart`/`SessionEnd`, o marcador e o vigia.
- **Agente encerrou** — três sinais, do mais forte ao mais fraco: (1) `SessionEnd` com o `CO_TID` da aba; (2) o **marcador de fim**: a linha da aba define `__co_fim`, que depois do agente imprime um OSC invisível `ESC ] 633;co-claude-fim;<exit code> BEL`, reconhecido pela thread leitora do PTY (vale para qualquer agente); (3) o **vigia de processos**: a cada 3 s, só com abas cujo perfil tem nomes de processo, um snapshot Toolhelp32 (~10 ms **[medido]**) procura o executável do agente descendente do terminal da aba. O vigia nunca declara saída de um processo que não viu e reconhece um agente novo digitado à mão.
- **Normalização de eventos**: eventos de outros CLIs são traduzidos para os nomes do Claude Code (`PermissionRequest` → `Notification permission_prompt`) e espelho, checkpoint, busca e título remoto só rodam se o perfil permitir (`hook.permissoes`).
- **Busca incremental**: por conversa guarda (caminho, mtime, tamanho, byte indexado); arquivo que cresceu continua de onde parou, arquivo que encolheu ou trocou de caminho (original → cópia) é reindexado; linha ainda sem `\n` não é consumida. A rota indexa por no máximo 1,5 s por chamada e devolve `pendentes`.
- **Toolkit** (`toolkit/`, plugin do Claude Code carregado com `--plugin-dir` só nas conversas do Claude Code): leva a skill `titulo-da-sessao`. `claude plugin validate centro-operacoes/toolkit` confere o manifesto.
- **Mensagem inicial** (Continuar assunto, sempre com o Claude Code): vai como argumento posicional. O PowerShell 5.1 não escapa aspas duplas ao chamar executável nativo, então o prompt é uma linha sem `"`, sem `-` no início e sem `\` no fim; o texto variável fica no arquivo.
- **Fechar a aba** manda Ctrl+C duas vezes para o agente (dispara o `SessionEnd` do Claude Code) e só depois encerra o processo. Só o ✕ conta como "fechada pelo usuário"; fechar o app ou uma queda deixam a aba na oferta de reabrir (só conversas do Claude Code: `cli = 'claude'`).
- **Variáveis de sessão do Claude Code** (`CLAUDECODE`, `CLAUDE_CODE_SESSION_ID`…) são removidas do ambiente de todas as abas; senão, abrir o app de dentro de um terminal do Claude Code faria o agente filho sair na hora.
- **Segurança**: servidor só em `127.0.0.1`; toda chamada (inclusive `/api/hook`) exige o token gerado na partida (`X-CO-Token` ou `?token=`) e o WebSocket confere também o `Origin`. `abrir-externo` aceita só `http(s)`, pastas de Projetos cadastrados e os anexos gravados nesta execução (como `arquivo`, só PDF, imagem e documento comuns), e recusa no VS Code caminhos com metacaracteres do `cmd.exe`.

### API

Toda rota HTTP exige o token gerado na partida, no header `X-CO-Token` ou em `?token=`. O WebSocket recebe o token por `?token=` (o navegador não manda header próprio no WebSocket) e confere o `Origin`.

| Rota | Uso |
|---|---|
| `GET /api/saude` | `{ok, inicio, versao, produto: "Cais"}` (aviso de desconexão) |
| `POST /api/protocolo/focar` | `{tid}` (12 hex; fora disso 400): clique no aviso do Windows via `cais://aba/<tid>`. Foca a janela que hospeda a aba (a destacada, solta ou pelo grupo; senão a principal, restaurando se minimizada) e publica no push `{tipo: "ativar_aba", tid, janela}`; só a janela indicada ativa a aba (`janela` ausente = a principal). Aba inexistente: `{ok: false, motivo: "aba_nao_encontrada"}` e só a principal vem para a frente |
| `POST /api/hook` | evento do hook do agente (JSON no corpo; aba/Projeto/CLI nos headers `X-CO-Tid`, `X-CO-Hub`, `X-CO-Origem`, `X-CO-Alvo`, `X-CO-Cli`; header vazio ou `$VAR` literal = ausente). Responde `sessionTitle` só para o Claude Code; senão `{}` |
| `GET /api/clis` | `[{id, nome, comando, disponivel, personalizado, modos, caps}]`; `caps` = `{id_controlavel, retomar, bifurcar, hooks: "completo"\|"basico", ler_conversa, bifurcar_em_turno, busca, titulo_remoto}` |
| `GET/POST /api/clis/personalizados`, `PUT/DELETE /api/clis/personalizados/{id}` | comandos personalizados (`{nome, comando, processos}`); as respostas trazem `perfil_id` = `personalizado-<id>`. Inválido → 400, inexistente → 404 |
| `GET/POST /api/hubs`, `PUT/DELETE /api/hubs/{id}` | Projetos: `{nome, pasta, subpasta?, cli_padrao?}`; `cli_padrao` validado contra os perfis (`""`/`null` limpa) |
| `POST /api/escolher-pasta`, `POST /api/abrir-externo` | seletor nativo; abrir URL/pasta/VS Code/anexo (`tipo`: `url`, `pasta`, `vscode`, `arquivo`, `pasta_do_arquivo`) |
| `GET /api/hubs/{id}/sessoes` | conversas do Projeto (do app e externas), cada uma com `cli` |
| `PUT /api/sessoes/{id}`, `POST /api/sessoes/mover`, `POST /api/sessoes/arquivar` | renomear, mover de Tópico, arquivar (em lote) |
| `GET /api/sessoes/{id}/conversa` | leitor (`desde_turno`, `limite`, `ate_turno`) |
| `GET /api/sessoes/{id}/checkpoints` | Linha do tempo (`turno_conversa` em cada marco) |
| `POST /api/sessoes/{id}/bifurcar-em` | Duplicar num turno |
| `GET /api/busca` | busca full-text |
| `GET/POST /api/hubs/{id}/grupos`, `PUT /api/hubs/{id}/grupos/ordem`, `PUT/DELETE /api/grupos/{id}`, `POST /api/grupos/{id}/continuar` | Tópicos e Continuar assunto |
| `GET /api/terminais` | abas abertas, cada uma com `cli`, `cli_nome`, `caps`, estado, `claude_ativo` e `saida: {motivo, em, codigo}` |
| `POST /api/hubs/{id}/terminais` | abrir aba: `{modo: novo\|resume\|fork\|shell, session_id?, cols, rows, grupo_id?, cli?, comando?}`. Sem `cli`, conversa nova usa o `cli_padrao` do Projeto (removido → claude); `cli` desconhecido → 400 "Agente desconhecido: X" |
| `POST /api/terminais/{tid}/retomar-aqui` | exige `caps.retomar` |
| `POST /api/terminais/{tid}/estado` | "trabalhando" otimista; em agente básico responde 200 sem marcar |
| `PUT /api/terminais/ordem`, `GET /api/terminais/anteriores`, `POST /api/terminais/reabrir`, `POST /api/terminais/anteriores/descartar` | ordem das abas e oferta de reabrir |
| `GET /api/restauracao`, `POST /api/restauracao/proximos` | restauração na partida: plano (abas por tipo, grupos com a marca de destacado, estado da interface) e a próxima leva |
| `GET/PUT /api/preferencias/retomar`, `GET/PUT /api/preferencias/estado-ui` | "Ao abrir, retomar onde parei" e o espelho do estado da janela principal (Projeto, Bordo, aba ativa) |
| `POST /api/terminais/{tid}/anexos/area-de-transferencia`, `POST /api/terminais/{tid}/anexos?nome=` | anexos (bytes no corpo) |
| `GET /api/area-de-transferencia` | `{texto, tem_imagem, tem_arquivos}`, só leitura |
| `GET /api/terminais/{tid}/git` | "Conferir com o git": `status --porcelain -z`, `diff-index --numstat HEAD` e `log --since` (início da conversa) na pasta da aba, cruzados com os Arquivos tocados (`mudados[].tocado`, `tocados_limpos`, `commits`). Pasta sem git, git ausente ou lento: 200 com `ok: false` e `motivo` (`nao_repo`, `sem_git`, `sem_pasta`, `tempo`, `falha`) |
| `GET /api/terminais/{tid}/git/diff?caminho=` | diff de um arquivo (relativo à raiz do repositório) contra o HEAD; arquivo novo = conteúdo inteiro; corta em 256 KB (`cortado`). Caminho absoluto, com `..`, em `.git`, começando por `-` ou `:` → 400 |
| `GET /api/terminais/{tid}/git/diff?arquivo=` | o mesmo diff pelo caminho **absoluto** de um dos Arquivos do Bordo: só arquivo que o agente desta aba editou (senão 403); fora do repositório da aba → `ok: false, motivo: fora_do_repo`; UNC → 400 |
| `POST /api/anexos/{id}/abrir` | abre um anexo **registrado** com o app padrão (`os.startfile`); o caminho vem da tabela, nunca do cliente. Executável/script/atalho → 403; tipo fora da lista "direto" (html, svg, zip...) sem `{confirmado: true}` → 409 |
| `DELETE /api/terminais/{tid}` | fechar aba |
| `GET /api/voz`, `PUT /api/preferencias/voz` | voz: `{ligada, tecla, teclas, fase: desligada\|instalando\|baixando\|carregando\|pronta\|erro, progresso, erro: {chave, detalhe, mensagem}, ouvindo, instalada: {pacotes, modelo}, tamanhos_mb}`; o PUT (`{ligada?, tecla?}`) liga (prepara numa thread) ou desliga (solta modelo e microfone) |
| `POST /api/voz/ligar`, `POST /api/voz/cancelar` | preparar se a preferência estiver ligada (o front chama na partida); cancelar instalação/download (desliga a preferência) |
| `POST /api/voz/ouvir`, `POST /api/voz/parar`, `POST /api/voz/cancelar-escuta` | tecla apertada (abre o microfone; 409 sem microfone ou fora de "pronta"); tecla solta com os nomes vivos no corpo (`{projetos, abas, grupos, agentes, aba_ativa}`) → `{texto, duracao_s, latencia_s, comando: {intencao, alvo, alvo_id, alvos, texto, precisa_confirmar, nao_reconhecido, agente_id}}`; janela perdeu o foco |
| `POST /api/voz/interpretar` | só o parser sobre um texto (diagnóstico; não exige a voz ligada) |
| `POST /api/voz/enviar` | `{tid, texto, enter}`: cola o texto falado (uma linha, sem controles); `enter` com Enter atrasado como o túnel, nunca em aba de shell |
| `WS /ws/terminais/{tid}` | entrada (`{"t":"i"}`), resize (`{"t":"r", c, r}`) e saída do terminal |

Rotas da v1 removidas: as do quadro de PRs, a de exportar PDF e `GET /api/hubs/{id}/git` (o status de git do Projeto, que rodava sozinho; o "Conferir com o git" do Bordo é outra coisa: por aba, só leitura e só quando você pede).

**Git só leitura (`co/git_leitura.py`).** Cada comando é uma lista de argumentos (nunca shell) com `--no-pager --no-optional-locks --literal-pathspecs -c core.fsmonitor=false`; os diffs usam `--no-ext-diff --no-textconv` e o plumbing `diff-index`, porque o `git diff` de porcelana regrava o `.git/index` mesmo com `--no-optional-locks`. Variáveis que redirecionariam o git (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE`, `GIT_EXTERNAL_DIFF`…) saem do ambiente; `GIT_TERMINAL_PROMPT=0`. A pasta vem do lançamento da aba (nunca do front); o caminho do diff passa por `caminho_seguro` (relativo, dentro da raiz, fora de `.git`) e vai depois de `--`. Saída limitada (2 MB, 500 entradas; 256 KB por diff) e timeout de 5 s por comando. Filtros `clean`/`smudge` definidos na config do próprio repositório continuam valendo, como em qualquer `git status`.

### Ambiente de cada aba

| Variável | Para quê |
|---|---|
| `CO_TID` | id da aba; vai em cada evento do hook |
| `CO_HUB_ID` | id do Projeto |
| `CO_ORIGEM`, `CO_SESSAO_ALVO` | origem da abertura e conversa-alvo (retomar/duplicar) |
| `CO_CLI` | id do perfil do agente |
| `CO_HOOK_TOKEN` | token do hook http (header `X-CO-Token`) |
| `CO_HOOK_PORTA` | porta do servidor (informativa) |

`CO_DESTINO_PNG` é interna do salvamento de imagem da área de transferência.

### Banco (`centro.db`)

| Tabela | Conteúdo |
|---|---|
| `hubs` | Projetos: nome, pasta, último acesso, `cli_padrao` |
| `grupos` | Tópicos: nome, cor, ordem, recolhido |
| `sessoes` | conversas do app e externas já editadas: título (`titulo_manual`), origem, original do Duplicar, arquivo da conversa e cópia de segurança, Tópico, arquivada, `cli` |
| `eventos` | log do hook (tipo, payload resumido, `tid` da aba) |
| `checkpoints` | marcos da Linha do tempo (linhas, bytes, `size:<n>;mtime_ns:<ns>` na coluna `sha256`) |
| `terminais_abertos` | abas por execução (tid, Projeto, modo, conversa, ordem, `cli`, `pasta` de abertura, grupo/painel, fechada pelo usuário) — base da restauração e do reabrir; linhas com mais de 30 dias são apagadas na partida |
| `titulo_pedidos` | fila do gerador de títulos |
| `clis_personalizados` | comandos personalizados: nome, comando, processos |
| `preferencias` | chave/valor |
| `meta_transcripts` | estado do parse incremental dos metadados (com `versao`) |
| `busca_arquivos`, `busca_fts` / `busca_txt` | índice da busca (FTS5, ou tabela comum no LIKE) |

Colunas e tabelas novas entram por migração idempotente (`ALTER TABLE … ADD COLUMN` / `CREATE … IF NOT EXISTS`); linhas antigas recebem `cli = 'claude'`.

### Módulos

| Módulo | Papel |
|---|---|
| `app.py` | janela pywebview, escolha da porta, uvicorn (sem deflate), espera da fila do pós-hook no fechamento |
| `co/server.py` | API, WebSocket, rota do hook e fila `FilaPosHook` |
| `co/clis/` | perfis de agente: `base.py` (`PerfilCLI`, `Capacidades`), `claude.py`, `generico.py`, registro em `__init__.py` |
| `co/launcher.py` | linha do PowerShell da aba, marcador de fim, ambiente, `hook-settings.json` (modos http/exec/powershell) |
| `co/pty_bridge.py` | terminais ConPTY, buffer de replay, marcador de fim e vigia de processos |
| `co/processos.py` | árvore de processos do Windows (ctypes/Toolhelp32) |
| `co/hook.py` + `hook_entry.py` | hook: `processar`, `pos_processar`, normalização de eventos, permissões por perfil |
| `co/estado.py` | evento do hook → estado da aba |
| `co/store.py` | SQLite e migrações |
| `co/sessions.py` | arquivos de conversa: metadados incrementais, cópia de segurança incremental, externas, leitor, corte do Duplicar num turno |
| `co/busca.py` | índice e consulta da busca |
| `co/titulo.py` | título pelo assunto (decisão, pedidos, modelo leve, `GeradorTitulos`) |
| `co/contexto.py` | Markdown do Continuar assunto |
| `co/anexos.py`, `co/area_transferencia.py` | anexos e leitura da área de transferência |
| `co/repo.py` | abrir URL, pasta, VS Code e anexos |
| `co/config.py` | nome do produto, diretório de dados, caminhos |
| `co/avisos.py` | avisos nativos (flash, toast WinRT com `launch="cais://aba/<tid>"`, lembrete de N1) |
| `co/protocolo.py` | protocolo `cais://`: `instancia.json`, handler (validação da URL, foco na instância viva) e registro em HKCU |
| `co/voz.py` | voz: instalação sob demanda (`pip --target`), download do modelo, captura (sounddevice) e transcrição (faster-whisper), tudo importado só com a voz ligada |
| `co/voz_parser.py` | comando de voz: prefixo "Cais", verbos e busca aproximada (rapidfuzz, ou difflib sem ele) contra os nomes vivos; sem LLM |
| `toolkit/` | plugin do Claude Code do app (skill `titulo-da-sessao`) |

## Licença

O Cais é distribuído sob a **[PolyForm Noncommercial License 1.0.0](./LICENSE)**. Em linguagem simples:

- **Pode:** usar, estudar, alterar e compartilhar o Cais (inclusive versões alteradas) para **fins não comerciais**: uso pessoal, estudo, pesquisa, projetos de hobby e uso por organizações sem fins lucrativos, instituições de ensino e órgãos públicos.
- **Não pode sem autorização:** usar comercialmente ou vender o Cais, ou uma versão alterada dele. Para isso, fale com o autor ([antufelipe](https://github.com/antufelipe)).
- **Ao compartilhar:** quem receber uma cópia, inteira ou em parte, precisa receber também os termos da licença (ou o link para eles) e a linha `Required Notice: Copyright (c) 2026 antufelipe (https://github.com/antufelipe/cais)`.
- **Não é open source no sentido da OSI:** a licença restringe o uso comercial, então o Cais é "código disponível", não software livre nem open source pela definição da Open Source Initiative.
- O software vem **como está, sem garantia**.

Este resumo só ajuda a entender; o que vale é o texto integral, em inglês, do arquivo [`LICENSE`](./LICENSE). Componentes de terceiros incluídos no repositório continuam sob as próprias licenças, por exemplo o xterm.js em `static/vendor/` ([`LICENSE-xterm.txt`](./static/vendor/LICENSE-xterm.txt), MIT).
