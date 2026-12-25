"""Convert documents to plain text, with blank lines between paragraphs."""

import io
import posixpath
import re
import threading
import zipfile
from collections import Counter
from collections.abc import Iterator
from html.parser import HTMLParser
from pathlib import Path, PurePath
from urllib.parse import unquote
from xml.etree import ElementTree

import pypdfium2 as pdfium

from fast_reading.text import decode, strip_markdown


class ConvertError(Exception):
    """The document can't be read; the message is meant for the user."""


# --- PDF ---------------------------------------------------------------------

_pdfium_lock = threading.Lock()  # PDFium is not thread-safe


def _pdf(data: bytes) -> str:
    with _pdfium_lock:
        try:
            document = pdfium.PdfDocument(data)
        except pdfium.PdfiumError as error:
            if "password" in str(error).lower():
                raise ConvertError("this PDF is password-protected") from error
            raise ConvertError("this PDF is damaged") from error
        try:
            pages = [_pdf_page(page) for page in document]
        finally:
            document.close()
    text = join_pages(pages)
    if not text.strip():
        raise ConvertError("this PDF has no text; it is probably a scan and needs OCR first")
    return text


def _pdf_page(page: pdfium.PdfPage) -> str:
    text_page = page.get_textpage()
    try:
        return text_page.get_text_bounded()
    finally:
        text_page.close()
        page.close()


def join_pages(pages: list[str]) -> str:
    """Rebuild running text from the visual lines of a paged document."""
    split = [[s for line in page.splitlines() if (s := line.strip())] for page in pages]
    lines = [line for page in _without_headers(split) for line in page]
    if not lines:
        return ""

    # PDFs don't mark paragraphs. A line that stops well short of the margin ends one,
    # if the sentence ended too or if it is short enough to be a heading.
    full = sorted(map(len, lines))[len(lines) * 3 // 4]
    result = []
    for line, following in zip(lines, [*lines[1:], ""]):
        result.append(line)
        sentence_ended = re.search(r"[.!?…:][\"'”’»)\]]*$", line)
        heading = len(line) < 0.6 * full and not following[:1].islower() and line[-1] not in ",;-\x02\ufffe"
        result.append("\n\n" if (sentence_ended and len(line) < 0.85 * full) or heading else "\n")
    text = "".join(result)

    text = re.sub(r"[\x02\ufffe\u00ad]\s*", "", text)  # PDFium's mark for a line-break hyphen
    text = re.sub(r"(?<=[^\W\d_])[-‐]\n(?=([^\W\d_]))",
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
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        self.hidden += tag in _HIDDEN
        self._space(tag)

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        self._space(tag)  # <title/> in XHTML hides nothing

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        self._space(tag)

    def _space(self, tag: str) -> None:
        if tag in _BLOCKS:
            self.parts.append("\n\n")
        elif tag in ("br", "td", "th"):
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def _html(data: bytes) -> str:
    parser = _HtmlText()
    parser.feed(decode(data))
    parser.close()
    return "".join(parser.parts)


def _epub(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as book:
        container = ElementTree.fromstring(book.read("META-INF/container.xml"))
        package_path = container.find(".//{*}rootfile").attrib["full-path"]
        package = ElementTree.fromstring(book.read(package_path))
        files = {
            item.attrib["id"]: posixpath.normpath(
                posixpath.join(posixpath.dirname(package_path), unquote(item.attrib["href"]))
            )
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
        return "\n\n".join(_html(book.read(name)) for name in chapters if name in names)


# --- DOCX --------------------------------------------------------------------

def _docx_parts(element: ElementTree.Element) -> Iterator[str]:
    tag = element.tag.rpartition("}")[2]
    if tag == "Fallback":  # a second copy of a text box, for old versions of Word
        return
    if tag == "p":
        yield "\n\n"
    elif tag == "t":
        yield element.text or ""
    elif tag in ("tab", "br", "cr"):
        yield " "
    for child in element:
        yield from _docx_parts(child)


def _docx(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as document:
        return "".join(_docx_parts(ElementTree.fromstring(document.read("word/document.xml"))))


# -----------------------------------------------------------------------------

def _markdown(data: bytes) -> str:
    return strip_markdown(decode(data))


_CONVERTERS = {
    ".pdf": _pdf,
    ".epub": _epub,
    ".docx": _docx,
    ".html": _html,
    ".htm": _html,
    ".xhtml": _html,
    ".md": _markdown,
    ".markdown": _markdown,
    ".txt": decode,
}
SUPPORTED = frozenset(_CONVERTERS)


def convert(data: bytes, name: str = "") -> str:
    """Return the text of a document; `name` is only used for its extension."""
    suffix = PurePath(name).suffix.lower()
    if data.startswith(b"%PDF-"):
        suffix = ".pdf"
    converter = _CONVERTERS.get(suffix, decode)
    if converter is decode and b"\0" in data and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        kinds = ", ".join(sorted(s[1:] for s in SUPPORTED))
        raise ConvertError(f"this file type is not supported (try {kinds})")
    try:
        return converter(data)
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, AttributeError) as error:
        raise ConvertError(f"this {suffix[1:].upper()} file is damaged") from error


def convert_file(path: Path) -> str:
    return convert(path.read_bytes(), path.name)
