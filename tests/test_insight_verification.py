"""
Unit tests for the Python verification pass (pure functions, no DB) — the
hybrid LLM+Python design's actual safety net. Every case here mirrors a
real failure mode observed live during this project: a citation matching
real data, a citation quietly wrong, and a computation whose final number
doesn't match its own operands (the exact class of error seen repeatedly
when testing elapsed-hours calculations against real timestamps).
"""
from app.llm.protocol import InsightCitation, InsightComputation, InsightDraft
from app.services.insight_verification import verify_insight

SOURCE_RECORD = {
    "invoice_number": "INV-88213",
    "unit_price": "14.0",
    "quantity": "850",
}

ADDITIONAL_CONTEXT = {
    "Purchase_Order": [{"po_number": "PO-2026-04471", "unit_price": "12.75", "quantity": "850"}],
}


def test_verified_when_citations_and_computation_are_all_correct():
    draft = InsightDraft(
        claim="The invoice unit_price differs from the PO unit_price by 1.25.",
        severity="high",
        citations=[
            InsightCitation(source="invoice", field="unit_price", value="14.0"),
            InsightCitation(source="Purchase_Order", field="unit_price", value="12.75"),
        ],
        computation=InsightComputation(operation="numeric_difference", operands=["14.0", "12.75"], result=1.25),
        input_tokens=100,
        output_tokens=50,
    )

    result = verify_insight(draft, SOURCE_RECORD, "Invoice", ADDITIONAL_CONTEXT)

    assert result.verified is True


def test_rejected_when_a_citation_does_not_match_real_data():
    """A hallucinated citation — the field is real but the claimed value isn't what's actually there."""
    draft = InsightDraft(
        claim="The invoice unit_price is 99.99.",
        severity="high",
        citations=[InsightCitation(source="invoice", field="unit_price", value="99.99")],
        computation=None,
        input_tokens=100,
        output_tokens=50,
    )

    result = verify_insight(draft, SOURCE_RECORD, "Invoice", ADDITIONAL_CONTEXT)

    assert result.verified is False
    assert "99.99" in result.reason


def test_rejected_when_citation_field_does_not_exist():
    draft = InsightDraft(
        claim="The invoice has a discount_code of ABC.",
        severity="low",
        citations=[InsightCitation(source="invoice", field="discount_code", value="ABC")],
        computation=None,
        input_tokens=100,
        output_tokens=50,
    )

    result = verify_insight(draft, SOURCE_RECORD, "Invoice", ADDITIONAL_CONTEXT)

    assert result.verified is False


def test_rejected_when_no_citations_given():
    draft = InsightDraft(
        claim="Something is wrong.", severity="high", citations=[], computation=None,
        input_tokens=100, output_tokens=50,
    )

    result = verify_insight(draft, SOURCE_RECORD, "Invoice", ADDITIONAL_CONTEXT)

    assert result.verified is False


def test_rejected_when_computation_result_does_not_match_real_arithmetic():
    """Mirrors the actual bug observed live: citations correct, but the claimed result doesn't match the operands."""
    draft = InsightDraft(
        claim="The invoice unit_price differs from the PO unit_price by 5.00.",
        severity="high",
        citations=[
            InsightCitation(source="invoice", field="unit_price", value="14.0"),
            InsightCitation(source="Purchase_Order", field="unit_price", value="12.75"),
        ],
        computation=InsightComputation(operation="numeric_difference", operands=["14.0", "12.75"], result=5.00),
        input_tokens=100,
        output_tokens=50,
    )

    result = verify_insight(draft, SOURCE_RECORD, "Invoice", ADDITIONAL_CONTEXT)

    assert result.verified is False
    assert "1.25" in result.reason  # the real answer, surfaced in the rejection reason


def test_rejected_when_computation_operand_was_not_actually_cited():
    """A computation can't invent numbers that weren't part of the claim's own grounded citations."""
    draft = InsightDraft(
        claim="Some difference.",
        severity="medium",
        citations=[InsightCitation(source="invoice", field="unit_price", value="14.0")],
        computation=InsightComputation(operation="numeric_difference", operands=["14.0", "999.0"], result=985.0),
        input_tokens=100,
        output_tokens=50,
    )

    result = verify_insight(draft, SOURCE_RECORD, "Invoice", ADDITIONAL_CONTEXT)

    assert result.verified is False


def test_elapsed_hours_computation_verified_against_real_timestamps():
    """Directly mirrors the real SLA-breach scenario: two ISO timestamps, elapsed hours re-computed independently."""
    incident_record = {"opened_at": "2026-04-08T11:20:00Z", "resolved_at": "2026-04-17T09:00:00Z"}
    draft = InsightDraft(
        claim="The incident took 213.67 hours to resolve.",
        severity="high",
        citations=[
            InsightCitation(source="Incident", field="opened_at", value="2026-04-08T11:20:00Z"),
            InsightCitation(source="Incident", field="resolved_at", value="2026-04-17T09:00:00Z"),
        ],
        computation=InsightComputation(
            operation="elapsed_hours",
            operands=["2026-04-08T11:20:00Z", "2026-04-17T09:00:00Z"],
            result=213.67,
        ),
        input_tokens=100,
        output_tokens=50,
    )

    result = verify_insight(draft, {}, "Vendor_Contract", {"Incident": [incident_record]})

    assert result.verified is True


def test_elapsed_hours_computation_rejected_when_wrong_like_the_real_observed_bug():
    """The exact class of error observed four separate times live: right citations, wrong elapsed-hours arithmetic."""
    incident_record = {"opened_at": "2026-04-08T11:20:00Z", "resolved_at": "2026-04-17T09:00:00Z"}
    draft = InsightDraft(
        claim="The incident took 234.67 hours to resolve.",
        severity="high",
        citations=[
            InsightCitation(source="Incident", field="opened_at", value="2026-04-08T11:20:00Z"),
            InsightCitation(source="Incident", field="resolved_at", value="2026-04-17T09:00:00Z"),
        ],
        computation=InsightComputation(
            operation="elapsed_hours",
            operands=["2026-04-08T11:20:00Z", "2026-04-17T09:00:00Z"],
            result=234.67,
        ),
        input_tokens=100,
        output_tokens=50,
    )

    result = verify_insight(draft, {}, "Vendor_Contract", {"Incident": [incident_record]})

    assert result.verified is False
    assert "213.67" in result.reason


def test_rejected_when_claim_text_states_a_different_number_than_its_own_verified_computation():
    """
    Mirrors the real bug observed live 2026-08-20: citations were real,
    the computation's own math was independently correct (25 - 18 = 7),
    but the claim's prose stated a completely different number ("11")
    that nothing else in the pipeline ever cross-checked.
    """
    license_record = {"seat_count": "25"}
    usage_record = {"active_users_30d": "18"}
    draft = InsightDraft(
        claim="The Software License is underutilized with 11 unused seats.",
        severity="medium",
        citations=[
            InsightCitation(source="Software_License", field="seat_count", value="25"),
            InsightCitation(source="Software_Usage", field="active_users_30d", value="18"),
        ],
        computation=InsightComputation(operation="numeric_difference", operands=["25", "18"], result=7.0),
        input_tokens=100,
        output_tokens=50,
    )

    result = verify_insight(draft, license_record, "Software_License", {"Software_Usage": [usage_record]})

    assert result.verified is False
    assert result.category == "claim_mismatch"
    assert "7.0" in result.reason


def test_verified_when_claim_text_does_state_the_verified_computation_result():
    """The other side of the same check: a claim that *does* state its own verified number must still pass."""
    license_record = {"seat_count": "30"}
    usage_record = {"active_users_30d": "18"}
    draft = InsightDraft(
        claim="The Software License is underutilized by 12 seats.",
        severity="medium",
        citations=[
            InsightCitation(source="Software_License", field="seat_count", value="30"),
            InsightCitation(source="Software_Usage", field="active_users_30d", value="18"),
        ],
        computation=InsightComputation(operation="numeric_difference", operands=["30", "18"], result=12.0),
        input_tokens=100,
        output_tokens=50,
    )

    result = verify_insight(draft, license_record, "Software_License", {"Software_Usage": [usage_record]})

    assert result.verified is True
