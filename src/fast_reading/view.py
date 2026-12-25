"""Draw the reader as a list of terminal lines."""

from __future__ import annotations

from typing import TYPE_CHECKING

from fast_reading.player import Player
from fast_reading.text import Word, focus_index

if TYPE_CHECKING:
    from fast_reading.playback import Reader

RESET, DIM, BOLD, FOCUS, INVERSE = "\x1b[0m", "\x1b[2m", "\x1b[1m", "\x1b[1;31m", "\x1b[7m"
KEYS = (
    ("n  p", "chapter"),
    ("PgDn PgUp", "page"),
    ("←  →", "sentence"),
    (",  .", "word"),
    ("g", "go to page, %"),
    ("b", "jump back"),
    ("c", "contents"),
    ("↑  ↓", "speed"),
)
HELP = "space play/pause   r restart   q quit"
HELP_ALONE = (  # when there is no room for the sidebar
    "space play   ↑↓ speed   c contents   n p chapter   PgDn PgUp page   g go to   b back   q quit"
)
HELP_CONTENTS = "↑↓ choose   enter open   esc close"
CONTEXT_WORDS = 200
MARGIN = 2
SIDEBAR_MIN_WIDTH, SIDEBAR_MIN_HEIGHT = 72, 14  # of the window


def clock(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


def fit(text: str, width: int) -> str:
    return text if len(text) <= width else text[: max(0, width - 1)] + "…"[:width]


def word_line(token: str, width: int) -> str:
    """The word, positioned so its focus letter is always in the same column."""
    column, focus = width // 2, focus_index(token)
    left = token[:focus][-column:] if column else ""
    right = token[focus + 1 :][: max(0, width - column - 1)]
    pad = " " * (column - len(left))
    return f"{pad}{BOLD}{left}{RESET}{FOCUS}{token[focus]}{RESET}{BOLD}{right}{RESET}"


def context_lines(words: list[Word], index: int, width: int, height: int) -> list[str]:
    """The paragraph around the current word, for finding your place when paused."""
    if height <= 0:
        return []
    first = last = index
    paragraph = words[index].paragraph
    while first > max(0, index - CONTEXT_WORDS) and words[first - 1].paragraph == paragraph:
        first -= 1
    end = min(len(words) - 1, index + CONTEXT_WORDS)
    while last < end and words[last + 1].paragraph == paragraph:
        last += 1

    lines, used, current = [""], 0, 0
    for i in range(first, last + 1):
        token = words[i].text[:width]
        if used and used + 1 + len(token) > width:
            lines.append("")
            used = 0
        if used:
            lines[-1] += " "
            used += 1
        used += len(token)
        if i == index:
            current = len(lines) - 1
            lines[-1] += f"{RESET}{FOCUS}{token}{RESET}{DIM}"
        else:
            lines[-1] += token
    top = max(0, min(current - height // 2, len(lines) - height))
    return [f"{' ' * MARGIN}{DIM}{line}{RESET}" for line in lines[top : top + height]]


def chapter_lines(reader: Reader, width: int, height: int) -> list[str]:
    """The part of the contents around the current or selected chapter, `width` wide."""
    chapters, current = reader.player.document.chapters, reader.player.chapter
    choosing = reader.mode == "contents"
    if not chapters:
        return [f"{DIM}{fit('  No chapters found', width):{width}}{RESET}"][:height]
    middle = reader.selected if choosing else current
    top = max(0, min(middle - height // 2, len(chapters) - height))
    lines = []
    for i, chapter in enumerate(chapters[top : top + height], top):
        indent = "  " * min(chapter.level, 3)
        text = f"{fit(indent + chapter.title, width - 2):{max(0, width - 2)}}"
        if choosing and i == reader.selected:
            lines.append(f"{INVERSE}› {text}{RESET}")
        elif i == current:
            lines.append(f"{FOCUS}› {RESET}{BOLD}{text}{RESET}")
        else:
            lines.append(f"{DIM}  {text}{RESET}")
    return lines


def place(player: Player) -> list[str]:
    lines = []
    if chapters := player.document.chapters:
        left = clock(player.chapter_remaining)
        lines.append(f"Chapter {player.chapter + 1} of {len(chapters)}, {left} left")
    lines.append(f"Page {player.page + 1} of {len(player.document.pages)}")
    return lines


def sidebar(reader: Reader, width: int, height: int) -> list[str]:
    """Exactly `height` lines, each exactly `width` columns wide."""
    blank = " " * width
    below = [blank, *(f"{fit('  ' + line, width):{width}}" for line in place(reader.player))]
    if height >= 22:
        below.append(blank)
        below += [f"{DIM}{fit(f'  {keys:<10} {action}', width):{width}}{RESET}" for keys, action in KEYS]
    header = [f"{BOLD}{fit('  Contents', width):{width}}{RESET}"]
    space = height - len(header) - len(below)
    chapters = chapter_lines(reader, width, space)
    return header + chapters + [blank] * (space - len(chapters)) + below


def render(reader: Reader, width: int, height: int) -> list[str]:
    """Exactly `height` lines, each at most `width - 1` columns wide."""
    width = max(1, width - 1)  # writing in the last column makes some terminals wrap
    if width + 1 >= SIDEBAR_MIN_WIDTH and height >= SIDEBAR_MIN_HEIGHT:
        side = max(28, min(width // 3, 44))
        left = sidebar(reader, side, height)
        right = _reading(reader, width - side - 1, height, alone=False)
        return [f"{a}{DIM}│{RESET}{b}" for a, b in zip(left, right)]
    if reader.mode == "contents":
        lines = chapter_lines(reader, width, max(1, height - 2))
        lines += [""] * (height - 1 - len(lines))
        return [*lines, f"{DIM}{fit('  ' + HELP_CONTENTS, width)}{RESET}"][:height]
    return _reading(reader, width, height, alone=True)


def _reading(reader: Reader, width: int, height: int, alone: bool) -> list[str]:
    player = reader.player
    inner = max(1, width - 2 * MARGIN)
    total = len(player.words)
    if reader.mode == "go to":
        pages = len(player.document.pages)
        status, keys = f"Go to page 1-{pages}, or e.g. 40%: {reader.typed}_", "enter go   esc cancel"
    else:
        state = "done" if player.finished else "playing" if player.playing else "paused"
        status = (
            f"{state}   {player.wpm} wpm   {player.index + 1}/{total}"
            f"   {clock(player.remaining)} left"
        )
        if alone:
            status += f"   page {player.page + 1}/{len(player.document.pages)}"
        status = reader.message or status
        keys = HELP_CONTENTS if reader.mode == "contents" else HELP_ALONE if alone else HELP
    word = word_line(player.words[player.index].text, width)
    if height < 10:
        return [word, "", f"{DIM}{fit(status, width)}{RESET}", *[""] * height][:height]

    column = width // 2
    rule = "─" * column + "{}" + "─" * (width - column - 1)
    done = inner if player.finished else inner * player.index // total
    footer = [
        f"  {'━' * done}{DIM}{'─' * (inner - done)}{RESET}",
        f"  {fit(status, inner)}",
        f"  {DIM}{fit(keys, inner)}{RESET}",
    ]
    top = max(0, height // 2 - 4)
    lines = [""] * top + [
        f"{DIM}{rule.format('┬')}{RESET}",
        word,
        f"{DIM}{rule.format('┴')}{RESET}",
        "",
    ]
    space = height - len(lines) - len(footer) - 1
    if not player.playing:
        lines += context_lines(player.words, player.index, inner, space)
    lines += [""] * (height - len(lines) - len(footer))
    return lines + footer
