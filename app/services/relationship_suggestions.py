"""
AI-suggested relationships — proposes a candidate Relationship between two
Context Objects by scoring how much their sampled field *values* overlap,
so an admin doesn't have to hand-author join_condition strings by knowing in
advance which fields correspond.

Deliberately name-agnostic: legitimate matches can have differently named
fields on each side (e.g. Invoice.vendor_id and a ServiceNow incident's
own vendor_id field under a different name), so every (source_field,
target_field) pair is scored on value overlap alone, not name similarity.

Non-negotiable (see CLAUDE.md): this only ever produces a *candidate* —
callers persist it with confirmed_at=null, suggested_by="ai". A suggestion,
however high its confidence, is inert until a human confirms it, identical
to a hand-authored relationship from that point on.
"""

DEFAULT_CONFIDENCE_THRESHOLD = 0.5


def _overlap_coefficient(a: list[str], b: list[str]) -> float:
    """|A ∩ B| / min(|A|, |B|) — what fraction of the smaller set's distinct values also appear in the other."""
    set_a, set_b = set(a), set(b)
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / min(len(set_a), len(set_b))


def suggest_best_match(
    source_samples: dict[str, list[str]],
    target_samples: dict[str, list[str]],
    threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> tuple[str, str, float] | None:
    """
    Try every (source_field, target_field) pair across the two samples,
    return the best-scoring one as (source_field, target_field, confidence)
    if it's at or above `threshold`, else None.
    """
    best: tuple[str, str, float] | None = None
    for source_field, source_values in source_samples.items():
        for target_field, target_values in target_samples.items():
            score = _overlap_coefficient(source_values, target_values)
            if score >= threshold and (best is None or score > best[2]):
                best = (source_field, target_field, score)
    return best
