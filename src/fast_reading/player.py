"""Playback state: where we are, how fast we go, and what each key does."""

from itertools import accumulate

from fast_reading.text import Word

MIN_WPM, MAX_WPM, WPM_STEP, DEFAULT_WPM = 50, 1500, 25, 300


def change_wpm(wpm: int, steps: int) -> int:
    return max(MIN_WPM, min(wpm + steps * WPM_STEP, MAX_WPM))


class Player:
    def __init__(self, words: list[Word], wpm: int, index: int = 0) -> None:
        if not words:
            raise ValueError("nothing to read")
        self.words = words
        self.wpm = wpm
        self.index = max(0, min(index, len(words) - 1))
        self.playing = False
        self.finished = False
        self.words_read = 0
        self.seconds_read = 0.0
        # _elapsed[i] is the total weight of the words before i.
        self._elapsed = [0.0, *accumulate(w.weight for w in words)]

    def _seconds(self, weight: float) -> float:
        # Scaled so the pauses don't make the text slower than the chosen wpm overall.
        return weight * len(self.words) / self._elapsed[-1] * 60 / self.wpm

    @property
    def delay(self) -> float:
        """Seconds the current word stays on screen."""
        return self._seconds(self.words[self.index].weight)

    @property
    def remaining(self) -> float:
        """Seconds until the end of the text."""
        if self.finished:
            return 0.0
        return self._seconds(self._elapsed[-1] - self._elapsed[self.index])

    def advance(self) -> None:
        """The current word has been shown for its full time."""
        self.words_read += 1
        self.seconds_read += self.delay
        if self.index == len(self.words) - 1:
            self.playing, self.finished = False, True
        else:
            self.index += 1

    def seek(self, index: int) -> None:
        self.index = max(0, min(index, len(self.words) - 1))
        self.finished = False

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
        elif key == "r":
            self.seek(0)
