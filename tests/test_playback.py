import pytest

from fast_reading.document import Chapter, Document, from_text
from fast_reading.playback import Reader
from fast_reading.player import Player
from fast_reading.text import parse


@pytest.fixture
def reader():
    chapters = [Chapter(str(i), 0, i * 10) for i in range(10)]
    return Reader(Player(Document(parse("word " * 100), chapters, [0, 50]), 300, 35))


def press(reader, *keys):
    return [reader.handle(key) for key in keys][-1]


def test_choose_a_chapter(reader):
    press(reader, " ", "c")
    assert not reader.player.playing and reader.selected == 3
    press(reader, "down", "down", "up", "\r")
    assert reader.player.index == 40 and reader.mode == "read"
    press(reader, "c", "end", "down", "\x1b")
    assert reader.player.index == 40  # closed without choosing
    press(reader, "b")
    assert reader.player.index == 35


@pytest.mark.parametrize(
    "typed, index", [("2", 50), ("25%", 25), ("100%", 99), ("0%", 0), ("12\x08\x08" + "1", 0), ("", 35)]
)
def test_go_to(reader, typed, index):
    press(reader, "g", *typed, "\r")
    assert reader.player.index == index and not reader.message


@pytest.mark.parametrize("typed", ["0", "3", "101%", "%", "1%2"])
def test_go_to_nowhere(reader, typed):
    press(reader, "g", *typed, "\r")
    assert reader.player.index == 35 and typed in reader.message
    press(reader, ".")
    assert not reader.message


def test_quit(reader):
    assert press(reader, "g", "\x1b") is False
    assert press(reader, "c", "\x1b") is False
    assert press(reader, "\x1b") is True
    assert press(reader, "c", "q") is True
    assert press(reader, "g", "\x03") is True


def test_no_chapters():
    reader = Reader(Player(from_text("Some words."), 300))
    press(reader, "c")
    assert reader.mode == "read" and "No chapters" in reader.message
