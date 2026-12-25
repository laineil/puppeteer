# Puppeteer

One pair of hands, every window moves. Control several windows of the same app at once on a Mac, record and replay scripts, keep them in folders, and schedule them to run by themselves. Made for BlueStacks Air multi-instance windows, and works with other Mac apps too.

[繁體中文](README.md)

## Install and start

You need Python 3.9 or later. In Terminal:

```bash
cd PUPPETEER
bash start.sh
```

The first run sets up its own environment and installs what it needs. After that it starts right away and opens the control panel at `http://127.0.0.1:8777/`.

To try the panel without touching any real window: `bash start.sh --demo`

## Updating

Replace the `PUPPETEER` folder with the new one and run `bash start.sh`. Scripts, schedules and settings are stored elsewhere and are not affected.

Up to 0.9.2 the program folder was called `multipilot`. The first start of the new version copies your scripts, schedules and settings over and leaves the old ones as they were. Once you see that everything is there, you can delete the `multipilot` folder.

## Permissions

The panel lists any missing permission at the top. In System Settings → Privacy & Security, allow the **terminal app** you use:

| Permission | Used for |
|---|---|
| Accessibility | Sending clicks and arranging windows |
| Input Monitoring | Reading what you do in the main window |
| Screen Recording | Auto test and waiting for images |

Then quit the terminal completely (Command + Q) and start again.

## Pages

Use the bar on the left to switch pages. Each feature lives on its own page, and **Stop all** stays in the bar.

| Page | What it has |
|---|---|
| Home | What the tool does, with shortcuts to each feature |
| Sync | One card per window. The golden crown is the main window, colored gems follow, dark ones do not. Click a card to toggle following |
| Record | Choose a window and record a new script. Click **Show steps** to see each one |
| Scripts | Sort scripts into folders, run them and see their progress. Tick one or more windows to run in. Open the steps when you want to adjust them |
| Combine | Join several scripts into one |
| Schedule | Set a time or an interval, and a script runs by itself in the windows you pick |
| Log | The full log, with a filter for problems |
| Settings | Theme, font, text size, language, delivery method, shortcuts, permissions |

The panel does not keep capturing the game. It takes a single picture only when you pick an image to wait for or run the auto test.

## Appearance

In Settings you can choose:

- **Theme:** System, Light, Dark or Night hall.
- **Font:** Standard, Rounded, Kai or Serif.
- **Text size:** Small, Normal, Large or Extra large.

## Sync

1. Open your windows with the BlueStacks Air multi-instance manager.
2. On the Sync page, click **Make main** on one window and **Follow** on the others, or just click **All follow**.
3. Click **Side by side** to put the game windows on the left and the panel on the right, then **Start sync** (`Control + Option + S`).

Clicks, drags and scrolling in the main window now happen in every following window.

If nothing happens in the other windows, click **Auto test** in Settings, then click a button in the picture that opens a new screen. The tool finds a delivery method that works and remembers it.

## Scripts

- **Record:** open the Record page, choose a window, type a name if you like, press the red button (`Control + Option + R`), do the actions in that window, then stop.
- **Edit:** click **Show steps** to change waits and order, or delete steps. Steps stay folded until you open them, and your choice is remembered. The small picture beside each step shows where it taps.
- **Wait for an image:** insert a wait for an image, then drag a box around a button in the picture. Each window waits for that button before going on, so slow loading does not cause wrong taps.
- **Combine:** open the Combine page, pick scripts in order, and set repeats and waits for each part. Parts are linked, so editing one updates every script that uses it.

**Stop everything:** `Control + Option + X`

## Folders for scripts

- Click **New folder** on the Scripts page, then drag scripts onto it, or use the folder menu next to the script's name.
- Click a folder to fold or unfold it. Point at it to see **Rename** and **Delete**.
- Deleting a folder keeps its scripts. They move to **Unsorted**.
- Once there are folders, the Record page asks where to save new scripts, and the menus on the Combine and Schedule pages are grouped.
- Moving and renaming do not affect schedules or combined scripts.

## Schedule

On the Schedule page, choose a script, tick one or more windows, choose when, then click **Add schedule**.

| When | Use it for |
|---|---|
| Once | One date and time. It turns itself off afterwards |
| Set times | One or more times a day, on the days of the week you choose |
| At intervals | Every few minutes or hours, counted from when you save it |

- **Keep the program open and the Mac awake.** Turn on **Keep the Mac awake while something is scheduled** to stop the Mac and its display from sleeping on their own. Closing the lid or choosing Sleep still stops it.
- A run that is more than 2 minutes late is marked as missed and is not made up for later.
- If a window is still running another script, the schedule waits up to 30 minutes, then skips that run.
- Windows are recognized by app and title, so they are found again after the game was reopened. Give each window a different name. If some are not open, the script runs in the others and the log says so.
- A script used by a schedule cannot be deleted until the schedule is.

## Covered windows

macOS can slow down apps you cannot see. There are two ways around it:

1. **Side by side:** every window stays visible, so nothing is slowed down. If the screen is too small, the windows shrink to fit.
2. **Keep full speed when covered**, in Settings: turns off macOS power saving for that app. Close and reopen the game windows for it to take effect. It uses a little more power, and unticking it restores the default.

## Language

Choose a language in Settings. To add one, copy `puppeteer/locales/en.json`, name it with the language code, and translate the values. It appears in the menu after a restart.

## Good to know

- In foreground mode, the tool checks before every click that the spot really belongs to the target window. If it is covered, nothing is clicked.
- Typing is not synced or recorded unless you turn it on in Settings. When on, what you type is saved in the script file, so turn it off before entering a password.
- The panel only accepts connections from this computer and sends nothing to the internet.
- Scripts are stored in `~/Library/Application Support/Puppeteer`.
- Windows must be on the current desktop and not minimized. Pinch and other multi-touch gestures are not supported.
- Background delivery relies on private macOS interfaces and may stop working after a major system update. Foreground mode is the fallback.
- Many games forbid multiple accounts or automation. Check the terms of the app first.

## Licenses

The bundled fonts Noto Serif TC, Huninn and LXGW WenKai TC use the SIL Open Font License 1.1. See `puppeteer/assets/FONT-LICENSES.txt`.
