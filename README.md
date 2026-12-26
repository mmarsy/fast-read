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
| n p | next / previous chapter |
| PgDn PgUp | next / previous page |
| g | go to a page (`120`) or a point in the text (`40%`) |
| c | choose from the contents: ↑ ↓, then Enter |
| b | back to where you were before jumping; again to return |
| r, Home | back to the start |
| q, Esc | quit |

To skip title pages and a printed table of contents, press `n` until you reach the first
chapter, or pick it with `c`. In windows at least 72 columns wide and 14 lines high, a
sidebar shows the chapters, where you are, and (from 22 lines) these keys.

The last speed you used is remembered for next time.

Reading starts at half the speed you set and gets up to full speed within three seconds,
each time you press play or jump. There is a pause of two words at the end of a sentence,
and of three at the end of a paragraph. Pauses come on top of the speed you set, so a text
takes a little longer than its length divided by the speed; the time left includes them.

Footnotes are left out, along with the numbers or stars that refer to them.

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

The arrows above the play button skip by chapter and by page. The list button at the top
right opens the contents, where you can pick a chapter, type a page number, or go back to
where you were before jumping. On a tablet or computer the contents stay open at the side.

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
`weights` (relative display time), `pauses` (extra time after a word, in words), `focus` (index of the highlighted letter) and
`paragraphs` (paragraph number). `sentences` lists the word indexes where sentences
start, `pages` lists where pages start, and `chapters` has the `title`, `level` (0 is the
top) and `start` of each chapter. Errors come back as `{"error": "..."}`.

## Conversion limits

- Scanned PDFs need OCR first; copy-protected files can't be read.
- Chapters come from an EPUB's contents, a PDF's bookmarks, or the headings in DOCX, HTML
  and Markdown. In other files, short lines such as "Chapter 3" are used, so some files
  have none.
- PDFs keep their own pages, counted from the first page of the file, so the numbers can
  differ from the printed ones. Other files are split into pages of about 300 words.
- Footnotes are recognised by their links, labels, or a marker such as `[1]` or `*` that
  matches one in the text. In PDFs they are small print at the foot of the page. A note
  that runs on to another page or paragraph may be left in part, and so are the source
  numbers in scientific papers, such as [13].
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
