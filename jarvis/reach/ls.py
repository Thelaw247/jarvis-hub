"""Folder listings that are quick on OneDrive (v0.37.0).

29 Nov, Laptop A: `look` took 20 s and was cut off, and `work_on` took 5 to 6 s. Every Path.is_dir() and stat() on
his OneDrive folders is a slow call, and both tools made several per file. os.scandir gives a folder's names, kinds,
sizes and dates in one pass, and a listing is kept for a short while so looking twice costs nothing.

v0.38.1: finding a piece of work by name read hundreds of folders ("pps8" with no course named: every item folder
of every course, 57 s through the remote bridge). The names are now kept in memory and searching by name uses
those (max_age=SEARCH_AGE) at no disk cost; showing him a folder (look) still reads it fresh. Since v0.39.0 the
keeping is done by jarvis.reach.index: all four of his places, updated as files change."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TTL_S = 45.0           # showing a folder: read again after this
SEARCH_AGE = 6 * 3600.0   # finding something by name: change notices keep listings current, and the index's
                          # safety-net walk (every 4 h) keeps them younger than this
WARM_MAX = 6000        # folders per walk
_CHANGES = [0]         # goes up whenever any listing is read afresh or dropped (the index reuses its work until then)
AFTER_FORGET: list[Any] = []   # called when everything is forgotten (the index walks again)
_CACHE: dict[str, tuple[float, tuple[Entry, ...]]] = {}


@dataclass(frozen=True)
class Entry:
    path: Path
    name: str
    is_dir: bool
    size: int = 0
    mtime: float = 0.0


def ls(folder: Path, *, hidden: bool = False, max_age: float = TTL_S) -> tuple[Entry, ...]:
    """What is in `folder`: folders first, then files, by name. () if it can't be read or isn't a folder."""
    key = str(folder)
    hit = _CACHE.get(key)
    if hit is not None and time.monotonic() - hit[0] < max_age:
        rows = hit[1]
    else:
        found = []
        try:
            with os.scandir(folder) as it:
                for e in it:
                    try:
                        is_dir = e.is_dir()
                        st = None if is_dir else e.stat()
                    except OSError:
                        is_dir, st = False, None
                    found.append(Entry(Path(e.path), e.name, is_dir, st.st_size if st else 0, st.st_mtime if st else 0.0))
        except OSError:
            found = []
        rows = tuple(sorted(found, key=lambda r: (not r.is_dir, r.name.lower())))
        if len(_CACHE) > 4 * WARM_MAX:
            _CACHE.clear()
        _CHANGES[0] += 1
        _CACHE[key] = (time.monotonic(), rows)
    return rows if hidden else tuple(r for r in rows if not r.name.startswith((".", "~$")))


def peek(folder: Path) -> tuple[Entry, ...] | None:
    """The listing if it was read a moment ago, else None. For "how many inside" without another slow read."""
    hit = _CACHE.get(str(folder))
    if hit is None or time.monotonic() - hit[0] >= TTL_S:
        return None
    return tuple(r for r in hit[1] if not r.name.startswith((".", "~$")))


def known_file(path: Path) -> bool:
    """True when the listing of its folder (already read) says this is a file: no need to try to list it."""
    hit = _CACHE.get(str(path.parent))
    if hit is None:
        return False
    return any(r.name == path.name and not r.is_dir for r in hit[1])


def peek_any(folder: Path) -> tuple[Entry, ...] | None:
    """The listing however old it is, or None if this folder was never read."""
    hit = _CACHE.get(str(folder))
    return None if hit is None else hit[1]


def forget() -> None:
    """After Jarvis changes a folder (or in tests): look afresh. The index starts its walk again at once."""
    _CACHE.clear()
    _CHANGES[0] += 1
    for hook in list(AFTER_FORGET):
        hook()


def changes() -> int:
    return _CHANGES[0]


def drop(folder: Path) -> None:
    """A folder is gone (deleted, moved away): forget it and everything that was under it."""
    key = str(folder)
    for k in [k for k in list(_CACHE) if k == key or k.startswith(key + os.sep)]:
        _CACHE.pop(k, None)
    _CHANGES[0] += 1


def under(root: Path) -> list[tuple[Path, tuple[Entry, ...]]]:
    """Every listing held for `root` and below it: (folder, what is in it)."""
    key = str(root)
    return [(Path(k), rows) for k, (_, rows) in list(_CACHE.items()) if k == key or k.startswith(key + os.sep)]


def walk(root: Path, depth: int = 6, limit: int = WARM_MAX, pause_s: float = 0.002, skip: Any = None) -> int:
    """Read every folder under `root` afresh, breadth first, to `depth` levels. Returns how many were read.
    `skip(entry)` true leaves a subfolder out (v0.39.0: code folders, and a place that lies inside another)."""
    level, n = [Path(root)], 0
    for _ in range(depth):
        below: list[Path] = []
        for folder in level:
            if n >= limit:
                return n
            n += 1
            below += [e.path for e in ls(folder, max_age=0.0) if e.is_dir and not e.name.startswith("_")
                      and not (skip is not None and skip(e))]
            if pause_s:
                time.sleep(pause_s)   # a background job: never hog the disk while he is talking
        if not below:
            break
        level = below
    return n
