# The `cais://` protocol

*No GIF: the Windows registry and the toast click don't show in a page capture.*

## What it is

A Windows protocol of its own (`cais://aba/<id>`) that brings Cais forward on a tab. It is what makes a click on a [Windows toast](notifications.md) open the tab that called.

## Why

Without it, the toast tells you a conversation needs you, but the click only dismisses it and you still hunt for the window and the tab. With it, one click and you are in the right terminal.

## How to register

The installer offers it as an option ("Register the cais:// link") and removes it on uninstall. When running from source, in the repository root, in PowerShell:

```powershell
.\Iniciar-Cais.cmd --atalho
```

This creates the "Cais" desktop shortcut and registers the protocol under `HKCU\Software\Classes\cais`: current user only, no admin. If you move the app folder, run the installer again (from source: `--atalho`). Every copy of Cais registers the same protocol, so the last `--atalho` run wins.

## How to remove

```powershell
.\Iniciar-Cais.cmd --remover-protocolo
```

This deletes the whole `HKCU\Software\Classes\cais` key and exits, without opening the app. It only deletes a `cais://` whose command has exactly the shape Cais writes; another program's registration with the same name is left alone. Delete the desktop shortcut like any shortcut.

## Security

- The registration points to the app's Python running `co\protocolo.py`, with the data folder. Nothing else is written to the registry.
- Any page or program can trigger a `cais://` link (the browser asks first). So the handler accepts **only** `cais://aba/` followed by 12 hexadecimal characters, checked by a regex over the whole URL; anything else is refused. **Nothing from the URL becomes a path, file or command.**
- The handler reads `instancia.json` in the data folder (port, key and process of the running Cais) and calls the local server on `127.0.0.1` with that key, which can do nothing but bring the window forward. The worst an outside link can do is bring Cais to the front.
- With no Cais open, the click opens Cais on that data folder, with no parameters. If the running Cais doesn't answer, the click doesn't open a second Cais next to it.
- The toast only carries the link when the registration points to this handler and to the data folder of the instance raising it. Otherwise the click only dismisses the toast.

Implementation details are in [Architecture](architecture.md#security).
