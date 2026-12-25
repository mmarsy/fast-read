# fast-reading

Speed-read documents in the terminal or on your phone. Words appear one at a time in
a fixed spot, with one letter highlighted, so your eyes don't have to move across the
page.

Reads PDF, EPUB, DOCX, HTML, Markdown and plain text.

## Install

Needs Python 3.10 or newer.

```
py -m venv venv
venv\Scripts\activate
pip install -e .
```

## In the terminal

```
fastread
```

This opens a menu with your library, where you can also open any other file, link a
folder, or start the phone server. Use ↑ ↓ to choose, ← → to change the speed, Enter to
open, and Esc to quit. Type to search; accents don't matter, so "zolw" finds "Żółw". Books
opened from the menu continue where you left off.

To skip the menu:

```
fastread book.pdf
fastread notes.md --wpm 450
fastread book.epub --start 1200
type book.txt | fastread
```

It opens paused: look at the highlighted letter, then press space. Pausing shows the
paragraph around the current word. When you quit a file opened this way, it prints the
word number to continue from.

| Key | Action |
| --- | --- |
| space | play / pause |
| ↑ ↓ | 25 wpm faster / slower |
| ← → | previous / next sentence |
| , . | back / forward one word |
| r | back to the start |
| q, Esc | quit |

The last speed you used is remembered for next time.

Long words and the ends of sentences stay on screen longer. The other words are
shortened to match, so the text as a whole runs at the speed you set.

Windows PowerShell 5.1 replaces letters such as "ł" with "?" when piping. Pass the
file name instead.

## On your phone

```
fastread serve
```

This serves the project's `books` folder, if there is one, plus any folders you link. You
only need to link a folder once:

```
fastread link D:\Books
```

Scan the QR code with a phone on the same Wi-Fi. Subfolders are included. New books show
up the next time you open the library page.

Tap the word to play or pause, and use the buttons to change speed or skip by sentence.
While paused, tap any word in the paragraph to jump to it, or drag the slider. Your place
in each book is remembered on the phone.

You can also open a file stored on the phone; it is converted on the computer and not
kept.

| Command | |
| --- | --- |
| `fastread link FOLDER` | add a folder to the library; link as many as you like |
| `fastread unlink FOLDER` | remove it again (files are not touched) |
| `fastread library` | list folders and books |
| `fastread serve FOLDER` | also include a folder, just this once |
| `fastread serve --wpm 450` | set the phone's speed when it opens the link; you can still change it there |
| `fastread serve --port 9000` | use another port (default 8765) |

**If the page doesn't load:** Windows asks about network access the first time; allow it
for private networks. Guest Wi-Fi often blocks devices from reaching each other.

**If the screen turns off while reading:** set a longer screen timeout on the phone.
Browsers only let HTTPS pages keep the screen on. Reading pauses and keeps your place.

**Security:** the link contains a key, and nothing in the library can be read without it.
The connection is not encrypted, so use it on networks you trust, and don't forward the
port to the internet. To replace the key, delete its value from `%APPDATA%\fastread\config.json`
(`~/.config/fastread/config.json` on Linux and macOS) and restart the server.

## API

Send the key (the part of the link after `#key=`) with every request:

```
curl -H "Authorization: Bearer KEY" http://COMPUTER:8765/api/books
```

| Request | Returns |
| --- | --- |
| `GET /api/books` | list of `id`, `title`, `kind`, `folder` |
| `GET /api/books/ID` | the converted book |
| `POST /api/convert?name=x.pdf` | the same, for the file sent as the request body (up to 100 MB) |

A converted book has a `title` and parallel lists with one entry per word: `words`,
`weights` (relative display time), `focus` (index of the highlighted letter) and
`paragraphs` (paragraph number). `sentences` lists the word indexes where sentences
start. Errors come back as `{"error": "..."}`.

## Conversion limits

- Scanned PDFs need OCR first; copy-protected files can't be read.
- PDFs don't mark paragraphs, so these are worked out from line lengths. Page numbers and
  repeated headers are removed. Tables and formulas come out jumbled.

## Platforms

Developed and tested on Windows 10 with Python 3.13. Linux and macOS are supported in the
code but haven't been tested. The phone page was tested in emulated iPhone and Android
browsers.

## Tests

```
pip install -e ".[dev]"
pytest
```
