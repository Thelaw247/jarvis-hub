"""v0.29.2: with no monitor the hub fills the only screen and what Jarvis opened came up underneath it (27 Nov).
Whatever he opens is now lifted over the hub once its window shows."""
from jarvis.reach import hands
from jarvis.reach.desktop import Desktop, Win, in_front


class Desk(Desktop):
    """A made-up desktop: `frames` is what is open at each look; the last one repeats."""

    def __init__(self, frames):
        self.ok, self.frames, self.raised, self.looks = True, list(frames), [], 0

    def windows(self):
        frame = self.frames[min(self.looks, len(self.frames) - 1)]
        self.looks += 1
        return list(frame)

    def raise_(self, win):
        self.raised.append(win.title)
        return True


class Clock:
    def __init__(self): self.t = 0.0
    def __call__(self): return self.t
    def sleep(self, s): self.t += s


HUB, WORD, EDGE = Win(1, "Jarvis Hub", 0, False), Win(2, "Essay - Word", 0, False), Win(3, "Canvas - Edge", 0, False)


def bring(desk, before, **kw):
    clock = Clock()
    return desk.bring_new(before, sleep=clock.sleep, clock=clock, **kw)


def test_a_new_window_is_lifted_as_soon_as_it_shows():
    pdf = Win(9, "Assignment 2.3.pdf - Adobe Acrobat", 0, False)
    desk = Desk([[HUB, WORD], [HUB, WORD], [pdf, HUB, WORD]])
    assert bring(desk, {1: "Jarvis Hub", 2: "Essay - Word"}) is True and desk.raised == ["Assignment 2.3.pdf - Adobe Acrobat"]


def test_a_file_taken_as_a_new_tab_by_an_open_browser_is_lifted_too():
    tab = Win(3, "Assignment 2.3.pdf - Edge", 0, False)
    desk = Desk([[HUB, WORD, tab]])
    assert bring(desk, {1: "Jarvis Hub", 2: "Essay - Word", 3: "Canvas - Edge"}) is True and desk.raised == ["Assignment 2.3.pdf - Edge"]


def test_an_app_that_was_already_open_is_found_by_its_name_and_the_hub_is_never_the_answer():
    spotify = Win(5, "Spotify Premium", 0, False)
    before = {1: "Jarvis Hub", 2: "Essay - Word", 5: "Spotify Premium"}
    desk = Desk([[Win(1, "Jarvis Hub - talking", 0, False), WORD, spotify]])       # only the hub's own title moved
    assert bring(desk, before, hint="spotify") is True and desk.raised == ["Spotify Premium"]
    nothing = Desk([[HUB, WORD]])
    assert bring(nothing, {1: "Jarvis Hub", 2: "Essay - Word"}, hint="netflix") is False and nothing.raised == []


def test_the_opener_still_opens_and_returns_at_once_whatever_the_lifting_does():
    opened = []
    pdf = Win(9, "notes.pdf", 0, False)
    desk = Desk([[HUB], [pdf, HUB]])
    assert in_front(opened.append, desk, background=False)("C:/x/notes.pdf") is None
    assert opened == ["C:/x/notes.pdf"] and desk.raised == ["notes.pdf"]

    class Broken(Desk):
        def bring_new(self, *a, **kw): raise OSError("windows said no")

    in_front(opened.append, Broken([[HUB]]), background=False)("C:/x/again.pdf")   # the lift failing never fails the open
    off = Desk([[HUB]])
    off.ok = False
    in_front(opened.append, off, background=False)("C:/x/linux.pdf")               # not Windows: just opens
    assert opened[1:] == ["C:/x/again.pdf", "C:/x/linux.pdf"] and off.looks == 0


def test_the_voice_programs_own_opens_are_lifted_as_well(tmp_path):
    (tmp_path / "GE 000 - Made Up").mkdir()
    doc = tmp_path / "GE 000 - Made Up" / "sheet.pdf"
    doc.write_bytes(b"%PDF")
    opened = []
    desk = Desk([[HUB], [Win(9, "sheet.pdf - Reader", 0, False), HUB]])
    out = hands.run("open", {"file": "GE 000 - Made Up/sheet.pdf"}, desktop=desk, opener=opened.append, root=tmp_path)
    assert out == {"ok": True} and opened == [str(doc.resolve())]
    import time

    for _ in range(100):
        if desk.raised:
            break
        time.sleep(0.02)
    assert desk.raised == ["sheet.pdf - Reader"]
