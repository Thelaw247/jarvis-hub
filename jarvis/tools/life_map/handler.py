"""life_map: he reshapes the map of his life by asking (jarvis.reach.lifemap)."""
import asyncio

from jarvis.reach import lifemap
from jarvis.tools.base import Result, ToolContext, ToolError, redraw_soon


async def run(args: dict, ctx: ToolContext) -> Result:
    action = str(args.get("action") or "")
    if action == "show":
        seen = await asyncio.to_thread(lifemap.outline, ctx.root)
        return Result(f"On his life map besides School and his courses: {seen or 'nothing yet'}.")
    try:
        said = await asyncio.to_thread(lambda: lifemap.change(
            ctx.root, action, str(args.get("name") or ""), under=str(args.get("under") or ""), summary=str(args.get("summary") or ""),
            note=str(args.get("note") or ""), new_name=str(args.get("new_name") or "")))
    except ValueError as exc:
        raise ToolError(str(exc)) from None
    if getattr(ctx, "refresh", None) is not None:
        try:
            redraw_soon(ctx.refresh)   # v0.41.0: he isn't kept waiting for the hub to redraw
        except Exception:  # noqa: BLE001 - the map is saved; the hub catches up on its next pass
            pass
    return Result(said + " One short line.")
