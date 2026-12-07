"""Text out of a file somebody hands us.

The app is otherwise built entirely on paste, and paste is a real cost in the
two places it matters most. The résumé comparison wants five documents that
exist as PDFs and Word files; a talk transcript arrives as whatever the
platform exported. Copying text out of a PDF loses the line breaks the claim
splitter reads, and copying forty thousand characters out of a transcript on a
phone is not a thing anyone does twice.

**No container for this.** Apache Tika would do it and would also be a second
service to run, keep up and have fall over independently of the app. What it
buys over two pure-Python libraries is better handling of unusual PDFs, plus
formats — legacy `.doc`, `.rtf` — that are worth naming as unsupported rather
than building a service for. A résumé exported from Word or Pages has a clean
text layer, and `pypdf` reads it.

**Nothing here is stored.** A file becomes text in a box you can see and edit,
and the ordinary accept step happens after that, unchanged. That is the same
rule everything else in this section follows, and it matters more here than
anywhere: an extractor is exactly the kind of thing that quietly returns a
page of navigation furniture, which `sources.looks_like_chrome` was written
about after it happened.
"""

from __future__ import annotations

import io
import logging
import os
import re
from typing import Any, Dict

log = logging.getLogger("career.files")

# Ten megabytes. A résumé PDF is under one and an hour of transcript is a few
# hundred kilobytes, so anything past this is a mistake — a scan at 600dpi, or
# the wrong file — and reading it costs memory in a process that serves four
# other sections.
MAX_BYTES = 10 * 1024 * 1024

# The most pages a PDF sent to Claude as a document may have. Anthropic's PDF support page gives 600 per
# request, and 100 when the model's context window is under 1M tokens; 100 holds for either, so a change of
# PERSONAL_MODEL can't make it wrong. A longer PDF is still read, as its text layer alone (routes.py
# post_extract_file): sent whole it spent a Claude call to come back as a 503 (review 2026-11-20, #7).
MAX_PDF_PAGES = 100

# An extraction that came back with the file's structure and none of its words.
# The usual cause is a PDF that is a picture of a document.
#
# Judged against the file's *size*, not on its own. A text-layer PDF yields
# roughly one character per twenty bytes; a scan yields almost none from
# megabytes. Testing the character count alone cries wolf at every genuinely
# short file — a three-line .txt is short, not broken — and a warning that
# fires on correct input is one that gets read past on the day it is right.
MIN_USEFUL_CHARS = 200
SUSPICIOUS_ABOVE_BYTES = 20 * 1024


class FileError(RuntimeError):
    """A file that cannot be read. The message is shown to a person, so it says
    what to do rather than what failed."""


def _extension(filename: str) -> str:
    return os.path.splitext(filename or "")[1].lower()


def _docx(data: bytes) -> str:
    """Paragraphs and table cells, in document order.

    Tables matter: a résumé laid out in an invisible table is common enough
    that ignoring them silently drops half of some documents.
    """
    try:
        import docx                       # noqa: PLC0415 - only when needed
    except ImportError as exc:            # pragma: no cover - present in the image
        raise FileError("Word support is not installed here") from exc

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:              # noqa: BLE001 - any parse failure reads the same
        raise FileError(
            "that .docx could not be opened — if it came from an old version of "
            "Word, open it and Save As .docx again"
        ) from exc

    lines = [p.text.strip() for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                lines.extend(part.strip() for part in cell.text.splitlines())
    return "\n".join(line for line in lines if line)


def _pdf(data: bytes) -> str:
    return _pdf_pages(data)[0]


def _pdf_pages(data: bytes):
    """(the text, how many pages)."""
    try:
        from pypdf import PdfReader       # noqa: PLC0415 - only when needed
    except ImportError as exc:            # pragma: no cover - present in the image
        raise FileError("PDF support is not installed here") from exc

    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:              # noqa: BLE001
        raise FileError("that PDF could not be read: {}".format(exc)) from exc

    # Page-joined with a blank line, so a bullet ending one page and a heading
    # starting the next do not become one line.
    return "\n\n".join(page.strip() for page in pages if page.strip()), len(pages)


def _plain(data: bytes) -> str:
    """Text, in whichever of three encodings works.

    The last of them is the catch: latin-1 decodes *any* byte sequence, so the
    chain never fails and a "could not decode" branch after it would be dead
    code. What that means in practice is that a binary file renamed `.txt`
    comes back as a page of control characters rather than as an error — so
    the check is on what came out, not on whether decoding threw.
    """
    text = ""
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    printable = sum(1 for c in text if c.isprintable() or c in "\n\r\t")
    if text and printable / len(text) < 0.85:
        raise FileError(
            "that does not look like text — it decoded to mostly control "
            "characters, which usually means the file is something else with a "
            ".txt name on it")
    return text


READERS = {
    ".docx": _docx,
    ".pdf": _pdf,
    ".txt": _plain,
    ".md": _plain,
    ".vtt": _plain,
    ".srt": _plain,
}

# Named rather than falling into "unsupported", because each of these has a
# specific answer and "unsupported file type" sends you looking for a setting.
EXPLAINED = {
    ".doc": "that is the pre-2007 Word format, which is a different thing "
            "entirely from .docx — open it in Word and Save As .docx",
    ".rtf": "rich text is not read here — open it and Save As .docx, or paste "
            "the text",
    ".pages": "a Pages document is a folder in a wrapper — export it as PDF or "
              "Word first",
    ".odt": "OpenDocument is not read here — export it as .docx or PDF",
}


def _tidy(text: str) -> str:
    """Trailing whitespace off, runs of blank lines down to one.

    The claim splitter is line-based, so this is not cosmetic: a PDF extraction
    routinely carries three blank lines and a page number between every
    section, and the splitter counts each of those as a line it had to reject.
    """
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in (text or "").splitlines()]
    out = []
    for line in lines:
        if not line and (not out or not out[-1]):
            continue
        out.append(line)
    return "\n".join(out).strip()


def read(filename: str, data: bytes) -> Dict[str, Any]:
    """The text of one file. Never writes anything.

    Returns the text plus a `note` when there is something the person needs to
    know — an empty extraction from a scanned PDF being the case that matters,
    because it is indistinguishable from "the file was empty" downstream.
    """
    if not data:
        raise FileError("that file is empty")
    if len(data) > MAX_BYTES:
        raise FileError(
            "that file is {:.1f}MB and the limit is {}MB — if it is a scan, the "
            "text has to be pasted".format(len(data) / 1024 / 1024, MAX_BYTES // 1024 // 1024))

    suffix = _extension(filename)
    if suffix in EXPLAINED:
        raise FileError(EXPLAINED[suffix])

    reader = READERS.get(suffix)
    if reader is None:
        raise FileError(
            "{} is not a kind of file this reads — PDF, .docx, .txt, .md, .vtt "
            "and .srt are".format(suffix or "that"))

    pages = None
    if suffix == ".pdf":
        raw, pages = _pdf_pages(data)
    else:
        raw = reader(data)
    text = _tidy(raw)
    note = ""
    if len(text) < MIN_USEFUL_CHARS and len(data) > SUSPICIOUS_ABOVE_BYTES:
        note = (
            "That file is {:.0f}KB and almost no text came out of it. A PDF that "
            "is a picture of a document has nothing to extract — reading it "
            "would need OCR, which this does not do. Pasting the text still "
            "works.".format(len(data) / 1024)
        )
    return {
        "filename": os.path.basename(filename or ""),
        "kind": suffix.lstrip("."),
        "text": text,
        "chars": len(text),
        "pages": pages,
        "note": note,
    }
