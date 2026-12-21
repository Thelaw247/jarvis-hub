"""The index of his files: every name in the folders Jarvis may use, kept in memory and kept current (v0.39.0).

He asked for it on 29 Nov: "he should have an index maintained of all the files in the folders he has access to
that updates in real time, so he knows where everything is and where to find it", shown in the life map under
Computer. That morning Jarvis had gone to Canvas for a practice set that sat in both Class Content and Downloads.

What it is:
  - the four places (jarvis.reach.files.places: Class Content, Desktop, Documents, Downloads), walked once when the
    core starts. Names, kinds, sizes and dates only; never a file's contents. In memory only: nothing about his
    files is written to disk or to the log.
  - kept current by the system's own change notices (the `watchfiles` package: ReadDirectoryChangesW on Windows).
    A file that is saved, moved, renamed or deleted is in or out of the index within about a second. Without the
    package, or if watching fails, everything is walked again every two minutes instead.
  - find(): where something is, by name, across all of it. No disk is touched, so it answers in milliseconds.

It is built on the listings jarvis.reach.ls already keeps (work_on and look search the same ones).
"""
from __future__ import annotations

import contextlib
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from jarvis.reach import ls, workfiles
from jarvis.reach.files import NAMES

log = logging.getLogger("jarvis.reach.index")

# folders that hold a program's own files, never something he would ask for by name
SKIP = {"node_modules", "__pycache__", "site-packages", "venv", "env", "dist", "build", "target", "obj", "bin",
        "$RECYCLE.BIN", "AppData", "System Volume Information"}
WALK_EVERY_S = 4 * 3600.0   # a full walk as a safety net while change notices are arriving (v0.41.0: was every
                            # half hour, 25 to 56 s of disk reading each time on his laptop, for nothing new)
WALK_BLIND_S = 120.0        # ... and this often when they are not
BURST = 150                 # more changed folders than this at once: walk everything instead
_CURRENT: Index | None = None
READABLE = (".md", ".txt", ".csv", ".tex", ".html", ".htm", ".docx", ".pptx")   # his writing, not data or code
READ_MOST = 3_000_000
PRIVATE = re.compile(r"pass(?:word|wd)|secret|token|credential|api[ _-]?key|\.env|recovery|2fa|backup codes", re.I)
_TEXTS: dict = {}               # path -> (mtime, words); about 30 MB at most
_TEXT_CHARS = 30_000_000


def _local(path: Path) -> bool:
    """False for a OneDrive placeholder (online only or recall on open), so reading never downloads it."""
    try:
        attrs = getattr(path.stat(), "st_file_attributes", 0)
    except OSError:
        return False
    return not attrs & (0x400000 | 0x1000 | 0x40000)    # RECALL_ON_DATA_ACCESS, OFFLINE, RECALL_ON_OPEN


def _text_of(path: Path, mtime: float) -> str:
    """A file's words in lower case (Word and PowerPoint read from their XML), kept until the file changes."""
    got = _TEXTS.get(str(path))
    if got is not None and got[0] == mtime:
        return got[1]
    text = ""
    try:
        if path.suffix.lower() in (".docx", ".pptx"):
            import zipfile  # noqa: PLC0415
            with zipfile.ZipFile(path) as z:
                parts = [n for n in z.namelist() if n.startswith(("word/document", "ppt/slides/slide")) and n.endswith(".xml")]
                text = " ".join(re.sub(r"<[^>]+>", " ", z.open(n).read(2_000_000).decode("utf-8", "ignore")) for n in parts[:60])
        else:
            text = path.read_text(encoding="utf-8", errors="ignore")
            if path.suffix.lower() in (".html", ".htm"):
                text = re.sub(r"<[^>]+>", " ", text)
    except Exception:  # noqa: BLE001 - unreadable (locked, broken, not really that kind): it holds nothing
        text = ""
    text = text[:200_000].lower()
    if sum(len(t) for _, t in _TEXTS.values()) + len(text) > _TEXT_CHARS:
        _TEXTS.clear()
    _TEXTS[str(path)] = (mtime, text)
    return text


COMMON = {"the", "and", "for", "my", "his", "with", "from", "that", "this", "one", "file", "files", "folder", "doc",
          "document", "thing", "stuff", "new", "old", "what", "did", "say", "said", "how", "much", "are", "was", "were",
          "where", "when", "which", "who", "about", "would", "will", "have", "had", "does", "there", "write", "wrote"}


def skipped(name: str) -> bool:
    return name.startswith((".", "_", "~$")) or name in SKIP


@dataclass(frozen=True)
class Hit:
    place: str          # class_content, desktop, documents, downloads
    path: Path
    name: str
    is_dir: bool
    mtime: float
    size: int
    score: float


class Index:
    def __init__(self, places: dict[str, Path], *, watch: bool = True) -> None:
        # the most specific place first, so a file in Class Content (which lies on the Desktop) is counted there
        self.places = dict(sorted(places.items(), key=lambda kv: -len(str(kv[1]))))
        self.watch = watch
        self.live = False            # change notices are arriving
        self.walked = 0.0            # when the last full walk finished (time.time), 0 before the first
        self.changes = 0             # change notices handled since the start
        self._lock = threading.Lock()
        self._kick = threading.Event()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._tokens: dict[str, list[str]] = {}
        self._paths: dict = {}
        self._everywhere: str | None = None
        self._flat: tuple[int, list] | None = None

    # ------------------------------------------------------------------ building it
    def _inner(self, place: str) -> set[str]:
        """Other places that lie inside this one: walked and counted as themselves, not twice."""
        root = self.places[place]
        return {str(r) for p, r in self.places.items() if p != place and root in r.parents}

    def walk(self) -> int:
        """Read every folder of every place afresh. Returns how many folders."""
        with self._lock:
            n = 0
            for place, root in self.places.items():
                inner = self._inner(place)
                n += ls.walk(root, skip=lambda e, inner=inner: skipped(e.name) or str(e.path) in inner)
            self.walked = time.time()
            return n

    def start(self) -> None:
        """From now on: a walk, then change notices, in two background threads. Safe to call once."""
        if self._threads:
            return
        ls.AFTER_FORGET.append(self._forgotten)

        def keep() -> None:
            while not self._stop.is_set():
                started = time.monotonic()
                with contextlib.suppress(Exception):
                    n = self.walk()
                    log.info("index.walked", extra={"count": n, "ms": round((time.monotonic() - started) * 1000)})
                self._kick.wait(WALK_EVERY_S if self.live else WALK_BLIND_S)
                self._kick.clear()

        self._threads = [threading.Thread(target=keep, name="jarvis-index-walk", daemon=True)]
        if self.watch:
            self._threads.append(threading.Thread(target=self._watch, name="jarvis-index-watch", daemon=True))
        for t in self._threads:
            t.start()

    def _forgotten(self) -> None:
        self.walked = 0.0
        self._kick.set()

    def stop(self) -> None:
        self._stop.set()
        self._kick.set()
        with contextlib.suppress(ValueError):
            ls.AFTER_FORGET.remove(self._forgotten)

    @property
    def partial(self) -> bool:
        """The first walk (or the one after a change by Jarvis) hasn't finished: an answer may be missing things."""
        return not self.walked

    def _watch(self) -> None:
        try:
            from watchfiles import (
                watch,  # noqa: PLC0415 - optional: without it the walk runs every two minutes
            )
        except ImportError:
            log.info("index.watch", extra={"status": "off", "reason": "watchfiles is not installed (setup-tools.bat adds it)"})
            return
        tops = [str(r) for p, r in self.places.items() if not any(o in r.parents for o in self.places.values())]
        while not self._stop.is_set():
            try:
                self.live = True
                log.info("index.watch", extra={"status": "on", "count": len(tops)})
                for batch in watch(*tops, watch_filter=None, debounce=400, step=100, stop_event=self._stop,
                                   recursive=True, raise_interrupt=False):
                    self.changed({p for _, p in batch})
            except Exception as exc:  # noqa: BLE001 - a folder went away, a drive hiccup: walk instead, then try again
                log.warning("index.watch", extra={"status": "failed", "error": type(exc).__name__})
            self.live = False
            self._kick.set()
            self._stop.wait(60.0)

    def _mine(self, path: Path) -> bool:
        """Is this path inside a place, and not inside something the index leaves out?"""
        for root in self.places.values():
            if path == root:
                return True
            if root in path.parents:
                return not any(skipped(part) for part in path.relative_to(root).parts[:-1])
        return False

    def changed(self, paths: set[str]) -> None:
        """The system says these changed: read their folders again (and a new folder's inside; a gone one is dropped)."""
        folders: set[Path] = set()
        for raw in paths:
            p = Path(raw)
            if not self._mine(p) or skipped(p.name):
                continue
            folders.add(p.parent)
            if not p.exists():
                ls.drop(p)
            elif p.is_dir():
                folders.add(p)
        if len(folders) > BURST:       # a sync, an unzip: one walk is cheaper than hundreds of re-reads
            self._kick.set()
            return
        for folder in folders:
            fresh = ls.ls(folder, max_age=0.0)
            for e in fresh:            # a folder that just appeared (dragged in, unzipped) is read all the way down
                if e.is_dir and not skipped(e.name) and ls.peek_any(e.path) is None:
                    ls.walk(e.path, pause_s=0, skip=lambda x: skipped(x.name))
        self.changes += len(folders)

    # ------------------------------------------------------------------ asking it
    def place_of(self, path: Path) -> str | None:
        return next((p for p, r in self.places.items() if path == r or r in path.parents), None)

    def entries(self, place: str | None = None):
        """Every indexed file and folder: (place, entry). A place inside another is counted once, as itself."""
        for p, root in self.places.items():
            if place and p != place:
                continue
            inner = self._inner(p)
            for folder, rows in ls.under(root):
                if any(str(folder) == i or str(folder).startswith(i + os.sep) for i in inner):
                    continue
                for e in rows:
                    if not skipped(e.name) and str(e.path) not in inner:
                        yield p, e

    def _names(self) -> list[tuple[str, ls.Entry, str]]:
        """Every indexed name, flat: (place, entry, its name in lower case). Rebuilt only after a folder changed."""
        flat = self._flat
        if flat is None or flat[0] != ls.changes():
            stamp = ls.changes()
            flat = self._flat = (stamp, [(p, e, e.name.lower()) for p, e in self.entries()])
            self._everywhere = None
            if len(self._paths) > 50_000:
                self._paths.clear()
        return flat[1]

    def _path_of(self, place: str, e) -> str:
        """The folders above a name, in lower case ("chem 142 - chemistry/assignments & labs/lab worksheets")."""
        folder = e.path.parent                  # one entry per folder (a few thousand), kept across changes
        got = self._paths.get(folder)
        if got is None:
            try:
                got = folder.relative_to(self.places[place]).as_posix().lower()
            except ValueError:
                got = ""
            self._paths[folder] = got
        return got

    def _toks(self, name: str) -> list[str]:
        t = self._tokens.get(name)
        if t is None:
            if len(self._tokens) > 200_000:
                self._tokens.clear()
            t = self._tokens[name] = workfiles.tokens(name)
        return t

    def find(self, what: str, place: str | None = None, limit: int = 8, folders: bool = True) -> list[Hit]:
        """Where is it? Files and folders whose name holds his words, best first, then the most recently changed."""
        if not self.walked and not self._threads:
            self.walk()                 # nothing keeps it (a test, a one-off): read everything now
        raw = [w for w in re.findall(r"[a-z]+|\d+(?:\.\d+)*", what.lower()) if len(w) > 1 or w.isdigit()]
        want = workfiles.tokens(what)
        if not raw:
            return []
        hits: list[Hit] = []
        # v0.41.0: a name is taken apart into words only if it could match at all. Doing it for every name made
        # "where is" take 1.2 to 2.2 s on his 6,667 folders instead of a few milliseconds.
        # With a number asked for, the name must hold that number ("P8", "PPS8", "Set 8"); without one, the start of
        # one of his words. The list of names is laid out flat once and reused until a folder changes.
        stems = {w[:4] for w in want if not w[0].isdigit()} | {w[:3] for w in raw if not w[0].isdigit()}
        digits = [w.lstrip("0") or "0" for w in want if w[0].isdigit()]
        whole = [re.compile(rf"(?<!\d)0*{re.escape(w.lstrip('0') or '0')}(?!\d)") for w in raw if w[0].isdigit()]   # 12 is not 112
        key = [w for w in raw if w not in COMMON]       # "the", "my": never what decides where it is
        for p, e, low in self._names():
            if (place and p != place) or (e.is_dir and not folders):
                continue
            if all(w in low for w in raw) and all(n.search(low) for n in whole):
                score = 3.0 + (1.0 if low.startswith(raw[0]) else 0.0)
            elif (len(key) > 1 and any(w in low for w in key) and all(n.search(low) for n in whole)
                  and all(w in low or w in self._path_of(p, e) for w in key)):
                # v0.61.0: "the chem worksheet" is "Worksheet 7 - Titration" inside "CHEM 142 - Chemistry"
                score = 2.5
            elif (not any(d in low for d in digits)) if digits else (not any(s in low for s in stems)):
                continue
            else:
                score = workfiles._score(want, self._toks(e.name), every=True)   # "pps 8" finds "PPS8 - RLO8 ..."
                if score <= 0:
                    continue
            hits.append(Hit(p, e.path, e.name, e.is_dir, e.mtime, e.size, score))
        if not hits and len(raw) > 1:
            hits = self._some_words(raw, place, folders)
        hits.sort(key=lambda h: (-round(h.score), -h.mtime, len(h.name)) if h.score >= 1 else (-1, -h.score, -h.mtime))
        return hits[:limit]

    def _some_words(self, raw: list[str], place: str | None, folders: bool) -> list[Hit]:
        """Nothing holds every word: the names that hold some (a word in the name counts twice a word in a folder
        above it). Scored under 1, so the answer can say they are partial and nothing opens on a guess (v0.61.0:
        "the rubric for my chem worksheet" is "Kostiuk_rubric_wk7.pdf" in Downloads)."""
        words = [w for w in raw if len(w) >= 3 and w not in COMMON]
        names = self._names()
        everywhere = self._everywhere
        if everywhere is None:
            everywhere = self._everywhere = (" ".join(low for _, _, low in names) + " "
                                             + " ".join({self._path_of(p, e) for p, e, _ in names}))
        if any(len(w) >= 5 and w not in everywhere for w in words):
            return []                   # the word that says what it is ("quantum notes") is nowhere: say so, don't guess
        out = []
        for p, e, low in names:
            if (place and p != place) or (e.is_dir and not folders):
                continue
            named = sum(1 for w in words if w in low)
            if not named:
                continue
            above = sum(1 for w in words if w not in low and w in self._path_of(p, e))
            out.append(Hit(p, e.path, e.name, e.is_dir, e.mtime, e.size, min(0.9, 0.1 * (2 * named + above))))
        return out

    def inside(self, ask: str, place: str | None = None, limit: int = 6, budget_s: float = 3.0) -> tuple[list[tuple[Hit, str]], bool]:
        """v0.61.0: the files whose words hold what he asked about, newest first within the time allowed, each with
        the line that matched. Bar level 7 (21 Dec): "what size are my boots" and "how much did I say the bridge
        would cost" were in his notes, and nothing could look inside a file."""
        words = [w for w in re.findall(r"[a-z]+|\d+(?:[.,]\d+)*", ask.lower()) if (len(w) >= 3 or w.isdigit()) and w not in COMMON]
        if not words:
            return [], False
        stems = [w[:5] if len(w) >= 6 else w for w in words]
        need = max(1, (len(stems) + 1) // 2)
        rows = [(p, e) for p, e, _ in self._names() if not e.is_dir and (not place or p == place)
                and e.path.suffix.lower() in READABLE and e.size <= READ_MOST and not PRIVATE.search(e.name)]
        rows.sort(key=lambda r: -r[1].mtime)
        stop = time.monotonic() + budget_s
        found: list[tuple[Hit, str]] = []
        cut = False
        for p, e in rows:
            if time.monotonic() > stop:
                cut = True
                break
            if not _local(e.path):
                continue                # a OneDrive file that lives online only: reading it would download it
            text = _text_of(e.path, e.mtime)
            got = sum(1 for s in stems if s in text)
            if got < need:
                continue
            parts = re.split(r"(?<=[.!?\n])\s+", text)
            at = max(range(len(parts)), key=lambda i: sum(1 for s in stems if s in parts[i]), default=0)
            line = " ".join(" ".join(parts[at:at + 3]).split())     # the line, and what follows it (the answer often does)
            first = min((line.find(s) for s in stems if s in line), default=0)
            line = line[max(0, first - 80):first + 240]              # one long paragraph or a table: the part that matched
            found.append((Hit(p, e.path, e.name, False, e.mtime, e.size, float(got)), line))
        found.sort(key=lambda h: (-h[0].score, -h[0].mtime))
        return found[:limit], cut

    def stats(self) -> dict[str, dict]:
        """Per place: how many files and folders, and the five most recently changed files."""
        out: dict[str, dict] = {}
        for p in self.places:
            files = [e for _, e in self.entries(p) if not e.is_dir]
            out[p] = {"files": len(files), "folders": sum(1 for _, e in self.entries(p) if e.is_dir),
                      "newest": sorted(files, key=lambda e: -e.mtime)[:5]}
        return out

    def label(self, hit_or_path: Hit | Path) -> str:
        path = hit_or_path.path if isinstance(hit_or_path, Hit) else hit_or_path
        place = self.place_of(path)
        if place is None:
            return path.name
        inner = path.relative_to(self.places[place]).as_posix()
        return f"{NAMES[place]} > {inner.replace('/', ' > ')}" if inner != "." else NAMES[place]


def when(mtime: float, now: datetime | None = None) -> str:
    now = now or datetime.now()
    t = datetime.fromtimestamp(mtime)
    days = (now.date() - t.date()).days
    clock = t.strftime("%I:%M %p").lstrip("0").lower()
    if days <= 0:
        return f"today {clock}"
    if days == 1:
        return f"yesterday {clock}"
    return t.strftime("%a %d %b").replace(" 0", " ") if days < 300 else t.strftime("%b %Y")


def elsewhere(what: str, limit: int = 3) -> str:
    """For work_on when Class Content has nothing by that name: where else on his laptop it is, in one sentence."""
    idx = current()
    if idx is None:
        return ""
    with contextlib.suppress(Exception):
        hits = [h for h in idx.find(what, limit=12, folders=False) if h.place != "class_content"][:limit]
        if hits:
            return (" The index of his files has it outside Class Content: "
                    + "; ".join(f"{idx.label(h)} (changed {when(h.mtime)})" for h in hits)
                    + ". Open it with where_is (what: the same words, open: true).")
    return ""


def current() -> Index | None:
    return _CURRENT


def use(index: Index | None) -> Index | None:
    """The core's one index (set at start; tests set and clear it)."""
    global _CURRENT  # noqa: PLW0603
    _CURRENT = index
    return index


# ---------------------------------------------------------------------- the hub's life map: Computer
COMPUTER = re.compile(r"\b(computer|laptop|pc|files|devices?)\b", re.I)
KINDS = {".pdf": "pdf", ".pptx": "slides", ".ppt": "slides", ".xlsx": "sheet", ".csv": "sheet", ".png": "image", ".jpg": "image",
         ".jpeg": "image", ".py": "code", ".m": "code", ".c": "code", ".cpp": "code", ".js": "code", ".html": "code"}


def _home(mine: list[dict] | None) -> str | None:
    """His own branch with a name like Computer, if he has made one."""
    return next((r["id"] for r in mine or [] if COMPUTER.search(str(r.get("name") or "")) and r.get("status") != "archived"), None)


def _bid(place: str) -> str:
    return f"computer-{place.replace('_', '-')}"


def branches(index: Index, have: set[str], top: str, mine: list[dict] | None = None,
             now: datetime | None = None) -> list[tuple[dict, dict | None]]:
    """For the hub's tree: a Computer branch (his own, if he has made one with a name like it) holding one branch per
    place, each with its counts and what changed last. Rebuilt whenever the tree is, so it is as current as the index."""
    home = _home(mine)
    out: list[tuple[dict, dict | None]] = []
    stats = index.stats()
    total = sum(s["files"] for s in stats.values())
    state = "kept live as files change" if index.live else "checked every two minutes"
    if home is None:
        home = "computer"
        if home not in have:
            out.append(({"id": home, "parent": top, "name": "Computer", "glyph": "PC", "kind": "area", "status": "active", "tier": 1,
                         "summary": f"{total:,} files indexed, {state}"},
                        {"branch_id": home, "status": "active",
                         "rollup": f"Jarvis keeps an index of every file in the folders he may use: {total:,} files, {state}. "
                                   "Ask him where anything is.",
                         "key_facts": [f"index-{p.replace('_', '-')}" for p in stats]}))
    for place, s in stats.items():
        bid = _bid(place)
        if bid in have:
            continue
        newest = s["newest"]
        last = f". Last changed: {newest[0].name[:70]} ({when(newest[0].mtime, now)})" if newest else ""
        tiles = [{"id": f"{bid}-f{i}", "name": e.name[:80], "kind": KINDS.get(e.path.suffix.lower(), "doc"), "branch_id": bid}
                 for i, e in enumerate(newest[:3])]
        out.append(({"id": bid, "parent": home, "name": NAMES[place], "glyph": NAMES[place][:2].upper(), "kind": "leaf",
                     "status": "active", "tier": 1, "summary": f"{s['files']:,} files in {s['folders']:,} folders"},
                    {"branch_id": bid, "status": "active", "rollup": f"{s['files']:,} files in {s['folders']:,} folders{last}",
                     "files": tiles, "key_facts": [f"{bid}-n{i}" for i in range(len(newest))]}))
    return out


def facts(index: Index, mine: list[dict] | None = None, now: datetime | None = None) -> list[dict]:
    """What the Computer branches say in words: per place its counts (on Computer) and its latest changes (on the place)."""
    home = _home(mine) or "computer"
    src = {"kind": "file", "label": "The index of your files"}
    out: list[dict] = []
    for place, s in index.stats().items():
        out.append({"id": f"index-{place.replace('_', '-')}", "branch_id": home, "confidence": "sure", "source": src,
                    "statement": f"{NAMES[place]}: {s['files']:,} files in {s['folders']:,} folders"})
        for i, e in enumerate(s["newest"]):
            out.append({"id": f"{_bid(place)}-n{i}", "branch_id": _bid(place), "confidence": "sure", "source": src,
                        "statement": f"{e.name[:90]} (changed {when(e.mtime, now)})"})
    return out
