"""When the voice window sends his mic to the core (v0.13.0): after "hey Jarvis", while he holds the talk key, or
always (the old behaviour, --listen always).

Nothing leaves the laptop while asleep (C23). The wake word is heard on the laptop itself; after it, the window
stays awake through the conversation: while a turn is open (he is talking, Jarvis is thinking or speaking), and for
a quiet spell after (so "and what about Friday?" needs no second "hey Jarvis"), then it goes back to sleep. Jarvis
speaking unprompted (a task's result) wakes it too, so "yes" or "stop" works without the wake word.

v0.38.0, how a conversation ends. Until now it never did: awake, the core shows "listening", and "listening"
counted as busy, so the quiet spell never started (3 wakes and 1 sleep in four days of his review recordings).
Now only a real turn is busy (the core says so: turn()), and:
  - the quiet spell is renewed only when Jarvis answered. Sound that got no answer (the room, a video, someone
    else) pauses the countdown and then it carries on from where it was, so a noisy room can't keep him awake;
  - the core sets the spell's length (linger()): short after he closes ("that's all"), longer when Jarvis asked
    him something.

Pure logic with an injectable clock, so the timing is tested without a mic.
"""
from __future__ import annotations

import time
from collections.abc import Callable

FOLLOW_UP_S = 8.0       # after the last exchange: still listening this long without a new "hey Jarvis"
LONGEST_S = 60.0        # the most the core may ask for
BUSY = {"thinking", "speaking"}


class Gate:
    def __init__(self, mode: str = "wake", *, follow_up_s: float = FOLLOW_UP_S,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if mode not in ("wake", "ptt", "always"):
            raise ValueError(f"listen mode {mode!r}: wake, ptt or always")
        self.mode = mode
        self.follow_up_s = follow_up_s
        self.clock = clock
        self.awake = mode == "always"
        self.ptt = False
        self._state_busy = False                  # the orb says thinking or speaking
        self._turn = False                        # the core says a turn is open
        self._quiet_since: float | None = None
        self._held: float | None = None           # where the countdown stood when a turn that may get no answer began
        self._limit = follow_up_s                 # this quiet spell's length

    @property
    def busy(self) -> bool:
        return self._state_busy or self._turn

    def _fresh(self) -> None:
        self._held = None
        self._quiet_since = None if self.busy else self.clock()

    def _edge(self, was: bool) -> None:
        if self.busy and not was:                 # a turn begins: the countdown waits where it is
            if self._quiet_since is not None:
                self._held, self._quiet_since = self._quiet_since, None
        elif was and not self.busy and self._quiet_since is None:
            self._quiet_since, self._held = (self._held if self._held is not None else self.clock()), None

    # ------------------------------------------------------------------ what happens
    def wake(self) -> list[dict]:
        """The wake word was heard (or Jarvis started speaking)."""
        if self.mode == "ptt" or self.awake:
            self._fresh()
            return []
        self.awake = True
        self._limit = self.follow_up_s
        self._fresh()
        return [{"type": "listen", "on": True}]

    def key(self, down: bool) -> list[dict]:
        if down == self.ptt:
            return []
        self.ptt = down
        out = [{"type": "ptt", "down": down}]
        if not down and self.mode == "wake":       # after a push-to-talk turn: carry on hands-free for a bit
            if not self.awake:
                out.append({"type": "listen", "on": True})
                self._limit = self.follow_up_s
            self.awake = True
            self._fresh()
        return out

    def core(self, state: str | None) -> None:
        """The core's orb state. Thinking and speaking are a turn in progress; "listening" alone is not (awake and
        quiet shows as listening too)."""
        was = self.busy
        self._state_busy = state in BUSY
        if state == "speaking":
            self._held = None                      # he was answered: the next quiet spell starts fresh
        self._edge(was)

    def turn(self, on: bool) -> None:
        """The core says a turn opened (he is talking, or it is being answered) or closed."""
        was = self.busy
        self._turn = bool(on)
        self._edge(was)

    def linger(self, seconds: object) -> None:
        """The core sets how long the next quiet spell lasts: short after a closing, longer after a question."""
        try:
            self._limit = max(0.3, min(LONGEST_S, float(seconds)))   # type: ignore[arg-type]
        except (TypeError, ValueError):
            self._limit = self.follow_up_s

    def jarvis_audio(self) -> list[dict]:
        """Audio from the core: Jarvis is speaking, maybe unprompted. Listen, so he can answer or stop him."""
        if self.mode == "ptt":
            return []
        if self.awake:
            self._held = None
            return []
        return self.wake()

    def tick(self) -> list[dict]:
        """Called with every mic frame: time to go back to sleep?"""
        if self.mode != "wake" or not self.awake or self.busy or self.ptt or self._quiet_since is None:
            return []
        if self.clock() - self._quiet_since >= self._limit:
            self.awake = False
            self._quiet_since = self._held = None
            self._limit = self.follow_up_s
            return [{"type": "listen", "on": False}]
        return []

    # ------------------------------------------------------------------ asking
    @property
    def sending(self) -> bool:
        return self.ptt or self.awake

    @property
    def listening_for_wake(self) -> bool:
        return self.mode == "wake" and not self.sending
