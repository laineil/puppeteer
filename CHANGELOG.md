# Changelog

[繁體中文](CHANGELOG.zh-TW.md)

What changed in each version, newest first. Only the newest version is maintained.

## 2.5.0 (2026-12-31)

**Added**

- **Puppeteer behind**, a switch next to **Side by side**. The app windows get the whole screen and Puppeteer goes behind them, so the windows are larger on a small screen. Windows that were made small before grow again. Click an app window, and Puppeteer goes behind it again by itself.

## 2.4.0 (2026-12-31)

**Added**

- Groups on the Sync page. Split the windows into up to nine groups. Each one has its own main window, and only that group follows it. Start sync turns on all of them together.
- With several groups, the buttons for following and unfollowing say which group they change, and **Clear all groups** starts over.
- Minimize the windows of a group, or of all groups, to the Dock with one click and open them again the same way. **Side by side** opens them first when needed.
- With many windows open, swipe the cards on the Sync page sideways, drag them with the mouse, or use the arrows.
- A complete menu bar: Settings, Restart and Uninstall in the Puppeteer menu, and new Control, Go and Help menus with shortcuts.

**Changed**

- Permissions survive updates. The app is now signed with a fixed certificate, so macOS recognizes the next version as the same app. Allow them one last time after updating to 2.4.0.
- The window to record is now chosen separately, so recording no longer changes the main window for syncing.
- Clicking a card makes it the main window when none is chosen yet.

**Fixed**

- The Dock could go on showing the Chinese name of an older version.
- Window names were cut off on small cards.

## 2.2.0 (2026-12-31)

**Added**

- **Check for Updates** in the Puppeteer menu, and an Updates card in Settings. A newer version is downloaded from GitHub, checked, and its installer opens.

## 2.1.1 (2026-12-31)

**Added**

- **Unfollow all** on the Sync page, next to **All follow**. It clears every following window in one click and keeps the main window. If syncing is on, it stops.

**Changed**

- The app is called Puppeteer in the Dock, Finder and the menu bar in every system language. The panel still follows the language chosen in Settings.

**Fixed**

- **Side by side** and tiling could leave windows at different sizes when an app refused to get smaller. The real sizes are now checked, and all windows take the smallest size that every one of them accepts. If they do not all fit, they overlap a little and the main window stays fully visible.
- Windows that moved but answered slowly are no longer reported as windows that could not be moved.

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
