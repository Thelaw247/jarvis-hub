"""look: what is really in one of his folders (v0.35.0). Read-only: names, kinds, sizes, dates. Never contents.

His note of 29 Nov: he asked Jarvis to check the Assignment 4 folder for computer science and make the files the
rubric describes, and Jarvis talked about Canvas instead. Jarvis could open a thing by name (work_on) and create a
thing (files), but he had no way to SEE a folder, so he could not check before acting. This is that sight."""
from __future__ import annotations

import asyncio
import re
import time
import zipfile
from datetime import datetime
from pathlib import Path

from jarvis.reach import files, workfiles
from jarvis.reach.ls import SEARCH_AGE, TTL_S, Entry, ls, peek
from jarvis.tools.base import Result, ToolContext, ToolError

MAX_LINES, DEPTH, FIND_DEPTH, ZIP_NAMES = 80, 3, 7, 12
RESOLVE_S = 6.0   # finding the folder he means: the best match so far is taken when this runs out
BUDGET_S = 8.0   # the tool is cut off at 20 s (29 Nov: it was, on his OneDrive). Stop sooner and say what was seen.


def _size(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def _kids(folder: Path) -> list[Path]:
    return [e.path for e in ls(folder)]


def _line(e: Entry, depth: int, zips: bool) -> str:
    pad = "  " * depth
    if e.is_dir:
        inside = ls(e.path) if depth + 1 < DEPTH else peek(e.path)   # the deepest level isn't read just to count it
        return f"{pad}{e.name}/" + (f"  ({len(inside)} inside)" if inside is not None else "")
    line = f"{pad}{e.name}  ({_size(e.size)}, changed {datetime.fromtimestamp(e.mtime):%d %b %H:%M})"
    if zips and e.name.lower().endswith(".zip") and e.size < 30 * 1024 * 1024:
        try:
            with zipfile.ZipFile(e.path) as z:
                names = [n for n in z.namelist() if not n.endswith("/")]
            shown = ", ".join(Path(n).name for n in names[:ZIP_NAMES])
            line += f"\n{pad}  holds {len(names)} files: {shown}" + (" ..." if len(names) > ZIP_NAMES else "")
        except Exception:  # noqa: BLE001 - not a zip we can read: the name and size are still true
            pass
    return line


def tree(folder: Path, find: list[str] | None = None, budget_s: float = BUDGET_S) -> tuple[list[str], int, bool]:
    """The lines to show, how many more there were, and whether time ran out. With `find`, only names holding every
    word, at any depth. Zips are opened only at the top of the folder asked about (opening one can make OneDrive
    download it)."""
    lines, more, late = [], 0, False
    until = time.monotonic() + budget_s

    def walk(here: Path, depth: int) -> None:
        nonlocal more, late
        for e in ls(here, max_age=SEARCH_AGE if find else TTL_S):   # a search uses the names kept in memory
            if time.monotonic() > until:
                late = True
                return
            hit = find is None or all(w in e.name.lower() for w in find)
            if hit:
                if len(lines) < MAX_LINES:
                    where = f"   in {e.path.parent.relative_to(folder).as_posix()}" if find and e.path.parent != folder else ""
                    lines.append(_line(e, depth if find is None else 0, zips=depth == 0) + where)
                else:
                    more += 1
            if e.is_dir and depth + 1 < (FIND_DEPTH if find else DEPTH) and not e.name.startswith("_"):
                walk(e.path, depth + 1)

    walk(folder, 0)
    return lines, more, late


def resolve(ask: str, cc, table: dict[str, Path]) -> Path | None:
    """His words → a folder inside his four places. A place and a path, or a course and the best-named folder in it."""
    text = ask.strip().strip("/\\")
    low = text.lower().replace("\\", "/")
    for place, base in table.items():
        for name in (files.NAMES[place].lower(), place.replace("_", " ")):
            if low == name:
                return base
            if low.startswith(name + "/"):
                try:
                    p = files.spot(table, place, text[len(name) + 1:])
                except files.Refused:
                    return None
                return p if p.is_dir() else (p.parent if p.is_file() else None)
    if cc is None:
        return None
    course = workfiles.pick_course(cc, text)
    # "math 133 class content", "the chem folder": those words name no folder inside the course (29 Nov: "class
    # content" picked "00 Class-Wide")
    text = re.sub(r"\bclass content\b|\bfolders?\b|\bcourse\b|\bfiles?\b|\beverything\b", " ", text, flags=re.I)
    roots = [(workfiles.course_folder(cc, str(course["course"])), course)] if course else \
        [(workfiles.course_folder(cc, str(c["course"])), c) for c in cc.courses()]
    best: tuple[float, int, Path] | None = None
    until = time.monotonic() + RESOLVE_S
    for root, c in roots:
        if root is None:
            continue
        skip = set(workfiles.tokens(str(c["course"]))) | set(workfiles.tokens(str(c.get("title") or "")))
        want = [w for w in workfiles.tokens(text) if w not in skip and w not in ("folder", "the", "for", "in", "my")]
        if not want:
            if course:
                return root
            continue
        level = [e.path for e in ls(root, max_age=SEARCH_AGE) if e.is_dir]
        deepest = 4 if course else 2   # no course named: only each course's sections and what is in them
        for depth in range(deepest):
            for p in level:
                score = workfiles._score(want, workfiles.tokens(p.name))  # noqa: SLF001
                if score > 0 and (best is None or (score, -depth) > (best[0], -best[1])):
                    best = (score, depth, p)
            if depth + 1 >= deepest or time.monotonic() > until:   # don't read a level that won't be searched
                break
            level = [k.path for p in level for k in ls(p, max_age=SEARCH_AGE) if k.is_dir and not k.name.startswith("_")]
            if not level:
                break
        if course and best is None:
            return root   # the course is right even if the words inside it matched nothing: show the course
    return best[2] if best else None


def look(ask: str, find: str, cc, table: dict[str, Path]) -> str:
    folder = resolve(ask, cc, table)
    if folder is None:
        raise ToolError(f"I couldn't tell which folder {ask!r} is. His places: {', '.join(files.NAMES[p] for p in table)}; "
                        "inside Class Content, name the course and the folder. Try again with a course code, or ask him.")
    words = [w for w in re.findall(r"[a-z]+|\d+(?:\.\d+)*", find.lower()) if w] or None   # "PPS8" finds "PPS 8" too
    lines, more, late = tree(folder, words)
    widened = ""
    if words and not lines and cc is not None:   # not in that folder: the whole course before giving up
        top = next((p for p in (folder, *folder.parents) if p.parent == cc.root), None)
        if top is not None and top != folder:
            widened = f"Not in {files.label(table, folder)}, so I looked through all of {top.name}. "
            folder = top
            lines, more, late = tree(folder, words)
    where = files.label(table, folder)
    if not lines:
        return ((f"{where}: nothing named like {find!r} anywhere inside. Ask where_is for it: it knows every file in all "
                 "his folders, and he often keeps a copy in Downloads. Canvas comes after that.")
                if words else f"{where} is empty.")
    where = widened + where
    head = f"{where}" + (f", names with {find!r}:" if words else ":") + f"\n(its path: {folder})"
    tail = (f"\n... and {more} more (narrow it with find)." if more else "")
    if late:
        tail += "\n(I stopped there: this folder is slow to read. Look again at one subfolder for the rest.)"
    return (f"{head}\n" + "\n".join(lines) + tail +
            "\n(To read one, read_document with that path plus the file's name. Decide only after you have read the instructions here.)")


async def run(args: dict, ctx: ToolContext) -> Result:
    ask = str(args.get("where") or "").strip()
    if not ask:
        raise ToolError("Say which folder.")
    if not getattr(ctx, "here", False) and getattr(ctx, "hands", None) is not None:
        raise ToolError("He is at the other laptop; I can only look in the folders of the laptop I run on. His Class Content "
                        "is the same on both (OneDrive), so say what is there from here if that is what he needs.")
    table = files.places()
    return Result(await asyncio.to_thread(look, ask, str(args.get("find") or "").strip(), ctx.classes, table))
