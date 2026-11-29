# Splash screen

![The animated Cais splash, in real time](img/splash.gif)

## What it is

The opening screen with the logo and the tagline ("Where your AI agents dock."), shown while the app finishes starting.

## Why

It covers the seconds while the local server and the UI get ready, instead of showing a blank window or one assembling piece by piece.

## How it works

- It shows once per app launch: not on F5, not in detached windows.
- It stays at least 2 s, so the animation finishes and the tagline can be read, and leaves when the app says it's ready. If startup is slow or fails, it leaves anyway after 6 s, so it never traps the screen.
- It follows the language chosen in [Preferences](preferences.md).
- With "reduce motion" on in Windows, it shows the final frame still, with just the fade.

[Restoring tabs](restore-session.md) starts right after, with the window already visible.
