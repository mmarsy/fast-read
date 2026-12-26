"""Remove footnotes that can only be recognised from the text itself.

A paragraph is taken for a note if it starts with a marker, such as "[1]" or "*", that
is also attached to a word before it. Formats that link or label their notes are handled
where they are converted.
"""

import re

from fast_reading.text import MARK

SYMBOLS = "*∗†‡§¶"
SUPERSCRIPTS = "¹²³⁰⁴⁵⁶⁷⁸⁹"

_MARKER = rf"\[(?:\d{{1,3}}|[{SYMBOLS}]{{1,3}})\]"
_NOTE = re.compile(
    rf"[ \t]*(?:\[Footnote (?P<named>\w{{1,3}}|[{SYMBOLS}]{{1,3}}):"
    rf"|(?P<bracketed>{_MARKER})\s*\S"
    rf"|(?P<symbol>[{SYMBOLS}]{{1,3}})(?=[^\W\d_]|[\"“„'‘(])"
    rf"|(?P<superscript>[{SUPERSCRIPTS}]+)\s*[^\W\d_])",
    re.MULTILINE,
)
_REFERENCE = re.compile(
    rf"(?<=[^\s\[(])[ ]?(?P<bracketed>{_MARKER})"
    rf"|(?<=[^\W\d_]|[.,;:!?”\"’»)])(?P<symbol>[{SYMBOLS}]{{1,3}})(?![^\W_])"
    rf"|(?<=[^\W\d_]|[.,;:!?”\"’»)])(?P<superscript>[{SUPERSCRIPTS}]+)"
)
_NEARBY = 3  # paragraphs between a symbol, which is used again and again, and its note


def drop_notes(text: str) -> str:
    parts = re.split(r"(\n\s*\n)", text)  # paragraphs, and the space between them
    waiting: dict[str, list[tuple[int, re.Match]]] = {}  # references by marker
    found: dict[int, list[re.Match]] = {}  # references to remove, by paragraph
    unclosed = 0  # brackets of a "[Footnote 1: ...]" that spans paragraphs
    for i in range(0, len(parts), 2):
        paragraph = parts[i].lstrip(MARK + " \t\n")
        marks = MARK * parts[i].count(MARK)
        if unclosed > 0:
            unclosed += paragraph.count("[") - paragraph.count("]")
            parts[i] = marks
            continue
        note = _NOTE.match(paragraph)
        if note and _claim(note, i, waiting, found):
            for other in _NOTE.finditer(paragraph, note.end()):  # more notes, one per line
                if paragraph[other.start() - 1] == "\n":
                    _claim(other, i, waiting, found)
            if note["named"]:
                unclosed = paragraph.count("[") - paragraph.count("]")
            parts[i] = marks
            continue
        for reference in _REFERENCE.finditer(parts[i]):
            waiting.setdefault(_marker(reference), []).append((i, reference))
    for i, references in found.items():
        for reference in sorted(references, key=lambda r: r.start(), reverse=True):
            parts[i] = parts[i][: reference.start()] + parts[i][reference.end() :]
    return drop_superscripts("".join(parts))


def _marker(match: re.Match) -> str:
    groups = match.groupdict()
    return f"[{groups['named']}]" if groups.get("named") else match[match.lastgroup]


def _claim(note: re.Match, at: int, waiting: dict, found: dict) -> bool:
    """Find the references to a note, and list them for removal."""
    marker = _marker(note)
    references = waiting.get(marker, [])
    if any(c in SYMBOLS for c in marker):
        references = [r for r in references if at - r[0] <= 2 * _NEARBY][:1]
    if not references:
        return False
    waiting[marker] = [r for r in waiting[marker] if r not in references]
    for i, reference in references:
        found.setdefault(i, []).append(reference)
    return True


def drop_superscripts(text: str) -> str:
    """Remove note numbers such as "word¹", but not "m²" or "10⁶"."""
    text = re.sub(rf"(?<=[^\W\d_{SUPERSCRIPTS}]{{3}})[{SUPERSCRIPTS}]+", "", text)
    return re.sub(rf"(?<=[.,;:!?”\"’»])[{SUPERSCRIPTS}]+", "", text)


def drop_markers(text: str, markers: set[str]) -> str:
    """Remove the markers of notes that have been taken out already."""
    for marker in markers:
        text = re.sub(rf"(?<=\S)[ ]?{re.escape(marker)}(?![^\W_])", "", text)
    return text
