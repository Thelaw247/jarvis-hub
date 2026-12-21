"""The hub starts itself again when new code has landed (v0.50.0, his ask of 13 Dec: no more running the start file
after every update).

The page already reloads itself on a new version. This is for the program under it: the hub's own server and the
voice it runs keep the code they started with until the program is started again. So a small thread watches the
VERSION file. When it changes and the copy has finished, it waits for a quiet moment (the orb resting, no task
running, twice in a row a few seconds apart), then tells the hub to close its windows and start again. After an
hour without a quiet moment it goes ahead anyway. Latency: none (one small file read every 30 s).
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

EVERY_S, QUIET_S, MOST_WAIT_S, TWICE_S = 30.0, 45.0, 3600.0, 6.0
RESTING = ("idle", "standby", "muted", "offline")


def version_on_disk(repo: Path) -> str:
    try:
        return (repo / "VERSION").read_text(encoding="ascii").strip()
    except OSError:
        return ""


def settled_for(repo: Path, now: float | None = None) -> float:
    """Seconds since the code folder last changed (the same folders the core watches)."""
    newest = 0.0
    for base in (repo / "VERSION", repo / "app.py", repo / "jarvis", repo / "jarvis_hub", repo / "ui"):
        try:
            newest = max(newest, base.stat().st_mtime)
            if base.is_dir():
                for path in base.rglob("*"):
                    if "__pycache__" not in path.parts:
                        try:
                            newest = max(newest, path.stat().st_mtime)
                        except OSError:
                            pass
        except OSError:
            continue
    return (now or time.time()) - newest


def resting(state: dict | None) -> bool:
    """Nothing is going on that a restart would cut off: he is not talking with Jarvis, and no task is running."""
    if not isinstance(state, dict):
        return False
    orb = (state.get("orb") or {}).get("state", "idle")
    running = any(t.get("state") == "running" for t in state.get("tasks") or [])
    return orb in RESTING and not running


def read_state(base: str) -> dict | None:
    try:
        with urllib.request.urlopen(f"{base}/api/state", timeout=4) as reply:  # noqa: S310 - the hub's own local address
            return json.loads(reply.read())
    except Exception:  # noqa: BLE001 - the core is starting again, or away
        return None


def watch(repo: Path, base: str, go: Callable[[], None], *, every_s: float = EVERY_S, quiet_s: float = QUIET_S,
          most_wait_s: float = MOST_WAIT_S, twice_s: float = TWICE_S, state: Callable[[str], dict | None] = read_state,
          sleep: Callable[[float], None] = time.sleep) -> threading.Thread:
    started_on = version_on_disk(repo)

    def run() -> None:
        seen_at = None
        while True:
            sleep(every_s)
            try:
                now_on = version_on_disk(repo)
                if not now_on or now_on == started_on:
                    seen_at = None
                    continue
                seen_at = seen_at or time.monotonic()
                if settled_for(repo) < quiet_s:
                    continue
                waited = time.monotonic() - seen_at
                if waited < most_wait_s:
                    if not resting(state(base)):
                        continue
                    sleep(twice_s)
                    if not resting(state(base)):
                        continue
                go()
                return
            except Exception:  # noqa: BLE001, S112 - never take the hub down over this
                continue

    thread = threading.Thread(target=run, name="jarvis-hub-update", daemon=True)
    thread.start()
    return thread
