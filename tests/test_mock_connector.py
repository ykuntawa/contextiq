"""Unit tests for MockConnector."""
from app.connectors.mock import MockConnector


async def test_fetch_records_returns_fixture_dict():
    fixture_data = {
        "incident": [
            {"id": "INC001", "vendor_id": "V100", "title": "Server outage"},
        ]
    }
    connector = MockConnector(fixture_data)

    records = await connector.fetch_records("incident")

    assert records == fixture_data["incident"]
