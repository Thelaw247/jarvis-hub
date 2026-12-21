"""arrange_windows: his open windows side by side on one screen, after his yes (jarvis.reach.desktop)."""
import asyncio
import time
from typing import Any

from jarvis.reach.desktop import Rect, Win, match, pick_screen, tile
from jarvis.tools.base import Result, ToolContext, ToolError

SPOTS = {1: ["the whole screen"], 2: ["the left half", "the right half"],
         3: ["the left half", "the top right", "the bottom right"], 4: ["the top left", "the top right", "the bottom left", "the bottom right"]}


OLD_VOICE = ("The voice program on the laptop he is at didn't answer: it is an older one. Tell him in one line to close "
             "Jarvis Hub on that laptop and open it again, then ask once more.")


async def far(hands, kind: str, args: dict | None = None) -> dict:
    """Ask the laptop he is talking from (jarvis.reach.hands), with a plain reason when it can't."""
    try:
        answer = await hands(kind, args or {})
    except TimeoutError:
        raise ToolError(OLD_VOICE) from None
    except Exception:  # noqa: BLE001 - the voice went away mid-question
        raise ToolError("The laptop he is at stopped answering. Say so in a few words.") from None
    if not answer.get("ok"):
        raise ToolError("Arranging windows works on his Windows laptop only. Say so in a few words.")
    return answer


BUSY_S = 15.0   # he touched the keyboard or mouse this recently: he is in the middle of something


def free_to_move(found: list[Win], ctx: ToolContext, desk, asked: bool = False) -> bool:
    """May the windows move without asking? His rule since 2026-11-29: yes, unless he is actively working on the
    computer. Two ways to know he isn't: every window to be moved is one Jarvis opened for him this session (his
    request was the yes), or he hasn't touched the keyboard or mouse for BUSY_S seconds. On the other laptop neither
    can be told, so one question is still asked there."""
    if asked:   # v0.51.0: he asked for this arrangement in what he just said, so that was the yes (15 Dec: "Shall I
        return True   # move them now?" after he had said "arrange them on the screen that you're on")
    book = getattr(ctx, "opened", None)
    if book is not None and found:
        own = book.handles()
        if all(w.handle in own or (hasattr(book, "recent") and book.recent(w.title)) for w in found):
            return True
    idle = desk.idle_s() if desk is not None and hasattr(desk, "idle_s") else None
    return idle is not None and idle >= BUSY_S


APPEAR_S, JUST_S = 8.0, 45.0   # how long to wait for a new window; how recent "Jarvis just opened it" is


def just_opened(book: Any, name: str) -> bool:
    thing = book.find(name)
    return thing is not None and time.time() - thing.at <= JUST_S


def short(title: str) -> str:
    """A title he would recognise, without a long page or file path."""
    title = title.split(" - ")[-1] if len(title) > 48 else title
    return title[:48]


async def run(args: dict, ctx: ToolContext) -> Result:
    asks = [str(a).strip() for a in (args.get("windows") or []) if str(a).strip()][:4]
    front = not asks   # v0.27.1: no names given means "the windows he has in front", so there is nothing to guess wrong
    here, hands, desk = bool(getattr(ctx, "here", False)), getattr(ctx, "hands", None), ctx.desktop
    if here and desk is not None:
        screens, open_now = desk.screens(), desk.windows()
    elif hands is not None:   # he is at the other laptop: its voice program looks and moves there (v0.24.1)
        seen = await far(hands, "windows")
        screens = [Rect(*r) for r in seen.get("screens") or []]
        open_now = [Win(int(w["handle"]), str(w.get("title") or ""), int(w.get("screen") or 0), bool(w.get("minimized")))
                    for w in seen.get("windows") or []]
    else:
        raise ToolError("I can't reach the laptop he is at right now, so no windows were moved. Say so in a few words.")
    if not screens:
        raise ToolError("Arranging windows works on his Windows laptop only. Say so in a few words.")
    theirs = [w for w in open_now if not w.title.startswith(("Jarvis Hub", "Jarvis Windows"))]
    if front:
        found, missing = [w for w in theirs if not w.minimized and w.title.strip()][:max(2, min(4, int(args.get("count") or 2)))], []
        if not found:
            raise ToolError("He has no windows open to arrange. Say so in a few words.")
    else:
        found, missing = match(asks, theirs)
        book = getattr(ctx, "opened", None)
        if missing and here and desk is not None and book is not None:
            # v0.40.1: an app Jarvis opened a moment ago has no window yet (29 Nov: Thonny; he had to say "you can
            # set the arrangement now"). Wait for it here instead of making him come back.
            started, waited = time.monotonic(), list(missing) if all(just_opened(book, m) for m in missing) else []
            while missing and time.monotonic() - started < APPEAR_S and all(just_opened(book, m) for m in missing):
                await asyncio.sleep(0.3)
                open_now = await asyncio.to_thread(desk.windows)
                theirs = [w for w in open_now if not w.title.startswith(("Jarvis Hub", "Jarvis Windows"))]
                found, missing = match(asks, theirs)
            if not missing:   # the window that appeared is one Jarvis opened: it may be moved without asking
                for name in waited:
                    win = next((w for w in found if name.lower() in w.title.lower()), None)
                    if win is not None:
                        book.add(name, book.find(name).kind, win)
    if missing:
        titles = "; ".join(short(w.title) for w in open_now[:10] if not w.title.startswith("Jarvis Hub")) or "none"
        raise ToolError(f"No open window matches {', '.join(repr(m) for m in missing)}. Open right now: {titles}. "
                        "If it isn't open yet, open it now with open_app and call arrange_windows again in this same reply (it waits "
                        "for the new window to appear); otherwise name it by a word from one of those titles, or ask him which he means.")
    want = str(args.get("screen") or "laptop")
    which = pick_screen(screens, open_now, want)
    spots = tile(len(found), screens[which])
    name = "his laptop screen" if want == "laptop" else "the monitor"
    if want == "free":   # say which screen that turned out to be
        name = "the monitor" if which == pick_screen(screens, open_now, "monitor") and len(screens) > 1 else "his laptop screen"
    plan = ", ".join(f"{short(w.title)} on {SPOTS[len(found)][i]}" for i, w in enumerate(found))
    if args.get("confirmed") is not True and not free_to_move(found, ctx, desk if here else None, asked=args.get("asked") is True):
        return Result(f"Nothing has moved yet: he is typing or clicking right now. The plan for {name}: {plan}. Ask him ONCE, in a "
                      "few words, if you may move his windows. When he says yes, call arrange_windows again with the same windows and "
                      "confirmed true, in that same turn. Never ask a second time.")
    if here and desk is not None:
        moved = [short(w.title) for w, spot in zip(found, spots, strict=True) if desk.place(w, spot)]
    else:
        done = await far(hands, "place", {"moves": [{"handle": w.handle, "to": [s.x, s.y, s.w, s.h]} for w, s in zip(found, spots, strict=True)]})
        moved = [short(w.title) for w in found if w.handle in (done.get("moved") or [])]
    if len(moved) != len(found):
        stuck = [short(w.title) for w in found if short(w.title) not in moved]
        return Result(f"Moved {', '.join(moved) or 'nothing'}. Windows would not let me move: {', '.join(stuck)} "
                      "(some apps running as administrator refuse). Tell him in one line.", is_error=not moved)
    return Result(f"Done on {name}: {plan}.")
