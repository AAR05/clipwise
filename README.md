# Clipwise — copy anything, Alt+1 does the rest

**The everyday task:** copy → switch app → paste → do the thing. People copy text dozens of times a day, and nearly every copy is the *first half* of a job: an address you'll paste into Maps, a date into your calendar, a price you'll convert, an error you'll Google.

**Clipwise finishes the job.** Copy as usual. A quiet card shows what it understood ("Dentist · Fri 25 Dec, 4:30 PM") and Alt+1 does it. Directions open, the event is created, ₹4,622.71 is on your clipboard ready to paste.

<p>
  <img src="docs/event.png" alt="Card after copying 'Dentist next Friday at 4:30pm': Add to calendar, Alt+1" width="373">
  <img src="docs/error.png" alt="Card after copying a KeyError: a one-line explanation and fix from a local model" width="373">
</p>

| You copy | Alt+1 does | Old way |
|---|---|---|
| An address | Opens directions in Google Maps | open Maps, paste, tap directions |
| "Dentist next Friday 4:30pm" | Creates the calendar event, title already filled in | open calendar, new event, type the title, pick the date and time |
| `$49.99` / `₹2.5 lakh` | Puts the converted amount on the clipboard (live rates) | search "usd to inr", do the math |
| `5 ft 11 in` / `350°F` | Puts the metric value on the clipboard | search the conversion |
| `1299*3 + 18%` | Puts the answer on the clipboard | open calculator, retype |
| `98765 43210` / an email | Opens a WhatsApp chat (no need to save the contact) / a new email | save the contact first |
| `EE123456789IN` | Opens live parcel tracking | find the courier site, paste |
| A stack trace | Streams a one-line cause plus the fix (AI) | search the error, open StackOverflow |
| Chinese / Hindi text | Translates it (AI) | open Translate, paste |
| A long article | 3-bullet TL;DR (AI) | read it all |
| `6E 2134`, `owner/repo#12`… | Whatever **you** taught it: flight status, a GitHub issue… | open the site, find the search box, paste |

---

## Install (about 2 minutes)
Clipwise runs on **Windows 10/11** and **macOS**. You need [Python 3.11 or newer](https://www.python.org/downloads/).

### Windows
In the Python installer, tick **"Add python.exe to PATH"**. Then in PowerShell:

```powershell
git clone https://github.com/AAR05/clipwise.git
cd clipwise
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

No git? Use **Code → Download ZIP** on GitHub, unzip it, and run the same commands from inside the folder (skip `git clone`).

A **C** icon appears in the system tray (bottom-right; it may be under the **^** arrow) with a "Clipwise is on" notification. Open [`demo.txt`](demo.txt), copy any line, and press **Alt+1**.

- **No console window:** run `.venv\Scripts\pythonw.exe app.py` instead of `python app.py`.
- **Start with Windows:** press **Win+R**, type `shell:startup`, Enter. In that folder, right-click → **New → Shortcut** and paste the line below (change the path to where you put Clipwise):
  ```
  "C:\path\to\clipwise\.venv\Scripts\pythonw.exe" "C:\path\to\clipwise\app.py"
  ```

### macOS
Install Python from [python.org](https://www.python.org/downloads/macos/) or with `brew install python`. Then in Terminal:

```bash
git clone https://github.com/AAR05/clipwise.git
cd clipwise
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

A **C** icon appears in the **menu bar** (top-right). Clipwise has no Dock icon. Copy any line from [`demo.txt`](demo.txt) and press **⌥1** (Option+1).

- **No permissions needed.** The ⌥1–3 shortcuts use the system's hotkey service, so macOS won't ask for Accessibility or Input Monitoring access.
- **Keep it running without Terminal:** `nohup .venv/bin/python app.py >/dev/null 2>&1 &` (run it from the `clipwise` folder).
- **Start at login:** run this once from the `clipwise` folder. It creates a login agent for your user only:
  ```bash
  mkdir -p ~/Library/LaunchAgents && cat > ~/Library/LaunchAgents/com.clipwise.plist <<EOF
  <?xml version="1.0" encoding="UTF-8"?>
  <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
  <plist version="1.0"><dict>
    <key>Label</key><string>com.clipwise</string>
    <key>ProgramArguments</key><array><string>$PWD/.venv/bin/python</string><string>$PWD/app.py</string></array>
    <key>RunAtLoad</key><true/>
  </dict></plist>
  EOF
  launchctl load ~/Library/LaunchAgents/com.clipwise.plist
  ```
  To undo it: `launchctl unload ~/Library/LaunchAgents/com.clipwise.plist && rm ~/Library/LaunchAgents/com.clipwise.plist`

### Check it works (optional)
```
python test_detect.py    # every detector + the cases that must stay silent + the speed budget
python test_ai.py        # AI backends against a fake streaming server
python test_custom.py    # your own actions: matching, safety, reload, errors
python test_app.py       # the real card on this OS: shows, hotkeys register and release, actions run
```
These run automatically on Windows and macOS for every change (GitHub Actions).

---

## Using it
- **Copy normally.** If Clipwise understands the text, a card slides in at the bottom-right. If it doesn't, nothing happens, on purpose.
- **Alt+1 / Alt+2 / Alt+3** (Mac: **⌥1 / ⌥2 / ⌥3**) run the card's buttons, or click them. The keys are only active while a card is showing, so they never clash with your other apps the rest of the time.
- The card **never steals focus**, so you can keep typing. It fades out after about 7 seconds, and **hovering over it** keeps it open.
- **Stop an AI answer** you don't need: press **Alt+1 / ⌥1** (the **Stop** button) while it's writing, or close the card. What came in so far stays copyable. Copying something new also stops it.
- **Menu** (right-click the C icon on Windows, click it in the Mac menu bar):

| Item | Does |
|---|---|
| Pause / Resume | Stop watching the clipboard (for screen-sharing or sensitive work) |
| AI settings… | Choose an AI backend for errors, translation and TL;DR (below) |
| Custom actions… | Open your own rules file in Notepad / TextEdit (below) |
| Quit Clipwise | Stops everything at once, including an AI answer still loading, and exits |

---

## AI: bring any key, or run it locally
Only three actions use AI (explain an error, translate, TL;DR). **Everything else works offline with no setup.** Open **Clipwise menu → AI settings…**, pick a provider, then press **Test** and **Save**:

| Option | Setup |
|---|---|
| **API key** (Claude, OpenAI, Gemini, Groq, OpenRouter, Mistral, DeepSeek, Together, or any OpenAI-compatible URL) | Pick the provider, paste your key, click **Load models**, pick one |
| **FreeLLMAPI** (one key over many free cloud tiers) | Start the [FreeLLMAPI](https://github.com/tashfeenahmed/freellmapi) desktop app and paste its unified key (from its tray popover). Model `auto`. Self-hosted server: change the URL to `http://localhost:3001/v1` |
| **Magnitude** (local: free, private, works offline) | Install [Magnitude](https://github.com/magnitudedev/magnitude), then `magnitude models pull unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL`, `magnitude models context <id> 8192`, and keep `magnitude serve` running |
| Ollama / LM Studio (local) | Start the server, **Load models**, pick one |

**Do small local models work?** Yes. Measured on a laptop (Intel Core Ultra 9 285H, integrated GPU) with Magnitude and Qwen 3.5 4B, through Clipwise:

| Task | First words | Done |
|---|---|---|
| Explain & fix a Python `KeyError` | **0.3–0.4 s** | 4–6 s |
| Translate Chinese → English | ~12 s | ~13 s |

Three things made it usable. Each was found by measuring:
1. **Turn thinking off.** Qwen 3.5 reasons silently by default. The first fix took **395 s** before any text appeared, and 0.3 s with thinking off. Clipwise turns thinking off automatically for local model servers. It doesn't for cloud APIs or gateways, which reject the extra request field.
2. **Cap the context.** Magnitude serves 256K tokens by default, which needs 11 GB and wouldn't load with other apps open. Clipwise needs about 2K tokens, so 8K is plenty, and the total drops to about 7 GB.
3. **Stay small.** A 27B model on the same machine benchmarks at about 1 token/second. Around 4B is the sweet spot. LFM 2.5 1.2B (about 1 GB) is the fallback for low-memory machines: fine for TL;DRs, weaker on code errors.

---

## Add your own actions
Got a copy-paste habit Clipwise doesn't know? Teach it in a few lines of `~/.clipwise-actions.toml` (**Clipwise menu → Custom actions…** creates it from [`actions.example.toml`](actions.example.toml) and opens it):

```toml
[[rule]]
name = "Flight"
icon = "✈️"
match = '(?P<airline>AI|6E|UK|SG|EK)\s?(?P<num>\d{2,4})'
preview = "Flight {airline} {num}"
actions = [
  { label = "Flight status", open = "https://www.google.com/search?q={airline}{num}+flight+status" },
]
```

<img src="docs/custom.png" alt="Card after copying 6E 2134: Flight status, Alt+1" width="373">

| Field | Meaning |
|---|---|
| `match` | A regular expression that must match the **whole** copied text |
| `preview` | What the card says it understood. `{0}` = the whole match, `{1}` `{2}` = groups, `{id}` = a `(?P<id>…)` group |
| `actions` | Up to 3 buttons. Each has a `label` and either `open` (a link) or `copy` (text for the clipboard) |
| `name`, `icon` | The card's tag and emoji |

- **Saving the file reloads it instantly.** A broken rule shows a notification, and the built-in actions keep working.
- Your rules run **before** the built-in ones, so a rule wins if both match.
- **Safe by design:** a rule must match the whole clip, so it can't fire inside a paragraph or on a password. Links can only be `https`, `http`, `mailto` or `tel`, never a file or program. Copied values are URL-encoded, so a clip can't change where a link goes.

---

## Why it works this way

### Problem insight
- **Copying is intent you can read.** What you copy says what you're about to do, but no OS acts on it. Every copy costs 3–6 context switches, and each switch is a chance to lose focus.
- **Why existing tools don't fix it:** clipboard managers store history (a *past* problem) and AI assistants wait for you to ask (a *prompt* problem). Neither does the next step.
- **Why the obvious version failed:** Windows 11 shipped "Suggested actions" in 2022 (copy a phone number or date, get a pop-up) and Microsoft has announced it will be removed. It handled two kinds of text, popped up whether or not it was useful, needed the mouse and had no AI. Clipwise handles eleven kinds plus your own, stays silent unless it's sure (the silent cases are tested), runs from one key, and keeps your data on the machine. Being right and being quiet matter more than the number of features.
- **Why people would keep using it:** zero setup, zero new habits. You keep copying exactly as before, and the only new thing is one key you press when you want it.

### The hard part: being instant and never wrong
An assistant that's slow or interrupts for nothing gets uninstalled within a day. So the engine is built around four rules:
1. **A speed budget.** Every detector is local and deterministic: **0.1 ms average, under 3 ms worst case** (measured in `test_detect.py`, which fails if any case goes over 50 ms). The ~1 s date-parser import is warmed off the hot path at startup.
2. **Silence is a feature.** Plain sentences, URLs, code, IDs and dates like `2026-12-19` produce *no card*. The tests check the silent cases as well as the positive ones.
3. **Private by design.** Password-manager copies are skipped by reading the flags they set (Windows clipboard-exclusion formats, macOS concealed/transient pasteboard types). Password- and API-key-shaped strings are never inspected. **Copied text never leaves the machine until you press a key**: a link action opens it in your browser, and an AI action sends it to the provider you chose (with a local model, it stays on the machine).
4. **The card stays out of your way.** It never takes focus, the Alt+1/2/3 hotkeys exist only while the card is on screen, it fades out by itself, and it pauses while you hover over it.

---

## Troubleshooting
| Problem | Fix |
|---|---|
| Can't find the C icon | Windows hides tray icons under the **^** arrow by the clock: drag it onto the taskbar to keep it visible. Or open settings directly: `python app.py --settings` |
| No card appears | Check the Clipwise menu says **Pause** (not Resume). Copies from password managers are ignored on purpose, and so is text that only looks like a password. |
| Alt+1 / ⌥1 does nothing | Another app may own that shortcut while the card is up. Click the button instead. |
| "Set up AI first" | Only AI actions need setup: **Clipwise menu → AI settings…** |
| "Can't reach …" | The local server or FreeLLMAPI app isn't running. Start it, then press **Test**. |
| "The model took too long" | The local model is still loading or doesn't fit in free memory. Close some apps or use a smaller model. |
| Clipwise is stuck or won't quit | Windows: Task Manager → find **Python** → End task, or run `taskkill /f /im pythonw.exe /im python.exe` (this also closes other Python programs). Mac: `pkill -f clipwise/app.py` |
| Currency looks slightly off | Live rates load at startup. Offline, Clipwise falls back to built-in rates. |

## Your data
| File | Holds |
|---|---|
| `~/.clipwise.json` | AI settings. **Any API key is stored as plain text** in your user folder. |
| `~/.clipwise-actions.toml` | Your custom actions |

Clipwise keeps no clipboard history and sends no telemetry. Its only automatic network call is fetching currency rates at startup (from open.er-api.com, with nothing about you in it). Copied text leaves the machine only when you press an action for it.

## Uninstall
Quit from the Clipwise menu, delete the `clipwise` folder, delete the two files above, and remove the startup shortcut (Windows) or login agent (macOS, see above) if you made one.

## License
Copyright © 2026 AAR05. **All rights reserved.** The source is public so it can be reviewed. You may not use, copy, modify or distribute it without written permission.
