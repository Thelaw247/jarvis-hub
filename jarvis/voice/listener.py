"""Hears "hey Jarvis" while the hub is closed, and opens it (v0.38.0, JARVIS_DESIGN_PRESENCE.md: dormant).

He asked for it on 29 Nov: "I would like to keep a script running in the background so Jarvis can hear when I say
his name ... when he is dormant the app should be closed ... if I say his name he wakes, opens his application".
Until now the wake word lived only inside the voice window the hub runs, so with the hub closed nothing listened.

    python -m jarvis.voice.listener        (Listen for Jarvis.bat starts it hidden, now and at sign-in)

What it does, and nothing more:
  - hub closed: the mic is open here and the same on-laptop "hey Jarvis" model runs (about 2 ms of CPU per 80 ms
    of sound). Nothing is transcribed, kept or sent anywhere (C23); the log gets one line per wake, a time and a
    score.
  - "hey Jarvis": it starts the hub, which starts its own voice window already awake (--woke), then lets go of
    the mic. The hub chimes when it is ready for him to speak.
  - hub open: it stays off the mic altogether and only checks, every few seconds, whether the hub is still there
    (jarvis/voice/presence.py). The hub's own voice window does the listening then.

Latency: saying his name with the hub closed costs the hub's start (several seconds on Laptop A) before the chime.
With the hub open nothing changes.

v0.40.0, the icon (his ask of 29 Nov: "a hidden icon that I can click the up arrow on my task bar, see the icon and
start or stop the background listening"). The listener shows an icon among the taskbar's hidden icons. Clicking it
turns background listening off (the mic is let go at once) or on again; its menu also opens the hub and quits. The
choice is remembered across restarts (a flag file, no content). It needs the `pystray` package, which Listen for
Jarvis.bat installs; without it the listener runs as before, with no icon.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from jarvis.voice import presence

LOG_MAX = 500_000    # bytes: the log starts again past this

POLL_S = 3.0          # how often it checks whether the hub is open
START_WAIT_S = 60.0   # after starting the hub: this long for it to appear before listening again
GONE_POLLS = 2        # the hub must be missing this many checks in a row (it is not gone while it restarts)
WARM_AFTER_S = 120.0  # v0.63.0: a hub he closed is kept warm again (started hidden) after this long
WARM_TRIES = 3        # warm starts that never came up before the listener stops trying (until its next start)


class Listener:
    """When to hold the mic and when to start the hub. Pure logic: the mic, the model and the hub are passed in."""

    def __init__(self, *, hub_open: Callable[[], bool], start_hub: Callable[[], bool],
                 clock: Callable[[], float] = time.monotonic, start_warm: Callable[[], bool] | None = None,
                 ask_hub: Callable[[str], bool] | None = None) -> None:
        self.hub_open, self.start_hub, self.clock = hub_open, start_hub, clock
        self.state = "resting" if hub_open() else "listening"   # listening | starting | resting
        self.enabled = True          # he can switch background listening off from the taskbar icon
        self._since = 0.0
        self._missing = 0
        self.wakes = 0
        # v0.63.0, the warm hub (his report of 21 Dec: 13 s from "Jarvis" to the hub on screen). While listening, the
        # hub is started hidden in the background; once it is up it holds the mark and its own voice window takes
        # over the wake word (as with the hub open), and his name only has to show the window.
        self.start_warm, self.ask_hub = start_warm, ask_hub
        self._gone_at = clock() - WARM_AFTER_S   # warm at once when the listener starts
        self._warming: float | None = None       # when a warm start was asked for, until the hub holds the mark
        self._warm_fails = 0
        self._show = False                       # he said the name while the warm hub was still coming up
        self._was_enabled = True

    @property
    def wants_mic(self) -> bool:
        return self.enabled and self.state == "listening"

    @property
    def says(self) -> str:
        """One line for the icon's tooltip."""
        if not self.enabled:
            return "Jarvis: background listening is off"
        return "Jarvis: the hub is open and listening" if self.state != "listening" else 'Jarvis: listening for "hey Jarvis"'

    def heard(self) -> bool:
        """"Hey Jarvis" was just said. True when this started the hub."""
        if not self.enabled or self.state != "listening":
            return False
        if self.hub_open():          # he opened it by hand a moment ago (or a warm one just came up): show it
            self.state, self._missing = "resting", 0
            if self.ask_hub is not None:
                self.ask_hub("show")
            return False
        if self._warming is not None:   # a warm hub is on its way: it is shown the moment it is there
            self._show = True
            return False
        self.wakes += 1
        if not self.start_hub():
            return False             # it couldn't be started: keep listening, the log says why
        self.state, self._since = "starting", self.clock()
        return True

    def poll(self) -> None:
        open_now = self.hub_open()
        if self._was_enabled and not self.enabled and open_now and self.ask_hub is not None:
            self.ask_hub("quit-if-hidden")   # background listening switched off: a hidden hub stops listening too
        self._was_enabled = self.enabled
        if open_now:
            self._warming, self._warm_fails = None, 0
            if self._show and self.ask_hub is not None:
                self._show = False
                self.ask_hub("show")
        if self.state == "listening":
            if open_now:
                self.state, self._missing = "resting", 0
            else:
                self._keep_warm()
        elif self.state == "starting":
            if open_now:
                self.state, self._missing = "resting", 0
            elif self.clock() - self._since > START_WAIT_S:
                self.state = "listening"
        elif open_now:
            self._missing = 0
        else:
            self._missing += 1
            if self._missing >= GONE_POLLS:
                self.state, self._gone_at = "listening", self.clock()

    def _keep_warm(self) -> None:
        """Hub closed, listening: start it hidden, unless he closed it a moment ago or it keeps failing to come up."""
        if self.start_warm is None or not self.enabled or self._warm_fails >= WARM_TRIES:
            return
        now = self.clock()
        if self._warming is not None:
            if now - self._warming > START_WAIT_S:   # it never came up: try again later
                self._warming, self._gone_at = None, now
                self._warm_fails += 1
            return
        if now - self._gone_at >= WARM_AFTER_S and self.start_warm():
            self._warming = now


def note(event: str, **facts: object) -> None:
    """One line in <Jarvis>/logs/listener.log: a time, what happened and numbers. Never sound, never words. It runs
    without a window (pythonw), so this file is the only place a problem can show."""
    folder = Path(os.environ.get("JARVIS_ROOT") or r"C:\Jarvis") / "logs"
    with contextlib.suppress(Exception):
        if folder.is_dir():
            f = folder / "listener.log"
            mode = "w" if f.exists() and f.stat().st_size > LOG_MAX else "a"
            with f.open(mode, encoding="utf-8") as out:
                out.write(time.strftime("%Y-%m-%d %H:%M:%S ") + event + "".join(f" {k}={v}" for k, v in facts.items()) + "\n")


def off_flag() -> Path:
    """Exists while he has background listening switched off (an empty file: the choice outlives a restart)."""
    return Path(os.environ.get("JARVIS_ROOT") or r"C:\Jarvis") / "voice" / "listener.off"


def remember(enabled: bool) -> None:
    flag = off_flag()
    with contextlib.suppress(OSError):
        if enabled:
            flag.unlink(missing_ok=True)
        elif flag.parent.is_dir():
            flag.write_text("", encoding="ascii")


def icon_there(icon, add: bool = False) -> bool | None:
    """Is his icon really in the taskbar's notification area? None when that cannot be asked (not Windows, the icon's
    own window is not up yet, a different pystray). v0.50.2: pystray asks Windows to add the icon once and does not
    look at the answer, and right after sign-in Windows can say no (the taskbar is still starting). With add=True
    it asks Windows to add it again. Asking costs well under a millisecond."""
    try:
        import ctypes  # noqa: PLC0415

        from pystray._util import win32  # noqa: PLC0415

        hwnd = getattr(icon, "_hwnd", None)
        if not hwnd:
            return None
        if add:
            icon._show()   # noqa: SLF001 - the library's own "add it" call; there is no public one that re-adds
        return bool(win32.Shell_NotifyIcon(win32.NIM_MODIFY, win32.NOTIFYICONDATAW(
            cbSize=ctypes.sizeof(win32.NOTIFYICONDATAW), hWnd=hwnd, hID=id(icon), uFlags=win32.NIF_TIP,
            szTip=icon.title or "")))
    except Exception:  # noqa: BLE001 - never worth stopping the listener for
        return None


class Tray:
    """The icon among the taskbar's hidden icons. Left click: listening on or off. Menu: the same, open the hub, quit.
    pystray and Pillow are imported only here, so a laptop without them still gets the listener, just no icon."""

    def __init__(self, logic: Listener, *, open_hub: Callable[[], object], quit_: Callable[[], None], icon: Path) -> None:
        self.logic, self.open_hub, self.quit_, self.icon_path = logic, open_hub, quit_, icon
        self.icon = None
        self._shown = ""
        self._there: bool | None = None   # what Windows last said about the icon (None: not asked yet)

    def _pictures(self):
        from PIL import Image, ImageDraw  # noqa: PLC0415

        try:
            on = Image.open(self.icon_path).convert("RGBA").resize((64, 64))
        except Exception:  # noqa: BLE001 - no icon file: a plain ring says the same
            on = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            ImageDraw.Draw(on).ellipse((8, 8, 56, 56), outline=(120, 200, 255, 255), width=8)
        grey = on.convert("LA").convert("RGBA")           # off: the same mark, greyed and faint
        grey.putalpha(on.getchannel("A").point(lambda a: a * 2 // 5))
        return on, grey

    def toggle(self, *_a) -> None:
        self.logic.enabled = not self.logic.enabled
        remember(self.logic.enabled)
        note("switched", listening="on" if self.logic.enabled else "off")
        self.refresh()

    def start(self) -> bool:
        try:
            import pystray  # noqa: PLC0415

            self._on, self._off = self._pictures()
            item, menu = pystray.MenuItem, pystray.Menu
            self.icon = pystray.Icon("jarvis-listener", self._on if self.logic.enabled else self._off, self.logic.says, menu(
                item('Listen for "hey Jarvis" in the background', self.toggle, checked=lambda _i: self.logic.enabled, default=True),
                item("Open Jarvis", lambda *_a: self.open_hub()),
                menu.SEPARATOR,
                item("Quit the listener", lambda *_a: self.quit_())))
            threading.Thread(target=self.icon.run, name="jarvis-listener-icon", daemon=True).start()
        except Exception as exc:  # noqa: BLE001 - no pystray, no desktop: listen without an icon
            note("icon_off", error=type(exc).__name__)
            self.icon = None
            return False
        self._shown = self.logic.says
        return True

    def refresh(self) -> None:
        """Keep the picture and the tooltip true to what the listener is doing."""
        if self.icon is None or self._shown == self.logic.says:
            return
        self._shown = self.logic.says
        with contextlib.suppress(Exception):
            self.icon.icon = self._on if self.logic.enabled else self._off
            self.icon.title = self._shown
            self.icon.update_menu()

    def keep(self, there: Callable[..., bool | None] = icon_there) -> None:
        """Make sure the icon is really there, and put it back when it is not (v0.50.2, his report of 15 Dec: the
        icon was gone after a restart while the log said icon=on). Called every few seconds; one log line per change."""
        if self.icon is None:
            return
        now = there(self.icon)
        if now is False:
            now = there(self.icon, add=True)
        if now is not None and now != self._there:
            self._there = now
            note("icon", shown="yes" if now else "no")

    def stop(self) -> None:
        if self.icon is not None:
            with contextlib.suppress(Exception):
                self.icon.stop()


def hub_command(root: Path, env: dict | None = None, woke: bool = True, warm: bool = False) -> list[str] | None:
    """How the hub is started on this laptop: the same Python "Jarvis Hub.bat" uses, with --woke (or --warm)."""
    env = env if env is not None else dict(os.environ)
    if warm:
        out = hub_command(root, env, woke=False)
        return out + ["--warm"] if out is not None else None
    local = env.get("LOCALAPPDATA")
    if local:
        exe = Path(local) / "JarvisHub" / "venv" / "Scripts" / "pythonw.exe"
        if exe.exists() and (root / "app.py").exists():
            return [str(exe), "app.py"] + (["--woke"] if woke else [])
    bat = root / "Jarvis Hub.bat"
    if os.name == "nt" and bat.exists():
        return ["cmd", "/c", str(bat)] + (["--woke"] if woke else [])
    return None


SETTINGS = ("JARVIS_CORE_SESSION", "JARVIS_CORE_URL")


def _saved_settings() -> dict[str, str]:
    """His saved settings as Windows holds them now (HKCU\\Environment), not as they were when this started."""
    try:
        import winreg  # noqa: PLC0415 - Windows only
    except ImportError:
        return {}
    found: dict[str, str] = {}
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        for name in SETTINGS:
            with contextlib.suppress(OSError):
                value, _kind = winreg.QueryValueEx(key, name)
                if value:
                    found[name] = str(value)
    return found


def fresh_env(env: dict | None = None, saved=_saved_settings) -> dict:
    """The environment the hub is started with. The listener runs for days, so the pairing it was started with can
    be out of date (10 Dec: a setup run paired again and the hub it opened was turned away, "offline"). The hub
    gets the pairing and core address as they are saved now. Values only pass through; none is logged."""
    out = dict(os.environ if env is None else env)
    out.update(saved())
    return out


def start_hub(root: Path, woke: bool = True, warm: bool = False) -> bool:
    if warm and os.environ.get("JARVIS_HUB_WARM", "1").strip().lower() in ("0", "off", "no"):
        return False
    command = hub_command(root, woke=woke, warm=warm)
    if command is None:
        note("no_hub", why="Jarvis Hub is not set up on this laptop (run setup.bat)")
        return False
    try:
        subprocess.Popen(command, cwd=str(root), env=fresh_env(),  # noqa: S603
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        note("hub_start_failed", error=type(exc).__name__)
        return False
    return True


def _version(root: Path) -> str:
    try:
        return (root / "VERSION").read_text(encoding="ascii").strip()
    except OSError:
        return ""


def _changed(root: Path) -> float:
    """When the code this program runs last changed on disk."""
    newest = 0.0
    for path in [root / "VERSION", *(root / "jarvis" / "voice").glob("*.py")]:
        with contextlib.suppress(OSError):
            newest = max(newest, path.stat().st_mtime)
    return newest


async def run(args: argparse.Namespace) -> int:
    from jarvis.voice import wake  # noqa: PLC0415 - numpy and onnxruntime only when it really runs
    from jarvis.voice.audio_io import Mic  # noqa: PLC0415

    mark = presence.hold(presence.LISTENER)
    if mark is None:
        note("already_running")          # v0.41.2: every way out leaves a line (7 Dec: it was gone with no trace)
        print("The background listener is already running.", flush=True)
        return 0
    if not mark.port:
        note("no_mark", why="Windows refused every port; running without one")
    if not wake.available():
        note("no_wake_word", why="run Run Jarvis on this laptop.bat")
        print("The wake word isn't set up on this laptop. Run Run Jarvis on this laptop.bat (or setup-voice.bat) first.", flush=True)
        mark.close()
        return 1
    root = Path(__file__).resolve().parents[2]
    try:
        hotword = wake.WakeWord()
    except Exception as exc:  # noqa: BLE001 - say why in the log; there is no window to say it in
        note("wake_failed", error=type(exc).__name__)
        return 1
    started_on, again = _version(root), False
    logic = Listener(hub_open=lambda: presence.held(presence.HUB), start_hub=lambda: start_hub(root),
                     start_warm=lambda: start_hub(root, woke=False, warm=True),
                     ask_hub=lambda word: presence.ask(presence.HUB, word))
    logic.enabled = not off_flag().exists()
    loop = asyncio.get_running_loop()
    mic, polled, retry_at = None, 0.0, 0.0
    doubt: tuple[float, float, float] | None = None   # (when, score, how much like him) of a call not yet let through
    quitting = threading.Event()

    def open_hub() -> None:   # from the icon's menu: just open it (he clicked, he didn't speak)
        if not presence.ask(presence.HUB, "show"):   # a warm (hidden) hub comes to the screen
            start_hub(root, woke=False)

    tray = Tray(logic, open_hub=open_hub, quit_=quitting.set, icon=root / "ui" / "icons" / "app.ico")
    has_icon = tray.start()
    note("started", state=logic.state, threshold=hotword.level, listening="on" if logic.enabled else "off",
         icon="on" if has_icon else "off", his_voice="on" if hotword.mine is not None else "off")
    print('Listening for "hey Jarvis" while the hub is closed. Close this window to stop.', flush=True)
    try:
        while not quitting.is_set():
            now = time.monotonic()
            tray.refresh()
            if now - polled >= POLL_S:
                polled, before = now, logic.state
                tray.keep()
                logic.poll()
                if logic.state != before:
                    note("state", now=logic.state)
                # v0.50.0: new code in the folder (and the copy has finished): start again on it. Safe at any poll:
                # nothing is half-done here (a wake is handled in one go, below).
                on_now = _version(root)
                if on_now and on_now != started_on and time.time() - _changed(root) > 45.0:
                    note("restarting", version=on_now)
                    again = True
                    break
            if not logic.wants_mic:
                if mic is not None:      # the hub is open (or opening): off the mic altogether
                    mic.close()
                    mic = None
                await asyncio.sleep(1.0)
                continue
            if mic is None:
                if now < retry_at:
                    await asyncio.sleep(1.0)
                    continue
                hotword.refresh()   # a wake-word check he has just made (or remade) counts from here on
                try:
                    mic = Mic(loop, args.mic, aec=None, boost=True)
                except Exception as exc:  # noqa: BLE001 - no mic right now (unplugged, in use): try again shortly
                    note("mic_failed", error=type(exc).__name__)
                    retry_at = now + 10.0
                    continue
            try:
                frame = await asyncio.wait_for(mic.frames.get(), 1.0)
            except TimeoutError:
                continue
            if hotword.feed(frame):
                started = logic.heard()
                him = {"him": round(hotword.him, 2)} if hotword.mine is not None else {}
                note("woke", score=round(hotword.score, 2), **him, hub="started" if started else logic.state,
                     count=logic.wakes)
                doubt = None
            elif hotword.refused is not None:
                # "hey Jarvis" in a voice his check did not take for his (a video, someone else). Held for a second
                # first: if the same call is let through a moment later, it was him and nothing is written
                best = max(hotword.refused[1], doubt[2] if doubt else 0.0)
                doubt = (doubt[0] if doubt else now, hotword.refused[0], best)
                hotword.refused = None
            if doubt is not None and now - doubt[0] >= 1.0:
                note("not_him", score=round(doubt[1], 2), him=round(doubt[2], 2))   # numbers only
                doubt = None
        if not again:
            note("quit")
        return 0
    finally:
        tray.stop()
        if mic is not None:
            with contextlib.suppress(Exception):
                mic.close()
        mark.close()
        if again:   # after the mark is let go, so the new one can take it
            with contextlib.suppress(Exception):
                subprocess.Popen([sys.executable, "-m", "jarvis.voice.listener", *sys.argv[1:]], cwd=str(root), env=fresh_env(),  # noqa: S603
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jarvis.voice.listener",
                                     description='Hear "hey Jarvis" while the hub is closed, and open it')
    parser.add_argument("--mic", type=int, help="microphone number (see: python -m jarvis.voice.talk --devices)")
    args = parser.parse_args(argv)
    # v0.41.2: the first thing it does is say it was launched. After a restart, no "launched" line means Windows never
    # ran it (the start-up entry is missing or switched off); a "launched" with nothing after means it died here.
    note("launched", pid=os.getpid(), cwd=Path.cwd().name)
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 0
    except Exception as exc:  # noqa: BLE001 - no window to show it in: the log gets the reason
        note("stopped", error=type(exc).__name__, why=str(exc)[:160].replace("\n", " "))
        return 1


if __name__ == "__main__":
    sys.exit(main())
