"""work_on: find the work he means (jarvis.reach.workfiles), open it on his laptop, put its deadline on the hub."""
import asyncio
import os
import subprocess
from datetime import datetime
from pathlib import Path

from jarvis.reach import index as file_index
from jarvis.reach import workfiles
from jarvis.reach.classes import slug, when
from jarvis.reach.desktop import in_front
from jarvis.tools.base import Result, ToolContext, ToolError

CLAUDE_APP, CLAUDE_WEB = "claude://", "https://claude.ai/new"


def claude_running() -> bool:
    """Is the Claude app already open? (Windows task list; anywhere else: assume not.)"""
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq claude.exe", "/NH"], capture_output=True, text=True, timeout=4,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return "claude.exe" in out.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


OPEN = getattr(os, "startfile", None)   # Windows: the file's own app. None elsewhere (then nothing is opened)
MAX_OPEN = 2


def due_id(key: str) -> str:
    return f"due-{slug(key)[:40]}"


async def run(args: dict, ctx: ToolContext) -> Result:
    cc = ctx.classes
    ask = str(args.get("what") or "").strip()
    if not ask:
        raise ToolError("What should I pull up? Give the course or the piece of work, like 'GE 122 practice 6'.")
    now = datetime.now()
    work = await asyncio.to_thread(workfiles.find, cc, ask, now)   # OneDrive folders: off the loop, or his voice stutters
    elsewhere = "" if work is not None else await asyncio.to_thread(file_index.elsewhere, ask)
    if work is None:
        codes = ", ".join(str(c["course"]) for c in cc.courses()) or "none on file"
        close = await asyncio.to_thread(workfiles.near, cc, ask)
        if close:   # v0.30.0: offer what is nearest instead of "it isn't there"
            raise ToolError(f"Nothing in his Class Content folder is called {ask!r}. The closest there: {'; '.join(close)}. If one of "
                            "these is plainly what he means, call work_on again with that name exactly as written here. If not, ask where_is "
                            "for it (it knows every file in his folders), then tell him the closest one or two and ask which. Canvas "
                            "comes last, and only after you have told him it isn't in his folders." + elsewhere)
        raise ToolError(f"Nothing in his Class Content folder matches {ask!r}. His courses: {codes}. Ask where_is for it (it knows every file in his folders); if it isn't there either, ask him which course or which number. Canvas comes last." + elsewhere)
    root = cc.root.resolve()
    files = [f for f in work.files if root in f.resolve().parents][:MAX_OPEN]   # never anything outside Class Content
    opened: list[str] = []
    again: set[str] = set()   # things that were open already (Jarvis opened them earlier) and were only brought forward
    here = bool(getattr(ctx, "here", False))
    hands = getattr(ctx, "hands", None) if not here else None   # he is at the other laptop: its voice program opens it there
    can = (here and OPEN is not None) or hands is not None

    async def put(what) -> bool:
        """Open a file or folder inside Class Content, or a web page, on the laptop he is at."""
        try:
            if here:
                # Windows takes over a second to start the app (v0.29.1), and from the background the window comes up
                # underneath the full-screen hub unless it is lifted (v0.29.2: jarvis.reach.desktop.in_front)
                hint = what.stem if isinstance(what, Path) else ""
                desk, book = getattr(ctx, "desktop", None), getattr(ctx, "opened", None)
                name = what.name if isinstance(what, Path) else str(what)
                if book is not None:   # v0.34.0: he knows what he opened; a second "pull it up" lifts it, never a second copy
                    win = await asyncio.to_thread(book.window, name, desk)
                    if win is not None:
                        await asyncio.to_thread(desk.raise_, win)
                        again.add(name)
                        return True
                    book.add(name, "file" if isinstance(what, Path) else "page")
                found = (lambda win: book.add(name, win=win)) if book is not None else None
                await asyncio.to_thread(in_front(OPEN, desk, hint=hint, found=found), str(what))
                return True
            if isinstance(what, Path):
                answer = await hands("open", {"file": what.resolve().relative_to(root).as_posix()})
            else:
                answer = await hands("open", {"url": str(what)})
            return bool(answer.get("ok"))
        except Exception:  # noqa: BLE001 - it didn't open; the reply says where it is instead
            return False

    extra = [str(a) for a in (args.get("also") or []) if a in ("claude", "lecture_notes", "course_page")]
    if can:
        def around() -> tuple:
            """The folder checks for what else to open, in one go and off the loop (OneDrive answers slowly)."""
            whole = work.path is not None and work.path.is_dir()
            folder = workfiles.course_folder(cc, work.course)
            lectures = (sorted((p for p in (folder / "Lectures").glob("L[0-9]*") if p.is_dir()), key=lambda p: p.name)
                        if folder is not None and "lecture_notes" in extra and (folder / "Lectures").is_dir() else [])
            notes = workfiles._openable(lectures[-1])[:1] if lectures else []
            page = folder is not None and "course_page" in extra and (folder / "index.html").is_file()
            return whole, folder, lectures, notes, page

        whole, folder, lectures, notes, page = await asyncio.to_thread(around)
        for f in files or ([work.path] if whole else []):
            if await put(f):
                opened.append(f.name + (" (it was open already: brought to the front)" if f.name in again else ""))
        if work.url and not files and await put(work.url):   # it lives online (WebAssign, a Canvas quiz): its own page
            opened.append("its page in your browser")
        for f in notes:
            if await put(f):
                opened.append(f"the notes for {lectures[-1].name.split(' - ')[-1]}")
        if page and await put(folder / "index.html"):
            opened.append("the course page")
        if "claude" in extra:
            if here:
                if await asyncio.to_thread(claude_running):
                    opened.append("Claude (it was open already)")
                elif await put(CLAUDE_APP):
                    opened.append("Claude")
                elif await put(CLAUDE_WEB):
                    opened.append("Claude in your browser")
            else:
                try:
                    answer = await hands("open", {"app": "claude"})
                    if answer.get("ok"):
                        opened.append("Claude (it was open already)" if answer.get("was_open") else "Claude")
                except Exception:  # noqa: BLE001
                    pass
    if ctx.publish is not None and work.url:   # Canvas can't be framed in the hub: a card that opens it in his browser
        await ctx.show("window.push", {"id": f"w-web-{slug(work.course)}-{slug(work.label)[:24]}", "type": "web", "size": "2x1",
                                       "title": f"{work.course} {work.label}"[:120],
                                       "data": {"pages": [{"id": "p-work", "url": work.url, "title": work.label[:120], "frame": "no"}], "active": "p-work"}})
    if ctx.publish is not None:   # the hub: the deadline, then the course (its next classes and what else is due)
        if work.due is not None:
            await ctx.show("window.push", {"id": f"w-{due_id(work.due.key)}", "type": "countdown", "title": f"{work.course} {work.due.title}",
                                           "ref": due_id(work.due.key)})
        await ctx.show("window.push", {"id": f"w-{slug(work.course)}", "type": "branch_card", "title": work.course, "ref": slug(work.course)})
    said = [f"{work.course} · {work.label}" + (f" ({work.why})" if work.why else "")]
    if opened:
        said.append("Opened on his laptop: " + ", ".join(opened) + ".")
        try:                         # a hint only: never let it hold up the answer (or a test's teardown)
            newer = await asyncio.wait_for(asyncio.to_thread(newer_copy, files), 1.5)
        except Exception:  # noqa: BLE001
            newer = ""
        if newer:
            said.append(newer)
    elif work.path is not None:
        where = str(work.path.relative_to(cc.root)) if root in work.path.resolve().parents else work.path.name
        reason = ("there is no file in it to open, or it would not open on the laptop he is at" if can else
                  "he is talking from the other laptop and its voice program isn't reachable" if not here else
                  "this isn't a Windows laptop")
        said.append(f"Not opened ({reason}). It is in Class Content: {where}.")
    elif work.url:
        said.append(f"It lives online and wasn't opened ({'the laptop he is at did not open it; if that keeps happening, closing and reopening Jarvis Hub there fixes it' if not here else 'this is not a Windows laptop'}): {work.url}")
    else:
        said.append("There is no folder for it in Class Content yet, so nothing was opened.")
    if work.due is not None:
        try:
            soon = 0 <= (work.due.due.replace(tzinfo=None) - now.replace(tzinfo=None)).total_seconds() <= 86400
        except Exception:  # noqa: BLE001 - an odd date: treat it as not urgent
            soon = False
        due = (f"due {when(work.due.due, now)}" + (f" on {work.due.platform}" if work.due.platform else "")
               + (f", about {work.due.remaining_min} minutes of work left" if work.due.remaining_min else ""))
        said.append(f"It is {due}: within a day, so say so." if soon else
                    f"(For you, not to read out unless he asks: {due}.)")
    return Result(" ".join(said))


def newer_copy(files: list[Path]) -> str:
    """v0.61.0: a copy of the same work, changed later, outside Class Content (Bar level 7: he worked on the lab
    report in Downloads last night, and the older copy in Class Content was the one opened)."""
    idx = file_index.current()
    if idx is None or not files or idx.partial or not idx.walked:
        return ""                   # the index is still being read (after a start): say nothing rather than wait
    try:
        for f in files:
            mine, then = workfiles.family(f.name), f.stat().st_mtime
            words = " ".join(w for w in mine.split() if len(w) > 1)[:60]
            for hit in idx.find(words, limit=12, folders=False):
                if (hit.place != "class_content" and hit.mtime > then + 60 and workfiles.family(hit.name) == mine
                        and hit.path.suffix.lower() == f.suffix.lower()):
                    return (f"A newer copy of {f.name} is in {idx.label(hit)} (changed {file_index.when(hit.mtime)}). If "
                            "he means the one he worked on most recently, open that one with where_is (open: true).")
    except Exception:  # noqa: BLE001 - only a hint: never let it break the answer
        return ""
    return ""
