"""The library commands: link, unlink, library and serve."""

import argparse
import sys
from pathlib import Path

import segno

from fast_reading.library import DEFAULT_FOLDER, Settings, scan
from fast_reading.player import MAX_WPM, MIN_WPM
from fast_reading.server import Server, lan_addresses


def wpm_argument(value: str) -> int:
    number = int(value)
    if not MIN_WPM <= number <= MAX_WPM:
        raise argparse.ArgumentTypeError(f"must be between {MIN_WPM} and {MAX_WPM}")
    return number


def link_folder(folder: Path) -> str:
    """Add a folder to the library; raise ValueError if there is no such folder."""
    if not folder.is_dir():
        raise ValueError(f"{folder} is not a folder")
    settings = Settings()
    if folder not in settings.library:
        settings.folders.append(folder)
        settings.save()
    return f"Linked {folder} ({_count(folder)})."


def link(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="fastread link", description="Add a folder of books to the library.")
    parser.add_argument("folder", type=Path)
    try:
        print(link_folder(parser.parse_args(argv).folder.expanduser().resolve()))
    except ValueError as error:
        parser.error(str(error))
    print("Run `fastread serve` to read on your phone.")
    return 0


def unlink(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="fastread unlink", description="Remove a folder from the library. Its files are not touched."
    )
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args(argv).folder.expanduser().resolve()
    settings = Settings()
    if folder not in settings.folders:
        always = folder == DEFAULT_FOLDER
        parser.error(f"{folder} is " + ("always part of the library" if always else "not linked"))
    settings.folders.remove(folder)
    settings.save()
    print(f"Unlinked {folder}. Its files were not touched.")
    return 0


def library(argv: list[str]) -> int:
    argparse.ArgumentParser(prog="fastread library", description="List the linked folders and their books.").parse_args(argv)
    folders = Settings().library
    if not folders:
        print("No folders linked yet. Add one with `fastread link FOLDER`.")
    for folder in folders:
        print(f"{folder} ({_count(folder) if folder.is_dir() else 'not found'})")
        for book in scan([folder]):
            print(f"  {book.path.relative_to(folder)}")
    return 0


def serve(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="fastread serve", description="Read your library from a phone on the same network."
    )
    parser.add_argument("folders", nargs="*", type=Path, help="more folders to include, for this run only")
    parser.add_argument("-p", "--port", type=int, default=8765, help="default: 8765")
    parser.add_argument("-w", "--wpm", type=wpm_argument, help="set the phone's reading speed when it opens the link")
    parser.add_argument("--host", default="0.0.0.0", help="address to listen on (default: the whole network)")
    args = parser.parse_args(argv)

    extra = [folder.expanduser().resolve() for folder in args.folders]
    for folder in extra:
        if not folder.is_dir():
            parser.error(f"{folder} is not a folder")
    key = Settings().access_key()
    try:
        # Settings are read again on each scan, so `link` works while the server runs.
        server = Server((args.host, args.port), key, lambda: Settings().library + extra)
    except (OSError, OverflowError) as error:
        parser.error(f"cannot use {args.host}:{args.port} ({error}); try another --port")

    try:
        addresses = [args.host] if args.host != "0.0.0.0" else lan_addresses() or ["127.0.0.1"]
        speed = f"&wpm={args.wpm}" if args.wpm else ""
        urls = [f"http://{address}:{server.server_port}/#key={key}{speed}" for address in addresses]
        books = len(server.books())
        if sys.stdout.isatty():
            print(qr(urls[0]))
        print(f"Serving {_plural(books)}. On your phone, scan the code or open:\n\n  {urls[0]}\n")
        if len(urls) > 1:
            print("If that doesn't load, try:", *urls[1:], sep="\n  ", end="\n\n")
        if not books:
            print("The library is empty. Add books with `fastread link FOLDER`.\n")
        print("Anyone with this link can read your library. Press Ctrl+C to stop.", flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()
    return 0


def qr(content: str) -> str:
    """A QR code for a dark terminal: light squares are drawn, dark ones left empty."""
    rows = [[not dark for dark in row] for row in segno.make(content, micro=False).matrix_iter(border=2)]
    rows.append([False] * len(rows[0]))
    blocks = {(True, True): "█", (True, False): "▀", (False, True): "▄", (False, False): " "}
    return "\n".join(
        "  " + "".join(blocks[pair] for pair in zip(rows[i], rows[i + 1])) for i in range(0, len(rows) - 1, 2)
    )


def _count(folder: Path) -> str:
    return _plural(len(scan([folder])))


def _plural(books: int) -> str:
    return f"{books} book" + "s" * (books != 1)


COMMANDS = {"link": link, "unlink": unlink, "library": library, "serve": serve}
