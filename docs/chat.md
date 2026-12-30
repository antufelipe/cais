# Chat mode and message box

Chat mode shows a Claude Code conversation as a chat, with text you can select and copy, and a box to write in. The terminal keeps running underneath, and you can go back to it at any time.

![A conversation in chat mode, with the steps of one answer open and the message box below](img/chat.png)

Turn it on with the **Chat** button on the tab's card or **Ctrl+Shift+M**. Cais remembers the choice for each conversation. To start every Claude tab this way, turn on **Open Claude tabs in chat mode** in the box's options (sliders icon).

It works only with Claude Code, because Cais can read its conversations. The other agents stay in the terminal.

## The conversation

- What the agent does between one message and the next is grouped in one line, such as "Read 3 files, ran 1 search". Click it to see each step, then a step to see the changes, the command and its output. **Steps**, at the top, opens or closes all of them.
- **Aa** changes the text size.
- Select text with the mouse and press **Ctrl+C**, or right-click it. **Ctrl+A** selects only the conversation. The page doesn't scroll by itself while you have text selected.
- The **⋯** menu copies the last answer or the conversation, compacts it (`/compact`) or starts fresh (`/clear`).
- If you scroll up to read, **Jump to the end** takes you back.
- Links open in your default browser.
- **Load earlier messages** goes back in the conversation. **Reader** opens all of it.
- The **Tasks** row shows subagents and workflows that are running or ended in the last 15 minutes. Click one to follow its conversation; **Esc** goes back.
- **Esc** stops the agent, like in the terminal. So does the send button, which becomes a stop button while the agent works and the box is empty.

## Permissions

A permission request becomes a card with the command or the changes, and these buttons:

- **Allow** and **Deny**.
- **Deny and guide**: deny and say what to do instead, so the turn goes on.
- **Allow and don't ask again**, when Claude offers it.

The same request is open in the terminal, and the first answer wins. Cais never answers for you: if you take more than 5 minutes, only the terminal menu remains.

Some questions still need the terminal: those with several parts or several choices, answers in your own words, plan approval, and trusting a folder.

## The message box

| To | Do this |
|---|---|
| Send, or start a new line | **Enter** and **Shift+Enter**. The options can change it to Ctrl+Enter |
| Bring back an earlier message | **↑** on the first line. Cais keeps the last 200 |
| Mention a file | type **@** and part of its name |
| Attach a file | the paperclip, paste, or drop it on the tab |
| Send to several tabs | the destination button: this tab, the whole group, or the ones you choose |
| Reuse a text | **Ctrl+Space** opens your snippets |
| Interrupt the agent | **Esc**, or **Ctrl+C** with the box empty |
| Change the permission mode | the mode button, which goes to the next one like **Shift+Tab** in the terminal |
| Change the model or the effort | the model button. A model you pick here also becomes the default for new conversations |
| Go to the terminal | **Show terminal**, or **Ctrl+Shift+M** |

### Snippets

Save a text with a name and insert it whenever you need it. Cais fills in these fields:

| Field | Becomes |
|---|---|
| `{{projeto}}`, `{{pasta}}` | the Project's name and folder |
| `{{data}}`, `{{hora}}` | today's date and the time |
| `{{selecao}}` | the text selected in the terminal |
| `{{area}}` | the text on the clipboard |
| `{{cursor}}` | where the cursor will be |

Any other `{{name}}` becomes a blank for you to fill. **Tab** goes to the next one.

## The queue

If the agent is busy, your message waits and goes when it can. Messages go one at a time, in order, and leave the queue only when Claude Code confirms them. Each one has **Send now**, **Edit** and **Remove**. **Alt+Enter** skips the queue.

| The message says | When it goes |
|---|---|
| goes when the turn ends | right after the current turn |
| waiting for you to answer the permission, or a menu is open | after you answer it. Cais never types over a question |
| goes when the limit is back | when the usage limit resets |
| the turn failed | when you dismiss the error or click **Send now** |
| there's text in the terminal's box, or you're typing | when the box is empty and you stop |
| the agent didn't confirm | it is held. Check the terminal, then release or remove it |
| left over from before the app closed | it is held until you release it |

If you close the tab, its messages stay with the conversation and come back held when you resume it. The queue only works with Claude Code.

## Good to know

- An answer appears block by block, not word by word, because that is how Claude Code records it.
- Commands that open a menu, such as `/model` with no name, are sent normally. Pick the option in the terminal.
- A text you haven't sent is lost when the window closes.
- In the terminal, a web address longer than the line opens whole in Claude's normal text. Inside a code block, or in your own message, Claude Code breaks it into separate lines and the click opens only the first part: copy the address from Chat, where it is whole.
