"""
Python verification pass for LLM-generated Insights — the hybrid
LLM+Python design agreed early in this project (see CLAUDE.md, TASKS.md
Section 4). An InsightDraft's citations and any claimed computation are
only ever trusted after being independently re-checked against real data;
nothing is persisted as an Insight if verification fails.

Zero vertical-specific comparison code: this only ever re-validates
whatever the LLM structurally cited, using generic operations
(elapsed_hours/numeric_difference/percentage_of) that don't know or care
whether the fields involved are unit_price/negotiated_rate or a
completely different vertical's field names.
"""
from dataclasses import dataclass
from datetime import datetime

from app.llm.protocol import InsightComputation, InsightDraft

# Real timestamp/number math should be exact to a small fraction of an
# hour/unit; this is slack for the LLM's own reporting/rounding, not
# permission for a wrong answer — small enough to have caught every
# arithmetic error observed live during this project's own testing
# (consistently 10s of hours off on a ~213-hour elapsed-time calculation).
_TOLERANCE = 1.0


# Short label + plain-language explanation per failure category — the
# structured half of a rejection, alongside `reason` (the precise
# technical detail) and `ai_said`/`we_verified` (the specific numbers,
# set per failure site below). Together these are what let a details
# view render Status → What AI said → What we verified → Why it failed →
# Technical detail, instead of one long technical sentence.
_CATEGORY_LABELS = {
    "ungrounded": "No supporting data",
    "missing_citation": "Reference not found",
    "wrong_value": "Incorrect value",
    "invalid_computation": "Invalid calculation",
    "calculation_mismatch": "Calculation mismatch",
    "claim_mismatch": "Claim doesn't match its own math",
}

_CATEGORY_EXPLANATIONS = {
    "ungrounded": "The AI made a claim without citing any real data to back it up.",
    "missing_citation": "The AI referenced a field that isn't actually part of this record.",
    "wrong_value": "The AI cited a real field, but got its value wrong when double-checked.",
    "invalid_computation": "The AI's calculation wasn't structured correctly.",
    "calculation_mismatch": "The AI's calculation did not match the independently verified result.",
    "claim_mismatch": "The AI's own math checked out, but the claim's wording states a different number than that verified result.",
}


@dataclass
class VerificationResult:
    """
    `reason` is the precise technical detail (kept exactly as before —
    existing tests assert real numbers appear in it). `category`/
    `ai_said`/`we_verified` are the structured breakdown set at each
    failure site below, letting a caller (see app/workers/worker.py's run
    log) render a plain-language hierarchy without re-parsing `reason`'s
    free text. All three are None on a verified result — there's nothing
    to explain.
    """
    verified: bool
    reason: str | None = None
    category: str | None = None
    ai_said: str | None = None
    we_verified: str | None = None

    @property
    def category_label(self) -> str:
        return _CATEGORY_LABELS.get(self.category, "Verification failed")

    @property
    def why_it_failed(self) -> str:
        return _CATEGORY_EXPLANATIONS.get(self.category, "The AI's answer didn't pass a fact-check.")


def _lookup_cited_value(
    source: str,
    field: str,
    source_record: dict,
    source_name: str,
    additional_context: dict[str, list[dict]],
) -> str | None:
    """
    Find the real current value of a cited (source, field) pair. `source`
    is the LLM's own label for which record a field came from (e.g.
    "invoice", "vendor_contract") — matched case-insensitively against the
    actual Context Object names in scope for this call, tolerant of the
    LLM paraphrasing spacing/case but not tolerant of the field itself
    being wrong.
    """
    normalized = source.strip().lower().replace(" ", "_")

    if normalized in source_name.lower() or source_name.lower() in normalized:
        if field in source_record:
            return source_record[field]

    for name, records in additional_context.items():
        if normalized in name.lower() or name.lower() in normalized:
            for record in records:
                if field in record:
                    return record[field]

    return None


def _parse_operand(token: str) -> float:
    """An operand is either a plain number or an ISO 8601 timestamp (converted to hours-since-epoch for date math)."""
    token = token.strip()
    try:
        return float(token)
    except ValueError:
        pass
    return datetime.fromisoformat(token.replace("Z", "+00:00")).timestamp() / 3600


def _verify_computation(computation: InsightComputation, cited_values: set[str]) -> VerificationResult:
    """Every operand must itself be one of the claim's own citations — a computation can't invent numbers that weren't cited and verified."""
    for operand in computation.operands:
        if operand not in cited_values:
            return VerificationResult(
                False,
                f"Computation operand {operand!r} was not among the claim's own cited values",
                category="invalid_computation",
                ai_said=f"Used {operand!r} in its calculation",
                we_verified="That value was never actually cited as evidence",
            )

    try:
        parsed = [_parse_operand(op) for op in computation.operands]
    except ValueError as e:
        return VerificationResult(
            False,
            f"Could not parse computation operand as a number or timestamp: {e}",
            category="invalid_computation",
            ai_said="Used a value that isn't a valid number or date",
        )

    if computation.operation in ("elapsed_hours", "numeric_difference"):
        if len(parsed) != 2:
            return VerificationResult(
                False, f"{computation.operation} requires exactly 2 operands", category="invalid_computation"
            )
        actual = abs(parsed[1] - parsed[0])
    elif computation.operation == "percentage_of":
        if len(parsed) != 2:
            return VerificationResult(
                False, "percentage_of requires exactly 2 operands", category="invalid_computation"
            )
        actual = parsed[0] * (parsed[1] / 100)
    else:
        return VerificationResult(
            False, f"Unknown computation operation {computation.operation!r}", category="invalid_computation"
        )

    unit = " hours" if computation.operation == "elapsed_hours" else ""
    if abs(actual - computation.result) > _TOLERANCE:
        return VerificationResult(
            False,
            f"Claimed result {computation.result} for {computation.operation} does not match the "
            f"independently computed {actual:.2f} (operands: {computation.operands})",
            category="calculation_mismatch",
            ai_said=f"Calculated {computation.result}{unit}",
            we_verified=f"Independent calculation: {actual:.2f}{unit}",
        )
    return VerificationResult(True)


def _claim_states_result(claim: str, result: float) -> bool:
    """
    Cheap, tolerant check for whether `claim`'s own prose actually states
    the number its computation arrived at — the gap found live 2026-08-20:
    citations can be real and the computation's math can be independently
    correct, while the free-text claim itself quotes a *different* number
    (observed: claim said "11 unused seats," computation.result was 7).
    Neither the citation check nor _verify_computation ever looks at the
    claim's own wording, so that mismatch passed through undetected.

    Tries a few common renderings (whole number, one/two decimal places)
    since an LLM might write 7.0 as "7", "7.0", or "7.00" in prose — this
    is intentionally forgiving about *formatting*, not about the number
    being wrong. Not a full NLP check: it only asks "does this exact
    figure appear anywhere in the text," which is exactly as much
    structure as a plain-language claim actually has to verify against.
    """
    candidates = {str(result), f"{result:.1f}", f"{result:.2f}"}
    if result == int(result):
        candidates.add(str(int(result)))
    return any(candidate in claim for candidate in candidates)


def verify_insight(
    draft: InsightDraft,
    source_record: dict,
    source_name: str,
    additional_context: dict[str, list[dict]],
) -> VerificationResult:
    """
    Re-check every citation against real data, then (if a computation was
    claimed) re-run it independently. Rejects the whole draft — not a
    partial acceptance — if anything doesn't check out: a claim grounded
    in one hallucinated citation isn't a trustworthy claim just because
    its other citations were real.
    """
    if not draft.citations:
        return VerificationResult(
            False,
            "No citations given — refusing to persist an ungrounded claim",
            category="ungrounded",
            ai_said="Made a claim with no supporting citations",
        )

    cited_values: set[str] = set()
    for citation in draft.citations:
        actual = _lookup_cited_value(citation.source, citation.field, source_record, source_name, additional_context)
        if actual is None:
            return VerificationResult(
                False,
                f"Citation {citation.source}.{citation.field} does not exist in the real data shown to the model",
                category="missing_citation",
                ai_said=f"Cited {citation.source}.{citation.field}",
                we_verified="That field isn't part of this record",
            )
        if str(actual) != str(citation.value):
            return VerificationResult(
                False,
                f"Citation {citation.source}.{citation.field} claimed {citation.value!r} but the real value is {actual!r}",
                category="wrong_value",
                ai_said=f"{citation.source}.{citation.field} = {citation.value}",
                we_verified=f"The real value is {actual}",
            )
        cited_values.add(citation.value)

    if draft.computation is not None:
        computation_result = _verify_computation(draft.computation, cited_values)
        if not computation_result.verified:
            return computation_result
        if not _claim_states_result(draft.claim, draft.computation.result):
            return VerificationResult(
                False,
                f"Claim {draft.claim!r} does not state the independently verified computation "
                f"result ({draft.computation.result})",
                category="claim_mismatch",
                ai_said=f"Claim says: {draft.claim!r}",
                we_verified=f"The verified result is {draft.computation.result}",
            )

    return VerificationResult(True)
