"""Keep Jarvis core running without Servy (setup-core.bat starts this at sign-in).

Run with the core's own pythonw.exe from the repo folder. Every 15 s it asks the core's /healthz; when nothing
answers it starts `python -m jarvis.core` with no window, and starts it again if it stops. If a core is already
answering (Servy, or a terminal), it leaves it alone. Output goes to <Jarvis folder>\\logs\\core.console.log.

13 Dec:
- Only one of these runs at a time. setup-core.bat starts one every time it runs (and "Run Jarvis on this
  laptop.bat" runs it every time), and sign-in starts another; none of them ever stopped, so they piled up and
  raced each other to start the core. A second one now sees the lock and leaves at once.
- The core it starts knows it is supervised (JARVIS_SUPERVISED=1), so when new code lands it may stop at a quiet
  moment and be started again here on the new version (jarvis/core/updates.py).
- core.console.log is rolled over at 10 MB (it had grown to 9 MB since 22 Nov and was never trimmed).
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ROOT = Path(os.environ.get("JARVIS_ROOT") or r"C:\Jarvis")
PORT = int(os.environ.get("JARVIS_CORE_PORT") or 8770)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOG_MOST = 10_000_000


def answering() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=3):  # noqa: S310 - fixed local URL
            return True
    except urllib.error.HTTPError:
        return True  # it answered (red is still a running core)
    except Exception:  # noqa: BLE001 - not running
        return False


def only_one(root: Path):
    """Hold a lock for as long as this process lives; None when another watcher already holds it."""
    (root / "logs").mkdir(parents=True, exist_ok=True)
    handle = open(root / "logs" / "run-core.lock", "a+b")  # noqa: SIM115 - kept open on purpose: the lock lives with it
    try:
        if os.name == "nt":
            import msvcrt  # noqa: PLC0415

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl  # noqa: PLC0415

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def roll(log: Path, most: int = LOG_MOST) -> None:
    """Keep one older copy; never fails the start."""
    try:
        if log.exists() and log.stat().st_size > most:
            log.replace(log.with_name(log.name + ".1"))
    except OSError:
        pass


FETCH_S = 120.0     # how often GitHub is asked whether main has a newer version (one small request)
SETTLED_S = 60.0    # how long the folder must be quiet before this watcher starts itself again on the new code


def version_here() -> str:
    try:
        return (REPO / "VERSION").read_text(encoding="ascii").strip()
    except OSError:
        return ""


LISTENER_AGAIN_S = 600.0   # v0.63.1: at most this often, the background listener is started again after it stopped


def startup_listener() -> Path | None:
    """The sign-in entry "Listen for Jarvis.bat" writes; there only if he chose background listening."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    entry = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Jarvis listener.bat"
    return entry if entry.exists() else None


def listener_quit_on_purpose(root: Path | None = None) -> bool:
    """Did he quit it himself (the icon's menu)? Then it stays quit until he starts it or signs in again."""
    root = root or ROOT
    try:
        lines = (root / "logs" / "listener.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return False
    return bool(lines) and lines[-1].split(" ", 2)[-1].startswith("quit")


def keep_listener(state: dict, now: float, *, entry=startup_listener, running=None, start=None) -> bool:
    """v0.63.1 (20 Dec: the listener died at 17:47 with a MemoryError and nothing heard his name until he signed in
    the next morning). If he uses background listening, it isn't running, and he didn't quit it himself, start it
    again, at most every LISTENER_AGAIN_S. → whether it was started."""
    bat = entry()
    if bat is None or now - state.get("listener_at", -1e9) < LISTENER_AGAIN_S or listener_quit_on_purpose():
        return False
    if running is None:
        try:
            sys.path.insert(0, str(REPO))
            from jarvis.voice import presence  # noqa: PLC0415 - standard library only

            running = presence.held(presence.LISTENER)
        except Exception:  # noqa: BLE001
            return False
    if running:
        return False
    state["listener_at"] = now
    try:
        (start or (lambda b: subprocess.Popen(["cmd", "/c", str(b)], cwd=str(b.parent), creationflags=NO_WINDOW)))(bat)
        with open(ROOT / "logs" / "listener.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} started_again by=watcher\n")
    except Exception:  # noqa: BLE001, S110
        pass
    return True


def upkeep(lock, started_on: str, *, fetch_s: float = FETCH_S, settled_s: float = SETTLED_S) -> None:
    """Runs beside the loop that keeps the core up (v0.50.0). Every two minutes: fetch new code if there is any
    (jarvis/core/fetch.py, a short program of its own, so it is always the newest and works even if the core does
    not). And when the code in the folder is a different version from the one this watcher started on, and the
    copy has finished: start a new watcher from the new file and leave. The core it started carries on."""
    listener: dict = {}
    while True:
        time.sleep(fetch_s)
        try:
            keep_listener(listener, time.time())
        except Exception:  # noqa: BLE001, S110 - never the reason the core stops being looked after
            pass
        try:
            subprocess.call([sys.executable, "-m", "jarvis.core.fetch"], cwd=REPO, env=dict(os.environ, JARVIS_ROOT=str(ROOT)),
                            creationflags=NO_WINDOW, timeout=300)
        except Exception:  # noqa: BLE001, S110 - offline, or a broken release: try again in two minutes
            pass
        try:
            now_on = version_here()
            quiet = time.time() - max((REPO / "VERSION").stat().st_mtime, Path(__file__).stat().st_mtime)
            if now_on and now_on != started_on and quiet > settled_s:
                lock.close()                                                       # the new one needs the lock
                subprocess.Popen([sys.executable, str(Path(__file__).resolve())], cwd=REPO, creationflags=NO_WINDOW)  # noqa: S603
                os._exit(0)
        except Exception:  # noqa: BLE001, S110
            pass


def main() -> None:
    lock = only_one(ROOT)
    if lock is None:
        return   # another watcher is already keeping the core running
    import threading  # noqa: PLC0415

    threading.Thread(target=upkeep, args=(lock, version_here()), daemon=True, name="jarvis-upkeep").start()
    env = dict(os.environ, JARVIS_ROOT=str(ROOT), JARVIS_CORE_PORT=str(PORT), PYTHONUNBUFFERED="1",
               JARVIS_SUPERVISED="1")
    console = ROOT / "logs" / "core.console.log"
    while True:
        if answering():
            time.sleep(15)
            continue
        roll(console)
        with open(console, "ab") as log:
            subprocess.call([sys.executable, "-m", "jarvis.core"], cwd=REPO, env=env,
                            stdout=log, stderr=log, creationflags=NO_WINDOW)
        time.sleep(5)  # stopped (an update, a restart) or crashed: wait a moment, then start it again


if __name__ == "__main__":
    main()
