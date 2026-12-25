"""Run the reader on a terminal until the user quits."""

import time

from fast_reading.player import Player
from fast_reading.terminal import Terminal
from fast_reading.view import render

QUIT_KEYS = ("q", "\x1b", "\x03")
IDLE = 0.25  # how often to check for a resized window while nothing moves


def play(player: Player, terminal: Terminal) -> None:
    shown = time.monotonic()  # when the current word appeared
    while True:
        terminal.draw(render(player, *terminal.size()))
        wait = shown + player.delay - time.monotonic() if player.playing else IDLE
        key = terminal.read_key(max(0.0, wait))
        now = time.monotonic()
        if key in QUIT_KEYS:
            return
        if key is not None:
            before = player.index, player.playing
            player.handle(key)
            if before != (player.index, player.playing):
                shown = now
        elif player.playing and now >= shown + player.delay:
            # Count from when the word was due, so small delays don't add up.
            shown += player.delay
            player.advance()
            if now - shown > player.delay:  # e.g. the computer was asleep
                shown = now
