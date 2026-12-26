"""Text, pages, bookmarks and footnotes of PDF files."""

import ctypes
import math
import re
import threading
from collections import Counter

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from fast_reading.notes import SYMBOLS, drop_superscripts
from fast_reading.source import Bookmark, ConvertError, Mark, Source
from fast_reading.text import MARK

_lock = threading.Lock()  # PDFium is not thread-safe

_MARKER = rf"\d{{1,3}}|[{SYMBOLS}]{{1,3}}"
_SMALL = 0.85  # size of a raised marker compared with the text next to it, at most
_FINE_PRINT = 0.95  # size of footnotes compared with the body text, at most


def convert(data: bytes) -> Source:
    with _lock:
        try:
            document = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as error:
            if "password" in str(error).lower():
                raise ConvertError("this PDF is password-protected") from error
            raise ConvertError("this PDF is damaged") from error
        try:
            pages = _pages(document)
            bookmarks = _bookmarks(document)
        finally:
            document.close()
    text = join_pages(pages)
    if not text.replace(MARK, "").strip():
        raise ConvertError("this PDF has no text; it is probably a scan and needs OCR first")
    return Source(drop_superscripts(text), [Mark("page") for _ in pages], bookmarks)


def _bookmarks(document: pdfium.PdfDocument) -> list[Bookmark]:
    bookmarks = []
    for item in document.get_toc():
        destination = item.get_dest()
        page = destination.get_index() if destination else None
        if page is not None:
            bookmarks.append(Bookmark(item.get_title(), item.level, page))
    return bookmarks


class _Page:
    """The text of a page, with the size and height of its letters."""

    def __init__(self, page: pdfium.PdfPage) -> None:
        self._raw = page.get_textpage()
        self.text = self._raw.get_text_range()
        # Positions in the text are only positions on the page if nothing was left out.
        self.measurable = len(self.text) == self._raw.count_chars()
        if not self.measurable:
            self.text = self._raw.get_text_bounded()

    def size(self, i: int) -> float:
        matrix = pdfium_c.FS_MATRIX()
        pdfium_c.FPDFText_GetMatrix(self._raw, i, matrix)
        return pdfium_c.FPDFText_GetFontSize(self._raw, i) * math.hypot(matrix.b, matrix.d)

    def height(self, i: int) -> float:
        x, y = ctypes.c_double(), ctypes.c_double()
        pdfium_c.FPDFText_GetCharOrigin(self._raw, i, x, y)
        return y.value

    def is_sideways(self, i: int) -> bool:
        return abs(math.sin(pdfium_c.FPDFText_GetCharAngle(self._raw, i))) > 0.5

    def close(self) -> None:
        self._raw.close()


def _pages(document: pdfium.PdfDocument) -> list[str]:
    body = _body_size(document)
    result = []
    for page in document:
        text_page = _Page(page)
        result.append(_without_notes(text_page, body) if text_page.measurable else text_page.text)
        text_page.close()
        page.close()
    return [text.replace(MARK, "") for text in result]


def _body_size(document: pdfium.PdfDocument) -> float:
    """The most common letter size, from a sample of each page."""
    sizes: Counter[float] = Counter()
    for page in document:
        text_page = _Page(page)
        letters = [i for i, c in enumerate(text_page.text) if c.isalpha()] if text_page.measurable else []
        for i in letters[:: max(1, len(letters) // 30)]:
            sizes[round(text_page.size(i), 1)] += 1
        text_page.close()
        page.close()
    return sizes.most_common(1)[0][0] if sizes else 0.0


def _without_notes(page: _Page, body: float) -> str:
    """The text without footnotes in small print, nor the raised markers that refer to them."""
    text = page.text
    raised = _raised_markers(page)
    # Text up the margin, such as a stamp, isn't part of the page's flow.
    lines = [m.span() for m in re.finditer(r"[^\r\n]+", text) if not page.is_sideways(m.start())]

    def is_fine_print(start: int, end: int) -> bool:
        letters = [i for i in range(start, end) if text[i].isalpha()]
        return bool(letters) and page.size(letters[len(letters) // 2]) <= _FINE_PRINT * body

    # Notes run from the first line that starts with a marker down to the foot of the page.
    notes_from = None
    references = {text[start:end] for start, end, _ in raised}
    for start, end in reversed(lines):
        if text[start:end].strip().isdecimal():
            continue  # the page number
        if not is_fine_print(start, end) and len(text[start:end].strip()) > 3:
            break
        marker = re.match(rf"\s*({_MARKER})(?!\d)", text[start:end])
        if marker and end - start > marker.end():
            first, after = start + marker.start(1), start + marker.end(1)
            while after < end - 1 and text[after].isspace():
                after += 1
            if marker[1] in references or page.size(first) <= _SMALL * page.size(after):
                notes_from = start

    cuts = []
    noted = set()
    for start, end in lines:
        if notes_from is not None and start >= notes_from and not text[start:end].strip().isdecimal():
            cuts.append((start, end))
            if marker := re.match(rf"\s*({_MARKER})(?!\d)", text[start:end]):
                noted.add(marker[1])
    for start, end, certain in raised:
        if (certain or text[start:end] in noted) and (notes_from is None or start < notes_from):
            cuts.append((start, end))
    for start, end in sorted(cuts, reverse=True):
        text = text[:start] + text[end:]
    return text


def _raised_markers(page: _Page) -> list[tuple[int, int, bool]]:
    """Small raised numbers and symbols after a word: start, end, and whether that alone
    is enough to tell it is a reference. "m2" could be a unit, so it needs a note."""
    text = page.text
    result: list[tuple[int, int, bool]] = []
    base = -1  # the letter before the marker, also for the second one in "word1,2"
    for match in re.finditer(rf"[\d{SYMBOLS}]+", text):
        start, end = match.span()
        if not re.fullmatch(_MARKER, match[0]):
            continue
        follows = result and re.fullmatch(r"[ ,]{1,2}", text[result[-1][1] : start])
        if not follows:
            base = start - 1
            if base >= 0 and text[base] == " ":
                base -= 1
        if base < 0 or not (text[base].isalpha() or text[base] in ".,;:!?”\"’»)"):
            continue
        size = page.size(base)
        if page.size(start) > _SMALL * size or page.height(start) - page.height(base) < 0.15 * size:
            continue
        certain = bool(re.search(r"([^\W\d_]{3}|[.,;:!?”\"’»])$", text[max(0, base - 3) : base + 1]))
        result.append((start, end, certain))
    return result


def join_pages(pages: list[str]) -> str:
    """Rebuild running text from the visual lines, with a MARK where each page begins."""
    split = [[s for line in page.splitlines() if (s := line.strip())] for page in pages]
    lines = []
    begun = ""  # marks of pages that begin at the next line; several if some are empty
    for page in _without_headers(split):
        begun += MARK
        for line in page:
            lines.append(begun + line)
            begun = ""
    if not lines:
        return begun

    # PDFs don't mark paragraphs. A line that stops well short of the margin ends one,
    # if the sentence ended too or if it is short enough to be a heading.
    full = sorted(map(len, lines))[len(lines) * 3 // 4]
    result = []
    for line, following in zip(lines, [*lines[1:], ""]):
        result.append(line)
        sentence_ended = re.search(r"[.!?…:][\"'”’»)\]]*$", line)
        heading = len(line) < 0.6 * full and not following.lstrip(MARK)[:1].islower() and line[-1] not in ",;-\x02\ufffe"
        result.append("\n\n" if (sentence_ended and len(line) < 0.85 * full) or heading else "\n")
    text = "".join(result) + begun

    text = re.sub(r"[\x02\ufffe\u00ad]\s*", "", text)  # PDFium's mark for a line-break hyphen
    text = re.sub(rf"(?<=[^\W\d_])[-‐]\n(?={MARK}*([^\W\d_]))",
                  lambda m: "" if m[1].islower() else "-", text)
    text = re.sub(r"(?:[ \t]*\.){4,}", " ", text)  # dot leaders in tables of contents
    return re.sub(r" +(?=[.,;)](?:\s|$))", "", text)  # left by markers, or by wide spacing


def _without_headers(pages: list[list[str]]) -> list[list[str]]:
    """Drop page numbers and running headers: edge lines that recur across pages."""
    def key(line: str) -> str:
        return re.sub(r"\d+", "#", line)

    tops = Counter(key(page[0]) for page in pages if page)
    bottoms = Counter(key(page[-1]) for page in pages if page)
    result = []
    for page in pages:
        if page and bottoms[key(page[-1])] >= 3:
            page = page[:-1]
        if page and tops[key(page[0])] >= 3:
            page = page[1:]
        result.append(page)
    return result
