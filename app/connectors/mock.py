"""Mock connector implementation for testing."""
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.connectors.protocol import SourceConnector


class MockConnector:
    """
    Mock connector implementation for testing and development.
    
    Implements SourceConnector protocol, backed by in-memory fixture data.
    Used to test Context Object relationships and traversal logic without
    connecting to real external systems.
    """

    def __init__(self, fixture_data: Optional[Dict[str, List[Dict[str, Any]]]] = None):
        """
        Initialize with optional fixture data.
        
        Args:
            fixture_data: Dict mapping object_type to list of records.
                Example: {"incident": [{"id": "1", "title": "..."}], ...}
        """
        self.fixture_data = fixture_data or {}

    @classmethod
    def from_fixture_file(cls, path: str | Path, object_type: str) -> "MockConnector":
        """
        Build a MockConnector from a JSON fixture file containing a list of records.

        Args:
            path: Path to a JSON file holding a list of record dicts.
            object_type: The object type these records should be registered under
                (e.g. "incident", "deal", "employee").
        """
        with open(path) as f:
            records = json.load(f)
        return cls({object_type: records})

    async def fetch_records(
        self,
        object_type: str,
        filters: Optional[Dict[str, Any]] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch records from fixture data, optionally filtered.
        
        Args:
            object_type: The object type (must exist in fixture_data)
            filters: Optional filters to apply (supports simple equality checks)
            limit: Optional limit on number of results
            
        Returns:
            List of matching records
        """
        records = self.fixture_data.get(object_type, [])

        # Apply filters if provided
        if filters:
            filtered = []
            for record in records:
                match = True
                for key, value in filters.items():
                    if record.get(key) != value:
                        match = False
                        break
                if match:
                    filtered.append(record)
            records = filtered

        # Apply limit if provided
        if limit is not None:
            records = records[:limit]

        return records

    async def fetch_record_by_id(
        self, object_type: str, record_id: str
    ) -> Optional[Dict[str, Any]]:
        """
        Fetch a single record by ID from fixture data.
        
        Args:
            object_type: The object type
            record_id: The record ID
            
        Returns:
            Record if found, None otherwise
        """
        records = self.fixture_data.get(object_type, [])
        for record in records:
            if record.get("id") == record_id:
                return record
        return None

    async def search(
        self,
        query: str,
        object_type: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Search fixture data by text query.
        
        Searches all string fields in records for the query string (case-insensitive).
        
        Args:
            query: Search query text
            object_type: Optional filter to specific object type
            limit: Optional limit on results
            
        Returns:
            List of matching records
        """
        results = []
        object_types = [object_type] if object_type else self.fixture_data.keys()

        query_lower = query.lower()

        for obj_type in object_types:
            records = self.fixture_data.get(obj_type, [])
            for record in records:
                # Search all string values in the record
                for value in record.values():
                    if isinstance(value, str) and query_lower in value.lower():
                        results.append(record)
                        break  # Don't add the same record twice

        # Apply limit
        if limit is not None:
            results = results[:limit]

        return results
