"""Convert documents to plain text, with blank lines between paragraphs.

Where a page or chapter begins, the text contains a MARK, described by the entry at the
same place in `Source.marks`.
"""

import io
import posixpath
import re
import threading
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path, PurePath
from typing import NamedTuple
from urllib.parse import unquote, urldefrag
from xml.etree import ElementTree

import pypdfium2 as pdfium

from fast_reading.text import MARK, decode, strip_markdown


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
    text: str
    marks: list[Mark] = field(default_factory=list)
    bookmarks: list[Bookmark] = field(default_factory=list)


class ConvertError(Exception):
    """The document can't be read; the message is meant for the user."""


# --- PDF ---------------------------------------------------------------------

_pdfium_lock = threading.Lock()  # PDFium is not thread-safe


def _pdf(data: bytes) -> Source:
    with _pdfium_lock:
        try:
            document = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as error:
            if "password" in str(error).lower():
                raise ConvertError("this PDF is password-protected") from error
            raise ConvertError("this PDF is damaged") from error
        try:
            pages = [_pdf_page(page) for page in document]
            bookmarks = _pdf_bookmarks(document)
        finally:
            document.close()
    text = join_pages(pages)
    if not text.replace(MARK, "").strip():
        raise ConvertError("this PDF has no text; it is probably a scan and needs OCR first")
    return Source(text, [Mark("page") for _ in pages], bookmarks)


def _pdf_bookmarks(document: pdfium.PdfDocument) -> list[Bookmark]:
    bookmarks = []
    for item in document.get_toc():
        destination = item.get_dest()
        page = destination.get_index() if destination else None
        if page is not None:
            bookmarks.append(Bookmark(item.get_title(), item.level, page))
    return bookmarks


def _pdf_page(page: pdfium.PdfPage) -> str:
    text_page = page.get_textpage()
    try:
        return text_page.get_text_bounded().replace(MARK, "")
    finally:
        text_page.close()
        page.close()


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
    return re.sub(r"(?:[ \t]*\.){4,}", " ", text)  # dot leaders in tables of contents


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


# --- HTML and EPUB -----------------------------------------------------------

_BLOCKS = {
    "address", "article", "aside", "blockquote", "body", "dd", "div", "dl", "dt",
    "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr",
    "li", "main", "nav", "ol", "p", "pre", "section", "table", "tr", "ul",
}  # fmt: skip
_HIDDEN = {"script", "style", "title", "template"}


class _HtmlText(HTMLParser):
    """Text with marks at headings and at the elements whose ids are in `anchors`."""

    def __init__(self, anchors: dict[str, list[Mark]] | None = None) -> None:
        super().__init__()
        self.anchors = anchors or {}
        self.parts: list[str] = []
        self.marks: list[Mark] = []
        self.heading: Mark | None = None  # while inside one, to collect its title
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        self.hidden += tag in _HIDDEN
        self._space(tag)
        self._mark(attrs)
        if tag in ("h1", "h2", "h3"):
            self.heading = Mark("heading", "", int(tag[1]))
            self._add(self.heading)

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        self._space(tag)  # <title/> in XHTML hides nothing
        self._mark(attrs)

    def _mark(self, attrs: list) -> None:
        for name, value in attrs:
            if name in ("id", "name"):
                for mark in self.anchors.pop(value, []):
                    self._add(mark)

    def _add(self, mark: Mark) -> None:
        self.marks.append(mark)
        self.parts.append(MARK)

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        if tag in ("h1", "h2", "h3"):
            self.heading = None
        self._space(tag)

    def _space(self, tag: str) -> None:
        if tag in _BLOCKS:
            self.parts.append("\n\n")
        elif tag in ("br", "td", "th"):
            self.parts.append(" ")
            if self.heading:
                self.heading.title += " "

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            text = re.sub(r"\s+", " ", data)
            self.parts.append(text)
            if self.heading:
                self.heading.title += text


def _html(data: bytes, contents: dict[str, list[Mark]] | None = None) -> Source:
    """`contents` has the marks to place at elements by their id, or at the top for ""."""
    html = decode(data)
    anchors: dict[str, list[Mark]] = {"": []}
    ids = set(re.findall(r"""\b(?:id|name)\s*=\s*["']([^"']+)["']""", html))
    for name, marks in (contents or {}).items():
        anchors.setdefault(name if name in ids else "", []).extend(marks)
    top = anchors.pop("")
    parser = _HtmlText(anchors)
    parser.feed(html)
    parser.close()
    return Source(MARK * len(top) + "".join(parser.parts), top + parser.marks)


class _EpubNavigation(HTMLParser):
    """The entries of an EPUB 3 navigation page, as (link, mark) pairs."""

    def __init__(self) -> None:
        super().__init__()
        self.entries: list[tuple[str, Mark]] = []
        self.inside = False
        self.depth = 0
        self.link: Mark | None = None

    def handle_starttag(self, tag: str, attrs: list) -> None:
        values = dict(attrs)
        if tag == "nav":
            self.inside = "toc" in (values.get("epub:type") or "").split()
        elif self.inside and tag == "ol":
            self.depth += 1
        elif self.inside and tag == "a" and values.get("href"):
            self.link = Mark("contents", "", self.depth)
            self.entries.append((values["href"], self.link))

    def handle_endtag(self, tag: str) -> None:
        if tag == "nav":
            self.inside = False
        elif tag == "ol":
            self.depth = max(0, self.depth - 1)
        elif tag == "a":
            self.link = None

    def handle_data(self, data: str) -> None:
        if self.link:
            self.link.title += data


def _ncx(data: bytes) -> list[tuple[str, Mark]]:
    """The entries of an EPUB 2 contents file, as (link, mark) pairs."""
    entries = []

    def visit(parent: ElementTree.Element, level: int) -> None:
        for point in parent.iterfind("{*}navPoint"):
            title = point.findtext("{*}navLabel/{*}text") or ""
            entries.append((point.find("{*}content").attrib["src"], Mark("contents", title, level)))
            visit(point, level + 1)

    visit(ElementTree.fromstring(data).find("{*}navMap"), 0)
    return entries


def _epub_contents(book: zipfile.ZipFile, package: ElementTree.Element, folder: str) -> dict[str, dict[str, list[Mark]]]:
    """The book's own contents: file -> element id -> marks. Empty if it has none."""
    result: dict[str, dict[str, list[Mark]]] = {}
    items = package.findall(".//{*}manifest/{*}item")
    ncx = [i for i in items if i.attrib.get("media-type") == "application/x-dtbncx+xml"]
    navigation = [i for i in items if "nav" in i.attrib.get("properties", "").split()]
    for item in ncx + navigation:
        path = _join(folder, item.attrib["href"])
        try:
            if item in ncx:
                entries = _ncx(book.read(path))
            else:
                parser = _EpubNavigation()
                parser.feed(decode(book.read(path)))
                entries = parser.entries
        except (KeyError, AttributeError, ElementTree.ParseError):
            continue  # a broken contents file shouldn't stop the book from opening
        if entries:
            for link, mark in entries:
                file, name = urldefrag(link)
                target = _join(posixpath.dirname(path), file) if file else path
                result.setdefault(target, {}).setdefault(unquote(name), []).append(mark)
            break
    return result


def _join(folder: str, link: str) -> str:
    return posixpath.normpath(posixpath.join(folder, unquote(link)))


def _epub(data: bytes) -> Source:
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        container = ElementTree.fromstring(book.read("META-INF/container.xml"))
        package_path = container.find(".//{*}rootfile").attrib["full-path"]
        package = ElementTree.fromstring(book.read(package_path))
        folder = posixpath.dirname(package_path)
        files = {
            item.attrib["id"]: _join(folder, item.attrib["href"])
            for item in package.iterfind(".//{*}manifest/{*}item")
        }
        chapters = [
            files[ref.attrib["idref"]]
            for ref in package.iterfind(".//{*}spine/{*}itemref")
            if ref.attrib.get("linear") != "no" and ref.attrib["idref"] in files
        ]
        names = set(book.namelist())
        if "META-INF/encryption.xml" in names:  # may also list just the fonts
            encryption = ElementTree.fromstring(book.read("META-INF/encryption.xml"))
            encrypted = {
                unquote(e.attrib.get("URI", ""))
                for e in encryption.iter()
                if e.tag.endswith("}CipherReference")
            }
            if encrypted.intersection(chapters):
                raise ConvertError("this EPUB is copy-protected (DRM)")
        contents = _epub_contents(book, package, folder)
        parts = [_html(book.read(name), contents.pop(name, None)) for name in chapters if name in names]
        return Source("\n\n".join(p.text for p in parts), [mark for p in parts for mark in p.marks])


# --- DOCX --------------------------------------------------------------------

def _docx_levels(document: zipfile.ZipFile) -> dict[str, int]:
    """Heading level by style id. The ids are translated, but the names inside aren't."""
    if "word/styles.xml" not in document.namelist():
        return {}
    levels = {}
    for style in ElementTree.fromstring(document.read("word/styles.xml")).iterfind("{*}style"):
        name = style.find("{*}name")
        match = re.fullmatch(r"heading ([1-3])|title", _value(name).lower()) if name is not None else None
        if match:
            levels[_value(style, "styleId")] = int(match[1] or 0)
    return levels


def _value(element: ElementTree.Element, name: str = "val") -> str:
    """An attribute by its name without the XML namespace."""
    return next((v for k, v in element.attrib.items() if k.rpartition("}")[2] == name), "")


def _docx(data: bytes) -> Source:
    parts: list[str] = []
    marks: list[Mark] = []

    def visit(element: ElementTree.Element, heading: Mark | None) -> None:
        tag = element.tag.rpartition("}")[2]
        if tag == "Fallback":  # a second copy of a text box, for old versions of Word
            return
        text = ""
        if tag == "p":
            parts.append("\n\n")
            style = element.find("{*}pPr/{*}pStyle")
            level = levels.get(_value(style)) if style is not None else None
            heading = None
            if level is not None:
                heading = Mark("heading", "", level)
                marks.append(heading)
                parts.append(MARK)
        elif tag == "t":
            text = (element.text or "").replace(MARK, "")
        elif tag in ("tab", "br", "cr"):
            text = " "
        parts.append(text)
        if heading:
            heading.title += text
        for child in element:
            visit(child, heading)

    with zipfile.ZipFile(io.BytesIO(data)) as document:
        levels = _docx_levels(document)
        visit(ElementTree.fromstring(document.read("word/document.xml")), None)
    return Source("".join(parts), marks)


# -----------------------------------------------------------------------------

def _markdown(data: bytes) -> Source:
    lines = []
    marks = []
    fence = ""
    for line in decode(data).splitlines():
        if match := re.match(r"\s*(```|~~~)", line):
            fence = "" if fence == match[1] else fence or match[1]
        elif not fence and (match := re.match(r" {0,3}(#{1,6})\s+(.*?)\s*#*\s*$", line)):
            marks.append(Mark("heading", strip_markdown(match[2]), len(match[1])))
            line = f"{match[1]} {MARK}{match[2]}"
        lines.append(line)
    return Source(strip_markdown("\n".join(lines)), marks)


def _plain(data: bytes) -> Source:
    return Source(decode(data))


_CONVERTERS = {
    ".pdf": _pdf,
    ".epub": _epub,
    ".docx": _docx,
    ".html": _html,
    ".htm": _html,
    ".xhtml": _html,
    ".md": _markdown,
    ".markdown": _markdown,
    ".txt": _plain,
}
SUPPORTED = frozenset(_CONVERTERS)


def convert(data: bytes, name: str = "") -> Source:
    """Return the contents of a document; `name` is only used for its extension."""
    suffix = PurePath(name).suffix.lower()
    if data.startswith(b"%PDF-"):
        suffix = ".pdf"
    converter = _CONVERTERS.get(suffix, _plain)
    if converter is _plain and b"\0" in data and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        kinds = ", ".join(sorted(s[1:] for s in SUPPORTED))
        raise ConvertError(f"this file type is not supported (try {kinds})")
    try:
        return converter(data)
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, AttributeError) as error:
        raise ConvertError(f"this {suffix[1:].upper()} file is damaged") from error


def convert_file(path: Path) -> Source:
    return convert(path.read_bytes(), path.name)
