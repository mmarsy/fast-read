"""Playback state: where we are, how fast we go, and what each key does."""

from bisect import bisect_right
from itertools import accumulate

from fast_reading.document import Document

NEAR = 5  # words into a chapter or page where "previous" means the one before it

# After play or a jump, reading starts at this share of the speed and gets up to full speed.
RAMP_START, RAMP_SECONDS = 0.5, 3.0

MIN_WPM, MAX_WPM, WPM_STEP, DEFAULT_WPM = 50, 1500, 25, 300


def change_wpm(wpm: int, steps: int) -> int:
    return max(MIN_WPM, min(wpm + steps * WPM_STEP, MAX_WPM))


class Player:
    def __init__(self, document: Document, wpm: int, index: int = 0) -> None:
        words = document.words
        if not words:
            raise ValueError("nothing to read")
        self.document = document
        self.words = words
        self.wpm = wpm
        self.index = max(0, min(index, len(words) - 1))
        self.playing = False
        self.finished = False
        self.words_read = 0
        self.seconds_read = 0.0
        self._chapter_starts = [chapter.start for chapter in document.chapters]
        self._before_jump: int | None = None  # where `b` returns to
        self._landed: int | None = None  # where the last jump ended
        self._ramp = 0.0  # seconds read since playing started or the last jump
        # Time per word, in words at the chosen speed. Longer times for long words are
        # balanced by shorter ones for the rest; pauses between sentences come on top.
        scale = len(words) / sum(word.weight for word in words)
        self._times = [word.weight * scale + word.pause for word in words]
        self._elapsed = [0.0, *accumulate(self._times)]  # before each word

    def _seconds(self, words: float) -> float:
        return words * 60 / self.wpm

    @property
    def delay(self) -> float:
        """Seconds the current word stays on screen."""
        speed = RAMP_START + (1 - RAMP_START) * min(1.0, self._ramp / RAMP_SECONDS)
        return self._seconds(self._times[self.index]) / speed

    @property
    def remaining(self) -> float:
        """Seconds until the end of the text."""
        if self.finished:
            return 0.0
        return self._seconds(self._elapsed[-1] - self._elapsed[self.index])

    @property
    def chapter(self) -> int:
        """Number of the current chapter, from 0; -1 if there are none."""
        return bisect_right(self._chapter_starts, self.index) - 1

    @property
    def chapter_remaining(self) -> float:
        """Seconds until the next chapter in the contents, or the end of the text."""
        if self.finished:
            return 0.0
        following = self._next(self._chapter_starts)
        end = len(self.words) if following is None else following
        return self._seconds(self._elapsed[end] - self._elapsed[self.index])

    @property
    def page(self) -> int:
        """Number of the current page, from 0."""
        return max(0, bisect_right(self.document.pages, self.index) - 1)

    def advance(self) -> None:
        """The current word has been shown for its full time."""
        delay = self.delay
        self.words_read += 1
        self.seconds_read += delay
        self._ramp += delay
        if self.index == len(self.words) - 1:
            self.playing, self.finished = False, True
        else:
            self.index += 1

    def seek(self, index: int) -> None:
        self.index = max(0, min(index, len(self.words) - 1))
        self.finished = False
        self._ramp = 0.0

    def jump(self, index: int) -> None:
        """Seek further away, remembering the place for `jump_back`."""
        if self.index != self._landed:  # several jumps in a row count as one
            self._before_jump = self.index
        self.seek(index)
        self._landed = self.index

    def jump_back(self) -> None:
        """Return to where the last jump was made; again to undo that."""
        if self._before_jump is not None:
            target, self._before_jump = self._before_jump, self.index
            self.seek(target)
            self._landed = self.index

    def _next(self, starts: list[int]) -> int | None:
        i = bisect_right(starts, self.index)
        return starts[i] if i < len(starts) else None

    def _jump_next(self, starts: list[int]) -> None:
        start = self._next(starts)
        if start is not None:
            self.jump(start)

    def _jump_previous(self, starts: list[int]) -> None:
        """To the start of the current one, or of the one before when already there."""
        i = bisect_right(starts, self.index) - 1
        if i >= 0 and self.index - starts[i] <= NEAR:
            i = bisect_right(starts, starts[i] - 1) - 1
        self.jump(starts[i] if i >= 0 else 0)

    def previous_sentence(self) -> None:
        start = self._sentence_start(self.index)
        # Just into a sentence, "back" means the one before; otherwise replay this one.
        if self.index - start <= 2 and start > 0:
            start = self._sentence_start(start - 1)
        self.seek(start)

    def _sentence_start(self, index: int) -> int:
        while index > 0 and not self.words[index].starts_sentence:
            index -= 1
        return index

    def next_sentence(self) -> None:
        for i in range(self.index + 1, len(self.words)):
            if self.words[i].starts_sentence:
                return self.seek(i)
        self.seek(len(self.words) - 1)

    def handle(self, key: str) -> None:
        if key == " ":
            if self.finished:
                self.seek(0)
            self.playing = not self.playing
            self._ramp = 0.0
        elif key in ("up", "+", "="):
            self.wpm = change_wpm(self.wpm, 1)
        elif key in ("down", "-"):
            self.wpm = change_wpm(self.wpm, -1)
        elif key == "left":
            self.previous_sentence()
        elif key == "right":
            self.next_sentence()
        elif key in (",", "."):
            self.playing = False
            self.seek(self.index + (1 if key == "." else -1))
        elif key == "n":
            self._jump_next(self._chapter_starts)
        elif key == "p":
            self._jump_previous(self._chapter_starts)
        elif key == "page down":
            self._jump_next(self.document.pages)
        elif key == "page up":
            self._jump_previous(self.document.pages)
        elif key == "b":
            self.jump_back()
        elif key in ("r", "home"):
            self.jump(0)
