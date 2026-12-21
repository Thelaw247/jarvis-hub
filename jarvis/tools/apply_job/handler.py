"""apply_job: his one yes puts a job's drafts into his folders (jarvis.reach.jobs)."""
import asyncio

from jarvis.reach import jobs
from jarvis.tools.base import Result, ToolContext, ToolError


async def run(args: dict, ctx: ToolContext) -> Result:
    job = str(args.get("job") or "").strip() or await asyncio.to_thread(jobs.latest, ctx.root)
    waiting = await asyncio.to_thread(jobs.describe, ctx.root, job) if job else []
    if not waiting:
        raise ToolError("No job has files waiting. Say so in a few words.")
    if args.get("confirmed") is not True:
        return Result(f"Waiting for his yes, nothing is in his folders yet: {'; '.join(waiting)}. Ask once; on his yes call "
                      "apply_job with confirmed true.")
    out = await asyncio.to_thread(jobs.apply, ctx.root, job)
    said = f"In place: {'; '.join(out['made']) or 'nothing'}."
    if out["failed"]:
        said += " Not done: " + "; ".join(f"{name} ({why})" for name, why in out["failed"]) + "."
    return Result(said + " Tell him in one line. He can say 'undo that' to take the last one back.", is_error=not out["made"])
