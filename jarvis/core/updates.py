"""Picking up new code cleanly (13 Dec).

The code runs from the JarvisHub folder, and a new version lands there while Jarvis is running (OneDrive, or a
release copied in). On 13 Dec v0.47.0 arrived at 12:07 under a core started at 11:44 on v0.46.0: the fixes in it
were not running, and anything imported late (about 180 places import when first needed) would have come from the
new files, mixing two versions in one process.

So the core watches the VERSION file. When it changes, it waits until the folder has been quiet for a while (the
copy or the sync has finished), then for a moment when he is not mid-conversation and no task is running, and then
exits cleanly so its supervisor (ops/run-core.pyw, or Servy) starts the new code. It only does this when it knows
a supervisor will start it again (JARVIS_SUPERVISED=1); run by hand in a terminal, it only logs that an update is
waiting. Latency: none (one small file read every 30 s).
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("jarvis.core.updates")

EVERY_S = 30.0          # how often VERSION is read
QUIET_S = 45.0          # how long the code folder must be untouched before the new version counts as complete
MOST_WAIT_S = 3600.0    # if he is never idle, restart anyway after this long (he cannot keep running mixed code)
WATCHED = ("jarvis", "jarvis_hub", "ui")


def on_disk(repo: Path) -> str:
    try:
        return (repo / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def last_change(repo: Path, now: float | None = None) -> float:
    """Seconds since anything in the code folder last changed (VERSION and the package folders)."""
    newest = 0.0
    with contextlib.suppress(OSError):
        newest = (repo / "VERSION").stat().st_mtime
    for name in WATCHED:
        base = repo / name
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if "__pycache__" in path.parts:
                continue
            with contextlib.suppress(OSError):
                newest = max(newest, path.stat().st_mtime)
    return (now or time.time()) - newest


def watcher_alive(root: Path | None = None) -> bool:
    """Is a watcher (ops/run-core.pyw) running right now? It holds a lock on <Jarvis>/logs/run-core.lock for as long
    as it lives, so: if the lock cannot be taken, someone is there to start the core again."""
    root = root or Path(os.environ.get("JARVIS_ROOT") or (r"C:\Jarvis" if os.name == "nt" else str(Path.home() / "Jarvis")))
    try:
        handle = open(root / "logs" / "run-core.lock", "a+b")  # noqa: SIM115
    except OSError:
        return False
    try:
        if os.name == "nt":
            import msvcrt  # noqa: PLC0415

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl  # noqa: PLC0415

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        return False            # we could take it: nobody holds it
    except OSError:
        return True
    finally:
        handle.close()


def supervised() -> bool:
    """Will something start the core again if it stops? Told so by the watcher that started it, or (v0.50.0) a
    watcher is alive now: on 13 Dec the core had been started by an older watcher that did not say so, and it sat on
    v0.48.1 for an hour with v0.49.0 in the folder."""
    return os.environ.get("JARVIS_SUPERVISED") == "1" or watcher_alive()


async def watch(repo: Path, running: str, busy: Callable[[], bool], *, leave: Callable[[], None] | None = None,
                every_s: float = EVERY_S, quiet_s: float = QUIET_S, most_wait_s: float = MOST_WAIT_S) -> None:
    """Runs for the life of the core. Never raises."""
    leave = leave or (lambda: os._exit(0))   # the same clean stop as POST /api/restart; the supervisor restarts it
    seen_at: float | None = None
    told = False
    while True:
        await asyncio.sleep(every_s)
        try:
            new = await asyncio.to_thread(on_disk, repo)
            if not new or new == running:
                seen_at = None
                continue
            if seen_at is None:
                seen_at = time.monotonic()
                log.info("core.update_found", extra={"version": new})
            if not supervised():
                if not told:
                    told = True
                    log.warning("core.update_waiting", extra={"version": new, "reason": "not_supervised"})
                continue
            quiet = await asyncio.to_thread(last_change, repo)
            if quiet < quiet_s:
                continue
            waited = time.monotonic() - seen_at
            if busy() and waited < most_wait_s:
                continue
            log.info("core.update_restart", extra={"version": new, "ms": round(waited * 1000)})
            leave()
            return
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - never take the core down over this
            log.info("core.update_check_failed", extra={"error": type(exc).__name__})
