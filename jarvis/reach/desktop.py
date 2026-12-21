"""His open windows on this laptop: which are open, and putting them side by side on one screen.

His ask of 2026-11-22: with the hub on the monitor, Jarvis should lay out the laptop screen for the work at hand (the
Canvas page on one half, Claude on the other), and ask first so he can stop typing before anything moves.

`tile` and `match` are plain arithmetic and text (tested anywhere). `Desktop` talks to Windows itself through ctypes:
no extra package, a few milliseconds. It only moves and sizes windows; it never closes one, types into one or reads
what is inside one. Window titles are read only when he asks for an arrangement or Jarvis opens something for him
(to find the window that just appeared), and are not kept or logged.

v0.29.2, his report of 2026-11-27: with no monitor the hub fills the laptop's only screen, and whatever Jarvis opened
came up underneath it. Windows doesn't let a program in the background put a new window in front of the one in use,
and Jarvis's core is always in the background. `in_front` wraps any opener: it notes the windows that are open, starts
the thing, then finds the window that appeared and lifts it over the hub (`Desktop.bring_new`, `Desktop.raise_`).
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("jarvis.desktop")

HUB_TITLE = "Jarvis Hub"
SKIP_TITLES = ("Program Manager", "Windows Input Experience", "Settings", "Jarvis Windows")


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class Win:
    handle: int
    title: str
    screen: int          # index into Desktop.screens()
    minimized: bool = False


def tile(n: int, area: Rect) -> list[Rect]:
    """Where n windows go on one screen, left to right in the order he named them: one fills it, two share it side
    by side, three are one tall on the left and two stacked on the right, four are quarters."""
    n = max(1, min(n, 4))
    half_w, half_h = area.w // 2, area.h // 2
    left = Rect(area.x, area.y, half_w, area.h)
    right = Rect(area.x + half_w, area.y, area.w - half_w, area.h)
    if n == 1:
        return [area]
    if n == 2:
        return [left, right]
    top_r = Rect(right.x, area.y, right.w, half_h)
    bot_r = Rect(right.x, area.y + half_h, right.w, area.h - half_h)
    if n == 3:
        return [left, top_r, bot_r]
    return [Rect(area.x, area.y, half_w, half_h), top_r, Rect(area.x, area.y + half_h, half_w, area.h - half_h), bot_r]


def match(asks: list[str], windows: list[Win]) -> tuple[list[Win], list[str]]:
    """The window meant by each word ("canvas", "claude", "practice 6"), one window each. Returns (found, not found).
    A title has to hold every word of the ask; among those, one where the word is a part of the title in its own
    right ("... - Canvas - Google Chrome", "Claude") wins over a file that merely mentions it, then a window that
    isn't minimized, then the shortest title."""
    found: list[Win] = []
    missing: list[str] = []
    for ask in asks:
        words = [w for w in ask.lower().split() if w]
        hits = [w for w in windows if w not in found and words and all(x in w.title.lower() for x in words)]
        if not hits:
            missing.append(ask)
            continue
        def rank(w: Win, ask: str = ask) -> tuple:
            # "Canvas" as a part of the title in its own right (the site, the app) beats a file that only mentions it
            own = any(part.strip().lower().startswith(ask.lower()) for part in w.title.split(" - "))
            return (not own, w.minimized, len(w.title))

        found.append(min(hits, key=rank))
    return found, missing


def working_screen(windows: list[Win]) -> int | None:
    """The screen he is working on: the one holding his front window (the hub's own windows don't count, and a
    minimised window is not in front of anything). None when he has nothing open."""
    return next((w.screen for w in windows if not w.minimized and w.title.strip()
                 and not w.title.startswith((HUB_TITLE, "Jarvis Windows"))), None)


def free_screen(screens: int, windows: list[Win]) -> int | None:
    """The screen he is NOT working on (v0.51.0, his note of 15 Dec: Jarvis "did not think to not open them on the
    window I am currently working on"). None with one screen, or when he has nothing open."""
    at = working_screen(windows)
    if screens < 2 or at is None:
        return None
    return next((i for i in range(screens) if i != at), None)


def pick_screen(screens: list[Rect], windows: list[Win], want: str) -> int:
    """Which screen to lay out. "laptop" (the default) is the one the hub is not on, since the hub lives on his
    monitor; with one screen, or no hub open, it is the first. "monitor" is the one with the hub. "free" is the one
    he is not working on right now (falls back to "laptop" when that cannot be told)."""
    if want == "free":
        free = free_screen(len(screens), windows)
        if free is not None:
            return free
        want = "laptop"
    hub = next((w.screen for w in windows if w.title.startswith(HUB_TITLE)), None)
    if len(screens) < 2 or hub is None:
        return 0
    if want == "monitor":
        return hub
    return next(i for i in range(len(screens)) if i != hub)


def in_front(opener: Callable[[str], Any], desktop: Any = None, *, hint: str = "", wait_s: float = 6.0,
             background: bool = True, found: Callable[[Any], None] | None = None) -> Callable[[str], Any]:
    """An opener that also brings what it opened to the front. The opening itself is unchanged and returns at once;
    the lifting happens on its own thread (a new app can take seconds to show a window) and can never fail the open."""
    def go(target: str) -> Any:
        desk = desktop if desktop is not None else Desktop()
        before = None
        try:
            before = desk.snapshot() if getattr(desk, "ok", False) else None
        except Exception:  # noqa: BLE001
            before = None
        out = opener(target)
        if before is not None:
            def lift() -> None:
                try:
                    desk.bring_new(before, hint=hint, wait_s=wait_s, found=found)
                except Exception as exc:  # noqa: BLE001
                    log.warning("desktop.lift_failed", extra={"jv": {"error": type(exc).__name__}})
            if background:
                threading.Thread(target=lift, name="jarvis-lift", daemon=True).start()
            else:
                lift()
        return out
    return go


class Desktop:
    """Windows only. Every method is safe to call elsewhere: it reports nothing open and moves nothing."""

    def __init__(self) -> None:
        self.ok = sys.platform == "win32"

    def _api(self):
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        user32, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HMONITOR
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        return ctypes, wintypes, user32, dwm

    def _aware(self, user32):
        """Real pixels on every screen while we measure and move (laptop and monitor often scale differently).
        Returns the previous mode to put back, or None on a Windows too old to have it."""
        import ctypes  # noqa: PLC0415

        try:
            setter = user32.SetThreadDpiAwarenessContext
            setter.restype, setter.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
            return setter(ctypes.c_void_p(-4))      # per-monitor aware, version 2
        except Exception:  # noqa: BLE001
            return None

    def screens(self) -> list[Rect]:
        """Each screen's usable area (without the taskbar), in a stable left-to-right order."""
        if not self.ok:
            return []
        ctypes, wintypes, user32, _ = self._api()
        old = self._aware(user32)
        out: list[tuple[int, Rect]] = []

        class Info(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

        def each(monitor, _dc, _rect, _param):
            info = Info()
            info.cbSize = ctypes.sizeof(Info)
            if user32.GetMonitorInfoW(wintypes.HMONITOR(monitor), ctypes.byref(info)):
                r = info.rcWork
                out.append((int(monitor), Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)))
            return 1

        user32.EnumDisplayMonitors(None, None, proc_t(each), 0)
        if old:
            user32.SetThreadDpiAwarenessContext(old)
        out.sort(key=lambda m: (m[1].x, m[1].y))
        self._monitors = [m[0] for m in out]
        return [m[1] for m in out]

    def windows(self) -> list[Win]:
        """The ordinary windows he can see or has minimized, front to back. Titles only."""
        if not self.ok:
            return []
        ctypes, wintypes, user32, dwm = self._api()
        if not getattr(self, "_monitors", None):
            self.screens()
        out: list[Win] = []
        proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HWND, wintypes.LPARAM)

        def each(hwnd, _param):
            if not user32.IsWindowVisible(hwnd):
                return 1
            if user32.GetWindowLongW(hwnd, -20) & 0x00000080:      # a tool window (no taskbar button)
                return 1
            cloaked = wintypes.DWORD(0)
            dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            if cloaked.value:                                       # on another virtual desktop, or a hidden app frame
                return 1
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return 1
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value.strip()
            if not title or title in SKIP_TITLES:
                return 1
            monitor = int(user32.MonitorFromWindow(hwnd, 2) or 0)
            screen = self._monitors.index(monitor) if monitor in self._monitors else 0
            out.append(Win(int(hwnd), title, screen, bool(user32.IsIconic(hwnd))))
            return 1

        user32.EnumWindows(proc_t(each), 0)
        return out

    def snapshot(self) -> dict[int, str]:
        """Which windows are open right now (handle -> title), to compare with a moment later. Held in memory only."""
        return {w.handle: w.title for w in self.windows()}

    def bring_new(self, before: dict[int, str], *, hint: str = "", wait_s: float = 6.0, every_s: float = 0.2,
                  settle_s: float = 1.2, sleep: Callable[[float], None] = time.sleep,
                  clock: Callable[[], float] = time.monotonic, found: Callable[[Any], None] | None = None) -> bool:
        """Find the window that appeared since ``before`` and bring it to the front. A brand-new window is taken at
        once. An open window whose title changed (a browser that took the file as a new tab) is taken if nothing new
        shows within ``settle_s``. Failing both, the open window named like ``hint`` (the app was already running).
        The hub itself is never the answer. → whether something was brought forward."""
        t0, changed = clock(), None
        how, win = "none", None
        while True:
            now = [w for w in self.windows() if not w.title.startswith(HUB_TITLE)]
            new = next((w for w in now if w.handle not in before), None)
            if new is not None:
                how, win = "new", new
                break
            changed = changed or next((w for w in now if before.get(w.handle) != w.title), None)
            waited = clock() - t0
            if changed is not None and waited >= settle_s:
                how, win = "changed", changed
                break
            if waited >= wait_s:
                named = match([hint], now)[0] if hint.strip() else []
                if named:
                    how, win = "named", named[0]
                break
            sleep(every_s)
        if found is not None and win is not None:
            found(win)   # v0.34.0: so Jarvis knows which window is the thing he opened (jarvis.reach.opened)
        ok = self.raise_(win) if win is not None else False
        # field names the log keeps (jarvis.core.logs.KEEP): before v0.34.0 "how" and "ok" were silently dropped
        log.info("desktop.brought_forward", extra={"jv": {"kind": how, "status": "ok" if ok else "none", "ms": round((clock() - t0) * 1000)}})
        return ok

    def raise_(self, win: Win) -> bool:
        """Lift one window above everything (the full-screen hub included) and hand it the keyboard, since he asked
        for it. The lift (top-most for an instant, then ordinary again) works from the background; taking the
        keyboard needs Windows' agreement, so it borrows the input queue of the window in use for a moment. → lifted."""
        if not self.ok:
            return False
        ctypes, wintypes, user32, _ = self._api()
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.c_void_p]
        user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
        me = ctypes.windll.kernel32.GetCurrentThreadId()
        front = user32.GetForegroundWindow()
        other = user32.GetWindowThreadProcessId(front, None) if front else 0
        joined = bool(other and other != me and user32.AttachThreadInput(me, other, True))
        try:
            if user32.IsIconic(win.handle):
                user32.ShowWindow(win.handle, 9)                    # SW_RESTORE
            flags = 0x0001 | 0x0002 | 0x0040                        # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
            lifted = bool(user32.SetWindowPos(win.handle, wintypes.HWND(-1), 0, 0, 0, 0, flags | 0x0010))   # top-most, no focus yet
            user32.SetWindowPos(win.handle, wintypes.HWND(-2), 0, 0, 0, 0, flags | 0x0010)                  # ordinary again, still in front
            user32.BringWindowToTop(win.handle)
            user32.SetForegroundWindow(win.handle)
            return lifted
        finally:
            if joined:
                user32.AttachThreadInput(me, other, False)

    def idle_s(self) -> float | None:
        """Seconds since he last touched the keyboard or mouse (None when it can't be told). Talking to Jarvis is not
        input, so this is how "he is in the middle of typing something" is told from "he is waiting on Jarvis"."""
        if not self.ok:
            return None
        ctypes, wintypes, user32, _ = self._api()

        class LastInput(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        info = LastInput()
        info.cbSize = ctypes.sizeof(info)
        if not user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        return max(0.0, ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0)

    def place(self, win: Win, rect: Rect) -> bool:
        """Put one window exactly there (restored first if it was minimized or maximized), on top, without stealing
        the keyboard from whatever he is typing in."""
        if not self.ok:
            return False
        ctypes, wintypes, user32, dwm = self._api()
        old = self._aware(user32)
        try:
            user32.ShowWindow(win.handle, 9)                        # SW_RESTORE
            outer, frame = wintypes.RECT(), wintypes.RECT()
            pad_l = pad_r = pad_b = 0
            if user32.GetWindowRect(win.handle, ctypes.byref(outer)) and \
                    dwm.DwmGetWindowAttribute(win.handle, 9, ctypes.byref(frame), ctypes.sizeof(frame)) == 0:
                # Windows draws an invisible border around most windows: without this the halves leave a gap
                pad_l, pad_r, pad_b = frame.left - outer.left, outer.right - frame.right, outer.bottom - frame.bottom
            flags = 0x0010 | 0x0040                                 # SWP_NOACTIVATE | SWP_SHOWWINDOW
            ok = bool(user32.SetWindowPos(win.handle, 0, rect.x - pad_l, rect.y, rect.w + pad_l + pad_r, rect.h + pad_b, flags))
            # v0.29.2: "on top" has to hold over the full-screen hub too (one screen, no monitor): from the background
            # a plain move stays underneath it. Top-most for an instant, then ordinary again; the keyboard stays put.
            user32.SetWindowPos(win.handle, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
            user32.SetWindowPos(win.handle, wintypes.HWND(-2), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
            return ok
        finally:
            if old:
                user32.SetThreadDpiAwarenessContext(old)
