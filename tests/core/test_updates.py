"""13 Dec: v0.47.0 landed at 12:07 under a core started on v0.46.0 at 11:44, which kept running the old code (and
would have loaded new files into the old process). Also: the watcher that keeps the core running piled up, and its
console log was never trimmed."""
from __future__ import annotations

import asyncio
import importlib.machinery
import importlib.util
import os
from pathlib import Path

from jarvis.core import updates

REPO = Path(__file__).resolve().parents[2]


def folder(tmp_path: Path, version: str) -> Path:
    (tmp_path / "jarvis").mkdir()
    (tmp_path / "jarvis" / "a.py").write_text("x = 1\n")
    (tmp_path / "VERSION").write_text(version)
    old = os.path.getmtime(tmp_path / "VERSION") - 600
    for p in (tmp_path / "VERSION", tmp_path / "jarvis" / "a.py"):
        os.utime(p, (old, old))
    return tmp_path


def run_watch(repo, running, busy, monkeypatch, supervised=True, quiet_s=30.0, seconds=0.3):
    monkeypatch.setenv("JARVIS_SUPERVISED", "1" if supervised else "0")
    left = []

    async def main():
        task = asyncio.create_task(updates.watch(repo, running, busy, leave=lambda: left.append(True),
                                                 every_s=0.01, quiet_s=quiet_s, most_wait_s=999))
        await asyncio.sleep(seconds)
        task.cancel()

    asyncio.run(main())
    return left


def test_a_new_version_restarts_the_core_once_he_is_not_mid_conversation(tmp_path, monkeypatch):
    repo = folder(tmp_path, "0.47.0")
    assert run_watch(repo, "0.46.0", busy=lambda: False, monkeypatch=monkeypatch) == [True]
    assert run_watch(repo, "0.46.0", busy=lambda: True, monkeypatch=monkeypatch) == []        # mid-turn: waits
    assert run_watch(repo, "0.47.0", busy=lambda: False, monkeypatch=monkeypatch) == []       # nothing new


def test_it_waits_until_the_copy_has_finished(tmp_path, monkeypatch):
    repo = folder(tmp_path, "0.47.0")
    (repo / "jarvis" / "a.py").write_text("x = 2\n")                                         # still arriving
    assert run_watch(repo, "0.46.0", busy=lambda: False, monkeypatch=monkeypatch) == []


def test_run_by_hand_it_only_says_an_update_is_waiting(tmp_path, monkeypatch):
    repo = folder(tmp_path, "0.47.0")
    assert run_watch(repo, "0.46.0", busy=lambda: False, monkeypatch=monkeypatch, supervised=False) == []


def load_run_core():
    path = REPO / "ops" / "run-core.pyw"
    spec = importlib.util.spec_from_loader("run_core", importlib.machinery.SourceFileLoader("run_core", str(path)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_only_one_watcher_runs(tmp_path):
    rc = load_run_core()
    first = rc.only_one(tmp_path)
    assert first is not None
    assert rc.only_one(tmp_path) is None             # a second one leaves at once
    first.close()
    again = rc.only_one(tmp_path)
    assert again is not None
    again.close()


def test_the_console_log_rolls_over(tmp_path):
    rc = load_run_core()
    log = tmp_path / "core.console.log"
    log.write_bytes(b"x" * 2000)
    rc.roll(log, most=1000)
    assert not log.exists() and (tmp_path / "core.console.log.1").stat().st_size == 2000
    log.write_bytes(b"y" * 10)
    rc.roll(log, most=1000)
    assert log.exists()                              # small: left alone
