import pytest

from fast_reading.text import MAX_WORD, decode, focus_index, parse, strip_markdown


def texts(source):
    return [w.text for w in parse(source)]


def sentence_starts(source):
    return [w.text for w in parse(source) if w.starts_sentence]


def test_splits_words_and_paragraphs():
    words = parse("One two.\nThree.\r\n\r\nFour")
    assert [w.text for w in words] == ["One", "two.", "Three.", "Four"]
    assert [w.paragraph for w in words] == [0, 0, 0, 1]


@pytest.mark.parametrize("source", ["", " \n\n\t ", "----------"])
def test_nothing_to_read(source):
    assert parse(source) == []


def test_dashes_stay_with_words():
    assert texts("one – two—three") == ["one –", "two—", "three"]


def test_long_tokens_are_split_without_losing_text():
    url = "https://example.com/" + "a" * 60
    pieces = texts(url)
    assert "".join(pieces) == url
    assert max(map(len, pieces)) <= MAX_WORD


def test_control_characters_are_removed():
    assert texts("a\x1b[2Jb \x07 c") == ["a[2Jb", "c"]


def test_sentences():
    assert sentence_starts("Dr. Smith met J. Doe. “Hi!” She left, e.g. home. End") == [
        "Dr.", "“Hi!”", "She", "End",
    ]  # fmt: skip


def test_pauses_grow_with_punctuation():
    words = parse("aa bb, cc. Dd ee.\n\nFf")
    plain, comma, stop, _, paragraph, last = (w.weight + w.pause for w in words)
    assert plain < comma < stop < paragraph == last
    assert [w.pause > 0 for w in words] == [False, False, True, False, True, True]


@pytest.mark.parametrize(
    "data",
    ["żółć".encode(), "żółć".encode("utf-8-sig"), "żółć".encode("utf-16")],
)
def test_decode(data):
    assert decode(data) == "żółć"


def test_decode_never_fails():
    assert decode(b"caf\xe9 \x81")


def test_markdown():
    source = "# Title\nSome **bold** and *thin* `code`, a [link](http://x.y).\n- item\n```py\nrun()\n```"
    assert " ".join(texts(strip_markdown(source))) == (
        "Title Some bold and thin code, a link. item run()"
    )
    assert strip_markdown("snake_case_name 2 * 3 * 4") == "snake_case_name 2 * 3 * 4"


@pytest.mark.parametrize(
    "token, letter",
    [("a", "a"), ("the", "h"), ("reading", "a"), ("“the”", "h"), ("—", "—")],
)
def test_focus_letter(token, letter):
    assert token[focus_index(token)] == letter
