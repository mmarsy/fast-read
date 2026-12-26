from fast_reading.document import PAGE_WORDS, build, from_text
from fast_reading.source import Bookmark, Mark, Source
from fast_reading.text import MARK


def titles(document):
    return [(c.title, document.words[c.start].text) for c in document.chapters]


def test_even_pages_begin_with_sentences():
    document = from_text("One two three four five six seven. " * 200)
    assert document.pages[0] == 0 and len(document.pages) == 1400 // PAGE_WORDS + 1
    assert all(document.words[start].text == "One" for start in document.pages)
    assert from_text("word " * 700).pages == [0, 300, 600]


def test_pdf_bookmarks_find_their_heading():
    text = f"{MARK}Title page\n\n{MARK}about method here\n\n2.1 Method\n\nWe did. 3 Results\nIt worked.\n\n{MARK}Unrelated"
    bookmarks = [Bookmark("Method", 1, 1), Bookmark("Results", 0, 1), Bookmark("Lost", 0, 2), Bookmark("Bad", 0, 9)]
    document = build(Source(text, [Mark("page")] * 3, bookmarks))
    assert titles(document) == [("Start", "Title"), ("Method", "2.1"), ("Results", "3"), ("Lost", "Unrelated")]
    assert [c.level for c in document.chapters] == [0, 1, 0, 0]
    assert document.pages == [0, 2, len(document.words) - 1]


def test_chapters_are_guessed_in_plain_text():
    listed = "\n\n".join(f"Rozdział {i}" for i in range(1, 6))
    body = "\n\n".join(f"Rozdział {i}\n\n" + "Tekst jest tutaj. " * 30 for i in range(1, 6))
    document = from_text(f"Tytuł\n\n{listed}\n\nPart of this is not a heading.\n\n" + "Wstęp do książki. " * 30 + f"\n\n{body}")
    assert [title for title, _ in titles(document)][-5:] == [f"Rozdział {i}" for i in range(1, 6)]
    assert len(document.chapters) <= 7
    assert document.chapters[-5].start > 100


def test_text_without_chapters():
    assert from_text("Some text. Partly long.\n\nThe chapter on bees is good.").chapters == []
    assert from_text("").pages == []
