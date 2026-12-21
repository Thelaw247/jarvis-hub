from jarvis.tools.base import Result, ToolContext, ToolError


async def run(args: dict, ctx: ToolContext) -> Result:
    question = str(args.get("question", "")).strip()
    if not question:
        raise ToolError("Say what to research.")
    depth = args.get("depth") or "standard"
    t = await ctx.tasks.start("research", question, args={"depth": depth})
    return Result(f"Research started as task {t.id} ({depth}). If you have said nothing yet this turn, say a short 'On it'; otherwise say nothing more. The answer comes back when it's "
                  "done.", note="task")
