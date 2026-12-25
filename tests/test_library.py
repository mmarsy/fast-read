import pytest

from fast_reading.cli import main
from fast_reading.library import Settings, scan


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    path = tmp_path / "config" / "config.json"
    monkeypatch.setenv("FASTREAD_CONFIG", str(path))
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
