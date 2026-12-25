<p align="center"><img src="puppeteer/assets/crest-main.webp" width="110" alt=""></p>

<h1 align="center">Puppeteer</h1>

<p align="center"><b>One pair of hands. Every window moves.</b></p>

<p align="center"><a href="README.zh-Hant.md">繁體中文</a></p>

<p align="center"><img src="docs/images/en/home.webp" alt="The Puppeteer home page"></p>

Control several Mac app windows at the same time, record and replay scripts, keep them in folders, schedule them to run by themselves. It works on ordinary Mac windows, so it is not tied to one program: games, emulators such as BlueStacks Air, browsers and everyday apps can all be used.

> Real-device testing so far has been with BlueStacks Air. Not every app accepts background clicks. For a new app, run **Auto test** first, and use **Foreground** if no background method works.

## Screenshots

The windows and scripts shown are sample data. Click a picture to enlarge it.

<table>
<tr>
<td width="50%" valign="top"><a href="docs/images/en/sync.webp"><img src="docs/images/en/sync.webp" alt="Sync"></a><br><b>Sync</b><br>Click, drag or scroll in the main window, and every following window does the same.</td>
<td width="50%" valign="top"><a href="docs/images/en/scripts.webp"><img src="docs/images/en/scripts.webp" alt="Scripts"></a><br><b>Scripts</b><br>Sort scripts into folders and run them in any windows. Each script remembers how you last ran it.</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="docs/images/en/record.webp"><img src="docs/images/en/record.webp" alt="Record"></a><br><b>Record</b><br>Pick a window, play through it once, and it becomes a script.</td>
<td width="50%" valign="top"><a href="docs/images/en/combine.webp"><img src="docs/images/en/combine.webp" alt="Combine"></a><br><b>Combine</b><br>Join several scripts into one and run it in one go.</td>
</tr>
<tr>
<td width="50%" valign="top"><a href="docs/images/en/schedule.webp"><img src="docs/images/en/schedule.webp" alt="Schedule"></a><br><b>Schedule</b><br>Set times or an interval, and scripts run by themselves.</td>
<td width="50%" valign="top"><a href="docs/images/en/settings.webp"><img src="docs/images/en/settings.webp" alt="Settings"></a><br><b>Settings</b><br>Themes, fonts, text size, language and how clicks are delivered.</td>
</tr>
</table>

## Install and start

You need a Mac and Python 3.9 or later. In Terminal:

```bash
cd PUPPETEER
bash start.sh
```

The first run sets up its own environment and installs what it needs. After that it starts right away and opens the control panel at `http://127.0.0.1:8777/`.

To manage the environment with mamba instead:

```bash
mamba create -n puppeteer python=3.12 -y && mamba activate puppeteer
pip install -r requirements.txt
python -m puppeteer
```

To try the panel without touching any real window: `bash start.sh --demo`

## Updating

Replace the `PUPPETEER` folder with the new one and run `bash start.sh`. Scripts, schedules and settings are stored elsewhere and are not affected.

Up to 0.9.2 the program folder was called `multipilot`. The first start of the new version copies your scripts, schedules and settings over and leaves the old ones as they were. Once you see that everything is there, you can delete the `multipilot` folder.

## Permissions

The panel lists any missing permission at the top. In System Settings → Privacy & Security, allow the **terminal app** you use (Terminal, iTerm or another):

| Permission | Used for |
|---|---|
| Accessibility | Sending clicks and arranging windows |
| Input Monitoring | Reading what you do in the main window |
| Screen Recording | Auto test and waiting for images |

Then **quit the terminal completely** (Command + Q) and start again.

## Pages

Use the bar on the left to switch pages. Each feature lives on its own page, and **Stop all** stays in the bar.

| Page | What it has |
|---|---|
| Home | What the tool does, with shortcuts to each feature |
| Sync | One card per window. The golden crown is the main window, colored gems follow, dark ones do not. Click a card to toggle following |
| Record | Choose a window and record a new script. Click **Show steps** to see each one |
| Scripts | Keep scripts in folders, pick windows to run in, watch progress, and open the steps when you want to adjust them |
| Combine | Join several scripts into one |
| Schedule | Set a time or an interval, and a script runs by itself in the windows you pick |
| Log | The full log, with a filter for problems |
| Settings | Theme, font, text size, language, delivery method, shortcuts, permissions |

The panel does not keep capturing your windows. It only takes pictures when you pick an image to wait for or run the auto test.

## Appearance

In Settings you can choose:

- **Theme:** System, Light, Dark or Night hall.
- **Font:** Standard, Rounded, Kai or Serif.
- **Text size:** Small, Normal, Large or Extra large.

<table>
<tr>
<td width="33%" align="center"><a href="docs/images/en/sync.webp"><img src="docs/images/en/sync.webp" alt="Night hall"></a><br>Night hall</td>
<td width="33%" align="center"><a href="docs/images/en/theme-light.webp"><img src="docs/images/en/theme-light.webp" alt="Light"></a><br>Light</td>
<td width="33%" align="center"><a href="docs/images/en/theme-dark.webp"><img src="docs/images/en/theme-dark.webp" alt="Dark"></a><br>Dark</td>
</tr>
</table>

## First use: run the auto test

1. Open the app windows you want to control. For BlueStacks Air, use its multi-instance manager.
2. On the Sync page, choose the app at the top right, click **Make main** on one window and **Follow** on the others, or just click **All follow**.
3. Click **Side by side** to put the app windows on the left and the panel on the right, so nothing overlaps.
4. In Settings, click **Auto test**, then click a button in the picture that opens a new screen, such as a menu.

The tool tries three background methods and one foreground method in turn. It stops as soon as the screen reacts, picks that method and remembers it. Every result is written to the Log.

| | Background | Foreground |
|---|---|---|
| What happens | All windows move at once | After you release the mouse, windows are done one by one |
| Your mouse | Stays free | Is used while it runs |
| Compatibility | Depends on the app | Better |

## Sync

Click **Start sync** or press `Control + Option + S`. Clicks, drags and scrolling in the main window now happen in every following window.

## Record and run scripts

1. Open the Record page, choose a window, type a name if you like, and press the red button or `Control + Option + R`. Do the actions in that window, then press it again to stop. You can also name the script afterwards.
2. Click **Go to run**, tick one or more windows and run it. Different windows can run different scripts at the same time.
3. Each script remembers how you last ran it, including the windows you ticked:

   | Setting | What it does |
   |---|---|
   | Repeat | A set number of times, a set time (the run in progress is finished first), or endless |
   | Delay between runs | How many minutes and seconds a window waits after one run before it starts the next |
   | Speed | 0.5× to 2× |
   | Stagger windows | Shown when two or more windows are ticked. Makes them start one after another instead of together |

4. To fine-tune a script, click **Show steps** to change waits and order, or delete steps. Steps stay folded until you open them, and your choice is remembered.

**Add a wait for an image.** Windows load at different speeds, so replaying by time alone can tap the wrong thing. Click **Show steps**, choose where to insert, click **Add wait for image**, and drag a box around the button to wait for. Each window then waits for that button before going on.

**Stop everything:** `Control + Option + X`

## Folders for scripts

- Click **New folder** on the Scripts page, then drag scripts onto it, or use the folder menu next to the script's name.
- Click a folder to fold or unfold it. Point at it to see **Rename** and **Delete**.
- Deleting a folder keeps its scripts. They move to **Unsorted**.
- Once there are folders, the Record page asks where to save new scripts, and the menus on the Combine and Schedule pages are grouped.
- Moving and renaming do not affect schedules or combined scripts.

## Combined scripts

1. On the Combine page, click scripts in the order they should run. The same one can be added more than once.
2. Name it, set how many seconds to wait before each part, and click **Create combined script**.
3. Afterwards you can change the repeats, wait and order of each part, and insert waits or a wait for an image in between.

- Parts are linked to the original scripts, so editing one updates every combined script that uses it.
- A script that is in use cannot be deleted until it is removed from the combined script.
- Exporting a combined script takes the scripts it uses along.
- When a wait for an image is set to start over, only that part is repeated.
- Record every part so that it starts and ends on the same screen. Then they join without mistakes.

## Schedule

On the Schedule page, choose a script, tick one or more windows, choose when, then click **Add schedule**. The run settings start out as you last used them for that script.

| When | Use it for |
|---|---|
| Once | One date and time. It turns itself off afterwards |
| Set times | One or more times a day, on the days of the week you choose |
| At intervals | Every so many hours, minutes and seconds, at least 10 seconds. The first run can be right away or at a time you choose |

- **Keep the program open and the Mac awake.** Turn on **Keep the Mac awake while something is scheduled** to stop the Mac and its display from sleeping on their own. Closing the lid or choosing Sleep still stops it.
- **Two kinds of interval.** *At intervals* counts from the start of one run to the start of the next. *Delay between runs* is the wait after each run when one schedule repeats the script several times.
- If a run is still going when the next one is due, the next one is skipped.
- A run that is more than 2 minutes late is marked as missed and is not made up for later.
- If a window is still running another script, the schedule waits up to 30 minutes, then skips that run.
- Windows are recognized by app and title, so they are found again after the app was reopened. Give each window a different name. If some are not open, the script runs in the others and the log says so.
- A script used by a schedule cannot be deleted until the schedule is.

## When a window goes away

Scripts and schedules keep going when a window is covered, moved away or closed in the middle of the work:

| The window is | What happens |
|---|---|
| Covered, or on another desktop | Work goes on as usual |
| Minimized to the Dock, or hidden | The window is opened again and work goes on from the same step |
| Closed | The current run ends. If more runs are left, the script waits up to 30 minutes. After you reopen a window with the same name, it gets at least 1 minute to load, then the next run starts |

Sync does not open minimized windows by itself. Closing the panel's browser tab does not stop anything, but the program in the terminal has to stay open.

## Language

Choose a language in Settings. To add one, copy `puppeteer/locales/en.json`, name it with the language code, and translate the values. It appears in the menu after a restart.

## Safety

- In foreground mode, the tool checks before every click that the spot really belongs to the target window. If it is covered, nothing is clicked and the log says so.
- Typing is not synced or recorded unless you turn it on in Settings. When on, what you type is saved in the script file, so turn it off before entering a password.
- The panel only accepts connections from this computer. Nothing is sent to the internet.
- Scripts are stored in `~/Library/Application Support/Puppeteer`, one JSON file each, and survive updates.

## When something does not work

**The other windows lag behind.** The Sync page shows the delay of the tool itself, and the Log shows how many milliseconds each click took, usually under 10. If that number is small, the app itself is loading or waiting for the network. Wait for the following windows to catch up, or use a script with a wait for an image.

**Windows slow down when covered.** macOS can slow down apps you cannot see. There are two ways around it:

1. **Side by side:** every window stays visible, so nothing is slowed down. If the screen is too small, the windows shrink to fit.
2. **Keep full speed when covered**, in Settings: turns off macOS power saving for that app. Quit and reopen the app for it to take effect. It uses a little more power, and unticking it restores the default.

**Nothing happens.** The top lines of the Log say how many windows a click was sent to, or why it was not sent. Run **Auto test** again with another button that opens a new screen.

## Known limits

- After the program starts, look once at the desktop that holds your app windows, so that they are known. If an app slows down while it is on another desktop, turn on **Keep full speed when covered** in Settings.
- Pinch and other multi-touch gestures are not supported.
- On the Sync page, a window that was closed and reopened counts as a new window. Tick it again.
- Background delivery relies on private macOS interfaces and may stop working after a major system update. Foreground mode is the fallback.
- Some apps and many games forbid multiple accounts or automation. Check the terms of the app first.

## Development

`python -m pytest tests` tests syncing, recording and replaying on a simulated desktop. It does not need macOS, but install `pytest` first.

## Licenses

The bundled fonts Noto Serif TC, Huninn and LXGW WenKai TC use the SIL Open Font License 1.1. See `puppeteer/assets/FONT-LICENSES.txt`.
