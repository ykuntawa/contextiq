"""
Transition rule engine — decides the one correct next transition from a
state's TransitionRules, by evaluating each rule's condition_expr against an
instance's extracted field values. Pure function, no DB (same pattern as
CLAUDE.md's reference-agnostic Insight rules) — condition_expr itself lives
in the DB (TransitionRule rows), not in this code, so a different
Application's branching logic needs no code change.
"""
import operator as op
import re

from app.models import TransitionRule

_OPERATORS = {
    ">=": op.ge,
    "<=": op.le,
    "==": op.eq,
    "!=": op.ne,
    ">": op.gt,
    "<": op.lt,
}

# Longest operators first so ">=" isn't matched as ">" followed by "=".
_CLAUSE_RE = re.compile(
    r"^\s*(?P<field>\w+)\s*(?P<op>>=|<=|==|!=|>|<)\s*(?P<value>.+?)\s*$"
)

# A condition_expr is either one clause, or multiple clauses joined
# uniformly by AND or OR — never both in the same expression. That
# restriction (enforced in _parse_clauses) is deliberate: it keeps this a
# flat split-and-reduce instead of needing real operator-precedence/grouping
# parsing to stay unambiguous and provably safe (no eval()).
_AND_SPLIT_RE = re.compile(r"\s+AND\s+", re.IGNORECASE)
_OR_SPLIT_RE = re.compile(r"\s+OR\s+", re.IGNORECASE)


def _parse_clauses(condition_expr: str) -> tuple[list[str], str | None]:
    """
    Split condition_expr into its clause strings and joiner ('AND', 'OR', or
    None for a single clause). Raises ValueError if it mixes AND and OR, or
    if any individual clause doesn't match 'field_name operator value'.
    """
    has_and = bool(_AND_SPLIT_RE.search(condition_expr))
    has_or = bool(_OR_SPLIT_RE.search(condition_expr))
    if has_and and has_or:
        raise ValueError(
            f"condition_expr cannot mix AND and OR in the same rule: {condition_expr!r}"
        )

    if has_and:
        clauses, joiner = _AND_SPLIT_RE.split(condition_expr), "AND"
    elif has_or:
        clauses, joiner = _OR_SPLIT_RE.split(condition_expr), "OR"
    else:
        clauses, joiner = [condition_expr], None

    for clause in clauses:
        if not _CLAUSE_RE.match(clause):
            raise ValueError(f"Unparseable condition clause: {clause!r}")

    return clauses, joiner


def validate_condition_expr(condition_expr: str) -> None:
    """
    Raise ValueError if condition_expr isn't valid syntax. Called at
    TransitionRule create time (app/api/applications.py) so a malformed or
    AND/OR-mixed expression is rejected with a clean 400 up front, instead of
    surfacing as a crash the first time an instance actually hits this rule.
    """
    _parse_clauses(condition_expr)


def _evaluate_clause(clause: str, field_values: dict[str, str]) -> bool:
    """Evaluate one 'field_name operator value' clause against extracted field values."""
    match = _CLAUSE_RE.match(clause)
    field_name = match.group("field")
    compare = _OPERATORS[match.group("op")]
    raw_value = match.group("value").strip("'\"")

    if field_name not in field_values:
        return False

    actual = field_values[field_name]
    try:
        return compare(float(actual), float(raw_value))
    except ValueError:
        return compare(actual, raw_value)


def _evaluate_condition(condition_expr: str, field_values: dict[str, str]) -> bool:
    """Evaluate a condition_expr — one clause, or several joined uniformly by AND/OR — against extracted field values."""
    clauses, joiner = _parse_clauses(condition_expr)
    results = [_evaluate_clause(c, field_values) for c in clauses]

    if joiner == "AND":
        return all(results)
    if joiner == "OR":
        return any(results)
    return results[0]


def resolve_transition(
    from_state: str,
    field_values: dict[str, str],
    transition_rules: list[TransitionRule],
) -> TransitionRule | None:
    """
    Return the one TransitionRule that applies from the current state: the
    unconditional one, or the first whose condition_expr evaluates true.
    Returns None if no candidate rule's condition is satisfied.
    """
    candidates = [r for r in transition_rules if r.from_state == from_state]

    for rule in candidates:
        if rule.condition_expr is None:
            return rule
        if _evaluate_condition(rule.condition_expr, field_values):
            return rule

    return None
