# Local API

The Cais window talks to its server through these routes, on `127.0.0.1`. They are internal: they can change in any version. How the keys work is in [Architecture](architecture.md#security).

Every HTTP route requires the main key, in the `X-CO-Token` header or in `?token=` (the hook and tunnel routes also take the key of the calling tab), except `/api/membro/*` (member token only; see [OpenBot internals](openbot-internals.md#cais-tools-for-openbot-agents)). The WebSocket gets the token through `?token=` (browsers don't send custom headers on WebSockets) and checks `Origin`. The main routes:

| Route | Use |
|---|---|
| `GET /api/saude` | `{ok, inicio, versao, produto: "Cais"}` (disconnect notice) |
| `POST /api/protocolo/focar` | `{tid}` (12 hex; anything else 400): click on a Windows toast via `cais://aba/<tid>`. Focuses the window hosting the tab (detached, loose or by group; otherwise the main one, restoring it if minimized) and publishes `{tipo: "ativar_aba", tid, janela}` on push; only that window activates the tab (`janela` missing = main). Unknown tab: `{ok: false, motivo: "aba_nao_encontrada"}` and only the main window comes forward |
| `POST /api/hook` | agent hook event (JSON body; tab/Project/CLI in headers `X-CO-Tid`, `X-CO-Hub`, `X-CO-Origem`, `X-CO-Alvo`, `X-CO-Cli`; empty header or literal `$VAR` = missing; up to 32 MB). Answers `sessionTitle` only for Claude Code; otherwise `{}` |
| `GET /api/clis` | `[{id, nome, comando, disponivel, personalizado, modos, caps}]`; `caps` = `{id_controlavel, retomar, bifurcar, hooks: "completo"\|"basico", ler_conversa, bifurcar_em_turno, busca, titulo_remoto}` |
| `GET/POST /api/clis/personalizados`, `PUT/DELETE /api/clis/personalizados/{id}` | custom commands (`{nome, comando, processos}`); responses carry `perfil_id` = `personalizado-<id>`. Invalid → 400, missing → 404 |
| `GET/POST /api/hubs`, `PUT/DELETE /api/hubs/{id}` | Projects: `{nome, pasta, subpasta?, cli_padrao?}`; `cli_padrao` validated against the profiles (`""`/`null` clears) |
| `POST /api/escolher-pasta`, `POST /api/abrir-externo` | native picker; open URL/folder/VS Code/attachment (`tipo`: `url`, `pasta`, `vscode`, `arquivo`, `pasta_do_arquivo`) |
| `GET /api/hubs/{id}/sessoes` | the Project's conversations (app and external), each with `cli` |
| `PUT /api/sessoes/{id}`, `POST /api/sessoes/mover`, `POST /api/sessoes/arquivar` | rename, move to Topic, archive (in bulk) |
| `GET /api/sessoes/{id}/conversa` | reader (`desde_turno`, `limite`, `ate_turno`) |
| `GET /api/sessoes/{id}/checkpoints` | Timeline (`turno_conversa` on each checkpoint) |
| `POST /api/sessoes/{id}/bifurcar-em` | Duplicate at a turn |
| `GET /api/busca` | full-text search |
| `GET/POST /api/hubs/{id}/grupos`, `PUT /api/hubs/{id}/grupos/ordem`, `PUT/DELETE /api/grupos/{id}`, `POST /api/grupos/{id}/continuar` | Topics and Continue topic |
| `GET /api/terminais` | open tabs, each with `cli`, `cli_nome`, `caps`, state, `claude_ativo` and `saida: {motivo, em, codigo}` |
| `POST /api/hubs/{id}/terminais` | open a tab: `{modo: novo\|resume\|fork\|shell, session_id?, cols, rows, grupo_id?, cli?, comando?}`. Without `cli`, a new conversation uses the Project's `cli_padrao` (removed → claude); unknown `cli` → 400 "Agente desconhecido: X" |
| `POST /api/terminais/{tid}/abrir` | opens a parked tab (`parada: true`): `{cols, rows}`. Already open → 200 and nothing new starts; ended → 409 |
| `POST /api/terminais/{tid}/retomar-aqui` | requires `caps.retomar` |
| `POST /api/terminais/{tid}/estado` | optimistic "working"; for a basic agent answers 200 without marking |
| `PUT /api/terminais/ordem`, `GET /api/terminais/anteriores`, `POST /api/terminais/reabrir`, `POST /api/terminais/anteriores/descartar` | tab order and reopen offer |
| `GET /api/restauracao`, `POST /api/restauracao/proximos` | startup restore: plan (tabs by type, groups with the detached flag, UI state) and the next batch |
| `GET/PUT /api/preferencias/retomar`, `GET/PUT /api/preferencias/estado-ui` | "pick up where I left off" and the mirror of the main window state (Project, Bordo, active tab) |
| `POST /api/terminais/{tid}/anexos/area-de-transferencia`, `POST /api/terminais/{tid}/anexos?nome=` | attachments (bytes in the body) |
| `GET /api/area-de-transferencia` | `{texto, tem_imagem, tem_arquivos}`, read only |
| `GET /api/terminais/{tid}/arquivos?q=&limite=` | message box `@file`: files of the tab's folder (`git ls-files --cached --others --exclude-standard`, or a short scan that skips heavy folders), fuzzy-ranked, 20 s cache per folder |
| `GET/POST /api/terminais/{tid}/fila`, `PUT/DELETE /api/terminais/{tid}/fila/{id}` | the tab's message queue: list with the full text, add `{texto, chave?}` (repeating a `chave` adds nothing), edit, remove. Queue full (50) → 409, text over 100,000 characters → 413 |
| `POST /api/terminais/{tid}/fila/{id}/voltar`, `POST /api/terminais/{tid}/fila/{id}/agora`, `POST /api/terminais/{tid}/fila/soltar` | undo a removal (same message, same place; only the last 20, kept in memory), send now, release the held ones |
| `POST /api/distribuir` | Distribute: `{hub_id, origem, itens, linhas: [{chave, n, tid, session_id, texto}]}`, up to 50 lines; the answer has the state of each line |
| `POST /api/distribuir/andamento`, `POST /api/distribuir/situacao`, `DELETE /api/distribuir/{chave}` | what already went from each list, the state of each `chave`, and taking one out of the queue |
| `POST /api/distribuir/recomecar`, `POST /api/distribuir/inserir` | forget a list (`{ok: false}` while a line is on its way); put the text in the box of an agent that doesn't confirm, without sending |
| `GET/PUT /api/preferencias/compositor` | message box: `envio` (`enter`\|`ctrl_enter`), `fila`, `altura`, `snippets`, `historico`, plus chat mode `chat_padrao` (open Claude tabs in chat mode) and `chat_sessoes` (`{session_id: bool}`, last 300), `chat_letra` (`pequena`\|`normal`\|`grande`, text size) and `chat_passos` (show the agent's steps open) (PUT merges and normalizes limits) |
| `GET /api/terminais/{tid}/chat?antes_de=&turnos=` | chat items of the `turnos` turns (1–100, default 12) before byte `antes_de` (default: end of file); `{session_id, itens, inicio, fim}`, `inicio` = next `antes_de` (0 = start) |
| `POST /api/hook/permissao` | Claude Code `PermissionRequest` http hook (headers as in `/api/hook`). Holds while the tab's chat is open; answers `{"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"\|"deny"}}}` only after a click, otherwise `{}` |
| `POST /api/terminais/{tid}/permissao` | `{id, decisao: allow\|deny}` from the chat card → `{ok}`; `ok: false` = the request is no longer held (use the keys) |
| `WS /ws/chat/{tid}` | chat mode: server frames `{"t":"inicio", session_id, itens, inicio}`, `{"t":"itens", itens}`, `{"t":"pedidos", itens}` (open permission/question requests), `{"t":"hook", evento}`, `{"t":"tarefas", itens, removidos, todos?}` (Tasks footer: workflows `{id, tipo:"wf", nome, estado, fase, fases, ativos, total, agentes, uso}` and subagents `{id, tipo:"sub", nome, agente, estado, ultima, acoes, fundo, uso}` that changed) |
| `GET /api/terminais/{tid}/chat/agente/{id}?wf=&antes_de=&desde=` | read-only conversation of a subagent (or of agent `id` of workflow `wf`) in chat items: `{session_id, agente, itens, inicio, fim}`; `desde` = only the lines after that byte (`{itens, fim, reinicio?}`); ids are validated (404 outside the session folder) |
| `GET /api/terminais/{tid}/git` | "Check against git": `status --porcelain -z`, `diff-index --numstat HEAD` and `log --since` (conversation start) in the tab folder, crossed with the touched files (`mudados[].tocado`, `tocados_limpos`, `commits`). No git repo, git missing or slow: 200 with `ok: false` and `motivo` (`nao_repo`, `sem_git`, `git_antigo`, `sem_pasta`, `tempo`, `filtro`, `falha`) |
| `GET /api/terminais/{tid}/git/diff?caminho=` | diff of one file (relative to the repo root) against HEAD; a new file = whole content; cut at 256 KB (`cortado`). Absolute path, `..`, inside `.git`, starting with `-` or `:` → 400 |
| `GET /api/terminais/{tid}/git/diff?arquivo=` | the same diff by the **absolute** path of one of Bordo's Files: only a file this tab's agent edited (otherwise 403); outside the tab's repo → `ok: false, motivo: fora_do_repo`; UNC → 400 |
| `POST /api/anexos/{id}/abrir` | opens a **registered** attachment with the default app (`os.startfile`); the path comes from the table, never from the client. Executable/script/shortcut → 403; a type outside the "direct" list (html, svg, zip...) without `{confirmado: true}` → 409 |
| `DELETE /api/terminais/{tid}` | close tab |
| `GET /api/voz`, `PUT /api/preferencias/voz` | voice: `{ligada, tecla, teclas, fase: desligada\|instalando\|baixando\|carregando\|pronta\|erro, progresso, erro: {chave, detalhe, mensagem}, ouvindo, instalada: {pacotes, modelo}, tamanhos_mb}`; PUT (`{ligada?, tecla?}`) turns it on (prepares in a thread) or off (releases model and microphone) |
| `POST /api/voz/ligar`, `POST /api/voz/cancelar` | prepare if the preference is on (the front end calls it at startup); cancel install/download (turns the preference off) |
| `POST /api/voz/ouvir`, `POST /api/voz/parar`, `POST /api/voz/cancelar-escuta` | key down (opens the mic; 409 with no mic or not "pronta"); key up with the live names in the body (`{projetos, abas, grupos, agentes, aba_ativa}`) → `{texto, duracao_s, latencia_s, comando: {intencao, alvo, alvo_id, alvos, texto, precisa_confirmar, nao_reconhecido, agente_id}}`; window lost focus |
| `POST /api/voz/interpretar` | the parser alone on a text (diagnostics; doesn't need voice on) |
| `POST /api/voz/enviar` | `{tid, texto, enter}`: pastes the spoken text (one line, no control characters); `enter` with a delayed Enter like the tunnel, never in a shell tab |
| `WS /ws/terminais/{tid}` | terminal input (`{"t":"i"}`), resize (`{"t":"r", c, r}`) and output |

Tunnel, windows, push (SSE at `GET /api/eventos/stream`) and Bordo routes also exist; see `co/server.py`.
