"""
Document preprocessing before an LLM call. The goal is always the cheapest
representation that preserves enough fidelity to extract fields correctly:

- .txt              -> sent as-is (already the cheapest possible form)
- .docx             -> text extracted (paragraphs + tables), sent as text
- .xlsx             -> cell data extracted, sent as text
- .pdf, has a text layer   -> text extracted, sent as text (usually cheaper
                              than Claude's document/vision tokenization)
- .pdf, no text layer      -> sent as the native PDF for vision (a scanned
                              document has no text to extract — this is the
                              one case vision is actually required)

Every path collapses down to exactly two shapes an LLMProvider needs to
handle: "text/plain" or "application/pdf". Adding a new file type later
means adding one branch here, not touching any LLMProvider implementation.
"""
import io
import re

import openpyxl
import pypdf
from docx import Document as DocxDocument

# Below this many extracted characters, treat a PDF as having no usable text
# layer (a scan) rather than trusting a handful of stray characters.
_MIN_EXTRACTABLE_PDF_TEXT_CHARS = 20

_DOCX_CONTENT_TYPES = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_XLSX_CONTENT_TYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


def _clean_text(text: str) -> str:
    """Collapse repeated blank lines/trailing whitespace — free token savings, no quality loss."""
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pdf_text(content: bytes) -> str:
    reader = pypdf.PdfReader(io.BytesIO(content))
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _extract_docx_text(content: bytes) -> str:
    doc = DocxDocument(io.BytesIO(content))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def _extract_xlsx_text(content: bytes) -> str:
    workbook = openpyxl.load_workbook(io.BytesIO(content), data_only=True, read_only=True)
    parts = []
    for sheet in workbook.worksheets:
        parts.append(f"# Sheet: {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            if any(cell is not None for cell in row):
                parts.append(" | ".join("" if c is None else str(c) for c in row))
    return "\n".join(parts)


def prepare_document_for_llm(
    content: bytes, content_type: str, filename: str
) -> tuple[bytes, str]:
    """
    Returns (content_to_send, effective_content_type). effective_content_type
    is always "text/plain" or "application/pdf" — the only two shapes
    LLMProvider implementations need to accept.
    """
    lower_name = filename.lower()

    if content_type == "text/plain" or lower_name.endswith(".txt"):
        return content, "text/plain"

    if content_type in _DOCX_CONTENT_TYPES or lower_name.endswith(".docx"):
        text = _clean_text(_extract_docx_text(content))
        return text.encode(), "text/plain"

    if content_type in _XLSX_CONTENT_TYPES or lower_name.endswith(".xlsx"):
        text = _clean_text(_extract_xlsx_text(content))
        return text.encode(), "text/plain"

    if content_type == "application/pdf" or lower_name.endswith(".pdf"):
        text = _clean_text(_extract_pdf_text(content))
        if len(text) >= _MIN_EXTRACTABLE_PDF_TEXT_CHARS:
            return text.encode(), "text/plain"
        return content, "application/pdf"  # scanned/image-only PDF — needs vision

    # Unknown type — pass through unchanged; the provider will reject it if it can't handle it.
    return content, content_type
