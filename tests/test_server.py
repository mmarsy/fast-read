import json
import threading
from http.client import HTTPConnection

import pytest

from fast_reading.server import MAX_UPLOAD, Server


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "secret.txt").write_text("private")
    root = tmp_path / "books"
    root.mkdir()
    (root / "Żaba.txt").write_text("One two. Three!", "utf-8")
    (root / "empty.txt").write_text("")
    return root


@pytest.fixture
def server(folder):
    server = Server(("127.0.0.1", 0), "the-key", lambda: [folder])
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def call(server):
    def call(path, method="GET", body=None, key="the-key", **headers):
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=10)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        content = response.read()
        connection.close()
        is_json = response.headers["Content-Type"].startswith("application/json")
        return response.status, json.loads(content) if is_json else content.decode()
    return call


def test_read_a_book(call):
    status, books = call("/api/books")
    assert status == 200 and [b["title"] for b in books] == ["empty", "Żaba"]
    status, book = call(f"/api/books/{books[1]['id']}")
    assert status == 200
    assert book["title"] == "Żaba"
    assert book["words"] == ["One", "two.", "Three!"]
    assert book["sentences"] == [0, 2]
    assert book["pages"] == [0] and book["chapters"] == []
    assert len(book["weights"]) == len(book["pauses"]) == len(book["focus"]) == len(book["paragraphs"]) == 3


def test_edited_book_is_reloaded(call, folder):
    book_id = call("/api/books")[1][1]["id"]
    call(f"/api/books/{book_id}")
    (folder / "Żaba.txt").write_text("Changed entirely now", "utf-8")
    assert call(f"/api/books/{book_id}")[1]["words"] == ["Changed", "entirely", "now"]


@pytest.mark.parametrize("key", [None, "wrong", "żółć".encode().decode("latin-1")])
@pytest.mark.parametrize("path, method", [("/api/books", "GET"), ("/api/books/x", "GET"), ("/api/convert", "POST")])
def test_key_is_required(call, path, method, key):
    status, body = call(path, method, key=key)
    assert status == 401 and "Żaba" not in str(body)


@pytest.mark.parametrize(
    "path",
    ["/api/books/../secret.txt", "/api/books/..%2Fsecret.txt", "/../server.py", "/api/nope", "/web/app.js"],
)
def test_only_known_paths(call, path):
    assert call(path)[0] == 404


def test_convert_upload(call):
    status, book = call("/api/convert?name=%C5%BB.md", "POST", "# Hi **there**".encode())
    assert status == 200 and book["title"] == "Ż" and book["words"] == ["Hi", "there"]
    assert book["chapters"] == [{"title": "Hi there", "level": 0, "start": 0}]
    status, body = call("/api/convert?name=x.pdf", "POST", b"%PDF-nonsense")
    assert status == 422 and "damaged" in body["error"]


def test_dropped_connections_are_quiet(server, capsys):
    for error in (ConnectionResetError, ValueError):
        try:
            raise error
        except error:
            server.handle_error(None, ("phone", 1))
        assert bool(capsys.readouterr().err) == (error is ValueError)


def test_upload_limit(call):
    assert call("/api/convert", "POST", b"", **{"Content-Length": str(MAX_UPLOAD + 1)})[0] == 413


def test_errors_are_explained(call, folder):
    empty, frog = (b["id"] for b in call("/api/books")[1])
    assert call(f"/api/books/{empty}") == (422, {"error": "there is no text to read"})
    (folder / "Żaba.txt").unlink()
    assert call(f"/api/books/{frog}")[0] == 404


@pytest.mark.parametrize("path, text", [("/", "<!DOCTYPE html>"), ("/app.js", "use strict"), ("/style.css", ":root")])
def test_page_needs_no_key(call, path, text):
    status, body = call(path, key=None)
    assert status == 200 and text in body
