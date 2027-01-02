# Tower

The Tower shows every tab on one screen: who is waiting for you, what each agent has been doing, and what happened while you were away. You answer from there, without switching tabs.

![Tower with six fictional conversations](img/torre.png)

Open it with the **Tower** button at the top right or **Ctrl+Shift+L**. **Esc** closes it.

## The parts

| Part | What it shows | What you can do |
|---|---|---|
| **Waiting for you** | permission requests, questions, errors and requests cut off midway | allow, deny, **Deny and guide** (say what to do instead), pick an option, write an answer, dismiss |
| **Finished** | tabs that ended a turn you haven't seen, with the last answer | send the next message, mark as seen |
| **Timeline** | one bar per tab, for the last 1, 3, 6 or 24 hours | open a row to see the last request and answer, or to send a message |
| **Topics** | the cards agents keep about the work in progress | answer, close, reopen, delete |
| **What happened** | everything that finished, failed or asked for you, newest first | click to go to the tab |

A permission can also be answered in the terminal. The first answer wins.

After you answer a question, its card says **Answer sent**, with your text, until the agent gets it. **Remove** takes it back to the field, in front of anything you had written there. While the answer is in the queue, the card takes no other one. If it doesn't get there, the question stays open, with your text and what to do. If the agent doesn't confirm it, the question also stays, and the card asks you to check the tab: **Already answered** clears it.

## Next to one conversation

![The Tower view of the right panel, next to the terminal](img/torre-painel.png)

The panel to the right of the terminal (**Ctrl+Shift+E**) has a **Tower** view with only the open conversation: its requests, topics, queued messages, background work and the last 6 hours. The footer has **Interrupt**, **Close the tab** and **Full Tower**. An answer you started writing here also shows in the full Tower, and the other way around.

Closing a *topic* closes only its card. Closing the *tab* ends the agent.

## Topic cards

In work that takes several turns, an agent connected to the [tunnel](tunnel.md) can keep a card with the next step, what it found, what it is waiting for and a question for you. To start one, open a row in the timeline and click **Ask for a topic card**.

- **Cards outlive the conversation's memory.** When Claude Code compacts the conversation, your next message brings the open cards back to it.
- **Your answer goes to the tab** through the [message queue](chat.md#the-queue). If you already answered in the terminal, click **Already answered**.
- **Another tab of the same Project can pick up the topic** once the tab that owned it closes. While it is open, the request goes to that tab through the tunnel, so both must share a group or channel.
- Closed cards stay visible for 48 hours.

Agents can also search and read other conversations of the same Project, to use what was already found out. If a tab runs the `torre` plugin for Claude Code, its cards show up here too.

## Good to know

- **Stopped midway** means the tab came back but its last request was cut off when it closed. **Ask to continue** tells the agent to go on. A turn you stopped with Esc doesn't count.
- The two-sheets icon counts files that another tab of the same Project also edited in the last 3 hours.
- In the timeline, "up to" means Cais didn't see the end of that stretch, for example because it was closed.
- Agent work adds up across tabs, so two agents working for one hour count as two hours.
- Cursor, Gemini and custom commands show only whether they are open.
- No AI model is used to build this screen.
