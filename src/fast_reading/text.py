"""Turn raw text into a sequence of timed words."""

import codecs
import locale
import re
import unicodedata
from dataclasses import dataclass

# Stands in the text where a page or chapter begins. Unicode reserves this code point
# for such internal use; `parse_marked` reports where the marks were.
MARK = "\ufdd0"

MAX_WORD = 24  # longer tokens (URLs, mostly) are shown in pieces
LONG_WORD = 8
SENTENCE_PAUSE, PARAGRAPH_PAUSE = 2.0, 3.0  # in words, so shorter when reading faster

# Dots after these don't end a sentence.
ABBREVIATIONS = {
    "mr", "mrs", "ms", "dr", "prof", "st", "vs", "e.g", "i.e", "cf", "fig", "no",
    "np", "tzn", "tzw", "m.in", "ul", "św", "ok", "nr", "mgr", "inż",
}  # fmt: skip

_CLOSERS = "\"'”’»)]*_"
_OPENERS = "\"'“„‘«([*_"


@dataclass(frozen=True)
class Word:
    text: str
    weight: float  # display time relative to a plain short word
    pause: float  # extra time afterwards, in words
    paragraph: int
    starts_sentence: bool


def decode(data: bytes) -> str:
    """Decode bytes as UTF-8/UTF-16 (by BOM), else the system's legacy encoding."""
    return _decode(data).replace(MARK, "")


def _decode(data: bytes) -> str:
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode(locale.getencoding() if hasattr(locale, "getencoding")
                           else locale.getpreferredencoding(False), errors="replace")


def strip_markdown(text: str) -> str:
    """Remove the Markdown syntax that is distracting when read word by word."""
    text = re.sub(r"^\s*(```|~~~).*$", "", text, flags=re.M)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    # A heading is its own paragraph even without blank lines around it.
    text = re.sub(r"^ {0,3}#{1,6}\s+(.*?)\s*#*\s*$", r"\n\1\n", text, flags=re.M)
    text = re.sub(r"^\s*(?:>\s?)+", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*+]\s+", "\n", text, flags=re.M)
    text = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", text)
    text = re.sub(r"(?<![\w*])([*_])(?=\S)([^*_\n]+?)(?<=\S)\1(?![\w*])", r"\2", text)
    return re.sub(r"`([^`\n]+)`", r"\1", text)


def _tokens(paragraph: str) -> tuple[list[str], list[int]]:
    """The words of a paragraph, and which of them each mark comes before."""
    # "one—two" is two words to a reader.
    paragraph = re.sub(r"(\w)—(\w)", r"\1— \2", paragraph)
    result: list[str] = []
    marks: list[int] = []
    for raw in paragraph.split():
        marks += [len(result)] * raw.count(MARK)
        # Also drops escape sequences, which must never reach the terminal.
        token = "".join(c for c in raw if c.isprintable())
        if not token:
            continue
        if not any(c.isalnum() for c in token):
            if len(token) > 3:  # horizontal rules, table borders
                continue
            if result and len(result[-1]) + len(token) < MAX_WORD:
                result[-1] += " " + token  # keep a lone dash with its word
                continue
        result += [token[i : i + MAX_WORD] for i in range(0, len(token), MAX_WORD)]
    return result, marks


def _ends_sentence(token: str, following: str | None) -> bool:
    core = token.rstrip(_CLOSERS)
    if not core.endswith((".", "!", "?", "…")):
        return False
    if following is None:
        return True
    if following.lstrip(_OPENERS)[:1].islower():
        return False
    stem = core.rstrip(".").lstrip(_OPENERS)
    is_initial = len(stem) == 1 and stem.isupper() and stem != "I"
    return not (core.endswith(".") and (is_initial or stem.lower() in ABBREVIATIONS))


def _weight(token: str) -> float:
    weight = 1.0 + 0.05 * max(0, len(token) - LONG_WORD)
    if token.rstrip(_CLOSERS).endswith((",", ";", ":", "—", "–", "-")):
        return weight + 0.5
    return weight


def parse(text: str) -> list[Word]:
    return parse_marked(text)[0]


def parse_marked(text: str) -> tuple[list[Word], list[int]]:
    """The words, and for each MARK in the text the index of the word it comes before."""
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n"))
    words: list[Word] = []
    marks: list[int] = []
    number = 0
    for paragraph in re.split(r"\n\s*\n", text):
        tokens, positions = _tokens(paragraph)
        marks += [len(words) + position for position in positions]
        starts = True
        for token, following in zip(tokens, [*tokens[1:], None]):
            ends = _ends_sentence(token, following)
            pause = PARAGRAPH_PAUSE if following is None else SENTENCE_PAUSE if ends else 0.0
            words.append(Word(token, _weight(token), pause, number, starts))
            starts = ends
        number += bool(tokens)
    return words, marks


def focus_index(token: str) -> int:
    """Index of the letter the eye should rest on, slightly left of centre."""
    letters = [i for i, c in enumerate(token) if c.isalnum()]
    if not letters:
        return 0
    first, length = letters[0], letters[-1] - letters[0] + 1
    return first + min((length + 2) // 4, 4)
