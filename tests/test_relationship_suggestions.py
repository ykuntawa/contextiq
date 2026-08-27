"""Unit tests for AI-suggested relationship scoring (pure function, no DB)."""
from app.services.relationship_suggestions import suggest_best_match


def test_suggests_best_match_when_values_genuinely_overlap():
    """Fields with different names but overlapping values are still matched — scoring is value-based, not name-based."""
    source_samples = {
        "vendor_name": ["Sterling Components Inc.", "Acme Corp"],
        "vendor_id": ["VEND-4821", "VEND-9911"],
    }
    target_samples = {
        "affected_ci_vendor_id": ["VEND-4821", "VEND-9911", "VEND-1000"],
        "category": ["Network", "Integration"],
    }

    result = suggest_best_match(source_samples, target_samples)

    assert result is not None
    source_field, target_field, confidence = result
    assert source_field == "vendor_id"
    assert target_field == "affected_ci_vendor_id"
    assert confidence == 1.0


def test_no_suggestion_when_nothing_overlaps():
    """No field pair shares any values — nothing clears the threshold, no suggestion made."""
    source_samples = {
        "vendor_name": ["Sterling Components Inc."],
        "quantity": ["850"],
    }
    target_samples = {
        "category": ["Network"],
        "priority": ["High"],
    }

    result = suggest_best_match(source_samples, target_samples)

    assert result is None


def test_no_suggestion_when_overlap_below_threshold():
    """Some accidental overlap exists but it's too weak to be a real match — must not clear the default threshold."""
    source_samples = {"code": ["A1", "A2", "A3", "A4"]}
    target_samples = {"code": ["A1", "B2", "B3", "B4"]}

    result = suggest_best_match(source_samples, target_samples)

    assert result is None
