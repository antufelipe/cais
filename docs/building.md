# Building from source

## Requirements

- Windows 10 or 11 with WebView2 (built into Windows 11 and Edge). Cais uses ConPTY (`pywinpty`) and only runs on Windows.
- Python 3.12 or newer on the `PATH` (`python` or `py`).
- At least one agent on the `PATH` to open conversations: `claude`, `codex`, `cursor-agent` or `gemini`. Without one, the app opens but agents show as "not found" (the Terminal still works).
- `git` is optional: only [Check against git](git-check.md) uses it.

## Set up and run

From a PowerShell prompt:

```powershell
git clone https://github.com/antufelipe/cais
cd cais
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

`app.py` opens the native window. `app.py --browser` opens the app in your default browser instead (handy for F12 debugging), and `--port 8765` pins the port (default: any free port).

The voice packages (faster-whisper, sounddevice, rapidfuzz) are not in `requirements.txt`: the app installs them on demand into `<data>\voz\pacotes` when you turn voice on.

## macOS (experimental)

Cais also runs on macOS. Each tab opens your `zsh` (with your own `~/.zshrc`) instead of PowerShell, the terminals use the Unix pty (`ptyprocess`) and the window uses WKWebView. Data lives in `~/Library/Application Support/Cais` (or `CO_DATA_DIR`).

```bash
git clone https://github.com/antufelipe/cais
cd cais
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

`CO_SHELL` picks another shell for the tabs (it must read `$ZDOTDIR/.zshrc`, so zsh is the supported one). Not available on macOS yet: Windows toasts and taskbar badge, the `cais://` protocol, pasting images from the clipboard, and the PowerShell launchers. Many tests still assume Windows (PowerShell command lines, case-insensitive paths).

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t .
```

The tests open no real PTY or agent and run on Windows only (`pywinpty`).

Toolkit manifest check (needs Claude Code):

```powershell
claude plugin validate toolkit
```

## Optional PowerShell launchers

Two scripts at the repository root do the venv and `pip install` for you:

| Script | Use | Options |
|---|---|---|
| `Iniciar-Cais.ps1` (or double-click `Iniciar-Cais.cmd`, which needs no execution policy change) | everyday use, native window, no console; copies the database of an older install on first run | `-Atalho` creates a "Cais" desktop shortcut and registers the [`cais://`](protocol.md) protocol (current user only, no admin) · `-RemoverProtocolo` removes that registration and exits · `-Console` opens with a console to see errors · `-Navegador` opens in the browser |
| `iniciar.ps1` | development | `-Browser` opens in the browser · `-Port 8765` fixed port · `-Testes` runs the test suite and exits |

`Iniciar-Cais.ps1` sets the data folder to `%LOCALAPPDATA%\Cais` unless `CO_DATA_DIR` is set, and reinstalls dependencies only when `requirements.txt` changes. `iniciar.ps1` runs `pip install` on every start and lists the agents it found.

If PowerShell blocks a script, run once `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or use the `.cmd`.

## Where to look next

- [Architecture](architecture.md): how the pieces fit, internal names, API, database and modules.
- [Technical details](technical-details.md): environment variables and limitations.
- The product name lives in one place: `config.NOME_PRODUTO` / `config.TAGLINE` (the front end repeats it in `index.html` and the window title).

## Packaging the installer

`packaging\build.ps1` produces `dist\Cais-Setup-<version>.exe`, the same installer published on [Releases](https://github.com/antufelipe/cais/releases). The version comes from `co/__init__.py` (`__version__`).

Extra requirements:

- A host Python with the **same major.minor** as the bundled runtime (default `-PythonVersion 3.14.7`, so Python 3.14). It is only used to `pip install` the dependencies into the runtime, because the compiled wheels must match.
- [Inno Setup 6](https://jrsoftware.org/isinfo.php): `winget install JRSoftware.InnoSetup` (per-user install works).

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# options: -PythonVersion 3.14.7   -SkipInstaller (stage only)   -Iscc <path to ISCC.exe>
```

What the script does:

1. Downloads the official Python *embeddable* package from python.org (cached in `packaging\.work\cache`) and enables `site-packages` and the app folder in its `._pth` file.
2. Installs `requirements.txt` (minus `httpx`, which is test-only) plus `pip` into that runtime. `pip` stays because voice installs its packages on demand.
3. Copies `app.py`, `hook_entry.py`, `co\`, `static\`, `toolkit\`, `assets\` and `LICENSE`, runs an import smoke test with the bundled runtime, and compiles `packaging\cais.iss`.

Why not PyInstaller: Cais starts real `python.exe` / `pythonw.exe` processes for the tunnel MCP server, the `cais://` handler and the Claude Code hooks, and `pip` for voice. A frozen executable can't do that, so the installer ships a private Python instead (about 19 MB compressed).

What the installer does: installs per user (no admin) to `%LOCALAPPDATA%\Programs\Cais`, creates a Start menu shortcut (desktop optional), and optionally registers `cais://`. Uninstalling removes the program and its `cais://` registration only if it points to this copy. Your data in `%LOCALAPPDATA%\Cais` is kept.

### Automated builds

`.github/workflows/release.yml` runs on GitHub Actions (Windows runner). Pushing a tag `v*` runs the tests, builds the installer and attaches it to the GitHub Release for that tag. A manual run (**Actions → Build installer → Run workflow**) keeps the installer as a downloadable artifact.
