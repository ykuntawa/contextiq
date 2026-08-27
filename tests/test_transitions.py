"""Unit tests for the transition rule engine (pure function, no DB)."""
import pytest

from app.models import TransitionRule
from app.services.transitions import resolve_transition, validate_condition_expr

LEGAL_REVIEW_RULES = [
    TransitionRule(
        from_state="Legal Review",
        to_state="CFO Approval",
        condition_expr="contract_value > 50000",
        requires_approval=True,
        approver_role="Legal",
    ),
    TransitionRule(
        from_state="Legal Review",
        to_state="Active",
        condition_expr="contract_value <= 50000",
        requires_approval=True,
        approver_role="Legal",
    ),
]


def test_high_value_contract_routes_to_cfo_approval():
    rule = resolve_transition(
        "Legal Review", {"contract_value": "75000"}, LEGAL_REVIEW_RULES
    )

    assert rule is not None
    assert rule.to_state == "CFO Approval"


def test_low_value_contract_routes_to_active():
    rule = resolve_transition(
        "Legal Review", {"contract_value": "25000"}, LEGAL_REVIEW_RULES
    )

    assert rule is not None
    assert rule.to_state == "Active"


def test_unconditional_transition_always_matches():
    rules = [TransitionRule(from_state="Draft", to_state="Legal Review", condition_expr=None)]

    rule = resolve_transition("Draft", {}, rules)

    assert rule is not None
    assert rule.to_state == "Legal Review"


def test_no_matching_rule_returns_none():
    rule = resolve_transition("Active", {"contract_value": "10"}, LEGAL_REVIEW_RULES)

    assert rule is None


def test_and_condition_requires_all_clauses_true():
    rules = [
        TransitionRule(
            from_state="CFO Approval",
            to_state="Active",
            condition_expr="contract_value > 50000 AND vendor_country == US",
        )
    ]

    matches = resolve_transition(
        "CFO Approval", {"contract_value": "75000", "vendor_country": "US"}, rules
    )
    no_match_country = resolve_transition(
        "CFO Approval", {"contract_value": "75000", "vendor_country": "CA"}, rules
    )

    assert matches is not None
    assert no_match_country is None


def test_or_condition_requires_any_clause_true():
    rules = [
        TransitionRule(
            from_state="CFO Approval",
            to_state="Active",
            condition_expr="contract_value > 50000 OR priority == high",
        )
    ]

    matches_on_priority = resolve_transition(
        "CFO Approval", {"contract_value": "10", "priority": "high"}, rules
    )
    matches_neither = resolve_transition(
        "CFO Approval", {"contract_value": "10", "priority": "low"}, rules
    )

    assert matches_on_priority is not None
    assert matches_neither is None


def test_mixed_and_or_rejected():
    with pytest.raises(ValueError):
        validate_condition_expr("contract_value > 50000 AND vendor_country == US OR priority == high")


def test_valid_single_and_multi_clause_conditions_pass_validation():
    validate_condition_expr("contract_value > 50000")
    validate_condition_expr("contract_value > 50000 AND vendor_country == US")
    validate_condition_expr("contract_value > 50000 OR priority == high")
