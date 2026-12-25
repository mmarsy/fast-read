import re

import pytest

from fast_reading.document import Chapter, Document, from_text
from fast_reading.playback import Reader
from fast_reading.player import Player
from fast_reading.text import focus_index, parse
from fast_reading.view import clock, render, word_line


def plain(line):
    return re.sub(r"\x1b\[[\d;]*m", "", line)


@pytest.mark.parametrize("token", ["a", "reading", "“extraordinarily”"])
def test_focus_letter_stays_in_one_column(token):
    assert plain(word_line(token, 80))[40] == token[focus_index(token)]


def make_reader(text="extraordinarily " * 500, chapters=60):
    words = parse(text)
    contents = [Chapter(f"Chapter {i} with quite a long title", i % 3, i * 8) for i in range(chapters)]
    return Reader(Player(Document(words, contents, [0, 200, 400]), 300, 250))


@pytest.mark.parametrize("width", [1, 5, 20, 71, 72, 80, 200])
@pytest.mark.parametrize("height", [1, 3, 9, 10, 13, 14, 24, 60])
@pytest.mark.parametrize("keys", ["", " ", "c", "g", "g9\r"])
@pytest.mark.parametrize("chapters", [0, 60])
def test_frame_fits_the_window(width, height, keys, chapters):
    reader = make_reader(chapters=chapters)
    for key in keys:
        reader.handle(key)
    lines = render(reader, width, height)
    assert len(lines) == height
    if width >= 20:
        assert max(len(plain(line)) for line in lines) < width


def screen(reader, width=80, height=24):
    return plain("\n".join(render(reader, width, height)))


def test_context_only_when_paused():
    reader = Reader(Player(from_text("alpha beta gamma"), 300))
    assert "alpha beta gamma" in screen(reader)
    reader.handle(" ")
    assert "beta" not in screen(reader)


def test_sidebar():
    text = screen(make_reader(), 120)
    assert "›   Chapter 31 with" in text  # the current one, indented by its level
    assert "Chapter 32 of 60" in text and "Page 2 of 3" in text
    assert "jump back" in text
    assert "Contents" not in screen(make_reader(), 60)
    assert "page 2/3" in screen(make_reader(), 70)


def test_contents_without_room_for_the_sidebar():
    reader = make_reader()
    reader.handle("c")
    assert "Chapter 31 with quite a long title" in screen(reader, 50, 12)


def test_clock():
    assert [clock(5), clock(65), clock(3725)] == ["0:05", "1:05", "1:02:05"]
