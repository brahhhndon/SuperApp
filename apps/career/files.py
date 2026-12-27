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

import codecs
import io
import logging
import os
import re
import time
import zipfile
from typing import Any, Dict, List, Tuple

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

# Where reading stops. MAX_BYTES bounds the file, not what is inside it: a few
# compressed megabytes can hold hundreds of times that in text, and pypdf can
# spend minutes on a drawing-heavy page set. What was left out is always said
# (`note`), never dropped in silence. The time is checked between pages and
# blocks, so one very slow page can still run past it.
MAX_CHARS = 1_000_000
MAX_READ_PAGES = 1000
MAX_SECONDS = 20
MAX_UNZIPPED_BYTES = 200 * 1024 * 1024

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


class _Budget:
    """Counts what has been read, and says when to stop."""

    def __init__(self) -> None:
        self.chars = 0
        self.until = time.monotonic() + MAX_SECONDS

    def spent(self) -> bool:
        return self.chars > MAX_CHARS or time.monotonic() > self.until


def _docx(data: bytes) -> Tuple[str, str]:
    """(paragraphs and table cells in document order, what was left out).

    Tables matter: a résumé laid out in an invisible table is common enough
    that ignoring them silently drops half of some documents. In order matters
    too: read after every paragraph, a table's bullets landed under the last
    job on the page rather than their own.
    """
    try:
        import docx                       # noqa: PLC0415 - only when needed
    except ImportError as exc:            # pragma: no cover - present in the image
        raise FileError("Word support is not installed here") from exc

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as packed:
            unpacked = sum(item.file_size for item in packed.infolist())
        if unpacked <= MAX_UNZIPPED_BYTES:
            document = docx.Document(io.BytesIO(data))
    except Exception as exc:              # noqa: BLE001 - any parse failure reads the same
        raise FileError(
            "that .docx could not be opened — if it came from an old version of "
            "Word, open it and Save As .docx again"
        ) from exc
    if unpacked > MAX_UNZIPPED_BYTES:
        raise FileError(
            "that .docx unpacks to {:,}MB, which is too much to read here — paste the "
            "text instead".format(unpacked // 1024 // 1024))

    budget = _Budget()
    lines: List[str] = []
    # A merged cell is handed back once for each column it spans.
    seen: set = set()

    def walk(container: Any) -> bool:
        """Whether it read everything there was."""
        for block in container.iter_inner_content():
            if budget.spent():
                return False
            if hasattr(block, "rows"):
                for row in block.rows:
                    for cell in row.cells:
                        if cell._tc in seen:
                            continue
                        seen.add(cell._tc)
                        if budget.spent() or not walk(cell):
                            return False
            else:
                budget.chars += len(block.text)
                lines.extend(part.strip() for part in block.text.splitlines())
        return True

    whole = walk(document)
    return ("\n".join(line for line in lines if line),
            "" if whole else "That document is very long, so only the first part of it was read.")


def _pdf(data: bytes) -> Tuple[str, str, int]:
    """(the text, what was left out, how many pages the file has)."""
    try:
        from pypdf import PdfReader       # noqa: PLC0415 - only when needed
    except ImportError as exc:            # pragma: no cover - present in the image
        raise FileError("PDF support is not installed here") from exc

    budget = _Budget()
    pages: List[str] = []
    try:
        reader = PdfReader(io.BytesIO(data))
        count = len(reader.pages)
        for page in reader.pages:
            if budget.spent() or len(pages) >= MAX_READ_PAGES:
                break
            pages.append(page.extract_text() or "")
            budget.chars += len(pages[-1])
    except Exception as exc:              # noqa: BLE001
        raise FileError("that PDF could not be read: {}".format(exc)) from exc

    note = ""
    if len(pages) < count:
        note = "Only the first {:,} of that PDF's {:,} pages were read.".format(len(pages), count)
    # Page-joined with a blank line, so a bullet ending one page and a heading
    # starting the next do not become one line.
    return "\n\n".join(page.strip() for page in pages if page.strip()), note, count


def _plain(data: bytes) -> Tuple[str, str]:
    """Text, as UTF-16 when a byte-order mark says so, else UTF-8, else Windows'.

    UTF-16 is never guessed: almost any even number of bytes decodes as it, so
    trying it second turned an ordinary Windows file with one curly quote into
    a page of Chinese characters, every one of them printable.

    The last of them is the catch: with replacement it decodes *any* byte
    sequence, so a binary file renamed `.txt` comes back as a page of control
    characters rather than as an error — so the check is on what came out, not
    on whether decoding threw.
    """
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = data.decode("utf-16", errors="replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")

    printable = sum(1 for c in text if (c.isprintable() and c != "\ufffd") or c in "\n\r\t")
    if text and printable / len(text) < 0.85:
        raise FileError(
            "that does not look like text — it decoded to mostly control "
            "characters, which usually means the file is something else with a "
            ".txt name on it")
    if len(text) > MAX_CHARS:
        return text[:MAX_CHARS], "Only the first {:,} of that file's {:,} characters were read.".format(
            MAX_CHARS, len(text))
    return text, ""


# A PDF has pages to count as well, so `read` calls `_pdf` itself.
READERS = {
    ".docx": _docx,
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
    know: that only part of it was read, or that a scanned PDF gave no text,
    which is indistinguishable from "the file was empty" downstream.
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

    pages = None
    if suffix == ".pdf":
        raw, note, pages = _pdf(data)
    elif suffix in READERS:
        raw, note = READERS[suffix](data)
    else:
        raise FileError(
            "{} is not a kind of file this reads — PDF, .docx, .txt, .md, .vtt "
            "and .srt are".format(suffix or "that"))

    text = _tidy(raw)
    if len(text) < MIN_USEFUL_CHARS and len(data) > SUSPICIOUS_ABOVE_BYTES:
        # Added to what was left out, not in place of it.
        note = (note + " " if note else "") + (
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
