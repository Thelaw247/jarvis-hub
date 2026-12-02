# Jarvis

A personal AI assistant I'm building for my life as a first-year electrical engineering student. You talk to it,
it knows your classes, deadlines and files, and it takes care of the busywork: planning the week, pulling up the
problem set you need, tracking what's due, opening apps and files, and catching problems before they happen.

This repository is the **hub**: the desktop app where everything Jarvis knows and does can be seen, checked,
edited and undone. Nothing he does is hidden.

![Jarvis on standby: the orb and clock](docs/screenshots/standby.png)

| Working on a problem set | The Life Map |
| --- | --- |
| ![Windows Jarvis pulls up while you work](docs/screenshots/working.png) | ![Everything Jarvis knows, as a map](docs/screenshots/life-map.png) |

## What it does

- **Talks like a person.** Voice in and out, with a wake word. He waits for you to finish a thought, answers
  in a sentence or two, and goes quiet while you work.
- **Knows your context.** Classes, assignments, due dates and course files are pulled in from the sources you
  already use, so you don't have to fill in forms.
- **Asks before acting.** Anything that changes your calendar, files or messages shows up as a proposal you can
  accept, change or decline.
- **Remembers, with an undo.** Every fact Jarvis keeps shows where it came from. You can correct it, forget it,
  or undo one change at a time.
- **Opens what you need.** "Pull up problem set 7" opens it, and offers the solutions next to it.
- **Runs across two laptops.** One does the heavy lifting; the other shows a small strip and listens.

## Status

In active development (version in [`VERSION`](VERSION), history in [`CHANGELOG.md`](CHANGELOG.md)). The hub
ships with a built-in **demo** that plays a realistic made-up school day, so every screen can be tried without
an account or any keys.

All demo data is invented: the student (Alex), people, places, rooms and course codes are placeholders. No real
person's data is in git.

## Try the demo

Needs Windows 10/11 and Python 3.12 or newer.

```
uv sync --extra desktop --extra dev
uv run python app.py --demo             # native window, demo mode
uv run python app.py --demo --browser   # opens in an Edge app window instead
```

Keys: `Ctrl+K` or `/` command bar · `1`–`5` tabs · `Esc` back · `?` all shortcuts.

## Download

Get **JarvisHub-Setup.exe** from the [latest release](https://github.com/Thelaw247/jarvis-hub/releases/latest) and run
it. Python isn't needed. The installer isn't code-signed, so Windows SmartScreen may warn about an unknown publisher:
choose **More info**, then **Run anyway**.

To try it, open **Jarvis Hub (demo)** from the Start menu (or tick "Try the demo now" at the end of the install): a
made-up school day where every screen works with **no account and no keys**. The plain **Jarvis Hub** shortcut is the
real assistant, and shows "not set up" until jarvis-core is running (below).

## Running the real Jarvis: keys and permissions

The demo needs nothing. The real assistant also needs **jarvis-core** running on an always-on Windows laptop (see
[`LAPTOP_B_SETUP.md`](LAPTOP_B_SETUP.md)) and the keys below. You paste them once in the hub under
**Controls › Keys**, press **Check**, then **Make live**. They're kept only in that laptop's Windows Credential
Manager; the hub only ever shows their last 4 characters.

### API keys

| Service | Needed? | What Jarvis uses it for | Where to get it | Permissions to turn on |
| --- | --- | --- | --- | --- |
| **Anthropic API** | Required | The thinking: understanding you and answering | [console.anthropic.com › API keys](https://console.anthropic.com/settings/keys) | A normal API key. The account needs API credit (pay as you go), separate from any chat subscription. |
| **ElevenLabs** | Required for voice | Jarvis's speaking voice, and "cloud hearing" if you switch it on | [elevenlabs.io › API keys](https://elevenlabs.io/app/settings/api-keys) | If you restrict the key: **Text to Speech: Access** (required), **User: Read** (so the Keys page can check the key), and **Speech to Text: Access** only if you turn on cloud hearing. |
| **ElevenLabs voice ID** | Required for voice | Which voice Jarvis speaks with | Copy it from any voice in your ElevenLabs voice library | Not a secret: paste it under **Controls › Keys › Voice** and press **Save**. |
| **Composio** | Optional | Reading your Google Calendar ("what's my first class tomorrow?") | [platform.composio.dev](https://platform.composio.dev) | A project API key. The first time you ask about your calendar, Jarvis shows a **Connect Google Calendar** card; sign in with Google there. Jarvis only reads the calendar; it can't add, move or delete events. |
| **Backup password (restic)** | Optional | Encrypting backups of Jarvis's memory | You choose it | Keep a copy somewhere safe: without it, backups can't be opened. |
| **OpenWeather** | Optional (add from "Add a service") | Weather | [home.openweathermap.org › API keys](https://home.openweathermap.org/api_keys) | A free key is enough. |

Canvas and other school sites need no key: Jarvis opens them in its own Chrome window and you sign in yourself, so
your password is never typed or stored by Jarvis.

### Windows permissions

| Permission | Where | Why |
| --- | --- | --- |
| **Microphone** | Settings › Privacy & security › Microphone: turn on **Microphone access** and **Let desktop apps access your microphone** | So Jarvis can hear you. Nothing is sent until it hears "Hey Jarvis" or you hold **Right Ctrl** (push to talk). |
| **Sound output** | Your default speakers or headphones | Jarvis's voice. Headphones let you interrupt him (`--barge-in`). |
| **Never sleep when plugged in** (core laptop only) | Settings › System › Power | jarvis-core runs in the background and has to stay awake. |
| **Tailscale** (two laptops only) | Install on both laptops, signed in to the same account | Lets the second laptop reach the core privately. Never use `tailscale funnel`: that would put Jarvis on the internet. |
| **Google Chrome** | Installed normally | Jarvis's browser for Canvas and sign-ins. |
| **No administrator password** | | The hub installer and the core setup don't need one (installing Tailscale or Chrome may). |

## Tests

```
uv run python -m pytest            # unit and browser tests (browser tests need: python -m playwright install chromium)
uv run python tools/screenshots.py # every screen, both themes, saved to screenshots/out/
```

## How it's built

- **Hub:** Python (FastAPI) serving a plain HTML, CSS and JavaScript interface, shown in a native window with pywebview.
- **Design:** a warm "paper" day theme and a dark evening theme, with every colour defined once in `ui/tokens.css`.
- **Plans and design notes:** [`docs/`](docs). The build plan is in `docs/hub-build-plan.md`.

The hub's look takes inspiration from Huw Prosser's Jarvis HUD; this project isn't affiliated with him.

## Who made it

Designed, directed and built by De Wet Luus, using AI-assisted development tools.

## Licence

© 2026 De Wet Luus. All rights reserved. The code is public so people can see the work; it isn't licensed for
reuse.
