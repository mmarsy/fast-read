"""Turn raw text into a sequence of timed words."""

import codecs
import locale
import re
import unicodedata
from dataclasses import dataclass

MAX_WORD = 24  # longer tokens (URLs, mostly) are shown in pieces
LONG_WORD = 8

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
    paragraph: int
    starts_sentence: bool


def decode(data: bytes) -> str:
    """Decode bytes as UTF-8/UTF-16 (by BOM), else the system's legacy encoding."""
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


def _tokens(paragraph: str) -> list[str]:
    # "one—two" is two words to a reader.
    paragraph = re.sub(r"(\w)—(\w)", r"\1— \2", paragraph)
    result: list[str] = []
    for raw in paragraph.split():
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
    return result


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


def _weight(token: str, ends_sentence: bool, ends_paragraph: bool) -> float:
    weight = 1.0 + 0.05 * max(0, len(token) - LONG_WORD)
    if ends_paragraph:
        return weight + 1.5
    if ends_sentence:
        return weight + 1.0
    if token.rstrip(_CLOSERS).endswith((",", ";", ":", "—", "–", "-")):
        return weight + 0.5
    return weight


def parse(text: str) -> list[Word]:
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n"))
    words: list[Word] = []
    number = 0
    for paragraph in re.split(r"\n\s*\n", text):
        tokens = _tokens(paragraph)
        starts = True
        for token, following in zip(tokens, [*tokens[1:], None]):
            ends = _ends_sentence(token, following)
            weight = _weight(token, ends, following is None)
            words.append(Word(token, weight, number, starts))
            starts = ends
        number += bool(tokens)
    return words


def focus_index(token: str) -> int:
    """Index of the letter the eye should rest on, slightly left of centre."""
    letters = [i for i, c in enumerate(token) if c.isalnum()]
    if not letters:
        return 0
    first, length = letters[0], letters[-1] - letters[0] + 1
    return first + min((length + 2) // 4, 4)
