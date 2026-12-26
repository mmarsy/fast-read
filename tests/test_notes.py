import pytest
from fpdf import FPDF

from fast_reading.convert import convert
from fast_reading.notes import drop_notes
from fast_reading.text import MARK


def read(data, name):
    return " ".join(convert(data.encode() if isinstance(data, str) else data, name).text.replace(MARK, "").split())


@pytest.mark.parametrize(
    "text, expected",
    [
        ("A word[1] here.\n\n[1] The note.\n\nMore.", "A word here. More."),
        ("A word[1], and [2] two[2].\n\nEnd.\n\n[1] First.\n[2] Second.", "A word, and two. End."),
        ("Ceiling.*\n\n*The compass.\n\nMore.*\n\n*Again.", "Ceiling. More."),
        ("Struck,[*] and so.\n\n[*] A note.", "Struck, and so."),
        ("Said.[1]\n\n[Footnote 1: Long [very]\n\nlong.]\n\nMore.", "Said. More."),
        ("Word¹ and end.²\n\n¹ One.\n\n² Two.", "Word and end."),
        ("Name† here.\n\n†Died 1900.", "Name here."),
    ],
)
def test_notes_in_plain_text(text, expected):
    assert " ".join(drop_notes(text).split()) == expected


@pytest.mark.parametrize(
    "text",
    [
        "An area of 5 m² or 10⁶ cells, x² too.",
        "See [1] and [2].\n\nNo such notes.",
        "*Not a note, since nothing refers to it.",
        "[1] A list.\n\n[2] Of things.",
        "Two * three.\n\n* * *\n\nNext.",
        "Far.*\n\na\n\nb\n\nc\n\nd\n\n*Unrelated.",
        "f*** this.\n\nOK.",
    ],
)
def test_what_is_not_a_note_stays(text):
    assert drop_notes(text) == text


def test_marks_survive():
    text = f"{MARK}Word.*\n\n{MARK}*Note.\n\n{MARK}Next[1]\n\n{MARK}[1] {MARK}Note."
    assert drop_notes(text).count(MARK) == text.count(MARK)


REST = "<p>And on.</p>"


@pytest.mark.parametrize(
    "html",
    [
        # Linked both ways, as by most converters
        '<p>Some<a id="r1" href="#n1"><sup>1</sup></a> text.</p>' + REST + '<div id="n1"><a href="#r1">1</a>. Note.</div>',
        '<p>Some<sup><a id="r1" href="#n1">1</a></sup> text.</p>' + REST + '<ol><li id="n1"><p>Note. <a href="#r1">↩</a></p></li></ol>',
        # Project Gutenberg: the target is an empty link inside the note
        '<p>Some<a id="FN_1"></a><a href="#Foot_1" class="fnanchor">[1]</a> text.</p>' + REST
        + '<h3>FOOTNOTES:</h3><div class="footnote"><p><a id="Foot_1"></a><a href="#FN_1">[1]</a> Note.</p></div>',
        '<p>Some<a id="FN_1" href="#Foot_1">[1]</a> text.' + REST + '<p><a id="Foot_1" href="#FN_1">[1]</a> Note.',
        # EPUB 3
        '<p>Some<a epub:type="noteref" href="#n">see note</a> text.</p>' + REST + '<aside epub:type="footnote" id="n">Note.</aside>',
        '<p>Some<a role="doc-noteref" href="#n">a</a> text.</p>' + REST + '<section role="doc-endnotes"><h2>Notes</h2><p id="n">Note.</p></section>',
        # Not linked
        '<p>Some[*] text.</p><p class="footnote">[*] Note.</p>' + REST,
        "<p>Some<sup>1</sup> text.</p>" + REST,
        '<p>Some<sup><a href="#n1">1</a></sup> text.</p>' + REST + '<dl><dt id="n1">1</dt><dd>Note.</dd></dl>',
        '<p>Some <a href="#n1">[1]</a> text.</p>' + REST + '<table><tr><td><a name="n1">1</a></td><td>Note.</td></tr></table>',
    ],
)
def test_html_notes(html):
    assert read(html, "x.html") == "Some text. And on."


@pytest.mark.parametrize(
    "html, expected",
    [
        ("<p>The 1<sup>st</sup> of 10<sup>6</sup> m<sup>2</sup>, M<sup>rs.</sup> A</p>", "The 1st of 106 m2, Mrs. A"),
        ('<ol><li><a href="#c1">1</a></li></ol><h2 id="c1">One</h2><p>Text.</p>', "1 One Text."),
        ('<p><a href="#c1">[1]</a></p><h2 id="c1">One</h2><p>Text.</p>', "[1] One Text."),
        ("<p>Unclosed <p>paragraphs<ul><li>and<li>lists</ul>", "Unclosed paragraphs and lists"),
    ],
)
def test_html_that_is_not_a_note_stays(html, expected):
    assert read(html, "x.html") == expected


def test_deeply_nested_html():
    assert read("<b>" * 5000 + "deep", "x.html") == "deep"


def test_markdown_notes():
    text = "Some[^1] text[^long].\n\n[^1]: Note.\n[^long]: Another\n    with more.\n\n    And more.\n\nAnd on."
    assert read(text, "x.md") == "Some text. And on."


class Page(FPDF):
    def words(self, text, size=12, raised=False):
        self.set_font("Times", size=size)
        self.char_vpos = "SUP" if raised else "LINE"
        self.write(6, text)


def make_pdf(small=8, marker="1", stamp=False):
    pdf = Page()
    pdf.add_page()
    pdf.words("This is the body text of the page, with quite a few words in it. It has a note")
    pdf.words(marker, raised=True)
    pdf.words(" and goes on, with 10")
    pdf.words("6", raised=True)
    pdf.words(" cells of 5 m")
    pdf.words("2", raised=True)
    pdf.words(" each. More of the text follows here, to make it long enough.")
    pdf.set_y(-40)
    pdf.words(marker, size=small)
    pdf.words(" The note itself, in small print, which should not be shown at all.", size=small)
    if stamp:
        with pdf.rotation(90, 8, 120):
            pdf.set_font("Times", size=20)
            pdf.text(8, 120, "Sideways stamp")
    return bytes(pdf.output())


@pytest.mark.parametrize("marker", ["1", "*"])
def test_pdf_notes(marker):
    text = read(make_pdf(marker=marker), "x.pdf")
    assert "has a note and goes on, with 106 cells of 5 m2 each." in text
    assert "small print" not in text and text.endswith("long enough.")


def test_pdf_notes_above_a_stamp_in_the_margin():
    text = read(make_pdf(stamp=True), "x.pdf")
    assert "small print" not in text and "Sideways stamp" in text


def test_pdf_text_of_normal_size_stays():
    assert "small print" in read(make_pdf(small=12), "x.pdf")
