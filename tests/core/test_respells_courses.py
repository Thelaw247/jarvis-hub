"""v0.56.0, round 3: speech-to-text splits course words ("stat ix"), and work_on found nothing. It now respells a
run of his words that sounds like one of his course titles' words, and leaves everything else as he said it."""
from types import SimpleNamespace as NS

from jarvis.reach.workfiles import respell, respell_words

TITLES = ["Engineering", "Statics", "General", "Chemistry", "Calculus", "Circuits", "Physics"]


def test_garbled_course_words_come_back_spelled_right():
    assert respell_words("open the stat ix assignment", TITLES) == "open the statics assignment"
    assert respell_words("the cal cue less quiz", TITLES) == "the calculus quiz"
    assert respell_words("my circus lab", TITLES) == "my circuits lab"
    assert respell_words("fiz ix practice 4", TITLES) == "physics practice 4"


def test_everything_else_is_left_as_he_said_it():
    for said in ("lecture 14", "pps 6", "chem lab", "open my notes", "GE 122 practice 6", "physics"):
        assert respell_words(said, TITLES) == said


def test_his_course_titles_are_the_words_it_knows():
    cc = NS(courses=lambda: [{"course": "GE 122", "title": "Engineering Mechanics: Statics"}, {"course": "CHEM 142", "title": "General Chemistry"}])
    assert respell(cc, "stat ix assignment 5") == "statics assignment 5"
    assert respell(NS(courses=lambda: []), "stat ix") == "stat ix"
