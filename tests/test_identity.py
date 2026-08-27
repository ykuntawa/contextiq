"""Unit tests for identity field resolution — fixture-backed (real workday_employees.json), no DB."""
from app.services.identity import resolve_identity


async def test_resolves_known_employee_by_email():
    result = await resolve_identity("priya.anand@acme.com")

    assert result is not None
    assert result["name"] == "Priya Anand"
    assert result["title"] == "CFO"


async def test_resolves_known_employee_by_email_case_insensitively():
    result = await resolve_identity("Priya.Anand@Acme.com")

    assert result is not None
    assert result["name"] == "Priya Anand"


async def test_resolves_known_employee_by_name_when_no_email_given():
    result = await resolve_identity("Jordan Whitfield")

    assert result is not None
    assert result["email"] == "jordan.whitfield@acme.com"
    assert result["title"] == "AP Manager"


async def test_returns_none_for_a_value_not_in_the_directory():
    """An external vendor contact has no internal-directory match — this is expected, not an error."""
    result = await resolve_identity("contracts@sterlingcomponents.example.com")

    assert result is None
