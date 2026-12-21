"""where_is: the index of his files, asked by name (v0.39.0, jarvis/reach/index.py)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path

from jarvis.reach import files, index
from jarvis.reach.desktop import in_front
from jarvis.tools.base import Result, ToolContext, ToolError

OPEN = getattr(os, "startfile", None)   # Windows: the file's own app. None elsewhere (then nothing is opened)
# what may be opened from anywhere: documents and pictures. Never a kind Windows would run, and outside Class
# Content no web page or script either (a downloaded one is not his own work)
SAFE = (".pdf", ".docx", ".doc", ".pptx", ".xlsx", ".md", ".txt", ".png", ".jpg", ".jpeg", ".csv")
HIS_OWN = (".html", ".htm", ".py", ".m")


def size(n: int) -> str:
    return f"{n / 1_048_576:.1f} MB" if n >= 1_048_576 else f"{max(1, round(n / 1024))} KB"


def may_open(hit: index.Hit) -> bool:
    kind = hit.path.suffix.lower()
    return hit.is_dir or kind in SAFE or (hit.place == "class_content" and kind in HIS_OWN)


def the_index() -> index.Index:
    return index.current() or index.Index(files.places(), watch=False)


async def run(args: dict, ctx: ToolContext) -> Result:
    what = str(args.get("what") or "").strip()
    inside = str(args.get("inside") or "").strip()
    if not what and not inside:
        raise ToolError("Which file? Give its name or part of it, like 'pps 8' or 'resume'; or what it says, as inside.")
    idx = the_index()
    place = args.get("place") if args.get("place") in idx.places else None
    if inside:          # v0.61.0: what his files say, not what they are called
        found, cut = await asyncio.to_thread(idx.inside, f"{inside} {what}".strip(), place)
        more = (" Not every file was read in the time allowed (the newest were): ask again and more are read."
                if cut else "")
        if not found:
            return Result(f"None of his notes, documents or slides (text, Word, PowerPoint) say anything like {inside!r}."
                          f"{more} PDFs and pictures are not read by this search: read_document reads one when you know which.")
        opened = ""
        if args.get("open"):         # open the one file that says it best; with a tie, ask which
            best = found[0][0]
            if len(found) == 1 or best.score > found[1][0].score:
                opened = "\n" + (await put(best, ctx) if may_open(best) else "Not opened: that kind of file is never opened for him.")
            else:
                opened = "\nNot opened: more than one says it. Ask him which, by the place or the date."
        return Result("Found inside his files, best match first:\n" + "\n".join(
            f"{i}. {idx.label(h)} (changed {index.when(h.mtime)}): \"{line}\"" for i, (h, line) in enumerate(found, 1))
            + "\nThe quoted line is what the file says: answer from it, and read_document the file for more." + more + opened)
    hits = await asyncio.to_thread(idx.find, what, place, 8)
    still = " (The index is still being read after a restart; if it should be there, ask again in a moment.)" if idx.partial else ""
    if not hits:
        where = files.NAMES[place] if place else "his Class Content, Desktop, Documents or Downloads"
        return Result(f"Nothing named like {what!r} in {where}.{still} Try fewer words or the number alone; if it is course "
                      "work he hasn't downloaded, tell him it isn't on the laptop before you offer Canvas.")
    partly = "Nothing holds all of those words. These hold some of them (best first):\n" if hits[0].score < 1 else ""
    lines = [f"{i}. {idx.label(h)}" + ("/" if h.is_dir else f"  ({size(h.size)}, changed {index.when(h.mtime)})") for i, h in enumerate(hits, 1)]
    clear = hits[0].score >= 1 and (len(hits) == 1 or round(hits[0].score) > round(hits[1].score) or hits[0].name == hits[1].name)
    opened = ""
    if args.get("open") and clear and may_open(hits[0]):
        opened = await put(hits[0], ctx)
    elif args.get("open") and not clear:
        opened = "Not opened: more than one fits. Ask him which, by what tells them apart (the place or the date)."
    elif args.get("open"):
        opened = "Not opened: that kind of file is never opened for him. Tell him where it is."
    same = len({h.name for h in hits[:2]}) == 1 and len(hits) > 1
    note = " The first two are the same file in two places." if same else ""
    return Result(partly + "\n".join(lines) + (f"\n{opened}" if opened else "") + note + still)


async def put(hit: index.Hit, ctx: ToolContext) -> str:
    here = bool(getattr(ctx, "here", False))
    if not here or OPEN is None:
        return "Not opened: he isn't at the laptop the files are on. Tell him where it is."
    desk, book = getattr(ctx, "desktop", None), getattr(ctx, "opened", None)
    try:
        if book is not None:   # the same care as work_on (v0.34.0): lift what is open, never a second copy
            win = await asyncio.to_thread(book.window, hit.name, desk)
            if win is not None:
                await asyncio.to_thread(desk.raise_, win)
                return f"{hit.name} was open already: brought to the front."
            book.add(hit.name, "file")
        found = (lambda win: book.add(hit.name, win=win)) if book is not None else None
        await asyncio.to_thread(in_front(OPEN, desk, hint=Path(hit.name).stem, found=found), str(hit.path))
    except Exception:  # noqa: BLE001 - it didn't open: the list above still says where it is
        return "It wouldn't open. Tell him where it is."
    return f"Opened on his laptop: {hit.name}."
