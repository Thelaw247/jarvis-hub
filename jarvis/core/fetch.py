"""Getting new code onto this laptop by itself (v0.50.0, his ask of 13 Dec: "a live restart and update every time new
code is pushed instead of having me run the run-jarvis thing every time").

Run as a small program of its own every two minutes by the watcher that keeps the core running (ops/run-core.pyw):

    pythonw -m jarvis.core.fetch

It asks GitHub one small question (what does VERSION say on main?), and only when that is a higher version than the
one in this folder does it download the code and put it in place. Everything else then follows by itself: the core,
the hub and the background listener each notice the new VERSION and start again at a quiet moment.

What it will and will not do:
- Only his own repository, only over https, only with the read-only token he saved on the hub's Keys page
  ("GitHub (code updates)"). No token: it fetches nothing, but says so (update_check.json, once a day in the log,
  and the core's health shows `updates` amber), since 21 Dec. Before, it was silent.
- Never a lower or equal version. Never deletes a file. Never writes outside the code folder, and never into a
  folder whose name starts with a dot. VERSION is written last, so a half-copied release is never taken for a whole one.
- It does not install new Python packages. A release that needs one still needs "Run Jarvis on this laptop.bat".
- The log (<Jarvis>/logs/updates.log) holds times, version numbers and counts.
Standard library only (plus the key store), so it keeps working even when a release has broken the core.
Latency: none; it is a separate process that runs for about a second.
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path, PurePosixPath

OWNER_REPO = "Thelaw247/Jarvis"
API = f"https://api.github.com/repos/{OWNER_REPO}"
KEY_ID = "github-updates"
MOST_BYTES = 80_000_000
TIMEOUT_S = 30

Get = Callable[[str, dict], tuple[int, bytes, dict]]


def numbers(version: str) -> tuple[int, ...]:
    out = []
    for part in str(version).strip().split("."):
        if not part.isdigit():
            return ()
        out.append(int(part))
    return tuple(out)


def newer(candidate: str, than: str) -> bool:
    """Is `candidate` a real version number, and higher than `than`?"""
    a, b = numbers(candidate), numbers(than)
    return bool(a) and len(a) == 3 and a > (b or (0, 0, 0))


def http_get(url: str, headers: dict) -> tuple[int, bytes, dict]:
    if not url.startswith("https://api.github.com/"):
        raise ValueError("not GitHub")
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 - https to api.github.com only (checked above)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as reply:  # noqa: S310
            return reply.status, reply.read(MOST_BYTES + 1), dict(reply.headers)
    except urllib.error.HTTPError as e:
        return e.code, b"", dict(e.headers or {})


def _headers(token: str, accept: str, etag: str = "") -> dict:
    out = {"Authorization": f"Bearer {token}", "Accept": accept, "X-GitHub-Api-Version": "2022-11-28",
           "User-Agent": "Jarvis-updater"}
    if etag:
        out["If-None-Match"] = etag
    return out


def remote_version(token: str, etag: str, get: Get = http_get) -> tuple[str | None, str]:
    """(the version on main, its etag). None when it has not changed since `etag`, or could not be read."""
    status, body, headers = get(f"{API}/contents/VERSION?ref=main", _headers(token, "application/vnd.github.raw+json", etag))
    if status != 200:
        return None, etag
    tag = next((v for k, v in headers.items() if k.lower() == "etag"), "")
    return body.decode("ascii", "replace").strip()[:20], tag


def download(token: str, get: Get = http_get) -> bytes | None:
    status, body, _ = get(f"{API}/zipball/main", _headers(token, "application/vnd.github+json"))
    return body if status == 200 and 0 < len(body) <= MOST_BYTES else None


def unpack(data: bytes, repo: Path, have: str) -> tuple[str, int]:
    """Put a downloaded copy of the code in place. → (its version, files written). Raises ValueError when it is not
    a newer, whole copy of the code."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        tops = {n.split("/", 1)[0] for n in names}
        if len(tops) != 1 or not names:
            raise ValueError("not one folder of code")
        top = next(iter(tops)) + "/"
        files: dict[str, str] = {}
        for name in names:
            rel = PurePosixPath(name[len(top):])
            parts = rel.parts
            if not parts or rel.is_absolute() or any(p in ("..", "") or ":" in p or "\\" in p for p in parts):
                raise ValueError("a path that leaves the folder")
            if parts[0].startswith("."):
                continue                                   # .github, .claude, .gitignore: not part of the running code
            files["/".join(parts)] = name
        if "VERSION" not in files or "jarvis/__init__.py" not in files or "app.py" not in files:
            raise ValueError("not the Jarvis code")
        version = z.read(files["VERSION"]).decode("ascii", "replace").strip()
        if not newer(version, have):
            raise ValueError("not a newer version")
        written = 0
        root = repo.resolve()
        for rel in sorted(files, key=lambda r: r == "VERSION"):      # VERSION last: it is what says "complete"
            target = (root / rel).resolve()
            if root not in target.parents:
                raise ValueError("a path that leaves the folder")
            fresh = z.read(files[rel])
            try:
                if target.is_file() and target.stat().st_size == len(fresh) and target.read_bytes() == fresh:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + ".new")
                part.write_bytes(fresh)
                os.replace(part, target)
                written += 1
            except OSError:
                if rel == "VERSION" or rel.startswith(("jarvis/", "jarvis_hub/", "ui/", "ops/")) or rel == "app.py":
                    raise                                   # code that could not be written: stop before VERSION says "done"
        return version, written


def token_from_store() -> str | None:
    try:
        from jarvis.secrets.backend import KeyringBackend, service_name  # noqa: PLC0415

        return KeyringBackend().get(service_name(KEY_ID, "live")) or None
    except Exception:  # noqa: BLE001 - no key store here, or no key: nothing to do
        return None


def once(repo: Path, root: Path, *, token: str | None = None, get: Get = http_get, now: Callable[[], float] = time.time) -> str:
    """One check. → what happened, in a word (also written to the log when it is news)."""
    token = token if token is not None else token_from_store()
    state_file = root / "data" / "update_check.json"
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if not token:
        # 21 Dec: Laptop A never had this key, so it sat on v0.53.0 through eight releases with nothing in any log.
        # Now the check is written down every time (the core's health shows it) and the log says so once a day.
        if now() - float(state.get("told_no_key") or 0) > 86_400:
            state["told_no_key"] = int(now())
            _log(root, "no key: updates are off on this laptop (hub: Controls > Keys > GitHub (code updates))")
        state.update(checked=int(now()), result="no_token")
        _save(state_file, state)
        return "no_token"
    have = ""
    try:
        have = (repo / "VERSION").read_text(encoding="ascii").strip()
    except OSError:
        return "no_code_here"
    result = "same"
    try:
        there, etag = remote_version(token, str(state.get("etag") or ""), get)
        if there is None:
            there = str(state.get("version") or "")
        state.update(etag=etag, version=there)
        if newer(there, have) and state.get("failed") != there:
            started = now()
            data = download(token, get)
            if data is None:
                result = "download_failed"
            else:
                try:
                    version, written = unpack(data, repo, have)
                    result = "updated"
                    _log(root, f"updated from={have} to={version} files={written} ms={round((now() - started) * 1000)}")
                except (ValueError, OSError, zipfile.BadZipFile) as e:
                    result = "refused"
                    state["failed"] = there                 # don't download the same thing every two minutes
                    _log(root, f"refused version={there} reason={type(e).__name__}")
    except Exception as e:  # noqa: BLE001 - offline, GitHub down: try again next time
        result = "unreachable"
        state["error"] = type(e).__name__
    state["checked"] = int(now())
    state["result"] = result
    _save(state_file, state)
    return result


def _save(state_file: Path, state: dict) -> None:
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


STALE_S = 900   # the watcher asks every two minutes: no check for fifteen means nothing is asking


def status(root: Path, *, now: Callable[[], float] = time.time, supervised: bool | None = None) -> tuple[str, dict]:
    """For the core's health (`updates`): is this laptop able to get new code by itself? → (status, info). A problem
    is amber only for a core run by the watcher (a laptop of his); a core run by hand or in a test just reports it."""
    out = _status(root, now)
    if supervised is None:
        supervised = os.environ.get("JARVIS_SUPERVISED") == "1"
    return out if supervised or out[0] == "ok" else ("ok", {"note": out[1].get("code", "")})


def _status(root: Path, now: Callable[[], float]) -> tuple[str, dict]:
    try:
        state = json.loads((root / "data" / "update_check.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "degraded", {"code": "never_checked"}
    result = str(state.get("result") or "")
    if result == "no_token":
        return "degraded", {"code": "no_update_key"}
    if now() - float(state.get("checked") or 0) > STALE_S:
        return "degraded", {"code": "not_checking"}
    if result in ("refused", "download_failed"):
        return "degraded", {"code": result, "version": str(state.get("version") or "")}
    return "ok", {"result": result, "main": str(state.get("version") or "")}


def _log(root: Path, line: str) -> None:
    try:
        (root / "logs").mkdir(parents=True, exist_ok=True)
        with open(root / "logs" / "updates.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {line}\n")
    except OSError:
        pass


def main() -> int:
    repo = Path(__file__).resolve().parents[2]
    root = Path(os.environ.get("JARVIS_ROOT") or (r"C:\Jarvis" if sys.platform == "win32" else str(Path.home() / "Jarvis")))
    once(repo, root)
    return 0


if __name__ == "__main__":
    sys.exit(main())
