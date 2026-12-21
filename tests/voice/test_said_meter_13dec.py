"""13 Dec: all four turns the meter flagged as "said something was done when it wasn't" were true replies. It didn't
know show_page opens things, and it read a list of paired devices as a claim to have connected one."""
from jarvis.voice import said


def test_the_four_replies_of_13_dec_are_not_flagged():
    shown = [("show_page", True)]
    assert "said_undone" not in said.check("Netflix is up on your screen, sir.", shown)
    assert "said_undone" not in said.check("Whitelines is up on your screen, sir. I only have the store's front page.", shown)
    listed = [("bluetooth", False)]
    assert "said_undone" not in said.check('I don\'t see a pair called "headphones", sir. Paired devices are the soundcore '
                                           "Q30, the AfterShokz Titanium, and the WONDERBOOM 3. Which one should I connect?",
                                           listed)


def test_real_misses_are_still_caught():
    assert said.check("Netflix is up on your screen.", [])["said_undone"] == 1
    assert said.check("Your Q30 is connected.", [("bluetooth", False)])["said_undone"] == 1
    assert said.check("I've connected the Q30.", [])["said_undone"] == 1
    assert "said_undone" not in said.check("Your Q30 is connected.", [("bluetooth", True)])


def test_a_price_marked_down_is_not_a_claim_to_have_marked_work_done():
    reply = "The Flite Pro is the one I found at Zumiez, at about $140 marked down from $220."
    assert "said_undone" not in said.check(reply, [])
    assert said.check("I've marked it done.", [])["said_undone"] == 1
