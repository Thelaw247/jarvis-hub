"""open_app: any installed application, by name (jarvis.reach.apps: a Start Menu match or nothing opens)."""
import asyncio
import os

from jarvis.reach import apps
from jarvis.reach.desktop import in_front
from jarvis.tools.base import Result, ToolContext, ToolError


def not_found(name: str, near: list[str]) -> str:
    """What Jarvis is told when no app has that name (the Jarvis Bar replays it too)."""
    if not near:
        return f"No application called \"{name}\" is installed on that laptop. Ask which he means, or offer its website."
    return (f"No application called \"{name}\" is installed on that laptop. Installed names that sound like it, closest"
            f" first: {', '.join(near)}. If one fits what he is doing, open it now with open_app and say which you took;"
            " ask him only if none fits.")


async def run(args: dict, ctx: ToolContext) -> Result:
    name = " ".join(str(args.get("app") or "").split())[:80]
    if not name:
        raise ToolError("Say which application.")
    if getattr(ctx, "here", False):
        start = getattr(os, "startfile", None)   # v0.29.2: lifted over the hub once its window shows
        desk, book = getattr(ctx, "desktop", None), getattr(ctx, "opened", None)
        if book is not None:   # v0.34.0: opened by Jarvis earlier and still open: lift it, don't start it twice
            win = await asyncio.to_thread(book.window, name, desk)
            if win is not None:
                await asyncio.to_thread(desk.raise_, win)
                return Result(f"{name} was open already (you opened it earlier): brought to the front. One short line.")
        found = (lambda win: book.add(name, "app", win)) if book is not None else None
        opener = in_front(start, desk, hint=name, found=found) if start is not None else None
        answer = await asyncio.to_thread(lambda: apps.open_app(name, opener=opener))
        if book is not None and answer.get("ok"):
            book.add(name, "app")
    elif getattr(ctx, "hands", None) is not None:
        try:
            answer = await ctx.hands("app", {"app": name})
        except Exception:  # noqa: BLE001
            raise ToolError("The laptop he is at didn\'t answer, so nothing was opened. Closing and reopening Jarvis Hub "
                            "there fixes it. Say so in a few words.") from None
    else:
        raise ToolError("I can\'t reach the laptop he is at right now. Say so in a few words.")
    if answer.get("ok"):
        return Result(f"Opened {answer.get('opened') or name} on his laptop. One short line.")
    if answer.get("why") == "not_found":
        raise ToolError(not_found(name, answer.get("near") or []))
    raise ToolError("That application wouldn\'t open on that laptop. Say so in a few words.")
