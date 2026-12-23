# Notifications and sounds

*No GIF: Windows toasts and the taskbar button don't show in a page capture.*

## What it is

The signals that leave the Cais window when a conversation changes state and you **aren't looking**: the taskbar button flashes, a badge counts the tabs, a Windows toast appears and a short sound plays. Inside the window, the permanent signal is Departures and the `(N)` in the title.

## Why

You can work in another program while the agents run. When one of them stops on a permission prompt, Cais calls you, once, without nagging.

## When it alerts

| Situation | What happens (with the app out of focus) |
|---|---|
| `WAIT` or `ERROR` | the window's taskbar button flashes until the window gets focus, and a Windows toast appears. Entries less than 1.5 s apart become a single toast ("3 conversations are waiting on you") |
| `READY` | one grouped toast after 10 s, at most one every 30 s. Never flashes |
| `WAIT`/`ERROR` unanswered for 5 min | **one** reminder, a new flash and the sound. After that, silence |

- **Taskbar badge:** the number of tabs that need you (the same `(N)` as the title), drawn over the icon. Native window only.
- **Inside the app:** a sticky "N conversations are waiting on you" notice, with **Next** (**Ctrl+Shift+A**), shows when the tab is out of view.
- **Clicking the Windows toast:** brings Cais forward **on the tab that called** (in a grouped toast, the first one). This needs the `cais://` protocol registered: see [`cais://` protocol](protocol.md). Without it, the click only dismisses the toast.

## Sounds

Two sounds synthesized on the fly, no audio files: a short two-note bell for "needs you" and a low wood knock for "finished". In **Preferences › Sound and alerts**, each can be Off, Only when the app is out of focus or Always, with **Play** and volume. Default: "needs you" only when out of focus; "finished" off. At most one sound every 4 s.

## Details and limits

- The usage limit is not an error: a tab in `LIMIT` doesn't flash or send a toast. It only alerts if the limit is back and the conversation didn't resume. See [Tab states](tab-states.md#the-usage-limit).
- Each [detached window](detached-window.md) counts and flashes only for its own tabs.
- The Windows toast is always silent: the sound is Cais's own.
- With notifications turned off in Windows, only the flash remains.
- In browser mode there are no Windows toasts: in **Preferences › Sound and alerts** you can allow browser notifications, with the same grouping.

## Privacy and registry

- The toast carries the tab title and the start of the agent's request; the text stays on your machine, in the Windows notification center.
- So that Windows shows the Cais name and icon in the toast, the app writes, on the first notification and only if Windows accepts notifications, the key `HKCU\Software\Classes\AppUserModelId\Cais.App` (name and icon, current user only, no admin). Cais doesn't delete this key by itself; to remove it by hand, with the app closed:

  ```powershell
  Remove-Item -Path "HKCU:\Software\Classes\AppUserModelId\Cais.App" -Recurse
  ```
