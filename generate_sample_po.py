"""
Generate a realistic sample Purchase Order PDF for testing the PO Approval
Application's extraction pipeline. Built directly via pypdf's object model
(PdfWriter + a raw content stream using the standard Helvetica font) rather
than a hand-rolled byte PDF — the same approach used for the earlier sample
vendor contract, after a hand-rolled attempt turned out to have an invalid
xref table.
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
    ("Header", "Purchase Order"),
    ("Blank", ""),
    ("Field", "PO Number: PO-2026-04471"),
    ("Field", "Issue Date: March 3, 2026"),
    ("Field", "Requested By: Dana Whitfield, Procurement"),
    ("Blank", ""),
    ("Section", "Vendor"),
    ("Field", "Vendor Name: Sterling Components Inc."),
    ("Field", "Vendor ID: VEND-4821"),
    ("Field", "Vendor Contact: billing@sterlingcomponents.com"),
    ("Blank", ""),
    ("Section", "Order Details"),
    ("Field", "Item Description: Precision aluminum housing units, model SC-220"),
    ("Field", "Quantity: 850 units"),
    ("Field", "Unit Price: $12.75"),
    ("Field", "Total PO Value: $10,837.50"),
    ("Blank", ""),
    ("Section", "Delivery & Terms"),
    ("Field", "Requested Delivery Date: April 15, 2026"),
    ("Field", "Delivery Location: Acme Manufacturing, Dock 4, Columbus OH"),
    ("Field", "Payment Terms: Net 45"),
    ("Field", "Shipping Terms: FOB Origin"),
    ("Blank", ""),
    ("Section", "Approval"),
    ("Field", "Status: Pending Manager Approval"),
    ("Field", "Approval Threshold: Purchase orders over $10,000 require AP Manager sign-off"),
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

    out_path = "/Users/yogesh/Desktop/sample_purchase_order.pdf"
    with open(out_path, "wb") as f:
        writer.write(f)
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
