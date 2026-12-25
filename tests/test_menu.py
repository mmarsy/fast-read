import re
from pathlib import Path

import pytest

from fast_reading.library import Book, Settings
from fast_reading.menu import ACTIONS, PHONE, QUIT, Menu


@pytest.fixture
def settings(tmp_path):
    return Settings(tmp_path / "config.json")


@pytest.fixture
def books():
    titles = ["Dracula", "Pan Tadeusz", "Żółw", *(f"Book {i}" for i in range(50))]
    return [Book(str(i), Path(f"{title}.epub"), "") for i, title in enumerate(titles)]


@pytest.fixture
def menu(books, settings):
    return Menu(books, settings, 300)


def press(menu, *keys):
    result = None
    for key in keys:
        result = menu.handle(key)
    return result


def plain(lines):
    return [re.sub(r"\x1b\[[\d;]*m", "", line) for line in lines]


def test_choose(menu, books):
    assert press(menu, "\r") == books[0]
    assert press(menu, "down", "\r") == books[1]
    assert press(menu, *["up"] * (len(ACTIONS) + 1), "\r") == PHONE
    assert press(menu, "up", "\r") == books[-1]  # wraps around


def test_starts_on_the_last_read_book(books, settings):
    settings.save_position(books[2].path, 5, 100)
    menu = Menu(books, settings, 300)
    assert press(menu, "\r") == books[2]
    assert any("Żółw  5%" in line for line in plain(menu.render(80, 24)))


def test_speed(menu):
    press(menu, "right", "right", "left")
    assert menu.wpm == 325
    assert "325 wpm" in "\n".join(plain(menu.render(80, 24)))
    press(menu, *["left"] * 50)
    assert menu.wpm == 50


def test_search(menu, books):
    assert press(menu, *"zolw", "\r") == books[2]
    assert press(menu, "\x1b") is None and menu.search == ""
    assert press(menu, *"tad pan", "\r") == books[1]
    assert press(menu, *"xyz", "\r") is None  # nothing found
    press(menu, "up", "down")
    menu.render(80, 24)
    press(menu, *["\x08"] * 20)
    assert menu.search == "" and press(menu, "\r") == books[0]


def test_quit(menu):
    assert press(menu, "\x1b") == QUIT
    assert press(menu, "a", "\x03") == QUIT


def test_empty_library(settings):
    menu = Menu([], settings, 300)
    assert press(menu, "\r") == PHONE
    press(menu, "x", "up", "\r", "\x1b")
    assert press(menu, "\r") == PHONE


@pytest.mark.parametrize("width", [10, 40, 80])
@pytest.mark.parametrize("height", [1, 5, 9, 24, 80])
@pytest.mark.parametrize("keys", ["", "book", "nothing"])
def test_fits_the_window_and_shows_the_selection(menu, width, height, keys):
    press(menu, *keys, *["down"] * 30)
    lines = plain(menu.render(width, height))
    assert len(lines) == height
    assert max(map(len, lines)) < width
    assert any("›" in line for line in lines) == bool(menu.items)
