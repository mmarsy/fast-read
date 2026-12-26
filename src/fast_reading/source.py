"""What the converters produce."""

from dataclasses import dataclass, field
from typing import NamedTuple


class ConvertError(Exception):
    """The document can't be read; the message is meant for the user."""


@dataclass
class Mark:
    kind: str  # "page", "heading", or "contents" for an entry in the book's own contents
    title: str = ""
    level: int = 0


class Bookmark(NamedTuple):
    title: str
    level: int
    page: int


@dataclass
class Source:
    """Text with blank lines between paragraphs.

    Where a page or chapter begins, the text contains a MARK, described by the entry at
    the same place in `marks`.
    """

    text: str
    marks: list[Mark] = field(default_factory=list)
    bookmarks: list[Bookmark] = field(default_factory=list)
