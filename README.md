<p align="center"><img src="puppeteer/assets/logo.webp" width="180" alt=""></p>

<h1 align="center">Puppeteer</h1>

<p align="center"><b>One pair of hands. Every window moves.</b></p>

<p align="center"><a href="README.zh-TW.md">繁體中文</a></p>

<p align="center"><img src="docs/images/en/home.webp" alt="The Puppeteer home page"></p>

Control several Mac app windows at the same time, record and replay scripts, keep them in folders, schedule them to run by themselves, or hand the work to an AI. It works on ordinary Mac windows, so it is not tied to one program: games, emulators such as BlueStacks Air, browsers and everyday apps can all be used.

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
<td width="50%" valign="top"><a href="docs/images/en/ai.webp"><img src="docs/images/en/ai.webp" alt="AI agent"></a><br><b>AI agent</b><br>Describe a task in a sentence, and an AI operates the windows by looking at the screen.</td>
</tr>
</table>

## Install

For Macs with Apple Silicon and macOS 13 or later. Python and everything else is inside the app.

1. Download `Puppeteer-<version>.pkg` from [Releases](https://github.com/laineil/puppeteer/releases/latest) and open it.
2. macOS says it could not verify the installer, because it is not registered with Apple. Choose **Done**, open System Settings → Privacy & Security, scroll down and choose **Open Anyway**. On macOS 13 and 14 you can also Control-click the file and choose **Open**.
3. Follow the steps and enter the password of your Mac.

Puppeteer then opens in its own window. From now on, open it from Applications. Closing the window does not stop your scripts and schedules: click the Dock icon to show it again. To stop everything, choose **Quit Puppeteer** from the menu bar or press Command + Q.

On an Intel Mac or an older macOS, use [the source code](#run-from-source) instead.

## Update

From 2.2.0 on, choose **Check for Updates…** in the Puppeteer menu, or **Check for updates** on the Settings page. If there is a newer version, click **Download and install**. Puppeteer downloads the installer from GitHub, checks the file and opens it.

For an older version, or if GitHub cannot be reached, download the new installer yourself and open it. Either way it replaces the old version and keeps your scripts, schedules and settings. What changed is in the [changelog](CHANGELOG.md). From 2.4.0 on, macOS keeps the permissions when you update. Only after updating from 2.2.0 or older do they have to be allowed once more.

## Uninstall

Open **Settings** in the panel and choose **Uninstall** at the bottom. This removes the app, saved AI keys, its permissions, its log, and the full speed setting it made for other apps.

Scripts, schedules and settings stay on your Mac unless you tick **Also delete scripts, schedules and settings**. The app and your scripts go to the Trash, so you can still put them back.

If the app no longer opens, drag `Puppeteer` from Applications to the Trash. Your scripts are in `~/Library/Application Support/Puppeteer`.

## Permissions

The panel lists any missing permission at the top. Choose **Open permission settings** there, and allow **Puppeteer** in System Settings → Privacy & Security:

| Permission | Used for |
|---|---|
| Accessibility | Sending clicks and arranging windows |
| Input Monitoring | Reading what you do in the main window |
| Screen Recording | Auto test, waiting for images and the AI agent |

Then choose **Restart** at the top of the panel.

## Pages

Use the bar on the left to switch pages. Each feature lives on its own page, and **Stop all** stays in the bar. Click the **?** beside a setting to read what it does.

| Page | What it has |
|---|---|
| Home | What the tool does, with shortcuts to each feature |
| Sync | One card per window. The golden crown is the main window, colored gems follow, dark ones do not. Click a card to toggle following. Split them into groups with a main window each |
| Record | Choose a window and record a new script. Click **Show steps** to see each one |
| Scripts | Keep scripts in folders, pick windows to run in, watch progress, and open the steps when you want to adjust them |
| Combine | Join several scripts into one |
| Schedule | Set a time or an interval, and a script runs by itself in the windows you pick |
| AI agent | Describe a task, and an AI operates the chosen windows by looking at the screen |
| Log | The full log, with a filter for problems |
| Settings | Theme, font, text size, language, delivery method, shortcuts, permissions, quit, uninstall |

The panel does not keep capturing your windows. It only takes pictures when you pick an image to wait for, run the auto test, or use the AI agent.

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
2. On the Sync page, choose the app at the top right, click **Make main** on one window and **Follow** on the others, or just click **All follow**. **Unfollow all** clears them again and keeps the main window.
3. Click **Side by side** to put the app windows on the left and the panel on the right, so nothing overlaps. On a small screen, turn on **Puppeteer behind** first. The app windows then get the whole screen and the panel waits behind them.
4. In Settings, click **Auto test**, then click a button in the picture that opens a new screen, such as a menu.

The tool tries three background methods and one foreground method in turn. It stops as soon as the screen reacts, picks that method and remembers it. Every result is written to the Log.

| | Background | Foreground |
|---|---|---|
| What happens | All windows move at once | After you release the mouse, windows are done one by one |
| Your mouse | Stays free | Is used while it runs |
| Compatibility | Depends on the app | Better |

## Sync

Click **Start sync** or press `Control + Option + S`. Clicks, drags and scrolling in the main window now happen in every following window.

### Groups

Split the windows into groups that sync separately, for example four windows of one account set and four of another:

1. Set up the first group as usual: a main window and the ones that follow.
2. Click **Add group**, then choose a main window and followers for it. Windows that belong to another group carry its number.
3. Click **Start sync**. It turns on every group. What you do in a main window only happens in its own group.

- Click a group at the top to show and change it. A window is in one group at a time; choosing it in another group moves it there.
- With several groups, **The rest follow group n** adds the windows without a group, and **Unfollow all in group n** leaves the other groups alone. **Clear all groups** starts over.
- **Side by side** arranges the group you are looking at.
- **Minimize group n** sends its windows to the Dock together, and **Open group n** brings them back. **Minimize all groups** does it for every group. Windows in the Dock are not synced, and windows that are running a script stay open.

With many windows open, swipe the cards sideways, drag them with the mouse, or use the arrows.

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

## AI agent

Use your own AI account to let an AI look at the screen and operate your windows.

1. On the AI agent page, choose a service under **Connect an AI**, follow the steps shown there, then click **Test**.
2. Write what you want done, tick the windows and click **Let the AI do it**.
3. Every step is listed with what the AI thought and did. When it is finished, **Save as a script** keeps the actions so you can replay or schedule them without the AI.

| Service | With a subscription | With an API key |
|---|---|---|
| Claude | Yes, through the official Claude Code. Needs a paid plan | Yes |
| ChatGPT | Yes, through the official Codex CLI | Yes |
| Gemini | No. Google does not let other programs use a subscription | Yes |

- **Subscription:** this tool runs the official program that you installed and signed in to yourself, and uses your plan's allowance. It never sees your password or reads your sign-in.
- **API key:** billed by use, separately from a subscription. The key is kept in the macOS Keychain, never in a file, and is never sent back to the panel.
- The subscription route is for your own use. To offer this tool to other people, use API keys and check each company's terms first.

With several windows, **Each window on its own** gives every window its own AI and uses several times the allowance. **Follow the first window** uses it once, but all windows must show the same screen.

**Memory**

- Your answers to the AI are kept under **What the AI knows** and go along with every task in the same app, so the same thing is not asked again. You can add notes yourself, or remove them with ✕.
- Earlier tasks in the same window and how they ended go along too, until the program is closed.
- A yes to spending, deleting or messaging counts once. To let it happen every time, say so in your answer. Paying real money is asked about every time.
- Answers about passwords or codes are never kept.
- Only the latest run is shown. Older ones are folded under **Earlier runs**.

**Safety**

- The AI only receives pictures of the chosen windows and can only answer with taps, drags, scrolls, typing and waits inside them. It cannot run commands or read your files.
- The AI is told to ask you before spending real money or valuable currency, deleting things or messaging other people, and never to type passwords. That is an instruction to the AI, not a guarantee. **If in doubt, turn on Ask me before every step, or try it with an account that does not matter first.**
- It stops at the step limit, or after 6 looks in a row without any change on the screen. `Control + Option + X` stops it at any time.

One look and one decision usually take several seconds, so it is not suited to real-time combat. It works best for menus: mail, rewards, cleaning up a bag. The AI cannot watch you do something and learn it. For fixed routines, record a script and set a delay between runs, or let the AI do it once and save it as a script, which is much faster and uses no allowance.

## When a window goes away

Scripts, schedules and the AI keep going when a window is covered, moved away or closed in the middle of the work:

| The window is | What happens |
|---|---|
| Covered, or on another desktop | Work goes on as usual |
| Minimized to the Dock, or hidden | The window is opened again and work goes on from the same step |
| Closed | The current run ends. If more runs are left, the script waits up to 30 minutes. After you reopen a window with the same name, it gets at least 1 minute to load, then the next run starts |

The AI agent stops when its window is closed. Sync does not open minimized windows by itself. Closing Puppeteer's window does not stop anything, but Puppeteer has to stay open. Quitting it stops everything.

## Language

Choose a language in Settings. To add one, copy `puppeteer/locales/en.json`, name it with the language code, and translate the values. It appears in the menu after a restart.

## Safety

- In foreground mode, the tool checks before every click that the spot really belongs to the target window. If it is covered, nothing is clicked and the log says so.
- Typing is not synced or recorded unless you turn it on in Settings. When on, what you type is saved in the script file, so turn it off before entering a password.
- The panel only accepts connections from this computer. Nothing is sent to the internet except what you let the AI agent see. GitHub is only asked for a newer version when you click the button.
- What you told the AI is stored in `ai-notes.json` in the same folder, and is only sent to the service you chose, along with a task.
- Scripts are stored in `~/Library/Application Support/Puppeteer`, one JSON file each, and survive updates.

## When something does not work

**The other windows lag behind.** The Sync page shows the delay of the tool itself, and the Log shows how many milliseconds each click took, usually under 10. If that number is small, the app itself is loading or waiting for the network. Wait for the following windows to catch up, or use a script with a wait for an image.

**Windows slow down when covered.** macOS can slow down apps you cannot see. There are two ways around it:

1. **Side by side:** every window stays visible, so nothing is slowed down. If the screen is too small, the windows shrink to fit. Some apps cannot get that small. Then all windows keep the same size and overlap a little, with the main window fully visible.
   - **Puppeteer behind**, the switch next to it, leaves the whole screen to the app windows, so they are larger. Click the Dock icon or press Command + Tab to use Puppeteer. When you click an app window, it goes behind again.
2. **Keep full speed when covered**, in Settings: turns off macOS power saving for that app. Quit and reopen the app for it to take effect. It uses a little more power, and unticking it restores the default.

**The app does not open.** Look at the end of `~/Library/Logs/Puppeteer.log` for the reason.

**Nothing happens.** The top lines of the Log say how many windows a click was sent to, or why it was not sent. Run **Auto test** again with another button that opens a new screen.

## Known limits

- After the program starts, look once at the desktop that holds your app windows, so that they are known. If an app slows down while it is on another desktop, turn on **Keep full speed when covered** in Settings.
- Pinch and other multi-touch gestures are not supported.
- On the Sync page, a window that was closed and reopened counts as a new window. Tick it again.
- Background delivery relies on private macOS interfaces and may stop working after a major system update. Foreground mode is the fallback.
- Some apps and many games forbid multiple accounts or automation. Check the terms of the app first.

## Run from source

You need a Mac and Python 3.9 or later. In Terminal:

```bash
git clone https://github.com/laineil/puppeteer.git
cd puppeteer
bash start.sh
```

No git? On the [GitHub page](https://github.com/laineil/puppeteer), choose **Code → Download ZIP**, unzip it, and run `bash start.sh` in the unzipped folder.

The first run sets up its own environment and installs what it needs. After that it starts right away. Run this way, the panel opens in your browser at `http://127.0.0.1:8777/`.

To update, press `Control + C` in the terminal, then run `git pull` and `bash start.sh` again.

Without the app, permissions belong to the **terminal** you use (Terminal, iTerm or another). Allow it in System Settings, then quit the terminal completely (Command + Q) and start again. To uninstall, delete the folder.

To manage the environment with mamba instead:

```bash
mamba create -n puppeteer python=3.12 -y && mamba activate puppeteer
pip install -r requirements.txt
python -m puppeteer
```

To try the panel without touching any real window: `bash start.sh --demo`

## Development

`python -m pytest tests` tests syncing, recording and replaying on a simulated desktop. It does not need macOS, but install `pytest` first.

`python3.12 packaging/build.py` builds the installer in `dist`, on Linux or macOS. The top of that file lists what it needs.

## Licenses

Copyright (c) 2026 Laineil

Puppeteer is licensed under the [Apache License 2.0](LICENSE).

The bundled fonts Noto Serif TC, Huninn and LXGW WenKai TC use the SIL Open Font License 1.1. See `puppeteer/assets/FONT-LICENSES.txt`.

The installed app also contains Python, NumPy, OpenCV, PyObjC, certifi and OpenSSL. Their licenses are inside the app, in `Contents/Resources/python/licenses` and `Contents/Resources/packages`.
