"""v0.28.0: "connect to my Wonderboom". Paired audio devices only; the Windows part runs in its own process."""
import asyncio
from types import SimpleNamespace

import pytest

from jarvis.reach import bluetooth
from jarvis.tools.base import ToolError
from jarvis.tools.bluetooth import handler


class Windows:
    """Pretends to be the helper: two paired devices; connecting takes effect on the second look."""

    def __init__(self, on=(), works=True, ok=True):
        self.on, self.works, self.ok, self.calls, self.pending = set(on), works, ok, [], None

    def __call__(self, action, name=""):
        self.calls.append((action, name))
        if not self.ok:
            return {"ok": False, "why": "Add-Type failed"}
        if action == "list" and self.pending and self.works:
            kind, who = self.pending
            (self.on.add if kind == "connect" else self.on.discard)(who)
            self.pending = None
        if action in ("connect", "disconnect"):
            self.pending = (action, name)
        rows = [{"device": d, "name": f"{kind} ({d})", "connected": d in self.on, "asked": d == name, "hr": 0}
                for d in ("WONDERBOOM", "De Wet's AirPods") for kind in ("Headphones", "Headset")]
        return {"ok": True, "devices": rows}


def go(win, action, device=""):
    return bluetooth.run(action, device, ask=win, sleep=lambda s: None)


def test_it_connects_the_one_he_names_and_checks_that_windows_did_it():
    win = Windows()
    assert go(win, "connect", "my Wonderboom speaker") == {"ok": True, "did": "WONDERBOOM is connected", "devices": {"WONDERBOOM": True, "De Wet's AirPods": False}}
    assert ("connect", "WONDERBOOM") in win.calls                  # the exact paired name goes to Windows, never his words
    assert go(win, "connect", "wonderboom")["did"] == "WONDERBOOM was already connected"
    assert go(win, "disconnect", "the wonder boom")["did"] == "WONDERBOOM is disconnected"
    assert go(win, "list")["devices"] == {"WONDERBOOM": False, "De Wet's AirPods": False}


def test_it_says_plainly_when_it_cannot():
    assert "Nothing paired is called \"bose\". Paired: WONDERBOOM, De Wet's AirPods." in go(Windows(), "connect", "bose")["why"]
    assert go(Windows(), "connect", "my speaker")["ok"] is False      # two are paired: "my speaker" could be either
    off = go(Windows(works=False), "connect", "airpods")
    assert off["ok"] is False and "still shows as not connected. Is it switched on and in range?" in off["why"]
    assert "Windows wouldn't list" in go(Windows(ok=False), "list")["why"]
    assert go(Windows(), "pair", "x")["ok"] is False
    assert bluetooth.pick("my speaker", ["WONDERBOOM"]) == ["WONDERBOOM"]   # only one paired: that's the one


def test_the_helper_is_one_child_process_and_a_broken_one_is_an_answer_not_a_crash():
    seen = []

    def run(cmd, **kw):
        seen.append((cmd, kw["env"]["JARVIS_BT_ACTION"], kw["env"]["JARVIS_BT_NAME"]))
        return SimpleNamespace(stdout='noise\n{"ok":true,"devices":[]}\n', stderr="")

    assert bluetooth.ask_windows("connect", "WONDERBOOM", run=run) == {"ok": True, "devices": []}
    assert seen[0][0][0] == "powershell" and seen[0][0][-1].endswith("bt_audio.ps1") and seen[0][1:] == ("connect", "WONDERBOOM")
    assert bluetooth.ask_windows("list", run=lambda *a, **k: (_ for _ in ()).throw(OSError())) == {"ok": False, "why": "OSError"}
    assert bluetooth.ask_windows("list", run=lambda *a, **k: SimpleNamespace(stdout="", stderr="boom\nlast line"))["why"] == "last line"
    script = bluetooth.SCRIPT.read_text(encoding="utf-8")
    assert "7FA06C40-B8F6-4C7E-8556-E8C33A12E54D" in script and "$code = @'" in script


def test_the_tool_reports_in_plain_words(monkeypatch):
    win = Windows()
    real = bluetooth.run
    monkeypatch.setattr(bluetooth, "run", lambda action, device: real(action, device, ask=win, sleep=lambda s: None))
    here = SimpleNamespace(here=True)
    assert asyncio.run(handler.run({"action": "connect", "device": "Wonderboom"}, here)).content.startswith("WONDERBOOM is connected.")
    assert "WONDERBOOM (connected), De Wet's AirPods (not connected)" in asyncio.run(handler.run({"action": "list"}, here)).content
    with pytest.raises(ToolError, match="Nothing paired is called"):
        asyncio.run(handler.run({"action": "connect", "device": "bose"}, here))
