# Check against git

![Check against git in Bordo: what the agent changed, what changed outside it, and the commits](img/conferir-git.gif)

## What it is

A section of [Bordo](bordo.md) that, **only when you click**, runs `git` in read-only mode in the tab's folder and crosses the result with the files the agent touched.

## Why

Bordo's Files section knows what the agent edited with its own tools, but not what changed through commands (Bash), by you or by another agent. Check against git closes that gap before you review or commit: it shows what actually changed in the repository since the conversation started.

## How to use it

1. Open the panel (**Ctrl+Shift+E** or the **Panel** button) on its **Bordo** tab.
2. Click **Check against git** (or, in the palette, "Bordo: check against git").
3. Read the groups:
   - **Touched by the agent and changed**: files the agent edited that git sees as modified (in the GIF, `carrinho.ts` and the new `cupom.ts`).
   - **Changed outside Files**: changes that didn't come from the agent's edits, such as a README edited by hand.
   - **Touched by the agent, no change in git**: already committed, reverted or ignored.
   - **Commits since the conversation started**.
4. Click a file to see its diff against the last commit. A new file shows in full; huge diffs are cut (256 KB).
5. To look again, **Check again**. The section never refreshes by itself.

## Details and limits

- "this turn" and "before the conversation" come from the file's modification time.
- A folder outside a repository, `git` not installed or slow git (over 5 s) produce a simple message; the rest of Bordo is unaffected. `git` is an **optional** dependency of Cais.
- For Codex, Cursor, Gemini and the Terminal the section works, but without telling apart what the agent did.

## Security: read-only git

- Runs only when you click: never polling, never from a hook.
- Uses only read commands (`status`, `diff-index`, `log`), with `--no-optional-locks`, no pager, no external diff and no textconv. `diff-index` is used instead of `git diff` because the latter rewrites `.git/index`. Nothing is written to the repository.
- Each command is an argument list, never a shell line. Variables that would redirect git (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_EXTERNAL_DIFF`…) are removed from the environment.
- The folder comes from the tab launch, never from the UI. The diff path must be relative, inside the repository and outside `.git`.
- Output is capped (2 MB and 500 entries per command) with a 5 s timeout per command.
- `clean`/`smudge` filters configured in the repository itself still apply, as in any `git status`.
