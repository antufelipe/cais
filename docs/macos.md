# Cais on macOS

> **Experimental, and still at version 2.3.0.** Version 2.4.0 has no package for Mac because it wasn't tested there, so other pages may describe features yours doesn't have.
>
> Cais for Mac runs from its source code and was tested on one computer only: macOS 26.1, Apple silicon, Python 3.12. Intel Macs were never tested. There is no signed app and no installer yet. For daily work that can't stop, prefer Windows for now.

## Before you install

- macOS 12 or newer.
- Python 3.12, 3.13 or 3.14, from [python.org](https://www.python.org/downloads/), Homebrew (`brew install python@3.14`) or uv. The Python that comes with macOS is too old.
- At least one agent installed and signed in: `claude`, `codex`, `cursor-agent` or `gemini`.
- Optional: git, to [compare changes](bordo.md#check-against-git).
- An internet connection the first time, to download the Python packages.

## Install

1. Download `cais-macos-2.3.0.tar.gz` from the [2.3.0 release](https://github.com/antufelipe/cais/releases/tag/v2.3.0).
2. Open Terminal and run these lines:

   ```sh
   cd ~
   tar -xf ~/Downloads/cais-macos-2.3.0.tar*
   cd cais-macos-2.3.0
   sh Iniciar-Cais.command --atalho
   ```

The last line installs the packages inside that folder, creates `~/Applications/Cais.app` and opens Cais. After that, open **Cais** from Finder, Spotlight or the Dock.

If something fails on the way (no Python, no internet, a package that isn't the expected one), Cais stops with a message and doesn't open. Run the last line again: an installation that didn't finish starts over.

**`Cais.app` only points to the folder, so keep the folder.** If you move or delete it, the app says that it can't find it: run the last line again from the new place. If there is already a `Cais.app` in `~/Applications` that Cais didn't make, it is left as it is, and you get an error. Your home folder is a good place: in Downloads, Documents or Desktop, macOS asks for permission to read it.

To check the download, compare `shasum -a 256 ~/Downloads/cais-macos-2.3.0.tar.gz` with `SHA256SUMS-macos.txt` on the same release page. If your browser already unpacked the file to `.tar`, the sum is different: download it with that option off.

### If macOS blocks it

Cais has no Apple signature, so Apple hasn't checked it. **If you double-click `Iniciar-Cais.command`, macOS will probably refuse to open it**, saying it can't verify who made it or whether it is free of malware. That is the expected behavior for any unsigned download.

- Use the Terminal lines above. They run the same script, which you can read first: it is short, and it calls `cais.py`.
- If you unpack the file by double-clicking it in Finder, macOS marks every file in the folder as downloaded. Nothing there is meant to be double-clicked: go to that folder in Terminal and run the last line above.
- `Cais.app` is created on your own Mac, so this notice shouldn't appear for it. If it does, don't force it: open Cais with `sh Iniciar-Cais.command` and [tell us](https://github.com/antufelipe/cais/issues).
- Don't turn off Gatekeeper or any other protection of the system to use Cais. On a Mac managed by your company, ask the IT team first.

### Update or remove

Your projects, tabs, settings and history index are in `~/Library/Application Support/Cais`, outside the folder of the program. Updating or removing Cais doesn't touch them.

- **To update**, when there is a newer package for Mac, close Cais, unpack the new version and run `sh Iniciar-Cais.command --atalho` in its folder. `Cais.app` now points to the new one, and you can delete the old folder.
- **To remove**, close Cais and delete its folder and `~/Applications/Cais.app`. If you don't want your data anymore, delete `~/Library/Application Support/Cais` too.

## What works

"Seen on a Mac" means a person or the test suite checked it on that one computer.

| Part | Seen on a Mac |
|---|---|
| Installing with the lines above, `Cais.app`, and its notice when the folder was moved | yes |
| Window, adding a project, tabs with zsh | yes |
| Closing a tab ends what was running in it | yes |
| Cmd+T, Cmd+W, Cmd+K and Cmd+Shift+F | yes. The other shortcuts were tested only in a browser that says it is a Mac |
| Claude Code: a new conversation, its state in the sidebar (free, working, waiting for you) and its automatic title; resuming a conversation | yes |
| Database and keys readable only by you | yes |
| Reopening Terminal tabs in the same folder, and Cmd+Q ending everything | yes |
| Dock badge and bounce, notifications | not yet |
| Voice | not yet |
| Codex, Cursor and Gemini | not yet |

## What doesn't work

| Feature | Why |
|---|---|
| Clicking a notification to open the tab | `cais://` links need a signed app on macOS. Notifications appear with the name **Script Editor** |
| Remembering the position of the window | it opens at the default size |
| Moving a tab to its own window | it works, but stray `%` signs of zsh can stay above the prompt |
| Shells other than zsh | Cais only knows how to follow zsh. Your default shell can be another one |
| Checked versions of the voice packages | the list with hashes (`co/voz.lock`) is for Windows. On a Mac the three main versions are fixed and `pip` chooses the rest |

## What is different from Windows

| Topic | On macOS |
|---|---|
| Shortcuts | Cmd instead of Ctrl. Ctrl+Tab and Ctrl+Space stay the same. [Keyboard shortcuts](shortcuts.md) lists the Windows ones |
| Groups and Home | Ctrl+Option+1 to 9 and Ctrl+Option+0, because Option with a digit types characters on many keyboards |
| In the terminal | Ctrl always goes to the program: Ctrl+C interrupts, Ctrl+V is the agent's. Cmd+C copies and Cmd+V pastes. Copied files and images become attachments |
| Data (`<data>`) | `~/Library/Application Support/Cais` |
| Attachments | `<data>/anexos` |
| Shell of the tabs | zsh as a login shell, with your own `.zshrc`, history and theme |
| `PATH` | an app opened from Finder doesn't get the `PATH` of your terminal, so Cais asks your shell for it when it starts |

A project can be added through a link, and on macOS `/tmp` and `/var` already are links. Agents report the folder the link points to, so Cais treats both paths as the same project.

## Security

- The database, keys, hook files and `instancia.json` are created readable only by you (`0600`, folders `0700`). If Cais can't guarantee that, it stops with an error instead of writing.
- Keys go to other programs through the environment or a protected file, never in the command line, which any program can read with `ps`.
- A program already running as your user can read what you can read, as on Windows.
- The Python packages have exact versions, each one checked by SHA-256 ([`packaging/requirements-mac.lock`](../packaging/requirements-mac.lock)). Voice is the exception, as said above.
- Network, telemetry and what the agents send are the same as in [Cais and security software](security-software.md#network). The process names and folders of that page are the Windows ones.

## For developers

From a clone, use `sh Iniciar-Cais.command` in the same way. If Finder says you don't have permission to open it, run `chmod +x Iniciar-Cais.command` once. To run the tests:

```sh
.venv/bin/python -m pip install -r requirements.txt   # adds the test client
.venv/bin/python -m unittest discover -s tests -t .
```

To open the app with separate data, for a test, without touching yours:

```sh
open -n --env CO_DATA_DIR="$HOME/cais-test" ~/Applications/Cais.app
```

`tests/test_unix.py` opens real zsh terminals with made-up agents. Passing on Linux doesn't prove that something works on a Mac. `.github/workflows/mac-tests.yml` runs the suite on a GitHub Mac. It is started by hand and publishes nothing.

### The package

It is the source code of the tag, made by git, with no build step:

```sh
git -c core.autocrlf=false archive --format=tar.gz --prefix=cais-macos-2.3.0/ -o cais-macos-2.3.0.tar.gz v2.3.0
```

`git get-tar-commit-id` shows the commit it came from. Test that file on a Mac and publish the same one.

To change the versions of the packages, update `packaging/requirements.lock` first (see [Building from source](building.md#packaging-the-installer)) and then run `python packaging/travar.py --mac`, which works on any system.

### What is missing for a signed app

`packaging/mac/montar_app.py --runtime <folder>` puts Cais and a relocatable Python in `dist/Cais.app`. This mode was never run on a Mac. To give that app to other people, what is missing is:

1. **A relocatable Python** with a checked origin and hash, for each processor type.
2. **A signature**: a *Developer ID Application* certificate, from the Apple Developer Program (paid, yearly). Every executable and library inside the app has to be signed, from the inside out, with `codesign --options runtime --timestamp`. With the hardened runtime, the microphone needs the `com.apple.security.device.audio-input` entitlement, and packages installed later by the voice feature probably need `com.apple.security.cs.disable-library-validation`.
3. **Notarization**: `xcrun notarytool submit --wait` and then `xcrun stapler staple`.
4. **A test on a clean Mac**, downloading the app from the browser.
