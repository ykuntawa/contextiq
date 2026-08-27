"""
Generate a realistic sample Invoice PDF, referencing the same vendor and PO
as the existing sample documents (Sterling Components Inc. / VEND-4821 /
PO-2026-04471) so Invoice/PO/Contract link up for reasoning once Insight
generation exists — deliberately billed at $14.00/unit against a PO that
was $12.75/unit, so there's a real, catchable overcharge once that check
exists, not just clean matching data. Built via pypdf's object model
directly, same approach as the other two sample documents.
"""
from pypdf import PdfWriter
from pypdf.generic import (
    ContentStream,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

LINES = [
    ("Header", "STERLING COMPONENTS INC."),
    ("Header", "Invoice"),
    ("Blank", ""),
    ("Field", "Invoice Number: INV-88213"),
    ("Field", "Issue Date: April 20, 2026"),
    ("Field", "Due Date: June 4, 2026"),
    ("Field", "PO Number: PO-2026-04471"),
    ("Blank", ""),
    ("Section", "Bill To"),
    ("Field", "Vendor Name: Sterling Components Inc."),
    ("Field", "Vendor ID: VEND-4821"),
    ("Blank", ""),
    ("Section", "Line Items"),
    ("Field", "Item: Precision aluminum housing units, model SC-220"),
    ("Field", "Quantity: 850 units"),
    ("Field", "Unit Price: $14.00"),
    ("Field", "Total: $11,900.00"),
    ("Blank", ""),
    ("Section", "Payment"),
    ("Field", "Payment Terms: Net 45"),
    ("Field", "Remit to: billing@sterlingcomponents.example.com"),
]

FONT_SIZE = {"Header": 14, "Section": 11, "Field": 10, "Blank": 10}
FONT_NAME = {"Header": "/F2", "Section": "/F2", "Field": "/F1", "Blank": "/F1"}
LINE_GAP = {"Header": 20, "Section": 22, "Field": 16, "Blank": 10}


def main():
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)

    font1 = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font2 = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica-Bold"),
    })
    font1_ref = writer._add_object(font1)
    font2_ref = writer._add_object(font2)

    resources = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): font1_ref,
            NameObject("/F2"): font2_ref,
        })
    })
    page[NameObject("/Resources")] = resources

    stream = ContentStream(None, writer)
    ops: list[tuple] = [((), b"BT")]
    y = 760
    x = 60
    for kind, text in LINES:
        y -= LINE_GAP[kind]
        if not text:
            continue
        ops.append(((NameObject(FONT_NAME[kind]), NumberObject(FONT_SIZE[kind])), b"Tf"))
        ops.append(((NumberObject(x), NumberObject(y)), b"Td"))
        ops.append(((TextStringObject(text),), b"Tj"))
        ops.append(((NumberObject(-x), NumberObject(-y)), b"Td"))
    ops.append(((), b"ET"))
    stream.operations = ops

    content_ref = writer._add_object(stream)
    page[NameObject("/Contents")] = content_ref

    out_path = "/Users/yogesh/Desktop/sample_invoice.pdf"
    with open(out_path, "wb") as f:
        writer.write(f)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
