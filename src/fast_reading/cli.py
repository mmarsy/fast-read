"""Command-line entry point."""

import argparse
import sys
import time
from pathlib import Path

from fast_reading.commands import COMMANDS
from fast_reading.convert import ConvertError, convert, convert_file
from fast_reading.player import MAX_WPM, MIN_WPM, Player
from fast_reading.terminal import Terminal
from fast_reading.text import parse
from fast_reading.view import HELP, clock, render

QUIT_KEYS = ("q", "\x1b", "\x03")
EPILOG = f"""\
library commands (add -h for details):
  fastread link FOLDER     add a folder of books to your library
  fastread unlink FOLDER   remove it again
  fastread library         list your books
  fastread serve           read your library on your phone

keys:
  {HELP}"""
IDLE = 0.25  # how often to check for a resized window while paused


def wpm(value: str) -> int:
    number = int(value)
    if not MIN_WPM <= number <= MAX_WPM:
        raise argparse.ArgumentTypeError(f"must be between {MIN_WPM} and {MAX_WPM}")
    return number


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fastread",
        description="Speed-read text in the terminal, one word at a time.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("file", nargs="?", help="PDF, EPUB, DOCX, HTML, Markdown or text; omit or use - for stdin")
    parser.add_argument("-w", "--wpm", type=wpm, default=300, help="words per minute (default: 300)")
    parser.add_argument("-s", "--start", type=positive, default=1, metavar="N", help="start at word N")
    return parser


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


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        # Redirected output may use an encoding without "↑" or a letter in a book title.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if argv and argv[0] in COMMANDS:
        return COMMANDS[argv[0]](argv[1:])

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.file not in (None, "-"):
            text = convert_file(Path(args.file))
        elif sys.stdin is None or sys.stdin.isatty():
            parser.error("give a file to read, or pipe text in")
        else:
            text = convert(sys.stdin.buffer.read())
    except OSError as error:
        parser.error(f"cannot read {args.file}: {error.strerror}")
    except ConvertError as error:
        parser.error(f"cannot read {args.file or 'the input'}: {error}")

    words = parse(text)
    if not words:
        parser.error("there is no text to read")
    if args.start > len(words):
        parser.error(f"--start {args.start} is past the end ({len(words)} words)")
    if not sys.stdout.isatty():
        parser.error("output must be a terminal")

    player = Player(words, args.wpm, args.start - 1)
    try:
        with Terminal() as terminal:
            play(player, terminal)
    except KeyboardInterrupt:
        pass

    if player.words_read:
        speed = round(player.words_read / player.seconds_read * 60)
        print(f"Read {player.words_read} words in {clock(player.seconds_read)} ({speed} wpm).")
    if player.index and not player.finished:
        print(f"Stopped at word {player.index + 1}; continue with --start {player.index + 1}.")
    return 0
