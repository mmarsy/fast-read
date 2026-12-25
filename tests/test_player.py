import pytest

from fast_reading.player import MAX_WPM, MIN_WPM, Player
from fast_reading.text import parse

TEXT = "One two three four. Five six seven eight, nine. Ten eleven."


@pytest.fixture
def player():
    return Player(parse(TEXT), 300)


def test_whole_text_takes_as_long_as_the_wpm_says(player):
    expected = len(player.words) / 300 * 60
    assert player.remaining == pytest.approx(expected)
    player.handle(" ")
    while player.playing:
        player.advance()
    assert player.finished and player.remaining == 0
    assert player.words_read == len(player.words)
    assert player.seconds_read == pytest.approx(expected)


def test_space_replays_after_the_end(player):
    player.seek(10)
    player.advance()
    assert player.finished
    player.handle(" ")
    assert (player.index, player.playing, player.finished) == (0, True, False)


def test_sentence_navigation(player):
    player.handle("right")
    assert player.index == 4
    player.handle("right")
    player.handle("right")
    assert player.index == 10  # no more sentences: the last word
    player.seek(8)
    player.handle("left")
    assert player.index == 4  # replays the current sentence first
    player.handle("left")
    assert player.index == 0
    player.handle("left")
    assert player.index == 0


def test_word_step_pauses(player):
    player.handle(" ")
    player.handle(".")
    assert (player.index, player.playing) == (1, False)
    player.handle(",")
    player.handle(",")
    assert player.index == 0


def test_speed_limits(player):
    for _ in range(100):
        player.handle("up")
    assert player.wpm == MAX_WPM
    for _ in range(100):
        player.handle("down")
    assert player.wpm == MIN_WPM
