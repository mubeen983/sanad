"""Text extraction for PDF, Word, plain text, Markdown, CSV, HTML and images.

Every extractor returns a list of `Page` objects so that answers can cite a location.
PDFs keep their real page numbers; other formats are split into numbered sections.
Scanned PDF pages and images are transcribed with an OCR call to a vision model.
"""
from __future__ import annotations

import csv
import html
import io
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import config, llm


class ExtractionError(Exception):
    """Raised with a user-facing message when a file cannot be read."""


@dataclass
class Page:
    number: int
    text: str
    ocr: bool = False


@dataclass
class Extracted:
    pages: list[Page]
    kind: str  # pdf | docx | text | image
    location_label: str  # "Page" or "Section"
    page_count: int
    ocr_pages: int = 0
    warnings: list[str] = field(default_factory=list)
    title: str | None = None


_ARABIC_PRESENTATION = re.compile(r"[ﭐ-﷿ﹰ-﻿]")


def clean_text(text: str) -> str:
    if not text:
        return ""
    # NFKC turns ligatures (ﬀ) and Arabic/Urdu presentation forms (common in PDFs) into normal letters
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\x00", "").replace("­", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # de-hyphenate line breaks
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


_URDU_COMMON = {"کی", "کا", "کے", "ہے", "میں", "اور", "سے", "کو", "نے", "ہیں", "یہ", "پر", "ایک", "کہ", "تھا", "گیا", "بھی", "لیے"}
_ARABIC_CHARS = re.compile(r"[\u0600-\u06FF\u0750-\u077F]")
_EXPECTED = re.compile(r"[\u0600-\u06FF\u0750-\u077FA-Za-z0-9\s.,;:!?'\"()\[\]{}%/&@#*+=<>|_~^$€£₨-]")


def looks_garbled(text: str) -> bool:
    """Detect broken text layers, e.g. Urdu PDFs whose fonts lack a proper Unicode mapping.

    Signs: many unexpected characters (Cyrillic/combining marks mixed into Arabic script), or Arabic-script text
    in which almost none of the most common Urdu words appear (glyphs stored in visual/reversed order).
    """
    sample = re.sub(r"\s+", " ", text)[:4000]
    if len(sample) < 40:
        return False
    arabic = len(_ARABIC_CHARS.findall(sample))
    if arabic < 20:
        return False
    unexpected = sum(1 for ch in sample if not _EXPECTED.match(ch) and not unicodedata.category(ch).startswith("P"))
    if unexpected / len(sample) > 0.04:
        return True
    words = re.findall(r"[\u0600-\u06FF]+", sample)
    if len(words) >= 15:
        common = sum(1 for w in words if w in _URDU_COMMON)
        if common / len(words) < 0.03:
            return True
    return False


def _group_into_sections(blocks: list[str], target_chars: int = 3000) -> list[Page]:
    """Group paragraphs into numbered sections of roughly `target_chars` characters."""
    pages: list[Page] = []
    buf: list[str] = []
    size = 0
    for block in blocks:
        block = block.strip()
        if not block:
            continue
        if size + len(block) > target_chars and buf:
            pages.append(Page(len(pages) + 1, clean_text("\n\n".join(buf))))
            buf, size = [], 0
        buf.append(block)
        size += len(block)
    if buf:
        pages.append(Page(len(pages) + 1, clean_text("\n\n".join(buf))))
    return pages


def _line_key(line: str) -> str:
    """Normalise a line for header/footer detection: page numbers and digits vary from page to page."""
    return re.sub(r"\d+", "#", re.sub(r"\s+", " ", line.strip().lower()))


def strip_running_headers(pages: list[Page], edge_keys: list[set[str]] | None = None, edge_lines: int = 3) -> int:
    """Remove lines that repeat in the page margins of many pages (running headers, footers, page numbers).

    They add noise to every passage of a long report and pull irrelevant pages into search results.
    `edge_keys` (optional) gives, per page, the normalised text of blocks found in the top/bottom margin;
    without it the first and last few lines of each page are used.
    Returns the number of distinct repeated lines removed.
    """
    from collections import Counter

    text_pages = [(i, p) for i, p in enumerate(pages) if p.text.strip() and not p.ocr]
    if len(text_pages) < 4:
        return 0
    counts: Counter = Counter()
    for i, p in text_pages:
        lines = [l for l in p.text.split("\n") if l.strip()]
        keys = set(_line_key(l) for l in lines[:edge_lines] + lines[-edge_lines:])
        if edge_keys is not None and i < len(edge_keys):
            keys |= edge_keys[i]
        counts.update(k for k in keys if k)
    threshold = max(3, int(len(text_pages) * 0.2))

    def header_like(k: str) -> bool:
        words = [w for w in re.findall(r"[^\W\d_]+", k) if w not in ("page", "of", "p", "pg")]
        return not words or len(words) >= 3  # page numbers, or a title/header line (not short labels like "Table 1.1")

    repeated = {k for k, n in counts.items() if n >= threshold and len(k) <= 80 and header_like(k)}
    if not repeated:
        return 0
    for _, p in text_pages:
        kept = [l for l in p.text.split("\n") if _line_key(l) not in repeated]
        if any(l.strip() for l in kept):  # never empty a page
            p.text = clean_text("\n".join(kept))
    return len(repeated)


def _margin_keys(page, margin: float = 0.08) -> set[str]:
    """Normalised lines of text blocks that sit in the top or bottom margin of a PDF page."""
    h = page.rect.height
    keys = set()
    for x0, y0, x1, y1, text, *_ in page.get_text("blocks"):
        if y1 <= h * margin or y0 >= h * (1 - margin):
            for line in text.split("\n"):
                k = _line_key(clean_text(line))
                if k:
                    keys.add(k)
    return keys


def extract_pdf(path: Path) -> Extracted:
    import pymupdf

    try:
        doc = pymupdf.open(path)
    except Exception as exc:  # corrupt / not a PDF
        raise ExtractionError("This PDF is damaged or is not a valid PDF file.") from exc
    if doc.needs_pass:
        raise ExtractionError("This PDF is password-protected. Remove the password and upload it again.")
    if doc.page_count == 0:
        raise ExtractionError("This PDF has no pages.")

    pages: list[Page] = []
    warnings: list[str] = []
    margins: list[set[str]] = []
    ocr_used = 0
    for i, page in enumerate(doc):
        margins.append(_margin_keys(page))
        text = clean_text(page.get_text("text"))  # PDF reading order keeps multi-column pages intact
        blank = len(re.sub(r"\s", "", text)) < 25 and bool(page.get_images() or page.get_drawings())
        garbled = looks_garbled(text)
        needs_ocr = blank or garbled
        if needs_ocr:
            if ocr_used < config.MAX_OCR_PAGES:
                pix = page.get_pixmap(dpi=170)
                try:
                    text = clean_text(llm.ocr_image(pix.tobytes("png")))
                    ocr_used += 1
                    if garbled and not blank:
                        warnings.append(f"Page {i + 1} had an unreadable text layer and was read with OCR instead.")
                    pages.append(Page(i + 1, text, ocr=True))
                    continue
                except Exception as exc:
                    warnings.append(f"OCR failed on page {i + 1}: {llm.friendly_error(exc)}")
            elif ocr_used == config.MAX_OCR_PAGES:
                warnings.append(f"Only the first {config.MAX_OCR_PAGES} scanned pages were read with OCR.")
                ocr_used += 1
        pages.append(Page(i + 1, text))

    strip_running_headers(pages, margins)
    title = (doc.metadata or {}).get("title") or None
    count = doc.page_count
    doc.close()
    return Extracted(pages, "pdf", "Page", count, min(ocr_used, config.MAX_OCR_PAGES), warnings, title)


def extract_docx(path: Path) -> Extracted:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise ExtractionError("This Word file is damaged or is not a .docx file (old .doc files are not supported).") from exc

    blocks: list[str] = []
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, document)
            text = para.text.strip()
            if not text:
                continue
            style = (para.style.name or "").lower() if para.style is not None else ""
            if style.startswith("heading"):
                level = re.sub(r"\D", "", style) or "2"
                text = "#" * min(int(level), 6) + " " + text
            elif "list" in style:
                text = "- " + text
            blocks.append(text)
        elif tag == "tbl":
            table = Table(child, document)
            rows = []
            for r in table.rows:
                cells = [c.text.strip().replace("\n", " ").replace("|", "/") for c in r.cells]
                rows.append("| " + " | ".join(cells) + " |")
            if rows:
                ncols = rows[0].count("|") - 1
                rows.insert(1, "|" + " --- |" * ncols)
                blocks.append("\n".join(rows))
    pages = _group_into_sections(blocks)
    title = document.core_properties.title or None
    return Extracted(pages, "docx", "Section", len(pages), title=title)


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1256", "latin-1"):
        try:
            text = raw.decode(enc)
            if enc == "utf-16" and not raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
                continue
            return text
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def extract_text(path: Path) -> Extracted:
    text = _decode(path.read_bytes())
    suffix = path.suffix.lower()
    if suffix in (".html", ".htm"):
        text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
        text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</h\d>|</li>|</tr>", "\n", text)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    elif suffix == ".csv":
        rows = list(csv.reader(io.StringIO(text)))
        if rows:
            header = rows[0]
            lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
            lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
            # Repeat header every 40 rows so each section stays self-describing
            blocks = []
            for i in range(2, len(lines), 40):
                blocks.append("\n".join(lines[:2] + lines[i : i + 40]))
            pages = _group_into_sections(blocks or ["\n".join(lines)])
            return Extracted(pages, "text", "Section", len(pages))
    blocks = re.split(r"\n\s*\n", text)
    pages = _group_into_sections(blocks)
    return Extracted(pages, "text", "Section", len(pages))


def extract_image(path: Path) -> Extracted:
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}[path.suffix.lower()]
    try:
        text = clean_text(llm.ocr_image(path.read_bytes(), mime))
    except Exception as exc:
        raise ExtractionError(f"Could not read text from this image: {llm.friendly_error(exc)}") from exc
    return Extracted([Page(1, text, ocr=True)], "image", "Page", 1, ocr_pages=1)


def extract(path: Path) -> Extracted:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        result = extract_pdf(path)
    elif suffix == ".docx":
        result = extract_docx(path)
    elif suffix in (".txt", ".md", ".csv", ".html", ".htm"):
        result = extract_text(path)
    elif suffix in (".png", ".jpg", ".jpeg", ".webp"):
        result = extract_image(path)
    else:
        raise ExtractionError(f"Files of type {suffix or 'unknown'} are not supported.")

    total = sum(len(p.text.strip()) for p in result.pages)
    if total < 20:
        raise ExtractionError("No readable text was found in this file. If it is a scan, try a clearer copy.")
    return result
