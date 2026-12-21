"""v0.38.0: the background listener. With the hub closed it holds the mic and "hey Jarvis" opens the hub; with the
hub open it is off the mic. The mic and the model are not needed to test when it does which."""
from pathlib import Path

from jarvis.voice import listener, presence
from jarvis.voice.listener import GONE_POLLS, START_WAIT_S, Listener


class World:
    def __init__(self, hub=False, starts=True):
        self.hub, self.starts, self.started, self.t = hub, starts, 0, 0.0

    def start(self):
        self.started += 1
        return self.starts

    def make(self):
        return Listener(hub_open=lambda: self.hub, start_hub=self.start, clock=lambda: self.t)


def test_hub_closed_it_listens_and_his_name_opens_the_hub_once():
    w = World()
    it = w.make()
    assert it.state == "listening" and it.wants_mic
    assert it.heard() is True and w.started == 1
    assert it.state == "starting" and not it.wants_mic      # off the mic while the hub comes up
    assert it.heard() is False and w.started == 1           # a second "hey Jarvis" doesn't open a second hub
    w.hub = True
    it.poll()
    assert it.state == "resting" and not it.wants_mic


def test_hub_open_it_stays_off_the_mic_until_the_hub_has_really_gone():
    w = World(hub=True)
    it = w.make()
    assert it.state == "resting" and not it.wants_mic
    assert it.heard() is False and w.started == 0
    w.hub = False
    for _ in range(GONE_POLLS - 1):
        it.poll()
        assert not it.wants_mic                              # one missed check is not "closed"
    it.poll()
    assert it.state == "listening" and it.wants_mic


def test_he_opened_the_hub_by_hand_a_moment_before_saying_his_name():
    w = World()
    it = w.make()
    w.hub = True                                             # ... and the next check hasn't happened yet
    assert it.heard() is False and w.started == 0 and it.state == "resting"


def test_a_hub_that_never_appears_or_cannot_start_does_not_leave_him_unheard():
    w = World()
    it = w.make()
    it.heard()
    w.t += START_WAIT_S - 1
    it.poll()
    assert it.state == "starting"
    w.t += 2
    it.poll()
    assert it.state == "listening"                           # the hub never came up: listen again
    w.starts = False
    assert it.heard() is False and it.state == "listening"   # it couldn't even be started: keep listening


def _free_port():
    import socket

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_the_marks_are_held_while_alive_and_free_after():
    port = _free_port()
    assert not presence.held(port)
    mark = presence.hold(port)
    assert mark is not None and mark.port == port and presence.held(port) and presence.hold(port) is None
    for _ in range(30):                                      # asked every few seconds for hours: it keeps answering
        assert presence.held(port)
    mark.close()
    assert not presence.held(port)


def test_a_port_the_system_refuses_is_not_mistaken_for_another_jarvis():
    """v0.41.2 (7 Dec: after a restart the listener was gone and its log said nothing). A port nobody may bind used
    to read as "held": the listener would think it was already running and quit; the hub's mark would read as open
    for ever. Now only something that answers counts, and the next port is used instead."""
    import socket

    refused, spare = _free_port(), _free_port()
    real = socket.socket.bind

    def bind(self, addr):
        if addr[1] == refused:
            raise PermissionError(10013, "An attempt was made to access a socket in a way forbidden by its access permissions")
        return real(self, addr)

    import unittest.mock as mock

    with mock.patch.object(socket.socket, "bind", bind):
        assert not presence.held((refused, spare))           # nobody answers: not held
        mark = presence.hold((refused, spare))
        assert mark is not None and mark.port == spare       # the refused port is passed over
        assert presence.held((refused, spare)) and presence.hold((refused, spare)) is None   # ... and both sides agree
        mark.close()
        assert not presence.held((refused, spare))
        alone = presence.hold(refused)                       # every port refused: it still runs, without a mark
        assert alone is not None and alone.port == 0 and not presence.held(refused)
        alone.close()


def test_every_way_out_leaves_a_line(tmp_path, monkeypatch):
    import asyncio
    import sys
    import types
    from types import SimpleNamespace

    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("JARVIS_ROOT", str(tmp_path))
    port = _free_port()
    monkeypatch.setattr(presence, "LISTENER", port)
    monkeypatch.setitem(sys.modules, "jarvis.voice.audio_io", types.SimpleNamespace(Mic=None))
    from jarvis.voice import wake

    monkeypatch.setattr(wake, "available", lambda: False)
    assert asyncio.run(listener.run(SimpleNamespace(mic=None))) == 1          # no wake word model
    assert not presence.held(port)                                            # ... and it let go of its mark
    other = presence.hold(port)
    assert asyncio.run(listener.run(SimpleNamespace(mic=None))) == 0          # another listener is running
    other.close()
    monkeypatch.setattr(listener, "run", lambda args: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(sys, "argv", ["listener"])
    assert listener.main([]) == 1                                             # it broke before it began
    log = (tmp_path / "logs" / "listener.log").read_text(encoding="utf-8")
    assert "no_wake_word" in log and "already_running" in log and "launched pid=" in log and "stopped error=RuntimeError" in log


def test_the_hub_is_started_the_way_its_own_launcher_does(tmp_path):
    root = tmp_path / "hub"
    root.mkdir()
    (root / "app.py").write_text("")
    exe = tmp_path / "local" / "JarvisHub" / "venv" / "Scripts" / "pythonw.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert listener.hub_command(root, {"LOCALAPPDATA": str(tmp_path / "local")}) == [str(exe), "app.py", "--woke"]
    assert listener.hub_command(Path(tmp_path / "nowhere"), {}) is None


def test_the_log_holds_times_and_numbers_only(tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("JARVIS_ROOT", str(tmp_path))
    listener.note("woke", score=0.83, hub="started", count=1)
    line = (tmp_path / "logs" / "listener.log").read_text(encoding="utf-8")
    assert line.rstrip().endswith("woke score=0.83 hub=started count=1")


def test_the_hub_passes_the_wake_on_to_its_first_voice_window_only(monkeypatch):
    from jarvis_hub import voicehost

    spawned = []
    monkeypatch.setenv("JARVIS_CORE_SESSION", "x")
    monkeypatch.delenv("JARVIS_HUB_VOICE", raising=False)
    monkeypatch.setattr(voicehost, "voice_python", lambda root: "python")
    host = voicehost.VoiceHost(Path("."), woke=True)
    monkeypatch.setattr(host, "_spawn", lambda command: spawned.append(command) or True)
    host.start()
    host.start()                                             # a restart of the voice program is not a new wake
    assert spawned[0][-2:] == ["--take", "--awake"] and "--awake" not in spawned[1]


# ---- v0.40.0: the taskbar icon ------------------------------------------------------------------------------------
def test_switched_off_it_lets_go_of_the_mic_and_ignores_his_name():
    w = World()
    it = w.make()
    it.enabled = False
    assert not it.wants_mic and it.heard() is False and w.started == 0
    assert it.says == "Jarvis: background listening is off"
    it.enabled = True
    assert it.wants_mic and it.says == 'Jarvis: listening for "hey Jarvis"'
    w.hub = True
    it.poll()
    assert it.says == "Jarvis: the hub is open and listening"


def test_the_icon_switches_it_and_the_choice_outlives_a_restart(tmp_path, monkeypatch):
    import sys
    import types

    (tmp_path / "voice").mkdir()
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("JARVIS_ROOT", str(tmp_path))

    class Icon:
        def __init__(self, name, icon=None, title=None, menu=None):
            self.name, self.icon, self.title, self.menu, self.stopped, self.updates = name, icon, title, menu, False, 0

        def run(self): pass
        def stop(self): self.stopped = True
        def update_menu(self): self.updates += 1

    class Menu:
        SEPARATOR = "-"

        def __init__(self, *items): self.items = items

    def item(text, action, checked=None, default=False):
        return types.SimpleNamespace(text=text, action=action, checked=checked, default=default)

    monkeypatch.setitem(sys.modules, "pystray", types.SimpleNamespace(Icon=Icon, Menu=Menu, MenuItem=item))
    w = World()
    it = w.make()
    opened, quit_ = [], []
    tray = listener.Tray(it, open_hub=lambda: opened.append(1), quit_=lambda: quit_.append(1), icon=tmp_path / "none.ico")
    assert tray.start() is True and tray.icon.title == 'Jarvis: listening for "hey Jarvis"'
    first, hub, _sep, leave = tray.icon.menu.items
    assert first.default and first.checked(first) is True          # a plain click is the switch
    first.action()
    assert it.enabled is False and not it.wants_mic and listener.off_flag().exists()
    assert tray.icon.title == "Jarvis: background listening is off" and first.checked(first) is False
    assert tray.icon.icon is tray._off and tray.icon.updates == 1
    first.action()
    assert it.enabled is True and not listener.off_flag().exists() and tray.icon.icon is tray._on
    hub.action()
    leave.action()
    assert opened == [1] and quit_ == [1]
    w.hub = True                                                   # the hub opened: the tooltip follows
    it.poll()
    tray.refresh()
    assert tray.icon.title == "Jarvis: the hub is open and listening"
    tray.stop()
    assert tray.icon.stopped
    log = (tmp_path / "logs" / "listener.log").read_text(encoding="utf-8")
    assert "switched listening=off" in log and "switched listening=on" in log


def test_without_the_icon_package_it_still_listens(tmp_path, monkeypatch):
    import sys

    monkeypatch.setenv("JARVIS_ROOT", str(tmp_path))
    monkeypatch.setitem(sys.modules, "pystray", None)              # import pystray -> ImportError
    it = World().make()
    tray = listener.Tray(it, open_hub=lambda: None, quit_=lambda: None, icon=tmp_path / "none.ico")
    assert tray.start() is False and it.wants_mic
    tray.refresh()
    tray.stop()                                                    # nothing to do, nothing raised


def test_the_icons_open_does_not_pretend_he_spoke(tmp_path):
    root = tmp_path / "hub"
    root.mkdir()
    (root / "app.py").write_text("")
    exe = tmp_path / "local" / "JarvisHub" / "venv" / "Scripts" / "pythonw.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert listener.hub_command(root, {"LOCALAPPDATA": str(tmp_path / "local")}, woke=False) == [str(exe), "app.py"]


def test_the_hub_it_opens_gets_the_pairing_as_it_is_saved_now():
    """10 Dec: a setup run paired again; the listener, running since sign-in, opened the hub with the old pairing
    and the core turned it away ("offline")."""
    old = {"JARVIS_CORE_SESSION": "old", "PATH": "x"}
    env = listener.fresh_env(old, saved=lambda: {"JARVIS_CORE_SESSION": "new", "JARVIS_CORE_URL": "http://127.0.0.1:8770"})
    assert env["JARVIS_CORE_SESSION"] == "new" and env["JARVIS_CORE_URL"].endswith(":8770") and env["PATH"] == "x"
    assert old["JARVIS_CORE_SESSION"] == "old"                      # the listener's own environment is left alone
    assert listener.fresh_env(old, saved=dict)["JARVIS_CORE_SESSION"] == "old"   # nothing saved: what it had


def test_running_setup_again_keeps_the_pairing_unless_the_core_refuses_it():
    from pathlib import Path
    bat = (Path(__file__).resolve().parents[2] / "Run Jarvis on this laptop.bat").read_bytes().decode("ascii")
    assert 'if "%REMOTE%"=="1" set "JARVIS_CORE_SESSION="' in bat and '\r\nset "JARVIS_CORE_SESSION="\r\n' not in bat
    assert 'if "%PAIRCODE%"=="401"' in bat and bat.count("\n") == bat.count("\r\n")


def test_the_icon_is_put_back_when_windows_did_not_take_it(tmp_path, monkeypatch):
    """15 Dec: after a restart his icon was not among the hidden icons, while the log said icon=on. Right after
    sign-in Windows can refuse the icon, and the icon package does not look at the answer."""
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("JARVIS_ROOT", str(tmp_path))
    tray = listener.Tray(World().make(), open_hub=lambda: None, quit_=lambda: None, icon=tmp_path / "none.ico")
    tray.keep(there=lambda *_a, **_k: 1 / 0)                       # no icon at all: nothing asked, nothing raised
    tray.icon = object()
    asked, answers = [], [None, False, False, False, True, True, True, False, True]

    def there(icon, add=False):
        asked.append(add)
        return answers.pop(0)

    tray.keep(there)                                               # its window is not up yet: no line, no adding
    tray.keep(there)                                               # not there, and adding did not take: one "no"
    tray.keep(there)                                               # not there, added: "yes"
    tray.keep(there)                                               # still there: nothing new
    tray.keep(there)
    tray.keep(there)                                               # gone again (Explorer restarted), put back at once
    assert asked == [False, False, True, False, True, False, False, False, True]
    lines = [line.split(" ", 2)[2] for line in (tmp_path / "logs" / "listener.log").read_text().splitlines()]
    assert lines == ["icon shown=no", "icon shown=yes"]           # a line per change, not per check
    assert listener.icon_there(object()) is None                  # off Windows it cannot be asked, and says so


class Warm(World):
    """v0.63.0: the warm hub. start_warm starts the hub hidden; asked: the words said to whoever holds the mark."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.warmed, self.asked = 0, []

    def warm(self):
        self.warmed += 1
        return True

    def make(self):
        return Listener(hub_open=lambda: self.hub, start_hub=self.start, clock=lambda: self.t,
                        start_warm=self.warm, ask_hub=lambda word: self.asked.append(word) or True)


def test_with_the_hub_closed_a_hidden_hub_is_kept_warm_and_his_name_only_shows_it():
    w = Warm()
    it = w.make()
    it.poll()
    assert w.warmed == 1 and it.wants_mic          # still on the mic while the warm hub comes up
    it.poll()
    assert w.warmed == 1                            # asked once, not every poll
    w.hub = True                                    # it's up and holds the mark: its own voice window listens now
    it.poll()
    assert it.state == "resting" and not it.wants_mic
    assert it.heard() is False and w.started == 0   # never a second hub


def test_his_name_while_the_warm_hub_is_still_coming_up_shows_it_when_it_arrives():
    w = Warm()
    it = w.make()
    it.poll()
    assert it.heard() is False and w.started == 0   # not a second, cold hub
    w.hub = True
    it.poll()
    assert w.asked == ["show"]


def test_a_hub_he_closed_is_warmed_again_only_after_a_while_and_a_failing_one_is_given_up():
    from jarvis.voice.listener import WARM_AFTER_S, WARM_TRIES

    w = Warm(hub=True)
    it = w.make()
    w.hub = False
    for _ in range(GONE_POLLS):
        it.poll()
    assert it.state == "listening" and w.warmed == 0   # he just closed it: not straight back
    w.t += WARM_AFTER_S
    it.poll()
    assert w.warmed == 1
    for _ in range(WARM_TRIES + 2):                    # it never comes up
        w.t += START_WAIT_S + WARM_AFTER_S + 1
        it.poll()
        it.poll()
    assert w.warmed == WARM_TRIES


def test_switching_background_listening_off_stops_a_hidden_hub_and_keeps_none_warm():
    from jarvis.voice.listener import WARM_AFTER_S

    w = Warm(hub=True)
    it = w.make()
    it.enabled = False
    it.poll()
    assert w.asked == ["quit-if-hidden"]
    w.hub = False
    for _ in range(GONE_POLLS + 1):
        w.t += WARM_AFTER_S
        it.poll()
    assert w.warmed == 0


def test_a_held_mark_takes_one_word_and_a_silent_caller_is_still_only_asking(tmp_path):
    import time

    heard = []
    port = 18000 + (time.time_ns() // 1000) % 20000
    mark = presence.hold((port,), on_word=heard.append)
    try:
        assert presence.held((port,)) and presence.ask((port,), "show") and presence.ask((port,), "rm -rf")
        for _ in range(50):
            if heard:
                break
            time.sleep(0.02)
        time.sleep(0.1)
        assert heard == ["show"]                       # only known words are passed on
    finally:
        mark.close()
    assert not presence.ask((port,), "show")


def test_the_warm_hub_is_started_with_warm_and_never_woke(tmp_path):
    (tmp_path / "app.py").write_text("")
    venv = tmp_path / "local" / "JarvisHub" / "venv" / "Scripts"
    venv.mkdir(parents=True)
    (venv / "pythonw.exe").write_text("")
    cmd = listener.hub_command(tmp_path, {"LOCALAPPDATA": str(tmp_path / "local")}, warm=True)
    assert cmd[-2:] == ["app.py", "--warm"] and "--woke" not in cmd
