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
| Send to several tabs | the **To:** button: this tab, the whole group, or the ones you choose. The list shows the Project of each tab. With the keyboard, the arrows move, Space checks a tab, Tab goes to **Use the checked tabs** and Esc closes. If a tab doesn't get the message, the text stays in the box, and sending again goes only to the tabs that are missing. If you already wrote something else, the new text stays and the notice offers the retry |
| Send each item of a list to a different tab | [Distribute](#distribute-a-list) |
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

## Distribute a list

When the agent's last answer has a list, **Distribute** shows in the tab's header, with or without the Chat. Once you start sending, the same button tells how the list is going: "1 delivered · 1 queued · 2 left", with a warning mark if a line failed or needs a check. When the header is short of room it shows only the count delivered, like "1/5", and the words are in the tooltip. It stays there until the list is done, even if a newer answer comes.

In the Chat, every message with a list, yours or the agent's, also has the button at its end. Only the latest list keeps the button in view: in the earlier ones it shows when you point at the message or reach it with **Tab**. Choose a tab for each line and click **Send**. You can also open it from the **⋯** menu, or from the palette (**Ctrl+K**, "Distribute a list across tabs"): it takes the list in the message box, then the last one in the conversation, or lets you write one.

- A line without a destination is not sent. You can edit each line before sending.
- If the message has more than one list, you choose which one at the top. Once a line of a list was sent, **Distribute** opens on that list and the choice is locked until you click **Start over**.
- **Instruction for every line** is added to the end of each one, and you see it under the line.
- The destination is the conversation in that tab, not its title. If the tab closes or moves to another conversation before its turn, the line goes back to "no destination".
- The tabs are the open ones of the same Project, up to 50 lines at a time. A tab in its own window distributes only to the tabs in that window.

| The line says | What it means |
|---|---|
| Queued | it waits in [the queue](#the-queue) of that tab, with the reason. **Remove from queue** takes it out |
| Delivered | Claude Code confirmed it |
| Failed | it did not go. **Retry** sends only these, and each one only once |
| Check the tab | Cais can't tell if it arrived, so it never sends it again by itself. Look at the tab and decide |

Other agents don't confirm what they receive, so Cais doesn't send to them. With Codex on Windows, **Insert in the terminal** puts the text in its box and you press **Enter** there. For the others, and on a Mac, use **Copy**.

Closing the window keeps the progress: **Distribute** on the same message shows it again, also after you reload the window or restart Cais. A line that was delivered, or is still waiting, doesn't go again: to send the whole list once more, click **Start over**. Cais remembers this for 30 days and keeps no text for it, so the shared instruction and your edits to the lines don't come back: after a reload, a sent line shows the original text of the list, and the tab gets what you sent. If a line says **Check the tab**, **Start over** warns you first, because that line may have arrived.

## The queue

If the agent is busy, your message waits and goes when it can. Messages go one at a time, in order, and leave the queue only when Claude Code confirms them. Each one has **Send now**, **Edit** and **Remove**. **Send now**, like **Alt+Enter**, doesn't wait for the turn to end and doesn't interrupt it: the agent keeps working and reads the message next. **Edit** takes the message out of the queue and puts its text in the message box. **Remove** shows a notice with **Undo**, which puts the message back in its place. The notice stays for 10 seconds. A tab holds up to 50 messages.

With the tab in the terminal, its header shows **1 queued**: click it to read the messages and act on them. In that list, **Ctrl+Z** undoes **Remove** for one minute. The row on the side shows the same number.

| The message says | When it goes |
|---|---|
| goes when the turn ends | right after the current turn |
| waiting for you to answer the permission, or a menu is open | after you answer it. Cais never types over a question |
| goes when the limit is back | when the usage limit resets |
| the turn failed | when you dismiss the error or click **Send now** |
| there's text in the terminal's box, or you're typing | when the box is empty and you stop |
| the agent didn't confirm | it is held. Check the terminal, then release or remove it |
| left over from before the app closed | it is held until you release it |
| it was for another conversation in this tab | it came from **Distribute** and the tab moved on. Release it to send it here, or remove it |

If you close the tab, its messages stay with the conversation and come back held when you resume it. The queue only works with Claude Code.

## Good to know

- An answer appears block by block, not word by word, because that is how Claude Code records it.
- Commands that open a menu, such as `/model` with no name, are sent normally. Pick the option in the terminal.
- A text you haven't sent is lost when the window closes.
- In the terminal, a web address longer than the line opens whole in Claude's normal text. Inside a code block, or in your own message, Claude Code breaks it into separate lines and the click opens only the first part: copy the address from Chat, where it is whole.
