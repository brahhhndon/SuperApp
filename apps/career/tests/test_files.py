"""Text out of a file somebody hands us.

Real files throughout — a real .docx built by python-docx, a real PDF built
byte by byte. `pypdf` and `python-docx` are pure Python and live in the shared
requirements, so the local virtualenv has them and these tests read an actual
document rather than a fixture of what one might contain. A test that mocks
the extractor tests the mock.

The class worth reading is `TestWhatItRefusesAndWhy`. Every message here is
shown to a person, and "unsupported file type" for a `.doc` sends them looking
for a setting when the answer is Save As.
"""

import io

import pytest

from apps.career import files


def a_docx(paragraphs, table=None):
    import docx

    document = docx.Document()
    for line in paragraphs:
        document.add_paragraph(line)
    if table:
        grid = document.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, cell in enumerate(row):
                grid.cell(r, c).text = cell
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def a_pdf(lines):
    """A minimal, genuinely valid PDF with a text layer.

    Hand-built rather than pulled in through reportlab: one more dependency in
    the image so a test can write a file it then reads is a bad trade, and the
    format's five objects are not a mystery.
    """
    drawn = "".join(
        "({}) Tj 0 -14 Td\n".format(line.replace("(", r"\(").replace(")", r"\)"))
        for line in lines)
    stream = "BT /F1 11 Tf 40 750 Td\n{}ET".format(drawn).encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += "{} 0 obj\n".format(number).encode() + body + b"\nendobj\n"
    start = len(out)
    out += "xref\n0 {}\n".format(len(objects) + 1).encode()
    out += b"0000000000 65535 f \n"
    for offset in offsets:
        out += "{:010d} 00000 n \n".format(offset).encode()
    out += ("trailer\n<< /Size {} /Root 1 0 R >>\nstartxref\n{}\n%%EOF\n"
            .format(len(objects) + 1, start)).encode()
    return bytes(out)


class TestReadingAWordDocument:
    def test_paragraphs_come_back_in_order(self):
        got = files.read("resume.docx", a_docx([
            "ALEX RIVERA",
            "Grew the alliance pipeline by 35% across four ecosystems.",
            "Built the partner certification program from nothing.",
        ]))
        assert got["kind"] == "docx"
        assert got["text"].splitlines() == [
            "ALEX RIVERA",
            "Grew the alliance pipeline by 35% across four ecosystems.",
            "Built the partner certification program from nothing.",
        ]

    def test_a_resume_laid_out_in_a_table_is_not_half_lost(self):
        """Common enough to be the default in several Word templates. Reading
        only `document.paragraphs` silently drops every bullet in one."""
        got = files.read("resume.docx", a_docx(
            ["EXPERIENCE"],
            table=[["Northwind", "Jan 2026 – Present"],
                   ["Owns the alliance portfolio.", "New York, NY"]]))
        assert "Owns the alliance portfolio." in got["text"]
        assert "Jan 2026 – Present" in got["text"]

    def test_empty_paragraphs_do_not_survive_as_blank_lines(self):
        """The claim splitter is line-based. A Word export carries a blank
        paragraph between every section, and each one is a line it rejects."""
        got = files.read("resume.docx", a_docx(["One.", "", "", "Two."]))
        assert got["text"] == "One.\nTwo."


class TestReadingAPdf:
    def test_the_text_layer_comes_out(self):
        got = files.read("resume.pdf", a_pdf([
            "Grew the alliance pipeline by 35% across four ecosystems.",
            "Built the partner certification program from nothing.",
        ]))
        assert got["kind"] == "pdf"
        assert "Grew the alliance pipeline by 35%" in got["text"]
        assert "Built the partner certification program" in got["text"]

    def test_lines_survive_as_lines(self):
        """The whole reason to take the file rather than a paste: copying out
        of a PDF loses the line breaks, and the claim splitter reads lines."""
        got = files.read("resume.pdf", a_pdf(["First line.", "Second line."]))
        assert len(got["text"].splitlines()) == 2

    def test_a_big_file_that_yields_nothing_says_so(self):
        """A scan. Indistinguishable downstream from a file that was empty,
        so it has to be named here."""
        padded = a_pdf(["x"]) + b"\n%" + b"0" * 40000
        got = files.read("scan.pdf", padded)
        assert "OCR" in got["note"]

    def test_a_genuinely_short_file_is_not_accused_of_being_a_scan(self):
        """Judged against the file's size rather than on its own. A warning
        that fires on correct input is one that gets read past on the day it
        is right."""
        got = files.read("note.txt", b"Three short lines.\nNothing wrong here.")
        assert got["note"] == ""


class TestWhatItRefusesAndWhy:
    """Every message is shown to a person. "Unsupported file type" for a .doc
    sends them looking for a setting when the answer is Save As."""

    def test_a_legacy_doc_says_save_as_docx(self):
        with pytest.raises(files.FileError, match="Save As .docx"):
            files.read("resume.doc", b"\xd0\xcf\x11\xe0 old word")

    @pytest.mark.parametrize("name", ["resume.rtf", "resume.pages", "resume.odt"])
    def test_the_other_near_misses_each_get_their_own_answer(self, name):
        with pytest.raises(files.FileError) as caught:
            files.read(name, b"anything")
        assert "not a kind of file this reads" not in str(caught.value)

    def test_something_genuinely_unknown_lists_what_does_work(self):
        with pytest.raises(files.FileError, match="PDF"):
            files.read("holiday.jpg", b"\xff\xd8\xff")

    def test_a_file_with_no_extension_does_not_crash_on_the_message(self):
        with pytest.raises(files.FileError, match="not a kind of file"):
            files.read("Resume", b"some bytes")

    def test_an_empty_file(self):
        with pytest.raises(files.FileError, match="empty"):
            files.read("resume.pdf", b"")

    def test_something_too_large_is_refused_before_it_is_parsed(self):
        """Ten megabytes of PDF through pypdf in a process that also serves
        three other sections is a memory spike for a file that is a mistake."""
        with pytest.raises(files.FileError, match="limit"):
            files.read("scan.pdf", b"0" * (files.MAX_BYTES + 1))

    def test_a_docx_that_is_not_one(self):
        with pytest.raises(files.FileError, match="Save As .docx"):
            files.read("resume.docx", b"this is not a zip archive at all")

    def test_a_pdf_that_is_not_one(self):
        with pytest.raises(files.FileError, match="could not be read"):
            files.read("resume.pdf", b"not a pdf")


class TestPlainText:
    @pytest.mark.parametrize("name", ["notes.txt", "notes.md", "talk.vtt", "talk.srt"])
    def test_the_text_formats_a_transcript_actually_arrives_in(self, name):
        """A platform exports captions as .vtt or .srt far more often than as
        anything else, and both are text with timing lines in them."""
        got = files.read(name, "So the thing we found was this.".encode("utf-8"))
        assert "So the thing we found" in got["text"]

    def test_utf16_from_a_windows_export(self):
        got = files.read("notes.txt", "Grew it 35%.".encode("utf-16"))
        assert "Grew it 35%." in got["text"]

    def test_a_binary_file_with_a_txt_name_is_caught_by_what_came_out(self):
        """latin-1 decodes any byte sequence, so the decode never fails and a
        "could not decode" branch would be dead code. The check has to be on
        the result: mostly control characters is not text."""
        with pytest.raises(files.FileError, match="control characters"):
            files.read("notes.txt", bytes(range(0, 32)) * 40)

    def test_an_accented_name_is_not_mistaken_for_binary(self):
        """The check is a ratio, and it has to leave room for a résumé that
        says "résumé" — or a transcript full of em dashes."""
        got = files.read("notes.txt", "Café — Zürich — naïve — 35%".encode("utf-8"))
        assert "Café" in got["text"]


class TestItFeedsTheComparisonWithoutLosingTheStructure:
    """The reason this exists at all: a résumé arrives as a file, and the claim
    splitter reads lines. An extractor that flattens a document to one
    paragraph produces one enormous comparison row."""

    def test_a_docx_resume_splits_into_the_claims_it_contains(self):
        from apps.career import diff

        got = files.read("resume-2019.docx", a_docx([
            "ALEX RIVERA",
            "Brooklyn, NY · b@example.com · (555) 123-4567",
            "PROFESSIONAL EXPERIENCE",
            "Samanage — Enterprise Solution Architect",
            "New York, NY    May 2015 – Jan 2019",
            "Grew the alliance pipeline by 35% across four partner ecosystems.",
            "Built the partner certification program from nothing in six months.",
            "EDUCATION",
        ]))
        claims = diff.claims(got["text"])
        assert len(claims) == 2
        assert claims[0].startswith("Grew the alliance pipeline")


class TestWordTables:
    def test_a_table_is_read_where_it_sits(self):
        import docx

        document = docx.Document()
        document.add_paragraph("Northwind")
        table = document.add_table(rows=1, cols=3)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "Grew the pipeline."
        table.cell(0, 2).add_table(rows=1, cols=1).cell(0, 0).text = "Built the program."
        document.add_paragraph("Contoso")
        buffer = io.BytesIO()
        document.save(buffer)

        assert files.read("r.docx", buffer.getvalue())["text"].splitlines() == [
            "Northwind", "Grew the pipeline.", "Built the program.", "Contoso"]


class TestTextEncodings:
    def test_a_windows_file_is_not_read_as_utf16(self):
        """An even number of bytes with one curly quote: not UTF-8, and valid
        UTF-16, so it came back as Chinese, all of it printable."""
        data = "The partner’s launch went well, and early.".encode("cp1252")
        data += b"." * (len(data) % 2)
        assert files.read("n.txt", data)["text"].startswith("The partner’s launch")

    def test_a_byte_order_mark_is_not_part_of_the_text(self):
        assert files.read("n.txt", "Hello there".encode("utf-8-sig"))["text"] == "Hello there"
        assert files.read("n.txt", b"\xfe\xff" + "Hello there".encode("utf-16-be"))["text"] == "Hello there"


class TestItStopsAndSaysSo:
    def test_a_very_long_text(self, monkeypatch):
        monkeypatch.setattr(files, "MAX_CHARS", 20)
        got = files.read("n.txt", b"word " * 10)
        assert got["chars"] <= 20 and got["note"] == "Only the first 20 of that file's 50 characters were read."

    def test_a_very_long_word_document(self, monkeypatch):
        monkeypatch.setattr(files, "MAX_CHARS", 250)
        got = files.read("r.docx", a_docx(["A line of some length. " * 10] * 5))
        assert len(got["text"].splitlines()) == 2 and "only the first part" in got["note"]

    def test_reading_exactly_all_of_it_is_not_a_cut(self, monkeypatch):
        monkeypatch.setattr(files, "MAX_CHARS", 200)
        assert files.read("r.docx", a_docx(["A line of some length. " * 10]))["note"] == ""

    def test_a_word_document_that_unpacks_to_too_much(self, monkeypatch):
        monkeypatch.setattr(files, "MAX_UNZIPPED_BYTES", 1000)
        with pytest.raises(files.FileError, match="unpacks to"):
            files.read("r.docx", a_docx(["Hello."]))

    def test_a_pdf_past_its_pages_or_its_time(self, monkeypatch):
        from pypdf import PdfWriter

        out = PdfWriter()
        for _ in range(3):
            out.append(io.BytesIO(a_pdf(["A line that is on a page."])))
        buffer = io.BytesIO()
        out.write(buffer)

        monkeypatch.setattr(files, "MAX_READ_PAGES", 2)
        got = files.read("r.pdf", buffer.getvalue())
        assert got["pages"] == 3 and got["note"] == "Only the first 2 of that PDF's 3 pages were read."
        monkeypatch.setattr(files, "MAX_SECONDS", -1)
        assert files.read("r.pdf", buffer.getvalue())["note"].startswith("Only the first 0 of")
