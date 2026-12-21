"""v0.50.0, his ask of 13 Dec: new code reaches the laptop and every part starts again by itself. What matters most
here is what the fetcher refuses: it writes code that will then run."""
from __future__ import annotations

import io
import json
import threading
import zipfile
from pathlib import Path

import pytest

from jarvis.core import fetch, updates
from jarvis_hub import selfupdate


def code_zip(version: str, extra: dict | None = None, top: str = "Thelaw247-Jarvis-abc123") -> bytes:
    files = {"VERSION": version + "\n", "app.py": "# hub\n", "jarvis/__init__.py": "", "jarvis/core/new.py": "X = 1\n",
             ".github/workflows/ci.yml": "ci", ".claude/skills/x/SKILL.md": "skill", **(extra or {})}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in files.items():
            z.writestr(f"{top}/{name}" if top else name, text)
    return out.getvalue()


def repo_at(tmp_path: Path, version: str) -> Path:
    repo = tmp_path / "JarvisHub"
    (repo / "jarvis").mkdir(parents=True)
    (repo / "VERSION").write_text(version + "\n")
    (repo / "jarvis" / "__init__.py").write_text("")
    (repo / "jarvis" / "keep.py").write_text("KEEP = 1\n")
    return repo


def test_versions_compare_as_numbers():
    assert fetch.newer("0.50.0", "0.49.0") and fetch.newer("0.100.0", "0.99.9") and fetch.newer("1.0.0", "")
    assert not fetch.newer("0.49.0", "0.49.0") and not fetch.newer("0.48.9", "0.49.0")
    assert not fetch.newer("main", "0.1.0") and not fetch.newer("0.50", "0.49.0") and not fetch.newer("0.50.0-rc", "0.49.0")


def test_a_newer_copy_is_put_in_place_and_nothing_is_deleted(tmp_path):
    repo = repo_at(tmp_path, "0.49.0")
    version, written = fetch.unpack(code_zip("0.50.0"), repo, "0.49.0")
    assert version == "0.50.0" and written == 3                              # VERSION, app.py, jarvis/core/new.py
    assert (repo / "VERSION").read_text().strip() == "0.50.0" and (repo / "jarvis" / "core" / "new.py").exists()
    assert (repo / "jarvis" / "keep.py").exists()                            # a file the new copy lacks stays
    assert not (repo / ".github").exists() and not (repo / ".claude").exists()   # dot folders are not running code
    assert not list(repo.rglob("*.new"))


@pytest.mark.parametrize(("data", "why"), [
    (code_zip("0.49.0"), "not a newer version"), (code_zip("0.48.0"), "not a newer version"),
    (code_zip("0.50.0", {"../outside.py": "x"}), "leaves the folder"),
    (code_zip("0.50.0", {"jarvis/../../outside.py": "x"}), "leaves the folder"),
    (code_zip("0.50.0", {"C:/Windows/x.py": "x"}), "leaves the folder"),
    (code_zip("0.50.0", top=""), "not one folder"),
    (code_zip("banana"), "not a newer version"),
])
def test_what_the_fetcher_refuses(tmp_path, data, why):
    repo = repo_at(tmp_path, "0.49.0")
    with pytest.raises(ValueError, match=why):
        fetch.unpack(data, repo, "0.49.0")
    assert (repo / "VERSION").read_text().strip() == "0.49.0"                 # never says "done" for a refused copy
    assert not (tmp_path / "outside.py").exists()


def test_not_the_jarvis_code_is_refused(tmp_path):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("x/VERSION", "9.9.9\n")
        z.writestr("x/evil.py", "import os\n")
    with pytest.raises(ValueError, match="not the Jarvis code"):
        fetch.unpack(out.getvalue(), repo_at(tmp_path, "0.49.0"), "0.49.0")


def test_one_check_asks_one_small_question_and_downloads_only_when_main_is_ahead(tmp_path):
    repo, root, asked = repo_at(tmp_path, "0.49.0"), tmp_path / "Jarvis", []
    there = {"version": "0.49.0"}

    def get(url, headers):
        asked.append((url, headers))
        assert url.startswith("https://api.github.com/repos/Thelaw247/Jarvis/") and headers["Authorization"] == "Bearer tok"
        if "contents/VERSION" in url:
            if headers.get("If-None-Match") == f'"{there["version"]}"':
                return 304, b"", {}
            return 200, there["version"].encode(), {"ETag": f'"{there["version"]}"'}
        return 200, code_zip(there["version"]), {}

    assert fetch.once(repo, root, token="", get=get) == "no_token" and asked == []      # no token: nothing is asked
    assert fetch.once(repo, root, token="tok", get=get) == "same" and len(asked) == 1
    assert fetch.once(repo, root, token="tok", get=get) == "same" and asked[-1][1]["If-None-Match"] == '"0.49.0"'
    there["version"] = "0.50.0"
    assert fetch.once(repo, root, token="tok", get=get) == "updated"
    assert (repo / "VERSION").read_text().strip() == "0.50.0" and "zipball/main" in asked[-1][0]
    before = len(asked)
    assert fetch.once(repo, root, token="tok", get=get) == "same" and len(asked) == before + 1   # no second download
    log = (root / "logs" / "updates.log").read_text()
    assert "updated from=0.49.0 to=0.50.0 files=3" in log and "tok" not in log
    assert "tok" not in (root / "data" / "update_check.json").read_text()


def test_a_broken_download_is_tried_once_not_every_two_minutes(tmp_path):
    repo, root, zips = repo_at(tmp_path, "0.49.0"), tmp_path / "Jarvis", []

    def get(url, headers):
        if "contents/VERSION" in url:
            return 200, b"0.50.0", {"ETag": '"a"'}
        zips.append(1)
        return 200, b"this is not a zip", {}

    assert fetch.once(repo, root, token="tok", get=get) == "refused"
    assert fetch.once(repo, root, token="tok", get=get) == "same" and len(zips) == 1
    assert (repo / "VERSION").read_text().strip() == "0.49.0"

    def down(url, headers):
        raise OSError("offline")

    assert fetch.once(repo, root, token="tok", get=down) == "unreachable"
    assert fetch.http_get.__doc__ is None and pytest.raises(ValueError, fetch.http_get, "https://evil.example/x", {})


def test_the_core_knows_it_will_be_started_again_when_a_watcher_holds_the_lock(tmp_path, monkeypatch):
    monkeypatch.delenv("JARVIS_SUPERVISED", raising=False)
    monkeypatch.setenv("JARVIS_ROOT", str(tmp_path))
    (tmp_path / "logs").mkdir()
    assert updates.watcher_alive(tmp_path) is False and updates.supervised() is False
    import fcntl

    with open(tmp_path / "logs" / "run-core.lock", "a+b") as held:
        fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert updates.watcher_alive(tmp_path) is True and updates.supervised() is True
    assert updates.watcher_alive(tmp_path) is False
    monkeypatch.setenv("JARVIS_SUPERVISED", "1")
    assert updates.supervised() is True


def test_the_hub_starts_again_only_when_the_copy_is_done_and_nothing_is_going_on(tmp_path):
    repo = repo_at(tmp_path, "0.49.0")
    (repo / "app.py").write_text("")
    states = iter([{"orb": {"state": "speaking"}}, {"orb": {"state": "idle"}, "tasks": [{"state": "running"}]},
                   {"orb": {"state": "idle"}}, {"orb": {"state": "listening"}},          # quiet once, not twice
                   {"orb": {"state": "standby"}, "tasks": [{"state": "done"}]}, {"orb": {"state": "idle"}}])
    went, ticks = threading.Event(), []

    def sleep(seconds):
        ticks.append(seconds)
        if len(ticks) == 2:
            (repo / "VERSION").write_text("0.50.0\n")           # new code lands after the first look

    thread = selfupdate.watch(repo, "http://hub", went.set, every_s=0.0, quiet_s=-1.0, twice_s=0.0, state=lambda base: next(states), sleep=sleep)
    thread.join(3)
    assert went.is_set() and next(states, "all read") == "all read"
    assert selfupdate.resting(None) is False and selfupdate.resting({"orb": {"state": "idle"}}) is True
    assert selfupdate.settled_for(repo) < 5


def test_the_hub_starts_again_the_same_way_but_not_as_just_woken():
    import app

    cmd = app.again_command(["--woke", "--device", "A"])
    assert cmd[1].endswith("app.py") and cmd[2:] == ["--device", "A"]
    assert json.dumps(app.AGAIN) == '{"go": false}'


def test_a_voice_wake_opens_the_hub_straight_to_the_orb():
    import app

    assert app.page_url("http://127.0.0.1:1", "full", woke=True) == "http://127.0.0.1:1/?woke=1"
    assert app.page_url("http://127.0.0.1:1", "full") == "http://127.0.0.1:1/"
    assert app.page_url("http://127.0.0.1:1", "strip", woke=True) == "http://127.0.0.1:1/?size=strip"
    source = open(app.__file__, encoding="utf-8").read()
    assert source.index("target=voice.start") < source.index("local = LocalHub(args.port)")   # the voice starts before the hub's own server


def test_a_laptop_with_no_update_key_says_so_instead_of_staying_quiet(tmp_path):
    """21 Dec: Laptop A had no GitHub key, so it sat on v0.53.0 through eight releases and nothing anywhere said why."""
    repo, root, clock = repo_at(tmp_path, "0.53.0"), tmp_path / "Jarvis", [1_000_000.0]
    now = lambda: clock[0]  # noqa: E731
    assert fetch.status(root, now=now, supervised=True) == ("degraded", {"code": "never_checked"})
    assert fetch.once(repo, root, token="", get=lambda *a: pytest.fail("asked GitHub with no key"), now=now) == "no_token"
    assert fetch.status(root, now=now, supervised=True) == ("degraded", {"code": "no_update_key"})
    log = root / "logs" / "updates.log"
    assert log.read_text().count("no key") == 1 and "Controls > Keys > GitHub (code updates)" in log.read_text()
    clock[0] += 120                                                     # two minutes later: not said again
    fetch.once(repo, root, token="", now=now)
    assert log.read_text().count("no key") == 1
    clock[0] += 86_400                                                  # a day later: said once more
    fetch.once(repo, root, token="", now=now)
    assert log.read_text().count("no key") == 2


def test_the_update_check_is_healthy_only_while_it_runs_and_works(tmp_path):
    repo, root, clock = repo_at(tmp_path, "0.53.0"), tmp_path / "Jarvis", [1_000_000.0]
    now = lambda: clock[0]  # noqa: E731

    def get(url, headers):
        return (200, b"0.53.0", {"ETag": '"x"'}) if "contents/VERSION" in url else (404, b"", {})

    assert fetch.once(repo, root, token="tok", get=get, now=now) == "same"
    assert fetch.status(root, now=now, supervised=True) == ("ok", {"result": "same", "main": "0.53.0"})
    clock[0] += fetch.STALE_S + 1                                       # the watcher stopped asking
    assert fetch.status(root, now=now, supervised=True) == ("degraded", {"code": "not_checking"})


def test_a_core_run_by_hand_or_in_a_test_is_not_amber_over_updates(tmp_path):
    assert fetch.status(tmp_path, supervised=False) == ("ok", {"note": "never_checked"})
