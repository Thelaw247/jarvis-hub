"""draft: a task prepares a file; it reaches his folder only on his yes (jarvis.reach.jobs)."""
import asyncio

from jarvis.reach import files, jobs
from jarvis.tools.base import Result, ToolContext, ToolError


async def run(args: dict, ctx: ToolContext) -> Result:
    try:
        return Result(await asyncio.to_thread(jobs.stage, ctx.root, str(getattr(ctx, "job", "") or ""), args))
    except files.Refused as exc:
        raise ToolError(str(exc)) from None
