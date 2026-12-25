"""Command-line entry point."""

import argparse
import sys
from pathlib import Path

from fast_reading import menu
from fast_reading.commands import COMMANDS, wpm_argument
from fast_reading.convert import ConvertError
from fast_reading.document import load, load_file
from fast_reading.library import Settings
from fast_reading.playback import play
from fast_reading.player import Player
from fast_reading.terminal import Terminal
from fast_reading.view import HELP, KEYS, clock

EPILOG = f"""\
Without a file, a menu opens with your library.

library commands (add -h for details):
  fastread link FOLDER     add a folder of books to your library
  fastread unlink FOLDER   remove it again
  fastread library         list your books
  fastread serve           read your library on your phone

keys:
  {HELP}
""" + "\n".join(f"  {keys:<10} {action}" for keys, action in KEYS)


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
    parser.add_argument("file", nargs="?", help="PDF, EPUB, DOCX, HTML, Markdown or text; - for stdin")
    parser.add_argument("-w", "--wpm", type=wpm_argument, help="words per minute (default: the last speed used)")
    parser.add_argument("-s", "--start", type=positive, metavar="N", help="start at word N of the file")
    return parser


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
    speed = args.wpm or Settings().wpm
    typing = sys.stdin is not None and sys.stdin.isatty()
    if args.file is None and typing:
        if args.start:
            parser.error("--start needs a file")
        if not sys.stdout.isatty():
            parser.error("output must be a terminal")
        return menu.run(speed)

    start = args.start or 1
    try:
        if args.file not in (None, "-"):
            document = load_file(Path(args.file))
        elif typing or sys.stdin is None:
            parser.error("give a file to read, or pipe text in")
        else:
            document = load(sys.stdin.buffer.read())
    except OSError as error:
        parser.error(f"cannot read {args.file}: {error.strerror}")
    except ConvertError as error:
        parser.error(f"cannot read {args.file or 'the input'}: {error}")

    total = len(document.words)
    if not total:
        parser.error("there is no text to read")
    if start > total:
        parser.error(f"--start {start} is past the end ({total} words)")
    if not sys.stdout.isatty():
        parser.error("output must be a terminal")

    player = Player(document, speed, start - 1)
    try:
        with Terminal() as terminal:
            play(player, terminal)
    except KeyboardInterrupt:
        pass
    Settings().save_wpm(player.wpm)

    if player.words_read:
        speed = round(player.words_read / player.seconds_read * 60)
        print(f"Read {player.words_read} words in {clock(player.seconds_read)} ({speed} wpm).")
    if player.index and not player.finished:
        print(f"Stopped at word {player.index + 1}; continue with --start {player.index + 1}.")
    return 0
