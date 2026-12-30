# History, topics and search

Cais lists all Claude Code conversations of each Project, including the ones you started outside it. You can read, resume, duplicate, organize and search them. Conversations with other agents aren't recorded.

## What you can do with a conversation

Click a Project in the sidebar to see its conversations.

| To | Do this |
|---|---|
| Read without starting the agent | click the conversation. **Ctrl+F** searches in it |
| Continue where it stopped | **Resume** |
| Start a new one from it | **Duplicate**. The original doesn't change |
| Go back to an earlier point | **Go back to a point…**, then **Read up to here** or **Duplicate up to here** |
| Rename | **F2**. Leave it empty to return to the automatic title |
| Hide from the list | **Archive**. **Show archived** brings it back |

Each row shows, when available, the branch, model, lines changed and estimated cost.

## Automatic titles

A few seconds after your first request, the conversation gets a short title about its subject. Cais does this once per conversation: the title stays the same if the subject changes, if you close Cais or if you resume later. Claude Code shows the same name in `/resume`. A title you gave, with **F2** or with `/rename` before the automatic one, is never replaced.

If naming fails (no connection, for example), Cais tries again when you send another request at least 30 minutes later, up to 3 times per conversation.

Titles come from your own Claude Code, with its light model, and use a little of your quota. To turn them off: **Preferences › Terminal › Name conversations**. To ask for a new one right away, type `/titulo-da-sessao` in the conversation.

## Topics

A Topic groups the conversations of a Project about the same subject, such as "New login".

- **Create** with **New Topic**, or from selected conversations with **New Topic from selection…**.
- **Move** by dragging conversations. Ctrl+click and Shift+click select several.
- **Organize** from the menu of the Topic: rename, color, order, delete. When you delete a Topic, its conversations stay in the Project.
- **Continue topic…** gathers what was said in its conversations and opens a new Claude Code conversation with that context.

**Ctrl+Z** undoes moving, archiving and deleting a Topic.

## Search

**Ctrl+Shift+F** searches what you and Claude Code wrote, in one Project or in all of them. **Enter** opens the conversation at that point. **Shift+Enter** goes to its tab or resumes it.

Search doesn't cover the output of commands or what subagents wrote.

## Pick up where you left off

After a restart, an update or a crash, Cais opens your last tabs again, with their groups and layout.

![Cais closes and, on reopening, the tabs, the group and Bordo come back](img/restaurar-estado.gif)

| Tab | How it comes back |
|---|---|
| Claude Code | in the same conversation |
| Codex, Cursor, Gemini and custom commands | in the same place, **parked**: nothing runs until you click **Open** |
| Terminal | a new terminal in the same folder |

- Cais can't resume the conversations of a parked tab's agent, so opening it starts a new one in the same folder. If you don't open it, it comes back parked next time.
- A tab you closed with **✕** doesn't come back.
- If a folder no longer exists, Cais tells you and opens the others.
- With two Cais windows open on the same data folder, the second doesn't restore, so nothing opens twice.

To choose what to reopen instead, turn off **Preferences › On launch, pick up where I left off**. Cais then shows a **Reopen** bar at the top.

## Keep a copy of conversations

Claude Code deletes old conversations by itself. To keep them, turn on **Preferences › Terminal › Keep a copy of conversations**. It is off by default. While it is on, Cais updates the copy at every turn and uses it when the original is gone.

Turning it off keeps the copies already made. To delete them, remove `%LOCALAPPDATA%\Cais\sessoes`. They hold everything that was said, so don't put that folder in a repository.
