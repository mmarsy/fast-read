"""The start-up menu: pick a book, set the speed, or start the phone server."""

import unicodedata
from pathlib import Path

from fast_reading.commands import link_folder, serve
from fast_reading.convert import ConvertError
from fast_reading.document import load_file
from fast_reading.library import Book, Settings, scan
from fast_reading.playback import IDLE, play
from fast_reading.player import Player, change_wpm
from fast_reading.terminal import Terminal
from fast_reading.view import BOLD, DIM, FOCUS, RESET

PHONE, OPEN, LINK = "Read on your phone", "Open a file…", "Link a folder of books…"
ACTIONS = (PHONE, OPEN, LINK)
QUIT = "quit"
HELP = "↑↓ choose   ←→ speed   enter open   type to search   esc quit"


def fold(text: str) -> str:
    """Lower-case without accents, so "zolw" finds "Żółw"."""
    text = unicodedata.normalize("NFKD", text.lower().replace("ł", "l"))
    return "".join(c for c in text if not unicodedata.combining(c))


class Menu:
    """What is on the menu and selected. `handle` returns the choice once one is made."""

    def __init__(self, books: list[Book], settings: Settings, wpm: int, message: str = "") -> None:
        self.books = books
        self.settings = settings
        self.wpm = wpm
        self.message = message
        self.search = ""
        # Start on the book read last, else on the first one.
        recent = {str(book.path): book for book in books}.get(settings.last_read or "")
        self.selected = self.items.index(recent) if recent else len(ACTIONS) if books else 0

    @property
    def items(self) -> list[str | Book]:
        if not self.search:
            return [*ACTIONS, *self.books]
        wanted = fold(self.search).split()
        return [b for b in self.books if all(word in fold(f"{b.title} {b.folder}") for word in wanted)]

    def handle(self, key: str) -> str | Book | None:
        items = self.items
        if key == "\x03" or (key == "\x1b" and not self.search):
            return QUIT
        if key in ("\r", "\n"):
            return items[self.selected] if items else None
        if key in ("up", "down"):
            if items:
                self.selected = (self.selected + (1 if key == "down" else -1)) % len(items)
        elif key in ("left", "right"):
            self.wpm = change_wpm(self.wpm, 1 if key == "right" else -1)
        elif key == "\x1b":
            self._find("")
        elif key in ("\x08", "\x7f"):
            self._find(self.search[:-1])
        elif len(key) == 1 and key.isprintable():
            self._find((self.search + key).lstrip())
        return None

    def _find(self, search: str) -> None:
        if search != self.search:
            self.search = search
            self.selected = 0 if search or not self.books else len(ACTIONS)

    def render(self, width: int, height: int) -> list[str]:
        """Exactly `height` lines, each at most `width - 1` columns wide."""
        inner = max(1, width - 5)

        def fit(text: str) -> str:
            return text if len(text) <= inner else text[: inner - 1] + "…"

        rows: list[str] = []
        selected_row = 0
        count = len(self.items) if self.search else len(self.books)
        heading = f"Search: {self.search}  ({count} found)" if self.search else f"Library  ({count})"
        if self.search:
            rows += [f"  {fit(heading)}", ""]
        for i, item in enumerate(self.items):
            if not self.search and i == len(ACTIONS):
                rows += ["", f"  {DIM}{fit(heading)}{RESET}"]
            text = fit(self._label(item, inner))
            if i == self.selected:
                selected_row = len(rows)
                rows.append(f"{FOCUS}› {RESET}{BOLD}{text}{RESET}")
            else:
                rows.append(f"  {text}")

        header = ["", f"  {fit(f'Fast reading     speed ← {self.wpm} wpm →')}", ""]
        footer = ["", f"  {fit(self.message)}", f"  {DIM}{fit(HELP)}{RESET}"]
        space = height - len(header) - len(footer)
        if space < 3:  # a tiny window: just the choice and the speed
            return [rows[selected_row] if rows else "", header[1], *[""] * height][:height]
        top = max(0, min(selected_row - space // 2, len(rows) - space))
        rows = rows[top : top + space]
        return header + rows + [""] * (space - len(rows)) + footer

    def _label(self, item: str | Book, width: int) -> str:
        if isinstance(item, str):
            return item
        percent = self.settings.percent_read(item.path)
        if not percent:
            return item.title
        note = f"  {percent}%"
        room = max(1, width - len(note))
        title = item.title if len(item.title) <= room else item.title[: room - 1] + "…"
        return title + note


def run(wpm: int) -> int:
    message = ""
    try:
        while True:
            with Terminal() as terminal:
                choice, wpm, message = _browse(terminal, wpm, message)
            if choice == QUIT:
                return 0
            # These need the normal screen, for typing a path or showing the QR code.
            if choice == PHONE:
                message = _serve(wpm)
            elif choice == LINK:
                folder = _ask("Folder of books to link")
                message = _try(lambda: link_folder(folder)) if folder else ""
            elif choice == OPEN:
                file = _ask("File to open")
                if file:
                    with Terminal() as terminal:
                        wpm, message = _read(terminal, file, wpm)
    except KeyboardInterrupt:
        return 0


def _browse(terminal: Terminal, wpm: int, message: str) -> tuple[str, int, str]:
    """Show the menu, and any books chosen from it, until something else is chosen."""
    while True:
        settings = Settings()
        menu = Menu(scan(settings.library), settings, wpm, message)
        choice = None
        while choice is None:
            terminal.draw(menu.render(*terminal.size()))
            key = terminal.read_key(IDLE)
            if key:
                menu.message = ""
                choice = menu.handle(key)
        if menu.wpm != wpm:
            wpm = menu.wpm
            Settings().save_wpm(wpm)
        if isinstance(choice, str):
            return choice, wpm, ""
        wpm, message = _read(terminal, choice.path, wpm)


def _read(terminal: Terminal, path: Path, wpm: int) -> tuple[int, str]:
    """Read a file from where it was left; return the final speed and any problem."""
    terminal.draw(["", f"  Opening {path.stem}…"[: terminal.size()[0] - 1]])
    try:
        document = load_file(path)
    except OSError as error:
        return wpm, f"Can't open {path.name}: {error.strerror}"
    except ConvertError as error:
        return wpm, f"Can't open {path.name}: {error}"
    if not document.words:
        return wpm, f"Can't open {path.name}: there is no text to read"
    player = Player(document, wpm, Settings().position(path))
    total = len(document.words)
    try:
        play(player, terminal)
    finally:  # also when stopped with Ctrl+C
        settings = Settings()
        settings.save_position(path, total if player.finished else player.index, total)
        settings.save_wpm(player.wpm)
    return player.wpm, ""


def _serve(wpm: int) -> str:
    try:
        serve(["--wpm", str(wpm)])
    except SystemExit:  # the reason has been printed
        input("Press Enter to go back to the menu.")
    return ""


def _ask(question: str) -> Path | None:
    print(f"{question} (you can drag it into this window; leave empty to go back):")
    try:
        # Terminals quote dropped paths, and PowerShell puts "& " in front.
        answer = input("> ").strip().removeprefix("& ").strip("\"'")
    except EOFError:
        return None
    return Path(answer).expanduser().resolve() if answer else None


def _try(action) -> str:
    try:
        return action()
    except ValueError as error:
        return str(error)
