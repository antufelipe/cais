# Voice commands

![Turning voice on, holding F9, speaking and sending the text to another tab](img/voz.gif)

## What it is

An optional push-to-talk: hold a key, speak and release. Starting with "Cais", the phrase becomes a command (go to a Project or a tab, open a conversation, send a note to another tab). Without "Cais", it becomes dictation into the focused tab. Transcription is **local** and no language model is called.

> **Portuguese only for now.** Transcription runs with `language="pt"` and the command parser knows Portuguese verbs ("abre", "vai para", "avisa", "fecha"…). The examples below are the Portuguese phrases you say, with a translation.

## Why

Send a note to another tab or switch Projects without leaving what you are doing, and dictate a long request without typing.

## How to use it

1. **Preferences › Voice › Voice commands.** The first time, the app shows the download size: the voice packages (~310 MB installed) and the base speech model (~148 MB). Progress shows in a notice, with **Cancel**.
2. When voice is ready, **hold F9** (change the key in Preferences › Voice: F9, F8, F4, Pause or Scroll Lock).
3. "Opening the microphone…" then "Listening… 0:01": speak. On release, "Transcribing…".
4. The result depends on the phrase:
   - **"Cais, abre o projeto loja-online"** (open project), **"Cais, vai para a aba API"** (go to tab), **"Cais, nova conversa com Codex"** (new conversation with Codex), **"Cais, próxima que precisa de mim"** (next one that needs me), **"Cais, mostra o bordo"** (show Bordo): navigates at once, with a notice of what was done.
   - **"Cais, avisa a aba API que rode os testes"** (tell the API tab to run the tests): opens a **Send to another tab** preview, with the target tab and editable text. **Enter** sends, **Esc** cancels.
   - **"Cais, fecha esta aba"** (close this tab): always asks for confirmation.
   - **Without "Cais"**: the text is pasted into the focused tab **without Enter**, for you to review.

## Details and limits

- Voice understands the names on screen right now: Projects, tab titles, groups and agents. A name that doesn't exist only produces a "Couldn't find…" notice; it never falls back to the current Project or tab.
- With a permission prompt open in the target tab, nothing is sent (Enter would approve the highlighted option). In a PowerShell terminal, or with text already typed in the target tab, the text is pasted without Enter.
- With no microphone, the app tells you when you hold the key.
- The packages (faster-whisper, sounddevice, rapidfuzz) are not in `requirements.txt`: they are installed on demand, with every version and hash fixed in `co/voz.lock`.

## Privacy

- Audio is transcribed on your PC (faster-whisper, base model). It **never leaves the machine and is never written to disk**.
- The command is decided by rules and fuzzy matching against on-screen names, **with no LLM**.
- The internet is used once, to download the packages and the model (at a pinned revision) into `<data>\voz\`. After that it works offline.
- When off, voice uses no microphone or memory. To free the space, turn it off and delete `<data>\voz\`.

> About the capture: there was no microphone during recording, so the voice server's responses were simulated in the page. The screen, size notice, indicators and preview are real; the command was interpreted by the app's real parser, and the final send to the tab is real too.
