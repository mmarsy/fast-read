"""Text, headings and footnotes of HTML, for web pages and the chapters of EPUB books."""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator
from html.parser import HTMLParser
from urllib.parse import unquote, urldefrag

from fast_reading.notes import SYMBOLS, drop_markers
from fast_reading.source import Mark, Source
from fast_reading.text import MARK

_BLOCKS = {
    "address", "article", "aside", "blockquote", "body", "dd", "div", "dl", "dt",
    "figcaption", "figure", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr",
    "li", "main", "nav", "ol", "p", "pre", "section", "table", "tr", "ul",
}  # fmt: skip
_HIDDEN = {"script", "style", "title", "template"}
_VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
    "track", "wbr",
}  # fmt: skip
# Elements whose end tag may be left out: what they end at, and what they can't end across.
_IMPLIED_ENDS = {
    "li": ({"li"}, {"ul", "ol"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr"}, {"table"}),
    "td": ({"td", "th"}, {"tr", "table"}),
    "th": ({"td", "th"}, {"tr", "table"}),
}
_P_LIMITS = _BLOCKS - {"p"} | {"td", "th"}

_NOTE_NAMES = {  # classes, ids, epub:types and roles
    "footnote", "footnotes", "endnote", "endnotes", "rearnote", "rearnotes",
    "doc-footnote", "doc-footnotes", "doc-endnote", "doc-endnotes",
}  # fmt: skip
_REFERENCE_NAMES = {
    "noteref", "fnanchor", "fnref", "footnote-ref", "footnote-reference", "footnoteref", "doc-noteref",
}  # fmt: skip
_MARKER = re.compile(rf"([\[(]?)\s*(\d{{1,4}}|[{SYMBOLS}]{{1,3}}|[a-z]|[ivxlc]{{1,6}})\s*[\])]?\.?", re.I)
_NOTE_START = re.compile(rf"\[(?:\d{{1,4}}|[{SYMBOLS}]{{1,3}})\]|[{SYMBOLS}]{{1,3}}")
_NOTES_HEADING = re.compile(r"(foot|end)?notes:?|przypisy:?", re.I)
_MAX_NOTE = 12_000  # letters; a link to anything longer is not to a footnote
_REMOVED = "\ufdd1"  # stands where a reference was taken out


class Node:
    __slots__ = ("tag", "attributes", "children", "parent")

    def __init__(self, tag: str, attributes: dict[str, str], parent: Node | None) -> None:
        self.tag = tag
        self.attributes = attributes
        self.children: list[Node | str] = []
        self.parent = parent

    def names(self) -> set[str]:
        values = (self.attributes.get(key) or "" for key in ("class", "epub:type", "role"))
        return set(" ".join(values).lower().split())

    def ids(self) -> list[str]:
        return [v for key in ("id", "name") if (v := self.attributes.get(key))]

    def ancestors(self) -> Iterator[Node]:
        node = self.parent
        while node:
            yield node
            node = node.parent

    def walk(self) -> Iterator[Node | str]:
        """This node and everything inside it, in reading order."""
        waiting: list[Node | str] = [self]
        while waiting:
            node = waiting.pop()
            yield node
            if isinstance(node, Node):
                waiting += reversed(node.children)

    def text(self) -> str:
        return "".join(n for n in self.walk() if isinstance(n, str)).strip()


class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.root = self.node = Node("", {}, None)

    def _close(self, tags: set[str], limits: set[str]) -> None:
        node = self.node
        while node.parent and node.tag not in limits:
            if node.tag in tags:
                self.node = node.parent
                return
            node = node.parent

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in _BLOCKS:
            self._close({"p"}, _P_LIMITS)
        if tag in _IMPLIED_ENDS:
            self._close(*_IMPLIED_ENDS[tag])
        self.handle_startendtag(tag, attrs)
        if tag not in _VOID:
            self.node = self.node.children[-1]

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        self.node.children.append(Node(tag, dict(attrs), self.node))

    def handle_endtag(self, tag: str) -> None:
        node = self.node
        while node.parent:
            if node.tag == tag:
                self.node = node.parent
                return
            node = node.parent

    def handle_data(self, data: str) -> None:
        self.node.children.append(data)


def parse(html: str) -> Node:
    builder = _Builder()
    builder.feed(html)
    builder.close()
    return builder.root


# --- Footnotes ---------------------------------------------------------------

def find_notes(pages: dict[str, Node]) -> set[Node]:
    """The elements to leave out: notes, and the references to them in the text.

    `pages` are the documents that may link to each other, by path, in reading order.
    """
    removed: set[Node] = set()
    targets: dict[tuple[str, str], Node] = {}
    links: list[tuple[str, Node]] = []
    for path, root in pages.items():
        for node in root.walk():
            if isinstance(node, str):
                continue
            for name in node.ids():
                targets.setdefault((path, name), node)
            if node.tag == "a" and "#" in (node.attributes.get("href") or ""):
                links.append((path, node))
            if node.names() & _NOTE_NAMES or _NOTE_NAMES.intersection(node.ids()):
                removed.add(node)
            elif node.tag == "sup" and _is_loose_reference(node):
                removed.add(node)

    notes: set[Node] = set()  # elements linked to by references
    for path, link in links:
        reference = _reference(link)
        # A note usually links back to its reference with a marker of the same kind.
        if not reference or any(node in notes or node in removed for node in (link, *link.ancestors())):
            continue
        file, name = urldefrag(link.attributes["href"])
        file = posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(file))) if file else path
        target = targets.get((file, unquote(name)))
        note = _note(target) if target else []
        if target and not note:
            continue  # it links to something else, such as a chapter
        removed.add(reference)
        notes.update(note)
    removed |= notes
    return removed | _headings_of(notes | removed)


def _reference(link: Node) -> Node | None:
    """The element to remove if a link looks like a reference to a note."""
    text = link.text()
    marker = _MARKER.fullmatch(text)
    if link.names() & _REFERENCE_NAMES:
        reference = link
    elif not marker:
        return None
    else:
        raised = any(isinstance(n, Node) and n.tag == "sup" for n in (*link.walk(), *link.ancestors()))
        if not raised and not marker[1]:
            return None
        reference = link
    parent = link.parent
    if parent and parent.tag == "sup" and _MARKER.fullmatch(parent.text()):
        return parent
    return reference


def _is_loose_reference(sup: Node) -> bool:
    """A raised number without a link, after a word or punctuation; not "10<sup>6</sup>"."""
    if not re.fullmatch(rf"\d{{1,3}}|[{SYMBOLS}]{{1,3}}", sup.text()) or not sup.parent:
        return False
    if any(isinstance(n, Node) and n.tag == "a" for n in (*sup.walk(), *sup.ancestors())):
        return False
    siblings = sup.parent.children
    before = siblings[siblings.index(sup) - 1] if siblings[0] is not sup else ""
    before = before if isinstance(before, str) else before.text()
    return bool(re.search(r"([^\W\d_]{3}|[.,;:!?”\"’»])$", before))


def _note(target: Node) -> list[Node]:
    """The elements that make up the note a reference links to."""
    node: Node | None = target
    while node and node.tag not in _BLOCKS and node.tag not in ("td", "th"):
        node = node.parent
    if node and node.tag in ("td", "th"):
        node = next((n for n in node.ancestors() if n.tag == "tr"), node)
    if not node or node.tag in ("body", "main", "article", "h1", "h2", "h3") or not node.parent:
        return []
    if len(node.text()) > _MAX_NOTE:
        return []
    result = [node]
    if node.tag == "dt":
        siblings = [n for n in node.parent.children if isinstance(n, Node)]
        result += siblings[siblings.index(node) + 1 :][:1]
    return result


def _headings_of(removed: set[Node]) -> set[Node]:
    """Headings such as "Footnotes" right before notes."""
    result = set()
    for parent in {node.parent for node in removed if node.parent}:
        siblings = [n for n in parent.children if isinstance(n, Node)]
        for node, following in zip(siblings, siblings[1:]):
            if following in removed and node.tag in _BLOCKS and _NOTES_HEADING.fullmatch(node.text()):
                result.add(node)
    return result


# --- Text --------------------------------------------------------------------

def to_source(root: Node, contents: dict[str, list[Mark]] | None = None, removed: set[Node] = frozenset()) -> Source:
    """Text with marks at headings and at the entries of the book's `contents`.

    `contents` has the marks to place by the id of an element, or "" for the top.
    """
    ids = {name for node in root.walk() if isinstance(node, Node) for name in node.ids()}
    anchors: dict[str, list[Mark]] = {}
    marks: list[Mark] = []
    for name, entries in (contents or {}).items():
        if name in ids:
            anchors[name] = list(entries)
        else:
            marks += entries
    parts = [MARK * len(marks)]
    markers: set[str] = set()  # of notes without a link, to remove from the text
    heading: tuple[Node, Mark] | None = None

    waiting: list[tuple[Node | str, bool]] = [(root, True)]
    while waiting:
        node, begins = waiting.pop()
        if isinstance(node, str):
            text = re.sub(r"\s+", " ", node).replace(MARK, "").replace(_REMOVED, "")
            parts.append(text)
            if heading:
                heading[1].title += text
            continue
        if node in removed:
            if begins:
                parts.append(_REMOVED)
                if node.tag in _BLOCKS and (marker := _NOTE_START.match(node.text())):
                    markers.add(marker[0])
            continue
        if node.tag in _HIDDEN:
            continue
        if node.tag in _BLOCKS:
            parts.append("\n\n")
        elif node.tag in ("br", "td", "th"):
            parts.append(" ")
            if heading:
                heading[1].title += " "
        if not begins:
            if heading and heading[0] is node:
                heading = None
            continue
        for name in node.ids():
            for mark in anchors.pop(name, []):
                marks.append(mark)
                parts.append(MARK)
        if node.tag in ("h1", "h2", "h3"):
            heading = node, Mark("heading", "", int(node.tag[1]))
            marks.append(heading[1])
            parts.append(MARK)
        if node.tag not in _VOID:
            waiting.append((node, False))
            waiting += [(child, True) for child in reversed(node.children)]

    text = re.sub(rf"\s*{_REMOVED}+(?=[.,;:!?)\]”’»])", "", "".join(parts)).replace(_REMOVED, "")
    if removed and not text.replace(MARK, "").strip():
        return Source("")  # a page of notes; don't list it as an empty chapter
    return Source(drop_markers(text, markers), marks)
