"""learn: a lesson about how to do his work, into the area's brief (jarvis.reach.jobs.learn)."""
import asyncio

from jarvis.reach import files, jobs
from jarvis.tools.base import Result, ToolContext, ToolError


async def run(args: dict, ctx: ToolContext) -> Result:
    try:
        return Result(await asyncio.to_thread(jobs.learn, ctx.root, str(args.get("area") or "general"), str(args.get("lesson") or "")))
    except files.Refused as exc:
        raise ToolError(str(exc)) from None
