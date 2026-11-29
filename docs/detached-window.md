# Detached window

![Detaching the Checkout group into its own window and bringing it back](img/janela-destacada.gif)

## What it is

A group (or a tab) can leave the main window and go to a **window of its own**, with just its grid. The terminals don't restart: they keep running on the same server.

## Why

Use a second monitor: the "Checkout" group stays open on the side while the main window carries on with the other tabs.

## How to use it

- **Detach:** **Ctrl+Shift+D**, the **Open in new window** button on the tab card, the group's ▾ menu or the [palette](command-palette.md) ("detach").
- In the main window, the group's place shows that **"Checkout" is in a separate window**, with **Go to window** and **Bring back**. The group chip gets an external-window icon.
- **Bring back:** **Ctrl+Shift+D** inside the detached window, or **Bring back** in the main one. The separate window closes and the terminals keep running in the main window.

## Details and limits

- The detached window has its own alerts: its title shows `(N)` only for the group's tabs, and its taskbar button flashes for them (see [Notifications](notifications.md)).
- F5 in the detached window reloads it with the same group.
- In browser mode, the detached window is a pop-up: the browser may block it (the app tells you to allow pop-ups). Truly closed, the group returns to the main window after 4 s. Another browser or tab won't find that window again.
- When Cais reopens, a group that was detached opens detached again, native window only (see [Pick up where you left off](restore-session.md)).

> About the capture: the GIF shows browser mode (a browser pop-up window), not the native window, with caption frames between windows.
