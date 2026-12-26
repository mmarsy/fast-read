"""Convert documents to plain text."""

import io
import posixpath
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path, PurePath
from urllib.parse import unquote, urldefrag
from xml.etree import ElementTree

from fast_reading import html_text, pdf_text
from fast_reading.notes import drop_notes
from fast_reading.source import ConvertError, Mark, Source
from fast_reading.text import MARK, decode, strip_markdown


def _html(data: bytes) -> Source:
    root = html_text.parse(decode(data))
    source = html_text.to_source(root, removed=html_text.find_notes({"": root}))
    source.text = drop_notes(source.text)
    return source


# --- EPUB --------------------------------------------------------------------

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
        pages = {name: html_text.parse(decode(book.read(name))) for name in chapters if name in names}
    notes = html_text.find_notes(pages)
    parts = [html_text.to_source(root, contents.get(name), notes) for name, root in pages.items()]
    text = "\n\n".join(part.text for part in parts)
    return Source(drop_notes(text), [mark for part in parts for mark in part.marks])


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
    return Source(drop_notes("".join(parts)), marks)


# -----------------------------------------------------------------------------

def _markdown(data: bytes) -> Source:
    lines = []
    marks = []
    fence = ""
    text = re.sub(r"^\[\^[^\]]+\]:.*(\n+(?: {2,}|\t).*)*", "", decode(data), flags=re.M)  # footnotes
    for line in re.sub(r"\[\^[^\]]+\]", "", text).splitlines():
        if match := re.match(r"\s*(```|~~~)", line):
            fence = "" if fence == match[1] else fence or match[1]
        elif not fence and (match := re.match(r" {0,3}(#{1,6})\s+(.*?)\s*#*\s*$", line)):
            marks.append(Mark("heading", strip_markdown(match[2]), len(match[1])))
            line = f"{match[1]} {MARK}{match[2]}"
        lines.append(line)
    return Source(strip_markdown("\n".join(lines)), marks)


def _plain(data: bytes) -> Source:
    return Source(drop_notes(decode(data)))


_CONVERTERS = {
    ".pdf": pdf_text.convert,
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
