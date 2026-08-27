"""Tests for LLM-bound document preprocessing (app/services/documents.py)."""
import io

import openpyxl
from docx import Document as DocxDocument
from pypdf import PdfWriter
from pypdf.generic import DictionaryObject, NameObject, NumberObject, StreamObject

from app.services.documents import prepare_document_for_llm


def _make_text_pdf_bytes(text: str) -> bytes:
    """A real, structurally valid single-page PDF with a genuine text layer, built via pypdf's own writer/object model (avoids hand-rolling PDF byte offsets)."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)

    content = f"BT /Helv 18 Tf 10 100 Td ({text}) Tj ET"
    stream = StreamObject()
    stream.set_data(content.encode())
    stream[NameObject("/Length")] = NumberObject(len(content))
    content_ref = writer._add_object(stream)

    font = DictionaryObject()
    font[NameObject("/Type")] = NameObject("/Font")
    font[NameObject("/Subtype")] = NameObject("/Type1")
    font[NameObject("/BaseFont")] = NameObject("/Helvetica")
    font_ref = writer._add_object(font)

    resources = DictionaryObject()
    font_dict = DictionaryObject()
    font_dict[NameObject("/Helv")] = font_ref
    resources[NameObject("/Font")] = font_dict

    page[NameObject("/Contents")] = content_ref
    page[NameObject("/Resources")] = resources

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _make_blank_pdf_bytes() -> bytes:
    """A real, structurally valid PDF with a page but no text layer at all — simulates a scan."""
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_txt_passes_through_unchanged():
    content, content_type = prepare_document_for_llm(b"raw text content", "text/plain", "notes.txt")

    assert content == b"raw text content"
    assert content_type == "text/plain"


def test_txt_detected_by_extension_even_with_generic_content_type():
    content, content_type = prepare_document_for_llm(
        b"raw text content", "application/octet-stream", "notes.txt"
    )

    assert content == b"raw text content"
    assert content_type == "text/plain"


def test_docx_extracts_paragraphs_and_tables_as_text():
    doc = DocxDocument()
    doc.add_paragraph("Vendor: Northwind Networks")
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "unit_price"
    table.rows[0].cells[1].text = "125.00"
    buf = io.BytesIO()
    doc.save(buf)

    content, content_type = prepare_document_for_llm(
        buf.getvalue(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "contract.docx",
    )

    assert content_type == "text/plain"
    text = content.decode()
    assert "Vendor: Northwind Networks" in text
    assert "unit_price" in text
    assert "125.00" in text


def test_xlsx_extracts_cell_values_as_text():
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Invoice"
    sheet.append(["line_item", "quantity", "unit_price"])
    sheet.append(["Widget A", 10, 5.5])
    buf = io.BytesIO()
    workbook.save(buf)

    content, content_type = prepare_document_for_llm(
        buf.getvalue(),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "invoice.xlsx",
    )

    assert content_type == "text/plain"
    text = content.decode()
    assert "Sheet: Invoice" in text
    assert "Widget A" in text
    assert "5.5" in text


def test_pdf_with_text_layer_is_extracted_to_text():
    pdf_bytes = _make_text_pdf_bytes("Vendor Contract - Northwind Networks Inc")

    content, content_type = prepare_document_for_llm(pdf_bytes, "application/pdf", "sample.pdf")

    assert content_type == "text/plain"
    assert "Vendor Contract - Northwind Networks Inc" in content.decode()


def test_scanned_pdf_falls_back_to_native_pdf_for_vision():
    blank_pdf = _make_blank_pdf_bytes()

    content, content_type = prepare_document_for_llm(blank_pdf, "application/pdf", "scan.pdf")

    assert content_type == "application/pdf"
    assert content == blank_pdf
