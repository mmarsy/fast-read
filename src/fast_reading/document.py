"""A document ready for reading: its words, and the chapters and pages they are in."""

import re
from dataclasses import dataclass
from pathlib import Path

from fast_reading.convert import convert, convert_file
from fast_reading.source import Bookmark, Source
from fast_reading.text import Word, parse_marked

PAGE_WORDS = 300  # for documents without pages of their own

_HEADING = re.compile(
    r"(chapter|part|book|volume|act|scene|letter|canto|prologue|epilogue|introduction|preface|foreword"
    r"|appendix|rozdział|część|księga|tom|akt|scena|list|pieśń|prolog|epilog|wstęp|przedmowa|posłowie)\b"
    r"(\W+(\d+|[ivxlc]+|[^\W\d]+)\b.*)?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Chapter:
    title: str
    level: int
    start: int  # index of its first word


@dataclass(frozen=True)
class Document:
    words: list[Word]
    chapters: list[Chapter]
    pages: list[int]  # index of the first word on each page


def load(data: bytes, name: str = "") -> Document:
    return build(convert(data, name))


def load_file(path: Path) -> Document:
    return build(convert_file(path))


def from_text(text: str) -> Document:
    return build(Source(text))


def build(source: Source) -> Document:
    words, positions = parse_marked(source.text)
    marks = list(zip(source.marks, positions))
    pages = [at for mark, at in marks if mark.kind == "page"]
    if source.bookmarks:
        chapters = _bookmarked(source.bookmarks, words, pages)
    else:
        contents, headings = (
            [Chapter(mark.title, mark.level, at) for mark, at in marks if mark.kind == kind]
            for kind in ("contents", "heading")
        )
        chapters = contents if len(contents) > 1 else headings or contents or _guess(words)
    return Document(words, _tidy(chapters, len(words)), pages or _even_pages(words))


def _bookmarked(bookmarks: list[Bookmark], words: list[Word], pages: list[int]) -> list[Chapter]:
    """PDF bookmarks point to a page; find the heading itself on that page."""
    chapters = []
    for title, level, page in bookmarks:
        if page >= len(pages):
            continue
        start, end = pages[page], pages[page + 1] if page + 1 < len(pages) else len(words)
        wanted = _letters(title)
        for i in range(start, end):
            begins = i == 0 or words[i].paragraph != words[i - 1].paragraph
            if not begins and not re.fullmatch(r"\d+(\.\d+)*\.?", words[i].text):
                continue
            line = _letters(" ".join(w.text for w in words[i : i + len(title.split()) + 2]))
            if wanted and re.match(rf"[\d ]*{re.escape(wanted)}\b", line):
                start = i
                break
        chapters.append(Chapter(title, level, start))
    return sorted(chapters, key=lambda c: c.start)


def _letters(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _guess(words: list[Word]) -> list[Chapter]:
    """Short paragraphs such as "Chapter 3", for documents that don't mark their headings."""
    found: list[Chapter] = []
    start = 0
    for i in range(1, len(words) + 1):
        if i < len(words) and words[i].paragraph == words[start].paragraph:
            continue
        title = " ".join(w.text for w in words[start : min(i, start + 13)])
        if i - start <= 12 and _HEADING.match(title):
            found.append(Chapter(title, 0, start))
        start = i

    # Headings packed closely together are a printed table of contents, not chapters.
    result: list[Chapter] = []
    group: list[Chapter] = []
    for chapter in [*found, None]:
        if group and (chapter is None or chapter.start - group[-1].start > 40):
            result += group if len(group) < 4 else group[-1:]
            group = []
        if chapter:
            group.append(chapter)
    return result


def _tidy(chapters: list[Chapter], total: int) -> list[Chapter]:
    result: list[Chapter] = []
    lowest = min((c.level for c in chapters), default=0)
    for chapter in chapters:
        title = " ".join(chapter.title.split())
        tidy = Chapter(title, chapter.level - lowest, chapter.start)
        repeated = result and (result[-1].title, result[-1].start) == (tidy.title, tidy.start)
        if title and tidy.start < total and not repeated:
            result.append(tidy)
    if result and result[0].start > 0:
        result.insert(0, Chapter("Start", 0, 0))
    return result


def _even_pages(words: list[Word]) -> list[int]:
    """Pages of about PAGE_WORDS words that begin with a sentence where possible."""
    pages = [0] if words else []
    for target in range(PAGE_WORDS, len(words), PAGE_WORDS):
        start = target
        while start > target - PAGE_WORDS // 2 and not words[start].starts_sentence:
            start -= 1
        pages.append(start if words[start].starts_sentence else target)
    return pages
