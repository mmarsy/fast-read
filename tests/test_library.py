from types import SimpleNamespace

import pytest

from fast_reading.cli import main
from fast_reading.library import Settings, scan


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    path = tmp_path / "config" / "config.json"
    monkeypatch.setenv("FASTREAD_CONFIG", str(path))
    monkeypatch.setattr("fast_reading.library.DEFAULT_FOLDER", tmp_path / "default")
    return path


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "Książki"
    for name in ("b.txt", "sub/A.PDF", ".hidden/c.txt", "~$d.docx", "picture.jpg"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("text")
    return root


def test_scan(folder):
    assert [(b.title, b.kind, b.folder) for b in scan([folder])] == [("b", "txt", ""), ("A", "pdf", "sub")]
    assert len(scan([folder, folder / "sub"])) == 2  # overlapping folders list a book once
    assert scan([folder / "missing"]) == []


def test_link_and_unlink(folder, capsys):
    assert main(["link", str(folder)]) == 0
    assert main(["link", str(folder)]) == 0
    assert Settings().folders == [folder.resolve()]
    assert "2 books" in capsys.readouterr().out
    main(["library"])
    assert "b.txt" in capsys.readouterr().out
    assert main(["unlink", str(folder)]) == 0
    assert Settings().folders == []
    assert (folder / "b.txt").exists()


def test_link_needs_a_folder(folder):
    with pytest.raises(SystemExit):
        main(["link", str(folder / "b.txt")])
    assert Settings().folders == []


def test_key_is_kept(folder):
    key = Settings().access_key()
    main(["link", str(folder)])
    assert len(key) >= 16 and Settings().access_key() == key


def test_default_folder_is_always_included(tmp_path, folder):
    assert Settings().library == []
    default = tmp_path / "default"
    default.mkdir()
    main(["link", str(folder)])
    main(["link", str(default)])
    assert Settings().library == [default, folder.resolve()]


def test_progress(folder):
    book = folder / "b.txt"
    assert (Settings().position(book), Settings().percent_read(book), Settings().last_read) == (0, 0, None)
    Settings().save_position(book, 1, 1000)
    assert (Settings().position(book), Settings().percent_read(book)) == (1, 1)
    Settings().save_position(book, 1000, 1000)
    assert (Settings().position(book), Settings().percent_read(book)) == (0, 100)
    assert Settings().last_read == str(book)


def test_speed_is_remembered():
    assert Settings().wpm == 300
    Settings().save_wpm(425)
    assert Settings().wpm == 425


def test_stopping_the_server_while_it_starts(monkeypatch, capsys):
    def interrupted():
        raise KeyboardInterrupt

    monkeypatch.setattr("fast_reading.commands.lan_addresses", interrupted)
    monkeypatch.setattr("fast_reading.commands.Server", lambda *_: SimpleNamespace(server_close=lambda: None))
    assert main(["serve"]) == 0
    assert "Stopped." in capsys.readouterr().out
