"""not_for_me: the turn ends in silence. The talker stops at this call (jarvis.voice.talker_t1); this only names it."""
from jarvis.tools.base import Result, ToolContext

NAME = "not_for_me"


async def run(args: dict, ctx: ToolContext) -> Result:
    return Result("")
