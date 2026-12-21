"""v0.44.0, his request of 12 Dec: "train him to hear me only". Fifty takes of "hey Jarvis" become voice prints, and
the wake word then has to be in his voice. No microphone and no models here: a made-up wake model and a made-up
voice-print maker stand in, and the made-up voices are just directions in space."""
import json
from pathlib import Path

import numpy as np

from jarvis.voice import wake
from jarvis.voice import wake_train as wt

DIMS = 32
HIS, OTHER = np.eye(DIMS, dtype=np.float32)[0], np.eye(DIMS, dtype=np.float32)[1]
FRAME = b"\x01\x00" * 320            # 20 ms
LOUD = (np.ones(320, dtype=np.int16) * 3000).tobytes()


def near(v, rng, spread=0.05):
    p = v + rng.normal(0, spread, v.size).astype(np.float32)
    return p / np.linalg.norm(p)


class Model:
    """A wake model that says "hey Jarvis" on a schedule: one score per 80 ms."""

    def __init__(self, scores):
        self.scores, self.resets = list(scores), 0

    def predict(self, _chunk):
        return {"hey_jarvis": self.scores.pop(0) if self.scores else 0.0}

    def reset(self):
        self.resets += 1


class Voice:
    def __init__(self, prints):
        self.prints, self.asked = list(prints), []

    def print_of(self, pcm):
        self.asked.append(len(pcm))
        return self.prints.pop(0) if len(self.prints) > 1 else self.prints[0]


def his_prints(tmp_path, level=0.6):
    rng = np.random.default_rng(1)
    wake.Mine(np.array([near(HIS, rng) for _ in range(20)]), level, {"made": "test"}).save(wake.mine_path(tmp_path))


def feed(ww, frames=60):
    return sum(ww.feed(FRAME) for _ in range(frames))


# ---- the wake word, once he has taught it his voice --------------------------------------------------------------
def test_his_prints_are_numbers_that_save_and_load(tmp_path):
    his_prints(tmp_path, level=0.62)
    mine = wake.Mine.load(wake.mine_path(tmp_path))
    assert mine.prints.shape == (20, DIMS) and mine.level == 0.62 and mine.facts == {"made": "test"}
    assert mine.chance(HIS) > 0.9 and mine.chance(OTHER) < 0.3
    assert wake.Mine.load(tmp_path / "nothing.npz") is None


def test_hey_jarvis_in_his_voice_wakes_and_in_another_voice_does_not(tmp_path):
    his_prints(tmp_path)
    now = [0.0]
    ww = wake.WakeWord(tmp_path, model=Model([0.0] * 8 + [0.9]), clock=lambda: now[0], voice=Voice([HIS]))
    assert feed(ww) == 1 and ww.him > 0.9 and ww.refused is None

    voice = Voice([OTHER])
    ww = wake.WakeWord(tmp_path, model=Model([0.0] * 8 + [0.9, 0.9]), clock=lambda: now[0], voice=voice)
    assert feed(ww) == 0                                      # the words were there, the voice was not his
    assert ww.refused is not None and ww.refused[0] == 0.9 and ww.refused[1] < 0.3
    assert len(voice.asked) == 2                              # each 80 ms of the call got its own look
    assert max(voice.asked) <= int(wake.WINDOW_S * 16000) * 2   # at most the last second and a half of sound


def test_a_doubtful_first_instant_does_not_cost_him_the_call(tmp_path):
    his_prints(tmp_path)
    ww = wake.WakeWord(tmp_path, model=Model([0.0] * 8 + [0.6, 0.9]), clock=lambda: 0.0, voice=Voice([OTHER, HIS]))
    assert feed(ww) == 1 and ww.refused is None


def test_without_his_prints_or_without_the_speaker_model_it_works_as_before(tmp_path, monkeypatch):
    ww = wake.WakeWord(tmp_path, model=Model([0.0] * 8 + [0.9]), clock=lambda: 0.0, voice=Voice([OTHER]))
    assert ww.mine is None and feed(ww) == 1 and ww.him == 1.0            # never taught: any voice
    his_prints(tmp_path)
    ww = wake.WakeWord(tmp_path, model=Model([0.0] * 8 + [0.9]), clock=lambda: 0.0)
    assert ww.mine is not None and feed(ww) == 1                          # prints, but no speaker model on disk
    monkeypatch.setenv("JARVIS_WAKE_MINE", "off")
    ww = wake.WakeWord(tmp_path, model=Model([0.0] * 8 + [0.9]), clock=lambda: 0.0, voice=Voice([OTHER]))
    assert ww.mine is None and feed(ww) == 1                              # switched off by hand


def test_prints_made_while_it_runs_are_picked_up_when_listening_resumes(tmp_path):
    ww = wake.WakeWord(tmp_path, model=Model([]), clock=lambda: 0.0, voice=Voice([HIS]))
    assert ww.mine is None
    his_prints(tmp_path)
    ww.refresh()
    assert ww.mine is not None and len(ww.mine.prints) == 20
    wake.mine_path(tmp_path).unlink()
    ww.refresh()
    assert ww.mine is None


# ---- the recording session -----------------------------------------------------------------------------------------
class Source:
    def __init__(self):
        self.reads = self.flushes = 0

    def read(self):
        self.reads += 1
        return LOUD

    def flush(self):
        self.flushes += 1


def test_the_session_is_fifty_takes_in_five_rounds_then_his_name_then_the_room():
    assert sum(n for _k, n, _how in wt.ROUNDS) == 50 and len(wt.ROUNDS) == 5
    said, asked = [], []
    ear = wt.Ear(Model([0.9] * 100000), boost=lambda pcm: pcm)
    session = wt.run_session(Source(), ear, say=lambda *a, **k: said.append(" ".join(map(str, a))), ask=lambda p: asked.append(p) or "")
    kinds = [t.kind for t in session.takes]
    assert [kinds.count(k) for k in ("normal", "quiet", "loud", "far", "casual", "name", "room")] == [12, 10, 8, 10, 10, 10, 6]
    assert len(asked) == 7 and sum("NOW" in line for line in said) == 60
    take = session.takes[0]
    assert len(take.sound) == int(wt.TAKE_S * 16000) * 2 and len(take.scores) == 27     # 2.2 s, a look every 80 ms
    assert ear.model.resets >= 60                                 # the model starts afresh for every take


def test_a_take_gives_the_sound_the_listener_would_have_in_hand_when_the_wake_word_fires():
    scores = [0.0] * 10 + [0.6, 0.95, 0.7] + [0.0] * 14
    take = wt.Take("normal", bytes(27 * wt.STEP), scores)
    windows = take.windows()
    assert len(windows) == 3                                       # the first yes, the surest yes, the last yes
    assert [len(w) for w in windows] == [11 * wt.STEP, 12 * wt.STEP, 13 * wt.STEP]      # all the sound up to each
    assert wt.Take("quiet", bytes(27 * wt.STEP), [0.2] * 27).windows() == []            # never caught: not used
    late = wt.Take("normal", bytes(27 * wt.STEP), [0.0] * 26 + [0.9])
    assert len(late.windows()[0]) == wt.WINDOW                     # never more than a second and a half


def test_takes_are_kept_as_sound_on_the_laptop_and_read_back(tmp_path):
    session = wt.Session([wt.Take("normal", b"\x05\x00" * 1280, [0.1, 0.9]), wt.Take("room", b"\x07\x00" * 1280, [0.0])])
    where = wt.keep(session, tmp_path, "one")
    assert sorted(p.name for p in where.iterdir()) == ["001-normal.wav", "002-room.wav", "takes.json"]
    assert "sound" not in (where / "takes.json").read_text() and json.loads((where / "takes.json").read_text())[0]["scores"] == [0.1, 0.9]
    wt.keep(session, tmp_path, "two")
    back = wt.everything(tmp_path)
    assert [(t.kind, t.sound[:2], t.scores) for t in back[:2]] == [("normal", b"\x05\x00", [0.1, 0.9]), ("room", b"\x07\x00", [0.0])]
    assert len(back) == 4                                          # a second session adds to the first


# ---- making the prints ---------------------------------------------------------------------------------------------
def takes_for(n_his, room=6, caught=1.0):
    hit = [0.0] * 10 + [0.9] + [0.0] * 16
    miss = [0.1] * 27
    out = [wt.Take("normal", LOUD * 110, hit if i < n_his * caught else miss) for i in range(n_his)]
    out += [wt.Take("name", LOUD * 110, hit if i < 3 else miss) for i in range(10)]
    return out + [wt.Take("room", LOUD * 250, [0.0] * 30 + [0.7] + [0.0] * 31) for _ in range(room)]


class TrainVoice:
    """His takes come out near HIS, the room near OTHER. Told apart by how long the sound is."""

    def __init__(self, his_spread=0.04):
        self.rng, self.his_spread = np.random.default_rng(5), his_spread

    def print_of(self, pcm):
        return near(OTHER, self.rng, 0.08) if len(pcm) == wt.WINDOW else near(HIS, self.rng, self.his_spread)


def test_fifty_takes_become_his_prints_with_a_level_between_him_and_the_video():
    mine, report = wt.train(takes_for(50), TrainVoice())
    assert mine is not None and len(mine.prints) == 53                   # 50, and the 3 "Jarvis" the model caught
    assert report["usable"] == 50 and report["name_heard"] == 3 and report["by_round"] == {"normal": [50, 50], "name": [3, 10]}
    assert report["caught"] >= 0.9 and report["tested"] == 53
    assert report["room_pieces"] > 0 and report["room_through"] == 0 and report["room_wakes"] == 6
    assert report["room_typical"] < mine.level <= report["weakest"] + 0.05 and wt.LOWEST <= mine.level <= wt.HIGHEST
    assert mine.chance(HIS) >= mine.level > mine.chance(OTHER)
    assert mine.facts["takes"] == 50 and "made" in mine.facts


def test_it_stays_off_when_too_few_takes_were_caught_or_it_would_shut_him_out():
    mine, report = wt.train(takes_for(50, caught=0.3), TrainVoice())     # the wake word caught 15 + 3
    assert mine is None and "caught only 18" in report["why"]
    mine, report = wt.train(takes_for(50), TrainVoice(his_spread=3.0))   # his own takes are all over the place
    assert mine is None and report["why"] == "it would shut you out too often" and report["caught"] < 0.9
    said = []
    wt.tell(report, None, say=lambda *a: said.append(" ".join(map(str, a))))
    assert any("Not switched on" in line for line in said) and any("recordings are kept" in line for line in said)


def test_setting_the_check_aside_and_bringing_it_back(tmp_path):
    his_prints(tmp_path)
    assert "Set aside" in wt.set_aside(tmp_path, on=False) and not wake.mine_path(tmp_path).exists()
    assert wake.WakeWord(tmp_path, model=Model([]), voice=Voice([HIS])).mine is None
    assert "back on" in wt.set_aside(tmp_path, on=True) and wake.mine_path(tmp_path).exists()
    assert "already on" in wt.set_aside(tmp_path, on=True)


def test_the_file_he_clicks_is_plain_windows_text():
    bat = (Path(__file__).resolve().parents[2] / "Teach Jarvis your wake word.bat").read_bytes()
    text = bat.decode("ascii")
    assert bat.count(b"\n") == bat.count(b"\r\n") and "jarvis.voice.wake_train %*" in text and "pause" in text
