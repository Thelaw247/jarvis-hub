from jarvis.canvas import CanvasError, SignInNeeded
from jarvis.tools.base import Result, ToolContext, ToolError


async def run(args: dict, ctx: ToolContext) -> Result:
    link = str(args.get("link", "")).strip()
    if not link:
        raise ToolError("Give the Canvas link or path from canvas_find.")
    try:
        item = await ctx.canvas.read(link)
    except SignInNeeded as exc:
        # Laptop B, 2026-11-22: this surfaced as "Search Canvas failed (SignInNeeded)", which told Jarvis nothing.
        raise ToolError("Canvas isn't signed in on this laptop, so I can't look there. Do NOT open anything yet (his rule, 29 Nov: "
                        "never open Canvas without his say-so). First check his Class Content folder with work_on if you haven't. "
                        "If it has to be Canvas, tell him in one line that Canvas needs a sign-in and ask if he wants the sign-in "
                        "window opened now. Only on his yes, call sign_in with site canvas; you are told when it has worked.") from exc
    except CanvasError as exc:
        raise ToolError(f"Canvas didn't answer ({str(exc)[:120]}). Say so in one line; don't retry the same call.") from exc
    if item.file_path is not None and ctx.documents is not None:
        doc = await ctx.documents.read(str(item.file_path))
        return Result(item.header() + "\n\n" + doc.as_text())
    return Result(item.text())
