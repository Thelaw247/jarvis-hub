"""What Jarvis has opened in this session, and what is on De Wet's screen right now (v0.34.0).

His note of 2026-11-29: "I don't think he can tell when things are open, nor does he know when he opened them."
Both were true: every open was forgotten the moment it was made, and windows were only looked at while arranging.

- `Opened` remembers each thing Jarvis opened (its name, when, and the window that appeared for it). In memory only:
  it is gone when the core restarts, and it is never logged or written anywhere.
- `Opened.note(desktop)` is the few lines the model is shown on every turn: the windows open right now, front first,
  and which of them Jarvis opened. Window titles are read fresh for the turn and not kept. This changes the earlier
  rule (titles only while arranging) at his request; it applies only when he is talking at the laptop the core is on.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

HUB = ("Jarvis Hub", "Jarvis Windows")
MOST = 8


@dataclass
class Thing:
    name: str
    kind: str             # file | app | page
    at: float
    handle: int | None = None


def short(title: str, most: int = 60) -> str:
    title = " ".join(str(title).split())
    return title if len(title) <= most else title[: most - 1] + "..."


class Opened:
    def __init__(self, clock: Callable[[], float] = time.time, keep: int = 12) -> None:
        self._clock, self._keep = clock, keep
        self.things: list[Thing] = []

    def add(self, name: str, kind: str = "file", win: Any = None) -> Thing:
        """Jarvis just opened this. `win` is the window that appeared for it, when it could be found."""
        thing = self.find(name)
        if thing is None:
            thing = Thing(str(name), kind, self._clock())
            self.things.append(thing)
            del self.things[: -self._keep]
        thing.at = self._clock()
        if win is not None:
            thing.handle = int(win.handle)
        return thing

    def find(self, name: str) -> Thing | None:
        want = str(name).strip().lower()
        return next((t for t in reversed(self.things) if t.name.lower() == want), None)

    def handles(self) -> set[int]:
        return {t.handle for t in self.things if t.handle is not None}

    def recent(self, title: str, within_s: float = 600.0) -> bool:
        """Is this window one Jarvis opened a little while ago, going by its name? v0.51.0: an app with a start-up
        screen (Fusion) ends up in a different window from the one first seen, so the handle alone said "not mine"
        and he asked before moving a window he had opened 40 seconds earlier (15 Dec)."""
        low, now = str(title).lower(), self._clock()
        return any(len(t.name) >= 3 and t.name.lower() in low and now - t.at <= within_s for t in self.things)

    def window(self, name: str, desktop: Any) -> Any:
        """The open window Jarvis made for `name`, or None (never opened, or closed since)."""
        thing = self.find(name)
        if thing is None or thing.handle is None or desktop is None or not getattr(desktop, "ok", False):
            return None
        return next((w for w in desktop.windows() if w.handle == thing.handle), None)

    def _screens(self, every: list, wins: list, screens: int, mine: dict) -> list[str]:
        """The situation with two or more screens (v0.51.0): what is on each, which one he is working on, which is
        free, and that windows can go to either. He was never told any of this, so he said he could not move a
        window to the monitor, and put things over what De Wet was working on (15 Dec)."""
        from jarvis.reach.desktop import (  # noqa: PLC0415 - desktop imports nothing from here
            free_screen,
            working_screen,
        )

        hub = next((w.screen for w in every if w.title.startswith(HUB)), None)
        at, free = working_screen(every), free_screen(screens, every)

        def name(i: int) -> str:
            if hub is None:
                return f"screen {i + 1}"
            return "the monitor" if i == hub else ("his laptop screen" if screens == 2 else f"screen {i + 1}")

        lines = ["His screens right now:"]
        for i in range(screens):
            on = [w for w in wins if w.screen == i]
            said = []
            for w in on[:MOST]:
                tags = [tag for tag, yes in (("in front", w is wins[0]), ("minimised", w.minimized),
                                             ("you opened it", w.handle in mine or self.recent(w.title))) if yes]
                said.append(short(w.title, 48) + (f" ({', '.join(tags)})" if tags else ""))
            if len(on) > MOST:
                said.append(f"and {len(on) - MOST} more")
            role = [r for r, yes in (("he is working here", i == at), ("your hub is here", i == hub)) if yes]
            lines.append(f"- {name(i).capitalize()}" + (f" ({', '.join(role)})" if role else "") + ": " + ("; ".join(said) or "nothing open"))
        if free is not None:
            lines.append(f"Free screen: {name(free)}. What you open or arrange for him goes there (arrange_windows, screen \"free\"), "
                         "never over the window he is working in, unless he names a screen.")
        lines.append("You can move any window to either screen with arrange_windows.")
        return lines

    def note(self, desktop: Any = None) -> str:
        """What the model is told each turn. Empty when there is nothing to say. Never raises."""
        every, screens = None, 1
        try:
            if desktop is not None and getattr(desktop, "ok", False):
                every = [w for w in desktop.windows() if w.title.strip()]
                screens = len(desktop.screens())
        except Exception:  # noqa: BLE001
            every = None
        wins = [w for w in every if not w.title.startswith(HUB)] if every is not None else None
        mine = {t.handle: t for t in self.things if t.handle is not None}
        lines: list[str] = []
        if wins and screens >= 2:
            lines += self._screens(every, wins, screens, mine)
        elif wins is not None:
            if wins:
                lines.append("On his screen right now (front first):")
                for i, w in enumerate(wins[:MOST]):
                    tags = [tag for tag, on in (("in front", i == 0), ("minimised", w.minimized), ("you opened it", w.handle in mine)) if on]
                    lines.append(f"- {short(w.title)}" + (f" ({', '.join(tags)})" if tags else ""))
                if len(wins) > MOST:
                    lines.append(f"- and {len(wins) - MOST} more")
            else:
                lines.append("On his screen right now: no windows besides the hub.")
        if self.things:
            alive = {w.handle for w in wins} if wins is not None else None
            said = []
            for t in self.things[-6:]:
                when = datetime.fromtimestamp(t.at).strftime("%I:%M %p").lstrip("0").lower()
                state = "" if alive is None or t.handle is None else (", still open" if t.handle in alive else ", closed since")
                said.append(f"{t.name} ({when}{state})")
            lines.append("You opened this session: " + "; ".join(said) + ".")
        if not lines:
            return ""
        return "\n".join(lines) + ("\n(This is current. Don't ask whether something is open, and don't open again what is already open.)"
                                   if wins is not None else "")
