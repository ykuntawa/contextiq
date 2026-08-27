"""Tests for the pure matching logic in app/services/duplicate_detection.py."""
from app.services.duplicate_detection import _records_match


def test_exact_match_on_all_fields():
    new = {"vendor_id": "VEND-4821", "po_number": "PO-2026-04471", "total": "11900.0"}
    candidate = {"vendor_id": "VEND-4821", "po_number": "PO-2026-04471", "total": "11900.0"}
    assert _records_match(new, candidate, ["vendor_id", "po_number", "total"]) is True


def test_one_differing_field_means_no_match():
    new = {"vendor_id": "VEND-4821", "po_number": "PO-2026-04471", "total": "11900.0"}
    candidate = {"vendor_id": "VEND-4821", "po_number": "PO-2026-04471", "total": "12000.0"}
    assert _records_match(new, candidate, ["vendor_id", "po_number", "total"]) is False


def test_missing_field_on_either_side_means_no_match():
    new = {"vendor_id": "VEND-4821", "po_number": "PO-2026-04471"}
    candidate = {"vendor_id": "VEND-4821", "po_number": "PO-2026-04471", "total": "11900.0"}
    assert _records_match(new, candidate, ["vendor_id", "po_number", "total"]) is False


def test_empty_match_field_list_never_matches():
    new = {"vendor_id": "VEND-4821"}
    candidate = {"vendor_id": "VEND-4821"}
    assert _records_match(new, candidate, []) is False


def test_whitespace_is_normalized():
    new = {"total": " 11900.0 "}
    candidate = {"total": "11900.0"}
    assert _records_match(new, candidate, ["total"]) is True
