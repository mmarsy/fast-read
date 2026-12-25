import io
import zipfile

import pytest

from fast_reading.convert import ConvertError, convert, join_pages
from fast_reading.text import parse


def paragraphs(text):
    return [" ".join(p.split()) for p in text.split("\n\n") if p.strip()]


def make_pdf(*lines):
    """A minimal one-page PDF; PDFium rebuilds the missing cross-reference table."""
    drawn = " T* ".join(f"({line}) Tj" for line in lines)
    content = f"BT /F1 12 Tf 14 TL 50 700 Td {drawn} ET"
    return (
        "%PDF-1.4\n"
        "1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        "2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        "3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R"
        "/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
        f"4 0 obj<</Length {len(content)}>>stream\n{content}\nendstream endobj\n"
        "5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
        "trailer<</Root 1 0 R>>\n"
    ).encode()


def make_zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def make_epub(**extra):
    return make_zip({
        "META-INF/container.xml": '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/book.opf"/></rootfiles></container>',
        "OEBPS/book.opf": '<package xmlns="http://www.idpf.org/2007/opf"><manifest>'
        '<item id="b" href="text/two.xhtml"/><item id="a" href="text/one%201.xhtml"/></manifest>'
        '<spine><itemref idref="a"/><itemref idref="b"/></spine></package>',
        "OEBPS/text/two.xhtml": "<html><head><title/></head><body><p>Second.</p></body></html>",
        "OEBPS/text/one 1.xhtml": "<html><head><title>No</title><style>p{}</style></head>"
        "<body><h1>Żółw</h1><p>First\n\n<b>bo</b>ld&nbsp;&amp; so on.</p></body></html>",
        **extra,
    })  # fmt: skip


def test_pdf():
    text = convert(make_pdf("Hello from a", "small file."), "x.pdf")
    assert [w.text for w in parse(text)] == ["Hello", "from", "a", "small", "file."]


def test_pdf_is_recognised_without_a_name():
    assert "piped" in convert(make_pdf("piped"))


def test_pdf_without_text():
    with pytest.raises(ConvertError, match="OCR"):
        convert(make_pdf(""), "scan.pdf")


@pytest.mark.parametrize("name", ["x.pdf", "x.epub", "x.docx"])
def test_damaged(name):
    with pytest.raises(ConvertError, match="damaged"):
        convert(b"not really", name)


def test_pages_become_running_text():
    full = "This line of the text reaches all the way to the margin"
    pages = [f"The Book\n{full} {word}\n{full}\n{n}" for n, word in enumerate(["exam-", "one", "two"], 1)]
    pages[0] = f"The Book\n{full}\nand ends.\n{full} exam-\nple\n1"
    result = paragraphs(join_pages(pages))
    assert result[0] == f"{full} and ends."
    assert result[1].startswith(f"{full} example")
    assert "The Book" not in " ".join(result)
    assert not any(c.isdigit() for c in "".join(result))


def test_hyphens_at_line_ends():
    assert join_pages(["a won\x02\r\nderful Anglo-\nSaxon, see 1939-\n1945"]).split() == [
        "a", "wonderful", "Anglo-Saxon,", "see", "1939-", "1945",
    ]  # fmt: skip


def test_epub_follows_reading_order():
    assert paragraphs(convert(make_epub(), "x.epub")) == ["Żółw", "First bold & so on.", "Second."]


def test_epub_drm():
    encryption = (
        '<encryption xmlns:e="http://www.w3.org/2001/04/xmlenc#"><e:EncryptedData><e:CipherData>'
        '<e:CipherReference URI="{}"/></e:CipherData></e:EncryptedData></encryption>'
    )
    fonts_only = make_epub(**{"META-INF/encryption.xml": encryption.format("OEBPS/font.otf")})
    assert "Second." in convert(fonts_only, "x.epub")
    locked = make_epub(**{"META-INF/encryption.xml": encryption.format("OEBPS/text/two.xhtml")})
    with pytest.raises(ConvertError, match="DRM"):
        convert(locked, "x.epub")


def test_docx():
    document = (
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><w:body>'
        "<w:p><w:r><w:t>Zaż</w:t></w:r><w:r><w:t>ółć</w:t><w:tab/><w:t>x</w:t></w:r></w:p>"
        "<w:p><w:r><w:delText>gone</w:delText><w:t>Two</w:t></w:r>"
        "<mc:Fallback><w:t>copy</w:t></mc:Fallback></w:p></w:body></w:document>"
    )
    assert paragraphs(convert(make_zip({"word/document.xml": document}), "x.docx")) == ["Zażółć x", "Two"]


def test_unsupported_binary():
    with pytest.raises(ConvertError, match="not supported"):
        convert(b"MZ\0\0", "x.exe")
