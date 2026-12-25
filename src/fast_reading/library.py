"""Linked book folders, and the settings file that remembers them."""

import hashlib
import json
import os
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path

from fast_reading.convert import SUPPORTED
from fast_reading.player import DEFAULT_WPM

# The project's own "books" folder is always part of the library, if it exists.
DEFAULT_FOLDER = Path(__file__).resolve().parents[2] / "books"


@dataclass(frozen=True)
class Book:
    id: str
    path: Path
    folder: str  # where it is inside the linked folder, "" at the top

    @property
    def title(self) -> str:
        return self.path.stem

    @property
    def kind(self) -> str:
        return self.path.suffix[1:].lower()


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or _default_path()
        try:
            saved = json.loads(self.path.read_text("utf-8"))
        except FileNotFoundError:
            saved = {}
        self.folders = [Path(folder) for folder in saved.get("folders", [])]
        self.key: str = saved.get("key") or ""
        self.wpm: int = saved.get("wpm") or DEFAULT_WPM
        # Path -> [words read, words in total], the most recently read last.
        self.positions: dict[str, list[int]] = saved.get("positions", {})

    @property
    def library(self) -> list[Path]:
        """All folders to look for books in."""
        default = [DEFAULT_FOLDER] if DEFAULT_FOLDER.is_dir() else []
        return list(dict.fromkeys(default + self.folders))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = {
            "folders": [str(folder) for folder in self.folders],
            "key": self.key,
            "wpm": self.wpm,
            "positions": self.positions,
        }
        self.path.write_text(json.dumps(content, indent=2, ensure_ascii=False), "utf-8")

    def access_key(self) -> str:
        """The server's key. It stays the same so a phone's bookmark keeps working."""
        if not self.key:
            self.key = secrets.token_urlsafe(12)
            self.save()
        return self.key

    def save_wpm(self, wpm: int) -> None:
        if wpm != self.wpm:
            self.wpm = wpm
            self.save()

    def save_position(self, path: Path, read: int, total: int) -> None:
        self.positions.pop(str(path), None)
        self.positions[str(path)] = [read, total]
        self.save()

    def position(self, path: Path) -> int:
        """The word to continue from; a finished book starts over."""
        read, total = self.positions.get(str(path), (0, 1))
        return read if read < total else 0

    def percent_read(self, path: Path) -> int:
        read, total = self.positions.get(str(path), (0, 1))
        return -(-100 * read // total)  # rounded up, so a started book never shows 0

    @property
    def last_read(self) -> str | None:
        return next(reversed(self.positions), None)


def _default_path() -> Path:
    if custom := os.environ.get("FASTREAD_CONFIG"):
        return Path(custom)
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "fastread" / "config.json"


def scan(folders: list[Path]) -> list[Book]:
    """Every readable document in the folders and their subfolders."""
    books: dict[str, Book] = {}
    for root in folders:
        for current, directories, files in os.walk(root):
            directories[:] = [d for d in directories if not d.startswith(".")]
            for name in files:
                path = Path(current, name)
                if name.startswith((".", "~$")) or path.suffix.lower() not in SUPPORTED:
                    continue
                book_id = hashlib.sha256(str(path).encode("utf-8", "replace")).hexdigest()[:16]
                inside = path.parent.relative_to(root).as_posix()
                books.setdefault(book_id, Book(book_id, path, "" if inside == "." else inside))
    return sorted(books.values(), key=lambda b: (b.folder.lower(), b.title.lower()))
