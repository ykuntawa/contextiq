"""Protocol definition for source connectors."""
from typing import Any, Dict, List, Optional, Protocol


class SourceConnector(Protocol):
    """
    Protocol for connecting to external data sources (SaaS connectors).
    
    Any connector (ServiceNow, Salesforce, Workday, NetSuite, etc.) must implement
    these methods. The protocol is used for type checking — implementations are concrete.
    
    Connectors supply live data to Context Objects and enable reasoning across
    multiple systems.
    """

    async def fetch_records(
        self,
        object_type: str,
        filters: Optional[Dict[str, Any]] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Fetch records from the connector.
        
        Args:
            object_type: The type of object to fetch (e.g., 'incident', 'deal', 'employee')
            filters: Optional filters to apply (e.g., {'status': 'open'})
            limit: Optional limit on number of records returned
            
        Returns:
            List of record dictionaries
        """
        ...

    async def fetch_record_by_id(self, object_type: str, record_id: str) -> Optional[Dict[str, Any]]:
        """
        Fetch a single record by ID.
        
        Args:
            object_type: The type of object to fetch
            record_id: The ID of the record
            
        Returns:
            Record dictionary if found, None otherwise
        """
        ...

    async def search(
        self,
        query: str,
        object_type: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        """
        Search for records by text query.
        
        Args:
            query: Search query text
            object_type: Optional filter to specific object type
            limit: Optional limit on number of results
            
        Returns:
            List of matching record dictionaries
        """
        ...
