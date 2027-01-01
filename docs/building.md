# Building from source

## Requirements

- Windows 10 or 11 with WebView2 (built into Windows 11 and Edge). On a Mac, follow [Cais on macOS](macos.md#for-developers) instead.
- Python 3.12 or newer on the `PATH` (`python` or `py`).
- At least one agent on the `PATH` to open conversations: `claude`, `codex`, `cursor-agent` or `gemini`. Without one, the app opens but agents show as "not found" (the Terminal still works).
- `git` is optional. [Check against git](bordo.md#check-against-git) needs version 2.31 or newer.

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

The voice packages (faster-whisper, sounddevice, rapidfuzz) are not in `requirements.txt`: the app installs them on demand into `<data>\voz\pacotes` when you turn voice on. On Python 3.14 x64 (the installer's) it installs exactly what is in `co/voz.lock`, checked by SHA-256. To update it, install the new versions with `pip install --target <dir>`, test them and run `python packaging/travar.py --voz <dir>`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -t .
```

On Windows the tests open no real PTY or agent. On macOS and Linux, `tests/test_unix.py` opens real zsh terminals with made-up agents. Tests that only make sense on one system are skipped on the others, with the reason in the output.

Toolkit manifest check (needs Claude Code):

```powershell
claude plugin validate toolkit
```

## Launchers

Two scripts at the repository root do the venv and `pip install` for you:

| Script | Use | Options |
|---|---|---|
| `Iniciar-Cais.cmd` (double-click it; it runs `cais.py`) | everyday use, native window, no console and no PowerShell on the way | `--atalho` creates a "Cais" desktop shortcut and registers the [`cais://`](tab-states.md#click-a-notification-to-open-the-tab) protocol (current user only, no admin) · `--remover-protocolo` removes that registration and exits · `--console` opens with a console to see errors · `--navegador` opens in the browser |
| `iniciar.ps1` | development | `-Browser` opens in the browser · `-Port 8765` fixed port · `-Testes` runs the test suite and exits |

`cais.py` sets the data folder to `%LOCALAPPDATA%\Cais` unless `CO_DATA_DIR` is set, and reinstalls dependencies only when `requirements.txt` changes. `iniciar.ps1` runs `pip install` on every start and lists the agents it found. `Iniciar-Cais.ps1` still works and does the same as the `.cmd`.

On the first run, `Iniciar-Cais.cmd` also copies the database of an old "Centro de Operações" install (`%LOCALAPPDATA%\CentroOperacoes\centro.db`), if there is one. The original stays untouched.

If PowerShell blocks `iniciar.ps1`, run once `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Where to look next

- [Architecture](architecture.md): how the pieces fit, internal names, API, database and modules.
- [Local API](api.md) and [environment variables](configuration.md#environment-variables).
- The product name lives in one place: `config.NOME_PRODUTO` / `config.TAGLINE` (the front end repeats it in `index.html` and the window title).

## Packaging the installer

`packaging\build.ps1` produces `dist\Cais-Setup-<version>.exe`, the same installer published on [Releases](https://github.com/antufelipe/cais/releases). The version comes from `co/__init__.py` (`__version__`).

Extra requirements:

- A host Python with the **same major.minor** as the bundled runtime (default `-PythonVersion 3.14.11`, so Python 3.14). It is only used to `pip install` the dependencies into the runtime, because the compiled wheels must match.
- [Inno Setup 6](https://jrsoftware.org/isinfo.php): `winget install JRSoftware.InnoSetup` (per-user install works).

```powershell
.\packaging\build.ps1
# options: -SkipInstaller (stage only)   -Iscc <path to ISCC.exe>
```

What the script does:

1. Downloads the official Python *embeddable* package from python.org (cached in `packaging\.work\cache`) and enables `site-packages` and the app folder in its `._pth` file.
2. Installs the packages of `packaging/requirements.lock` into that runtime: exact versions, each one checked by SHA-256. To update them, install and test the new versions in `.venv` and run `python packaging/travar.py` (`--check` lists known vulnerabilities). `pip` stays because voice installs its packages on demand.
3. Copies `app.py`, `hook_entry.py`, `co\`, `static\`, `toolkit\`, `assets\` and `LICENSE`, runs `packaging/smoke.py` with the bundled runtime (imports, the local server over HTTP and WebSocket, a real terminal, an offline `pip install`, and no executable or compiled library outside the known lists), and compiles `packaging\cais.iss`.

Why not PyInstaller: Cais starts real `python.exe` / `pythonw.exe` processes for the tunnel MCP server, the `cais://` handler and the Claude Code hooks, and `pip` for voice. A frozen executable can't do that, so the installer ships a private Python instead (about 19 MB compressed).

What the installer does: installs per user (no admin) to `%LOCALAPPDATA%\Programs\Cais`, creates a Start menu shortcut (desktop optional), and optionally registers `cais://`. Uninstalling removes the program and its `cais://` registration only if it points to this copy. Your data in `%LOCALAPPDATA%\Cais` is kept.

### Automated builds

`.github/workflows/release.yml` runs on GitHub Actions (Windows runner). Pushing a tag `v*` runs three jobs: **test** (read-only token), **build** (read-only on the repository, only the hash-locked packages and the Inno Setup that comes with the runner) and **publish**, the only one that can write, which checks the installer's hash and attaches it to the GitHub Release for that tag, with `SHA256SUMS.txt` and a signed attestation of the commit and workflow that built it (`gh attestation verify <file> --repo antufelipe/cais`). A manual run (**Actions → Build installer → Run workflow**) keeps the installer as a downloadable artifact.
