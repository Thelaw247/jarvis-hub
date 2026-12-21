import hashlib

from jarvis.reach import route
from jarvis.tools.base import Result, ToolContext, ToolError

WORD = {"drive": "by car", "bike": "by bike", "walk": "on foot"}


def _time(minutes: int) -> str:
    hours, rest = divmod(int(minutes), 60)
    return f"{hours} h {rest} min" if hours and rest else f"{hours} h" if hours else f"{rest} min"


async def run(args: dict, ctx: ToolContext) -> Result:
    start, end = str(args.get("from") or "").strip(), str(args.get("to") or "").strip()
    if not start or not end:
        raise ToolError("A route needs two places: where from and where to. Ask him for the one that is missing.")
    try:
        found = await route.find(start[:120], end[:120], str(args.get("mode") or "drive"), client=ctx.extra.get("http"))
    except route.NoRoute as e:
        raise ToolError(str(e)) from e
    key = hashlib.sha1(f"{start}|{end}|{found['mode']}".lower().encode()).hexdigest()[:10]
    window = {"id": f"w-route-{key}", "type": "route", "title": f"To {found['to']['name']}"[:60], "size": "2x2", "data": found}
    return Result(f"On screen: the way from {found['from']['name']} to {found['to']['name']} {WORD[found['mode']]}: "
                  f"{found['km']} km, about {_time(found['minutes'])}. Say the distance and the time in one line; "
                  "the window has a link to the full map in his browser.", show=("window.push", window))
