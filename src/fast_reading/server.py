"""Serve the linked library to phones and other devices on the local network."""

import gzip
import hmac
import json
import socket
import sys
from collections.abc import Callable
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, urlsplit

from fast_reading.document import Document, load, load_file
from fast_reading.library import Book, scan
from fast_reading.source import ConvertError
from fast_reading.text import focus_index

MAX_UPLOAD = 100 * 1024 * 1024
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def playable(title: str, document: Document) -> dict:
    """What a client needs for playback. Positions are word indexes."""
    words = document.words
    if not words:
        raise ConvertError("there is no text to read")
    return {
        "title": title,
        "words": [w.text for w in words],
        "weights": [round(w.weight, 2) for w in words],
        "pauses": [w.pause for w in words],
        "focus": [focus_index(w.text) for w in words],
        "paragraphs": [w.paragraph for w in words],
        "sentences": [i for i, w in enumerate(words) if w.starts_sentence],
        "chapters": [{"title": c.title, "level": c.level, "start": c.start} for c in document.chapters],
        "pages": document.pages,
    }


def _pack(content: object) -> bytes:
    return gzip.compress(json.dumps(content, ensure_ascii=False).encode("utf-8"), 5)


@lru_cache(maxsize=8)
def _packed_book(path: Path, modified: int, size: int) -> bytes:
    return _pack(playable(path.stem, load_file(path)))


class Server(ThreadingHTTPServer):
    # On Windows this option would let two servers share one port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, address: tuple[str, int], key: str, folders: Callable[[], list[Path]]) -> None:
        self.key = key
        self._folders = folders
        self._books: dict[str, Book] = {}
        super().__init__(address, Handler)

    def server_bind(self) -> None:
        TCPServer.server_bind(self)  # HTTPServer adds a DNS lookup that can take seconds
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request: object, client_address: object) -> None:
        # Phones drop connections whenever they sleep or leave a page.
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)

    def books(self) -> list[Book]:
        books = scan(self._folders())
        self._books = {book.id: book for book in books}
        return books

    def book(self, book_id: str) -> Book:
        # Only files found by a scan have an id, so no other path can be requested.
        if book_id not in self._books:
            self.books()
        try:
            return self._books[book_id]
        except KeyError:
            raise ApiError(404, "this book is no longer in the library") from None


class Handler(BaseHTTPRequestHandler):
    server: Server
    protocol_version = "HTTP/1.1"
    timeout = 60

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path in STATIC:
            name, content_type = STATIC[path]
            body = resources.files("fast_reading").joinpath("web", name).read_bytes()
            self._send(200, body, content_type)
        else:
            self._api(lambda: self._get(path))

    def do_POST(self) -> None:
        self._api(self._convert)

    def _get(self, path: str) -> bytes:
        if path == "/api/books":
            return _pack([
                {"id": b.id, "title": b.title, "kind": b.kind, "folder": b.folder}
                for b in self.server.books()
            ])
        if path.startswith("/api/books/"):
            file = self.server.book(path.removeprefix("/api/books/")).path
            stat = file.stat()
            return _packed_book(file, stat.st_mtime_ns, stat.st_size)
        raise ApiError(404, "not found")

    def _convert(self) -> bytes:
        url = urlsplit(self.path)
        if url.path != "/api/convert":
            raise ApiError(404, "not found")
        length = self.headers.get("Content-Length", "")
        if not length.isdecimal():
            raise ApiError(411, "Content-Length is required")
        if int(length) > MAX_UPLOAD:
            raise ApiError(413, f"files can be up to {MAX_UPLOAD // 1024**2} MB")
        name = parse_qs(url.query).get("name", ["Untitled"])[0]
        data = self.rfile.read(int(length))
        return _pack(playable(Path(name).stem, load(data, name)))

    def _api(self, respond: Callable[[], bytes]) -> None:
        try:
            scheme, _, key = self.headers.get("Authorization", "").partition(" ")
            if scheme != "Bearer" or not hmac.compare_digest(key.encode(), self.server.key.encode()):
                raise ApiError(401, "missing or wrong key")
            status, body = 200, respond()
        except ApiError as error:
            status, body = error.status, _pack({"error": str(error)})
        except ConvertError as error:
            status, body = 422, _pack({"error": str(error)})
        except FileNotFoundError:
            status, body = 404, _pack({"error": "this file no longer exists"})
        except PermissionError:
            status, body = 403, _pack({"error": "this file can't be opened"})
        if status != 200:
            self.close_connection = True  # an upload may be left unread
        self._send(status, body, "application/json; charset=utf-8", gzipped=True)

    def _send(self, status: int, body: bytes, content_type: str, gzipped: bool = False) -> None:
        if gzipped and "gzip" not in self.headers.get("Accept-Encoding", ""):
            body, gzipped = gzip.decompress(body), False
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        if gzipped:
            self.send_header("Content-Encoding", "gzip")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        pass


def lan_addresses() -> list[str]:
    """This computer's addresses on local networks, the most likely one first."""
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # picks a route; UDP connect sends nothing
            found.append(probe.getsockname()[0])
        except OSError:
            pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return [a for a in dict.fromkeys(found) if not a.startswith("127.")]
