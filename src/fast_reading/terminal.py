"""Full-screen drawing and single-key input, on Windows and POSIX."""

import os
import shutil
import sys
import time

WINDOWS = sys.platform == "win32"

if WINDOWS:
    import ctypes
    import msvcrt
    from ctypes import wintypes
else:
    import select
    import termios
    import tty

KEYS_WINDOWS = {
    "H": "up", "P": "down", "K": "left", "M": "right",
    "I": "page up", "Q": "page down", "G": "home", "O": "end",
}  # fmt: skip
KEYS_POSIX = {
    b"A": "up", b"B": "down", b"D": "left", b"C": "right",
    b"5~": "page up", b"6~": "page down",
    b"H": "home", b"1~": "home", b"F": "end", b"4~": "end",
}  # fmt: skip


class Terminal:
    def __enter__(self) -> "Terminal":
        self._last: tuple | None = None
        if WINDOWS:
            self._enable_ansi()
        else:
            # The keyboard, even when the text is piped through stdin.
            self._fd = os.open("/dev/tty", os.O_RDONLY)
            self._saved = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
        # Alternate screen, hidden cursor.
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
        sys.stdout.flush()
        return self

    def __exit__(self, *_: object) -> None:
        sys.stdout.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()
        if WINDOWS:
            if self._mode is not None:
                self._kernel32.SetConsoleMode(self._handle, self._mode)
        else:
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._saved)
            os.close(self._fd)

    def _enable_ansi(self) -> None:
        self._kernel32 = ctypes.WinDLL("kernel32")
        self._kernel32.GetStdHandle.restype = wintypes.HANDLE
        self._kernel32.GetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.LPDWORD]
        self._kernel32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._handle = self._kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        self._mode: int | None = None
        mode = wintypes.DWORD()
        if self._kernel32.GetConsoleMode(self._handle, ctypes.byref(mode)):
            self._mode = mode.value
            # ENABLE_VIRTUAL_TERMINAL_PROCESSING
            self._kernel32.SetConsoleMode(self._handle, mode.value | 0x0004)

    def size(self) -> tuple[int, int]:
        return tuple(shutil.get_terminal_size())

    def draw(self, lines: list[str]) -> None:
        frame = (self.size(), lines)
        if frame == self._last:
            return
        resized = self._last is None or self._last[0] != frame[0]
        self._last = frame
        # Overwrite in place rather than clearing, which would flicker.
        body = "\n".join(line + "\x1b[K" for line in lines)
        sys.stdout.write(("\x1b[2J" if resized else "") + "\x1b[H" + body)
        sys.stdout.flush()

    def read_key(self, timeout: float) -> str | None:
        """Wait up to `timeout` seconds; return a character, a key name, or None."""
        return self._read_windows(timeout) if WINDOWS else self._read_posix(timeout)

    def _read_windows(self, timeout: float) -> str | None:
        deadline = time.monotonic() + timeout
        while not msvcrt.kbhit():
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            time.sleep(min(left, 0.01))
        key = msvcrt.getwch()
        if key in ("\x00", "\xe0"):
            return KEYS_WINDOWS.get(msvcrt.getwch(), "")
        return key.lower()

    def _read_posix(self, timeout: float) -> str | None:
        if not select.select([self._fd], [], [], max(0, timeout))[0]:
            return None
        key = os.read(self._fd, 1)
        if not key:
            return "q"  # the terminal is gone
        if key == b"\x1b" and select.select([self._fd], [], [], 0.02)[0]:
            if os.read(self._fd, 1) not in (b"[", b"O"):
                return ""
            sequence = final = os.read(self._fd, 1)
            while final and not 0x40 <= final[0] <= 0x7E:
                final = os.read(self._fd, 1)
                sequence += final
            return KEYS_POSIX.get(sequence, "")
        return key.decode("latin-1").lower()
