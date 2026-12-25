import re

import pytest

from fast_reading.player import Player
from fast_reading.text import focus_index, parse
from fast_reading.view import clock, render, word_line


def plain(line):
    return re.sub(r"\x1b\[[\d;]*m", "", line)


@pytest.mark.parametrize("token", ["a", "reading", "“extraordinarily”"])
def test_focus_letter_stays_in_one_column(token):
    assert plain(word_line(token, 80))[40] == token[focus_index(token)]


@pytest.mark.parametrize("width", [1, 5, 20, 80, 200])
@pytest.mark.parametrize("height", [1, 3, 9, 10, 24, 60])
@pytest.mark.parametrize("playing", [True, False])
def test_frame_fits_the_window(width, height, playing):
    player = Player(parse("extraordinarily " * 500), 300, 250)
    player.playing = playing
    lines = render(player, width, height)
    assert len(lines) == height
    if width >= 20:
        assert max(len(plain(line)) for line in lines) < width


def test_context_only_when_paused():
    player = Player(parse("alpha beta gamma"), 300)
    assert "alpha beta gamma" in plain("\n".join(render(player, 80, 24)))
    player.playing = True
    assert "beta" not in plain("\n".join(render(player, 80, 24)))


def test_clock():
    assert [clock(5), clock(65), clock(3725)] == ["0:05", "1:05", "1:02:05"]
