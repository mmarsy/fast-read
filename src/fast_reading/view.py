"""Draw the player as a list of terminal lines."""

from fast_reading.player import Player
from fast_reading.text import Word, focus_index

RESET, DIM, BOLD, FOCUS = "\x1b[0m", "\x1b[2m", "\x1b[1m", "\x1b[1;31m"
HELP = "space play/pause   ↑↓ speed   ←→ sentence   , . word   r restart   q quit"
CONTEXT_WORDS = 200
MARGIN = 2


def clock(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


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


def render(player: Player, width: int, height: int) -> list[str]:
    """Exactly `height` lines, each at most `width - 1` columns wide."""
    width = max(1, width - 1)  # writing in the last column makes some terminals wrap
    inner = max(1, width - 2 * MARGIN)
    state = "done" if player.finished else "playing" if player.playing else "paused"
    total = len(player.words)
    status = (
        f"{state}   {player.wpm} wpm   {player.index + 1}/{total}"
        f"   {clock(player.remaining)} left"
    )
    word = word_line(player.words[player.index].text, width)
    if height < 10:
        return [word, "", f"{DIM}{status[:width]}{RESET}", *[""] * height][:height]

    column = width // 2
    rule = "─" * column + "{}" + "─" * (width - column - 1)
    done = inner if player.finished else inner * player.index // total
    footer = [
        f"  {'━' * done}{DIM}{'─' * (inner - done)}{RESET}",
        f"  {status[:inner]}",
        f"  {DIM}{HELP[:inner]}{RESET}",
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
