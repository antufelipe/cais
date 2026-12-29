# Voice commands

Hold a key, speak and release. Start with "Cais" to give a command, or just speak to dictate text into the tab. Your voice is transcribed on your computer.

> Voice only understands Portuguese for now.

![Turning voice on, holding F9, speaking and sending the text to another tab](img/voz.gif)

## Turn it on

1. Go to **Preferences › Voice › Voice commands**. It is off by default.
2. The first time, confirm the download: about 310 MB of packages and 148 MB for the speech model.
3. Hold **F9**, speak and release. You can change the key to F4, F8, Pause or Scroll Lock.

## What you can say

| Say | What happens |
|---|---|
| "Cais, abre o projeto loja-online" | opens the Project |
| "Cais, vai para a aba API" | goes to the tab |
| "Cais, nova conversa com Codex" | starts a conversation |
| "Cais, próxima que precisa de mim" | goes to the next tab waiting for you |
| "Cais, mostra o bordo" | shows [Bordo](bordo.md) |
| "Cais, avisa a aba API que rode os testes" | shows the message for you to review. **Enter** sends |
| "Cais, fecha esta aba" | asks before closing |
| anything without "Cais" | types the text in the tab, without sending |

Use the names you see on the screen. If Cais doesn't find one, it tells you and does nothing. It also doesn't send anything to a tab that is asking for permission.

## Privacy

- The audio never leaves your computer and is never saved.
- Commands are matched by rules, without an AI model.
- Cais uses the internet only to download the packages and the model. After that, voice works offline.
- To free the space, turn voice off and delete `%LOCALAPPDATA%\Cais\voz`.
