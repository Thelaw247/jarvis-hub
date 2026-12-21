"""bluetooth: connect or disconnect a paired speaker or headphones on the laptop he is at (jarvis.reach.bluetooth)."""
import asyncio

from jarvis.reach import bluetooth
from jarvis.tools.base import Result, ToolContext, ToolError


async def run(args: dict, ctx: ToolContext) -> Result:
    action, device = str(args.get("action") or ""), " ".join(str(args.get("device") or "").split())[:60]
    if action not in ("connect", "disconnect", "list"):
        raise ToolError("Use connect, disconnect or list.")
    if getattr(ctx, "here", False):
        answer = await asyncio.to_thread(bluetooth.run, action, device)
    elif getattr(ctx, "hands", None) is not None:
        try:
            answer = await ctx.hands("bluetooth", {"action": action, "device": device})
        except Exception:  # noqa: BLE001 - an older voice program there, or it went away
            raise ToolError("The laptop he is at did not answer. Closing and reopening Jarvis Hub there fixes it. Say so in a few words.") from None
    else:
        raise ToolError("I can not reach the laptop he is at right now. Say so in a few words.")
    known = answer.get("devices") or {}
    paired = ", ".join(f"{n} ({'connected' if on else 'not connected'})" for n, on in known.items()) or "none"
    if not answer.get("ok"):
        raise ToolError(f"{answer.get('why') or 'That did not work.'}")
    if action == "list":
        return Result(f"Bluetooth speakers and headphones paired with his laptop: {paired}. Say it in one short line.")
    return Result(f"{answer.get('did')}. One short line.")
