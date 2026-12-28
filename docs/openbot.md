# OpenBot team

The **OpenBot team** room shows the agents of [OpenBot](https://openbot.run) (the desktop app) inside Cais: one card per agent with its little bot face, the live state, pending requests, and a chat with each one. Open it with **Ctrl+Shift+O**, the palette ("OpenBot: abrir equipe"), the bot button in the rail footer or Preferences › OpenBot. Esc, × or the same shortcut close it.

## What it uses on the OpenBot side

Only OpenBot's **local scripts API** (checked against OpenBot 0.81.2). No endpoint is made up and nothing in OpenBot's configuration is written.

- HTTP on `http://127.0.0.1:<random port>` with `Authorization: Bearer <token>`. It is on only while at least one agent has **Permissions › Local scripts** turned on.
- Port and token change on every OpenBot start. OpenBot writes them to `%APPDATA%\OpenBot\automation\{url,token}` (or `OPENBOT_AUTOMATION_DIR`).
- Routes used: `GET /v1/agents`, `POST /v1/agents/:id/messages`, `GET …/deliveries/:id`, `GET …/pending`, `POST …/prompts/:rid/answer`, `POST …/approvals/:rid/respond`, `POST …/context/clear`.
- No streaming: Cais polls deliveries and pending requests. Reads don't count against OpenBot's hourly limit (30 messages per agent per hour by default); messages do.
- OpenBot (openbot.run) does **not** speak AG-UI. The AG-UI "OpenBot" is a different product with the same name.

## Setting it up

1. In OpenBot, open an agent › Permissions and turn on **Local scripts**.
2. In Cais, open the room and click **Configurar conexão** (or Preferences › OpenBot › Conexão…).
3. Pick the source of port and token:
   - **Detectar automaticamente** (recommended): Cais reads the `url` and `token` files on every call and again after a 401, the same way OpenBot's own CLI does. The token is never stored by Cais.
   - **Informar porta e token**: typed by you and saved in the Cais preferences (plain text in the local database, like the other preferences). It goes stale every time OpenBot restarts; the room then says "O token mudou".
4. **Testar conexão**, then **Salvar**.

The integration is **off by default**: until it is turned on, no polling thread runs and nothing under `%APPDATA%\OpenBot` is read.

## The room

- **Team grid.** One card per agent, ranked like the Partidas board: waiting for you, error, answered, working, idle. Each card has the 96px bot on a small stage, name, routines, the state code cell (`AGUARDA`, `ERRO`, `PRONTO`, `ATIVO`, `LIVRE`), a state line ("trabalhando há 0:42", "na fila (2º)", "precisa de você: aprovar comando"), the start of the last answer and a pending badge. Amber appears only in `AGUARDA`/`ERRO` and in the pending badge.
- **Bot view.** A compact team list (from 900px), the bot at 120px in the header, the chat with the 28px bot next to each answer, a dashed "ghost" answer with the working bot while a delivery runs, and request cards with the bot's face (40px): approve or decline a command (A/R keys when the card has focus), answer a question (single choice up to 5 options, check boxes for multiple choice or more than 5 options, sent with the id `choice`; a text box when there are no options). Secret questions and browser takeovers must be answered in OpenBot.
- **Composer.** Enter sends, Shift+Enter breaks the line. The limit is counted in UTF-8 bytes (30,000 for the JSON body, under OpenBot's 32 KiB). No attachments: the API doesn't take them. A failed send can be retried with the same `clientMessageId` (OpenBot deduplicates for 24 h).
- **New conversation** clears the agent's context in OpenBot (`context/clear`), after a confirmation.
- **Outside the room.** A new pending request publishes `{tipo: "openbot"}` on the main push: the rail button shows the count and, if "Avisar quando um bot precisar de mim" is on, a "{bot} precisa de você" toast with "Abrir".

### History

The API has no conversation history, so Cais keeps its own: `<data>/openbot/<sha1(agentId)[:16]>.jsonl`, up to 500 items per agent. Only what went through Cais shows up; the room says so at the top of each chat. "Working" covers deliveries sent from Cais; pending requests cover any source.

## Bots inside the tabs

With the integration on, a bot working on a tab is visible where the tab is, in both directions:

| Direction | What happens | Where it shows |
|---|---|---|
| **Bot → Cais** | the bot reads, checks evidence, writes, queues a message or answers a request through its [Cais tools](#cais-tools-for-openbot-agents-ferramental-do-cais) | face and phrase ("Hal is reading the conversation") on the tab card, in Bordo › OpenBot, in Departures and in the Tower; the entry stays in "What bots did here" |
| **Cais → bot** | you call a bot from Bordo › OpenBot, or the tab's agent sends it a message through the tunnel | "Hal is thinking" while the turn runs, then the answer in the same place, with **Put in message**, **Conversation** and **Remove** |

- A call carries the tab's context (title, Project, state, last prompt and answer) and the tab id, so a bot with the kit reads the rest by itself.
- What shows is what happened: activity comes from calls the server received and from deliveries OpenBot confirmed. A bot that doesn't use the tools shows nothing.
- `co/bots.py` keeps this in memory; the audit trail is in the member's activity log.

## The bot faces

The API doesn't return avatars. OpenBot draws an agent's default face from its id: a soft plush silhouette, two pill eyes and a color, picked with a stable FNV-1a hash of `"<id>:shape"`, `"<id>:expression"` and `"<id>:color"`. `static/openbot-avatar.js` reimplements that idea from scratch (own SVG drawing, no OpenBot code): same seed, same families of 10 silhouettes (the drop is swapped like OpenBot does), 16 expressions and 8 colors. Agents whose face, color or picture was customized in OpenBot may look different in Cais; the connection dialog says so.

Mood follows the state: working = attentive with two rings, waiting for you = curious, error = sad, answered = happy, OpenBot closed = sleepy. Only the working bot moves (breathing, blink, rings opening); under `prefers-reduced-motion` nothing moves and the rings stay drawn.

## AG-UI inside Cais

`co/openbot.py` translates the polling into [AG-UI 1.0](https://docs.ag-ui.com/spec/1.0) events (`co/agui.py`), sent to the front end on `/ws/openbot` as `{t: "agui", agente, ev}`:

| OpenBot | AG-UI events |
|---|---|
| delivery created | `RUN_STARTED{threadId: "openbot:<id>", runId: <deliveryId>, protocolVersion: "1.0"}` + `CUSTOM{name: "openbot.delivery"}` |
| `running` | `STEP_STARTED{stepName: "turn"}` |
| `completed` | `STEP_FINISHED` → `TEXT_MESSAGE_START/CONTENT/END` → `RUN_FINISHED` |
| `failed` | `STEP_FINISHED` → `RUN_ERROR{code: "openbot.failed"}` |
| `interrupted` / `cancelled` | `RUN_FINISHED{outcome: {type: "cancelled"}}` |
| new / resolved pending request | `ACTIVITY_SNAPSHOT{activityType: "openbot.approval" \| "openbot.prompt" \| "openbot.browser"}` |

Pending requests are activities, not interrupts, because OpenBot's turn stays open while it waits. The front end reducer also handles `RUN_FINISHED{outcome: {type: "interrupt"}}`, so a real AG-UI agent would land on the same cards. `co/agui.py` also has an HTTP+SSE client (`rodar_http`, `ler_sse`) for real AG-UI agents; it is tested but has no screen yet.

## Security

- Cais only calls `http://127.0.0.1:<port>`; a `url` file pointing anywhere else is refused. No system proxy, never an `Origin` header.
- The token never reaches the front end, the log, WebSocket frames or error messages. `GET /api/preferencias/openbot` returns `tem_token`, never the token.
- The `/api/openbot/*` routes are behind the usual `X-CO-Token`; `/ws/openbot` checks token and Origin like the other WebSockets.
- Everything that comes from a bot (names, answers, questions, commands) is untrusted and rendered as text (`renderMarkdown` builds DOM nodes, no `innerHTML`).
- Approving a command, answering and clearing context always take an explicit click.

## API (Cais)

| Route | |
|---|---|
| `GET/PUT /api/preferencias/openbot` | `{ligado, origem: auto\|manual, porta, tem_token, avisar}`; PUT also takes `token` and `apagar_token` |
| `GET /api/openbot/estado` | `{configurado, ligado, origem, conectado, motivo?, endereco?, agentes_n, pendencias}` |
| `POST /api/openbot/testar` | one `GET /v1/agents` with the given (or saved) settings |
| `GET /api/openbot/agentes` | the team with state, pending count, last answer, queue |
| `GET /api/openbot/agentes/{id}/conversa` | local history + open requests + running deliveries |
| `POST /api/openbot/agentes/{id}/mensagens` | `{texto, repetir?}` → 202 |
| `POST /api/openbot/agentes/{id}/aprovacoes/{rid}` | `{decisao: aceitar\|recusar}` |
| `POST /api/openbot/agentes/{id}/perguntas/{rid}` | `{respostas: {<questionId>: [str]}}` |
| `POST /api/openbot/agentes/{id}/nova-conversa` | `context/clear` |
| `WS /ws/openbot` | server: `inicio`, `equipe`, `estado`, `agui`; client: `{t: "foco", agente}` |

OpenBot errors map to Cais statuses with pt-BR/en messages: closed 503, token 502, local scripts off for the agent 403, owner-only request 403, gone agent 404, expired request or busy agent 409, hourly limit 429.

## Limits

- Live state is partial: Cais sees only deliveries it sent, and there is no token streaming (the answer arrives whole).
- The agent's model has no read route in the API, so it isn't shown.
- Approvals only appear if the agent asks first (OpenBot's default is full access).
- Routines are listed (count) but can't be run from Cais yet.
- Manual mode stores the token in plain text in the local database.

## Cais tools for OpenBot agents (Ferramental do Cais)

Any OpenBot agent can become an **external member** of Cais and work inside it through its own MCP server and a skill, the way a Cais tab does. Nothing is tied to one agent: level, projects, permission switch and skill are per agent id.

### Pieces

| Piece | Where |
|---|---|
| External members, tokens, levels, activity log | `co/membros.py`; tables `membros_externos` and `membros_atividade` (created with `CREATE TABLE IF NOT EXISTS`, safe on old databases) |
| Member routes, tunnel bridge, welcome kit hooks | `co/ferramental.py` |
| MCP server for the agent (stdio, standard library only) | `co/cais_mcp.py` |
| Skill `cais` (pt-BR, for the agent) | `co/recursos/skill-cais/SKILL.md` |
| Panel and card buttons | `static/ferramental.js`, `static/openbot.js`, `static/openbot.css` |

### Levels

Each level includes the previous ones. All checks run on the server: the agent can read its own `membro.json` and call HTTP directly, so nothing is enforced in `cais_mcp.py`.

| Level | MCP tools |
|---|---|
| **Leitura** (default) | `estrutura()`, `torre()`, `novidades()`, `aba(tid)`, `ler(tid, n)`, `evidencias(tid)`, `tarefas(tid)`, `bordo(tid \| projeto)`, `buscar(texto)`, `ler_conversa(id)`, `aguardar_mudanca(tid?, timeout_s)` |
| **Conversa** | `pares()`, `enviar(para, texto)`, `mensagens()`, `aguardar()`, `assunto(…, tid?)` (a card of its own in the Tower, with a question for you; with `tid` it links to that tab), `avisar_me(eventos)` and `parar_avisos()` (Cais messages the bot when a tab finishes or needs you) |
| **Controle** | `registrar_prova(tid, comando, resultado, log)`, `escrever(tid, texto, fila?, revisao?, validade_min?, chave?)`, `cancelar(id)`, `abrir_aba(projeto, cli, pasta?, tarefa?)`, `interromper(tid)`; `responder_pedido(tid, pedido, opcao)` only with the separate switch |

Guards that always apply:
- **Projects.** A list per member: by default every project for reading, none for control. A tab outside the reading list doesn't exist for the member (404).
- **Hourly limit.** 120 actions that change something per member per hour (`membros.LIMITE_HORA`), on top of the tunnel limits (per minute, per peer, hop counter) and the channel pause.
- **Marker.** Everything the bot writes into a tab or sends through the tunnel starts with `[OpenBot · <Nome>]`.
- **Dialogs.** `escrever` and `interromper` refuse when the tab is working, waits for a permission, shows a TUI menu, has text typed by the user, or the user typed in the last 4 s. The server has no xterm buffer, so menus and the **folder trust dialog** are read from the ANSI-stripped PTY tail (`dialogo_na_tela`), and an old dialog still in the tail also blocks. Nothing ever answers the trust dialog.
- **`registrar_prova`.** Records in Bordo a test the bot ran elsewhere, with the bot's name and "not checked by Cais". It never counts as the agent's own test: the "edited without a test" warning stays.
- **`responder_pedido`.** Off by default, Controle and an allowed project only, and only through requests Cais is holding (`pendentes.decidir`, Chat mode open). It never sends keystrokes.
- **`abrir_aba`.** Only `modo=novo` with a built-in agent (`claude`, `codex`, `cursor-agent`, `gemini`); never a custom command or shell; `pasta` is a workspace alias.

### Tokens

- A member token (`cais_m_…`) is stored only as a SHA-256 hash; it survives restarts and dies on revoke. It is accepted only on `/api/membro/*`, in the `X-Cais-Membro` header (or `Authorization: Bearer`), never in `?token=`.
- The main token (`X-CO-Token`) gets 401 on `/api/membro/*`, and a member token gets 401 everywhere else, including the management routes.
- Tokens never go to logs, WebSocket frames or error messages. The panel shows one only right after "Gerar novo token".

### Where the bot shows up

While a bot uses a tab, its face and what it is doing appear on the tab card, in the tab list, in the Tower and in the Bordo, and its team card says which tab it is in. For 30 minutes afterwards the face stays, dimmed, with how long ago it was there. A bot working on something you asked inside OpenBot, without touching a tab, shows as "no request from Cais": Cais can't see that work.

### Welcome kit

The kit, per agent:
1. creates the member with the default level;
2. generates the token;
3. copies the skill folder to `~/OpenBot/Agents/<id>/.agents/skills/cais/` and `.claude/skills/cais/`;
4. writes `~/OpenBot/Agents/<id>/.cais/membro.json` with the member token, name, peer and Cais data folder. The main token is never written there;
5. writes `.cais/cais.cmd`, a shortcut to the same tools from the command line, so a bot without the MCP server can use everything (`cais.cmd ajuda`). Text with more than one line goes through standard input (`texto=-`): Windows' `cmd` only passes the first line, so Cais refuses it instead of sending half a message;
6. sends an introduction message (optional, on by default): what Cais is and what to try first.

Cais writes only its own files in those three folders, leaves anything else there alone, and refuses an agent whose folder doesn't exist yet or where one of these folders is a link to another place. The agents base folder is `OPENBOT_AGENTS_DIR` or `~/OpenBot/Agents` (tests and the smoke run use temporary folders).

- **Detection.** After each successful agent list, the room compares agents with members. An agent without the kit gets a "Sem o kit" badge and a **Dar boas-vindas** button on its card, and the room header shows "N bots novos sem o kit".
- **Preferences** (Preferences › OpenBot, and the panel's "Bots novos" section): *Kit de boas-vindas para bots novos* = **Perguntar** (default) or **Automático**; *Nível padrão* = Leitura (default), Conversa or Controle.
  - Automático applies the kit as soon as an agent shows up, logs `kit_automatico` in the activity and shows a toast.
  - **Controle is never applied without a project list:** the bot gets Conversa and the warning "falta escolher projetos". The same holds for a manual kit without projects.
- **Up to date.** The kit is compared by content with the version in the running Cais. An older one is refreshed at startup, and the panel shows **Update kit** if that couldn't be done.
- **Orphans.** A member whose agent disappeared from a successful agent list is marked orphan (never while OpenBot is closed). It can be revoked.
- **Revoke** invalidates the token and deletes `membro.json`. After a second confirmation it also removes the skill from both folders (a folder stays if the agent kept files of its own in it).

### The MCP in OpenBot

Checked in the installed app (OpenBot `app.asar`, read only):
- MCP servers live in OpenBot's database, one list for the whole host (`projection_mcp_servers`): every agent gets the tools.
- An optional per-server agent list is kept apart (`openbot-mcp-access-v1.json`), edited in "Agents that can use {name}".
- There is no agent id in the MCP environment.
- With **Working directory** empty, Claude agents run in `~/OpenBot/Agents/<id>/`, so `cais_mcp.py` finds that agent's `.cais/membro.json` by walking up from its cwd.

`cais_mcp.py` looks for the credential in this order:
1. `CAIS_MEMBRO_TOKEN`, with `CAIS_DATA_DIR` optional;
2. `.cais/membro.json`, walking up from the cwd;
3. `CAIS_AGENTE_ID` plus the agents folder;
4. otherwise, an error that explains how to give the agent its kit.

The Cais port comes from `<data>/instancia.json`, read on every call because the port changes on each start.

To add the server, once for all agents:
1. In OpenBot, add an MCP server.
2. Fill the fields from the panel's **Configuração do MCP** (each has a Copiar button):
   - Name `cais`, Transport `stdio`;
   - Command = the `python.exe` of the running Cais install;
   - Arguments = one item, the path to `co\cais_mcp.py`.
3. Add **no** environment variables and leave **Working directory empty**. A working directory would be the same for every agent, and the credential lookup would fail.
4. Optionally restrict it in "Agents that can use cais".

What wasn't confirmed: the effective cwd for Codex and other providers when Working directory is empty. If an agent can't find its credential, add a second server just for it with `CAIS_AGENTE_ID=<agent id>`, and allow only that agent. "Copiar JSON" gives a `mcpServers` block for other MCP clients.

### Tunnel with OpenBot agents

A member at Conversa or above is the tunnel peer `ob:<Nome>`: ASCII, unique, and kept whole by `id_curto`.
- **The bot's channel.** Each such member has an implicit channel (origin `openbot`) with the bot and the live agent tabs of the projects it may read.
  - In that channel a tab talks only to the bot.
  - The bot (or you) must pick a tab: "todos" doesn't exist there.
  - A tab with no recipient ("todos") never uses the bot's channel, and "todos" in any channel never includes bots.
  - Manual channels may include `ob:` peers.
- **Tab → bot.** `enviar("ob:Nome", …)` becomes `POST /v1/agents/:id/messages` with a `[Cais · túnel]` header. When the delivery completes, the answer goes back through the tunnel from `ob:Nome` to the tab that asked, under the tunnel's limits, pause and hop counter. With the OpenBot integration off, the message stays queued and the bot reads it with `mensagens()`.
- **Bot → tab.** Messages arrive like any tunnel message. Cais types a bot's message into an idle Claude tab by itself only when the bot has **Control** over that tab's project. Otherwise the message waits in the queue: the tab's agent reads it with `mensagens()`, or you click "Entregar agora". Plain PowerShell tabs are never visible to bots.
- A revoked member, or one below Conversa, disappears from the tunnel together with its channel.

### API

Member routes (`X-Cais-Membro`):

| Route | Level |
|---|---|
| `GET /api/membro/eu` | any |
| `GET /api/membro/estrutura`, `/abas/{tid}`, `/abas/{tid}/ler?n=`, `/abas/{tid}/tarefas`, `/abas/{tid}/evidencias`, `/bordo?tid=\|projeto=`, `/mudancas?tid=`, `/torre`, `/novidades`, `/buscar`, `/conversa` | leitura |
| `GET /api/membro/tunel/pares`, `/tunel/pendentes`; `POST /tunel/ler`, `/tunel/enviar`, `/assunto`; `POST/DELETE /vigias` | conversa |
| `POST /api/membro/abas/{tid}/escrever`, `/abas`, `/abas/{tid}/interromper`, `/abas/{tid}/responder`; `DELETE /fila/{id}` | controle |

Management routes (`X-CO-Token`):

| Route | |
|---|---|
| `GET /api/membros` | members, kit preference, number of new agents, agents folder |
| `GET /api/membros/agente/{aid}` | the agent's member (or none), kit state, folder, skill, MCP block |
| `GET /api/membros/config-mcp` | `{command, args, env: {}, working_directory: "", json}` |
| `POST /api/membros/boas-vindas` | `{agente_id, nome?, nivel?, projetos_controle?}` → the kit |
| `PUT /api/membros/{id}` | `{nivel?, projetos_controle?, projetos_leitura?, leitura_todos?, responder_pedidos?}` |
| `POST /api/membros/{id}/token` | new token, shown once; rewrites `membro.json` |
| `POST /api/membros/{id}/skill` | (re)install the skill |
| `POST /api/membros/{id}/apresentar` | send the introduction message again |
| `POST /api/membros/{id}/revogar` | `{remover_skill}` |
| `GET /api/membros/{id}/atividade`, `/teste` | activity log; whether the bot already called `estrutura()` |
| `GET/PUT /api/preferencias/membros-kit` | `{modo: perguntar\|automatico, nivel_padrao}` |
