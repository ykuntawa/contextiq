"""
Generate a realistic sample Vendor Contract PDF, referencing the same
vendor (Sterling Components Inc. / VEND-4821) as the existing sample PO
so Invoice/PO/Contract link up for reasoning once Insight generation
exists — the original sample contract used a different vendor (Bright
Path Logistics), which wouldn't join to anything. Built via pypdf's
object model directly, same approach as generate_sample_po.py.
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
    ("Header", "ACME MANUFACTURING CORP"),
    ("Header", "Vendor Contract Agreement"),
    ("Blank", ""),
    ("Field", "Vendor Name: Sterling Components Inc."),
    ("Field", "Vendor ID: VEND-4821"),
    ("Field", "Effective Date: January 1, 2026"),
    ("Field", "Expiration Date: December 31, 2026"),
    ("Field", "Contract Value: $150,000.00"),
    ("Field", "Payment Terms: Net 45"),
    ("Field", "SLA P0 (Critical) Response Hours: 4"),
    ("Field", "SLA P1 (High) Response Hours: 168"),
    ("Field", "SLA P2 (Standard) Response Hours: 336"),
    ("Field", "Penalty Rate: 5% discount per SLA breach incident"),
    ("Field", "Escalation Contact: contracts@sterlingcomponents.example.com"),
    ("Field", "Governing Law: State of Ohio"),
    ("Blank", ""),
    ("Section", "Scope"),
    ("Field", "Vendor shall supply precision aluminum housing units and"),
    ("Field", "related components per purchase orders issued under this"),
    ("Field", "Agreement."),
    ("Blank", ""),
    ("Section", "Service Level Agreement"),
    ("Field", "Vendor shall resolve incidents within the SLA Response Hours"),
    ("Field", "for the applicable priority tier specified above. Failure to"),
    ("Field", "meet the applicable tier entitles Customer to the Penalty Rate"),
    ("Field", "discount specified above, applied to the next invoice following"),
    ("Field", "the breach."),
    ("Blank", ""),
    ("Section", "Payment"),
    ("Field", "Customer shall pay Vendor per the Payment Terms above."),
    ("Field", "Invoices not disputed within 15 business days are deemed"),
    ("Field", "accepted."),
]

FONT_SIZE = {"Header": 14, "Section": 11, "Field": 10, "Blank": 10}
FONT_NAME = {"Header": "/F2", "Section": "/F2", "Field": "/F1", "Blank": "/F1"}
LINE_GAP = {"Header": 20, "Section": 22, "Field": 15, "Blank": 8}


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

    out_path = "/Users/yogesh/Desktop/sample_vendor_contract.pdf"
    with open(out_path, "wb") as f:
        writer.write(f)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
