# Changelog

[繁體中文](CHANGELOG.zh-TW.md)

What changed in each version, newest first. Only the newest version is maintained.

## 2.0.0 (2026-12-26)

Puppeteer is now a Mac app with its own installer and its own window.

**Added**

- An installer, `Puppeteer-2.0.0.pkg`, for Apple Silicon and macOS 13 or later. Python and everything else is inside the app, so the terminal is no longer needed.
- The panel opens in Puppeteer's own window instead of a browser tab. Closing the window does not stop scripts or schedules. Click the Dock icon to show it again.
- Uninstall, Restart and Quit at the bottom of the Settings page. Uninstall can also delete your scripts, schedules and settings.
- When another copy of Puppeteer is still running, the app offers to close it and carries on.
- This changelog.

**Changed**

- **Side by side** arranges Puppeteer's own window next to the app windows.
- What you do in Puppeteer's own window is never synced to the windows behind it.
- In the app, macOS permissions belong to Puppeteer instead of the terminal. Allow them again after every update.

Running from source with `bash start.sh` still works and still uses the browser.

## 1.0.4 (2026-12-26)

**Changed**

- New logo: a golden bar with three gems on strings, in the panel, the browser tab and the README.

## 1.0.3 (2026-12-26)

**Added**

- A logo of its own for the panel, the browser tab and link previews.
- `.gitignore`, so files made while running are not committed.

## 1.0.2 (2026-12-26)

**Added**

- AI agent: describe a task, and an AI operates the chosen windows by looking at the screen. Works with a Claude or ChatGPT subscription, or an API key for Claude, ChatGPT or Gemini.
- The AI remembers your answers and earlier tasks, so it does not ask the same thing again.
- A finished AI run can be saved as a script.
- A **?** beside settings that explains what each one does.
- The Apache License 2.0.

**Changed**

- The Chinese files are now named `zh-TW` instead of `zh-Hant`.

## 0.9.4 (2026-12-25)

**Added**

- A delay between runs in minutes and seconds, and running for a set time or endlessly.
- Every script remembers how you last ran it, including the windows.
- Schedule intervals in hours, minutes and seconds, and a time for the first run.
- Pictures in the README, and English as its main language.

**Changed**

- Scripts and schedules keep going while a window is covered or on another desktop. A minimized window is opened again, and a closed one is waited for.

## 0.9.3 (2026-12-25)

The first version on GitHub.

- Sync clicks, drags and scrolling from one window to the others.
- Record scripts, sort them into folders, combine them, and replay them in one or more windows.
- Run scripts once, at set times or at intervals.
- Wait for an image before going on.
- English and Traditional Chinese, four themes, four fonts and four text sizes.
