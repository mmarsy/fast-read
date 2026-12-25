import pytest

from fast_reading.document import Chapter, Document, from_text
from fast_reading.player import MAX_WPM, MIN_WPM, Player
from fast_reading.text import parse

TEXT = "One two three four. Five six seven eight, nine. Ten eleven."


@pytest.fixture
def player():
    return Player(from_text(TEXT), 300)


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


@pytest.fixture
def book():
    """100 words; "Two" is a part whose first chapter starts at the same word; page 3 is blank."""
    chapters = [Chapter("One", 0, 0), Chapter("Two", 0, 40), Chapter("Two A", 1, 40), Chapter("Three", 0, 80)]
    return Player(Document(parse("word " * 100), chapters, [0, 30, 60, 60, 90]), 300)


def places(player, *keys):
    result = []
    for key in keys:
        player.handle(key)
        result.append(player.index)
    return result


def test_chapters(book):
    assert places(book, "n", "n", "n") == [40, 80, 80]
    assert book.chapter == 3
    book.seek(90)
    assert places(book, "p", "p", "p", "p") == [80, 40, 0, 0]
    book.seek(45)
    assert book.chapter == 2 and places(book, "p") == [0]


def test_pages(book):
    assert places(book, "page down", "page down", "page down", "page down") == [30, 60, 90, 90]
    assert book.page == 4
    assert places(book, "page up", "page up", "page up", "page up") == [60, 30, 0, 0]
    book.seek(50)
    assert places(book, "page up") == [30]


def test_chapter_time(book):
    book.seek(70)
    share = book._elapsed[80] - book._elapsed[70]
    assert book.chapter_remaining == pytest.approx(book.remaining * share / (book._elapsed[100] - book._elapsed[70]))


def test_jump_back(book):
    book.handle("b")
    assert book.index == 0
    book.seek(7)
    # Skipping through several chapters counts as one jump; `b` toggles.
    assert places(book, "n", "n", "b", "b", "b") == [40, 80, 7, 80, 7]
    book.seek(20)
    assert places(book, "page down", "b") == [30, 20]


def test_without_chapters(player):
    assert player.chapter == -1
    assert places(player, "n", "p") == [0, 0]
    assert player.chapter_remaining == player.remaining
