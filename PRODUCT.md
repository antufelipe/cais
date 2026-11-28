# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

(Windows desktop app: pywebview/WebView2 window over a local FastAPI server. No front-end build step: plain HTML/CSS/ES JavaScript in `static/`, vendored xterm.js.)

## Users

Primary: a solo developer running many AI coding agents in parallel (typically 3–10 at once) across several projects, all day, on a large screen, keyboard first. The job: keep every agent moving — notice instantly which one is waiting for a decision, answer it, glance at what each one is doing, and get back to old conversations when needed. Future commercial audience (other devs) is possible but not the design target now.

## Product Purpose

Cais ("Onde seus agentes de IA atracam.") is one window that hosts every AI coding CLI session: real terminals (ConPTY) running Claude Code, Codex CLI, Cursor Agent, Gemini CLI or a custom command, grouped by project, with live state per session, searchable history, resume and duplicate. Success = the developer never loses track of an agent that is blocked, and switching between agents costs zero thought.

## Positioning

Not a terminal emulator and not an IDE: a session switchboard for AI agents. It knows each agent's state (working / waiting for you / done / error) from hooks, keeps a backup copy of every conversation, can read, search, resume and duplicate them from any turn — across CLIs, in one place.

## Operating Context

- Many agent tabs open at once; most of the time the developer watches one or two closely and triages the rest.
- Agents run long tasks; the critical moment is a permission prompt or a finished turn.
- Code context matters next to the terminal: branch, files the agent touched, open in VS Code / Explorer.
- Conversations come from the app and from CLIs started elsewhere (read from `~/.claude/projects`).

## Capabilities and Constraints

- Agents: Claude Code with full state (hooks over HTTP); others with basic state (open/closed).
- Per conversation from the transcript: title, model, branch, cost, lines +/−, tool calls summarized.
- Conversation reader by turn, timeline (checkpoints), duplicate from a turn, full-text search, topics (groups), archive, reopen tabs after restart, attachments/paste images into the terminal.
- Removed on purpose (user decision): the PR board ("Esteira"), PDF export, git status/ahead-behind metrics dashboards.
- Git, read-only and on demand only (user decision): the Bordo's "Conferir com o git" runs `git status`/`diff`/`log` in the tab's folder only when the developer clicks, crosses the result with the files the agent touched (changed by the agent, changed outside it, touched but clean, commits since the conversation started) and shows one file's diff on click. Never polling, never from a hook, never writing to the repository; short timeout; a folder without git or a missing `git` gets a plain message. `git` is an optional dependency.
- Voice (optional, off by default, user decision: no LLM, ever): hold a key to talk; local transcription (faster-whisper) and a rules parser against the live names. Navigation runs with a notice; sending to another tab and closing always go through a preview; dictation without "Cais" is pasted without Enter. Its packages and model are downloaded on demand (with progress and cancel) into the data folder, never into `requirements.txt`; off, it costs nothing.
- Terminology: Projeto, conversa (history item), aba (open terminal), agente, Tópico, Duplicar, cópia de segurança. Internal code names (hub, hub_id, /api/hubs) stay.
- Constraints: Windows only; no npm/build; fonts may be vendored into `static/`; keyboard-first (everything reachable by shortcut / command palette).

## Brand Commitments

- Name **Cais**, tagline "Onde seus agentes de IA atracam." (constant `NOME_PRODUTO` in `co/config.py`).
- Product-agnostic: never mention clients or companies in any material.
- No agent vendor's brand color owns the chrome; agents are identified by their own glyph.

## Evidence on Hand

Real usage data only from the developer's own machine (projects, transcripts). No customers, testimonials or benchmarks for marketing; internal benchmark: hook latency 260 ms → 31 ms (`../../_v2-analise/benchmarks.md`).

## Product Principles

1. Attention is the scarce resource: whoever needs the developer surfaces first, everywhere.
2. The terminal is the work; chrome recedes and never steals vertical space from it.
3. Keyboard first, mouse welcome.
4. Every agent is a first-class citizen; capabilities degrade gracefully, never hide the session.
5. Fast or it doesn't ship: no feature may add latency to typing or streaming.

## Accessibility & Inclusion

WCAG AA contrast in UI chrome; visible focus; prefers-reduced-motion respected; state never conveyed by color alone.
