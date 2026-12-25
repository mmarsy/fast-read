"""Run the reader on a terminal until the user quits."""

import re
import time

from fast_reading.player import Player
from fast_reading.terminal import Terminal
from fast_reading.view import render

IDLE = 0.25  # how often to check for a resized window while nothing moves
READ, CONTENTS, GO_TO = "read", "contents", "go to"


class Reader:
    """The player, plus the chapter list and the "go to" prompt that can take over the keys."""

    def __init__(self, player: Player) -> None:
        self.player = player
        self.mode = READ
        self.selected = 0  # chapter, while choosing one from the contents
        self.typed = ""  # so far, in the "go to" prompt
        self.message = ""

    def handle(self, key: str) -> bool:
        """Act on a key; return True to quit."""
        self.message = ""
        if key == "\x03":
            return True
        if self.mode == CONTENTS:
            return self._choose(key)
        if self.mode == GO_TO:
            self._type(key)
        elif key in ("q", "\x1b"):
            return True
        elif key in ("c", "\t"):
            if self.player.document.chapters:
                self.player.playing = False
                self.mode, self.selected = CONTENTS, self.player.chapter
            else:
                self.message = "No chapters found in this file. Press g to go to a page."
        elif key == "g":
            self.player.playing = False
            self.mode, self.typed = GO_TO, ""
        else:
            self.player.handle(key)
        return False

    def _choose(self, key: str) -> bool:
        chapters = self.player.document.chapters
        moves = {"up": -1, "down": 1, "page up": -10, "page down": 10, "home": -len(chapters), "end": len(chapters)}
        if key in moves:
            self.selected = max(0, min(self.selected + moves[key], len(chapters) - 1))
        elif key in ("\r", "\n", " "):
            self.player.jump(chapters[self.selected].start)
            self.mode = READ
        elif key in ("c", "\t", "\x1b"):
            self.mode = READ
        return key == "q"

    def _type(self, key: str) -> None:
        if key == "\x1b":
            self.mode = READ
        elif key in ("\x08", "\x7f"):
            self.typed = self.typed[:-1]
        elif re.fullmatch(r"[0-9%]", key) and len(self.typed) < 6:
            self.typed += key
        elif key in ("\r", "\n"):
            self.mode = READ
            if self.typed and not self._go_to(self.typed):
                self.message = f"There is no page {self.typed}."

    def _go_to(self, typed: str) -> bool:
        pages, words = self.player.document.pages, self.player.words
        if match := re.fullmatch(r"(\d+)%", typed):
            if int(match[1]) <= 100:
                self.player.jump(len(words) * int(match[1]) // 100)
                return True
        elif typed.isdecimal() and 1 <= int(typed) <= len(pages):
            self.player.jump(pages[int(typed) - 1])
            return True
        return False


def play(player: Player, terminal: Terminal) -> None:
    reader = Reader(player)
    shown = time.monotonic()  # when the current word appeared
    while True:
        terminal.draw(render(reader, *terminal.size()))
        wait = shown + player.delay - time.monotonic() if player.playing else IDLE
        key = terminal.read_key(max(0.0, wait))
        now = time.monotonic()
        if key is not None:
            before = player.index, player.playing
            if reader.handle(key):
                return
            if before != (player.index, player.playing):
                shown = now
        elif player.playing and now >= shown + player.delay:
            # Count from when the word was due, so small delays don't add up.
            shown += player.delay
            player.advance()
            if now - shown > player.delay:  # e.g. the computer was asleep
                shown = now
