# Preferences, theme and language

![Switching to the light theme, to English and back](img/preferencias-e-tema.gif)

## What it is

The **Preferences** menu (icon in the sidebar footer) gathers appearance, terminal, language, sound and alerts, voice and tunnel. Everything applies at once, without restarting.

## Why

Fit Cais to your setup: a light theme by day, the UI in English or Portuguese, sounds only when the app is out of focus.

## What's there

| Group | Options |
|---|---|
| **Appearance** | Dark, Light or Follow the system |
| **Terminal** | Light terminal in the light theme (by default the terminal stays dark in any theme, as agents expect); GPU acceleration (WebGL), which falls back to DOM mode by itself if the GPU fails; On launch, pick up where I left off ([details](restore-session.md)); Name conversations (on by default: your Claude CLI, on its light model, names each conversation by its subject, which spends a little of your quota; off, the name is the first request); Keep a copy of conversations (off by default: a copy of each Claude Code conversation, to bring back the ones Claude Code deletes by itself) |
| **Idioma / Language** | Português (Brasil) or English. The UI switches live, and titles built by the app ("Resume: …", "Continued: …") follow |
| **Sound and alerts** | "Needs you" and "finished" sounds: Off, Only when the app is out of focus or Always, with a **Play** button; volume Low, Medium or High. In browser mode, browser notifications ([details](notifications.md)) |
| **Voice** | Voice commands and the push-to-talk key ([details](voice.md)) |
| **Tunnel** | Register in Cursor Agent / Register in Gemini CLI ([details](tunnel.md#privacy-and-security)) |

## Details

- Preferences live on the local server, in the data folder: the native window opens on a new port at every start and loses browser storage.
- Sounds are synthesized on the fly (no audio files), never loop and play at most once every 4 s.
- A title you typed is never translated.
