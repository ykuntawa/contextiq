"""Tests that fixture files load correctly via MockConnector."""
from pathlib import Path

from app.connectors.mock import MockConnector

FIXTURES_DIR = Path(__file__).parent.parent / "fixtures"


async def test_servicenow_incidents_fixture_loads():
    connector = MockConnector.from_fixture_file(
        FIXTURES_DIR / "servicenow_incidents.json", object_type="incident"
    )

    records = await connector.fetch_records("incident")

    assert len(records) == 4


async def test_salesforce_deals_fixture_loads():
    connector = MockConnector.from_fixture_file(
        FIXTURES_DIR / "salesforce_deals.json", object_type="deal"
    )

    records = await connector.fetch_records("deal")

    assert len(records) == 3


async def test_workday_employees_fixture_loads():
    connector = MockConnector.from_fixture_file(
        FIXTURES_DIR / "workday_employees.json", object_type="employee"
    )

    records = await connector.fetch_records("employee")

    assert len(records) == 3
