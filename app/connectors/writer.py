"""
Protocol + factory for writing new records into external connector-backed
systems — the write-side counterpart to app/connectors/protocol.py's
SourceConnector (read-side). Mirrors app/storage's Protocol+factory shape
(FileStorage/get_storage) so swapping in a real per-system implementation
later (NetSuite, Coupa, SAP Ariba, ...) is a factory change, not a rewrite
of anything that calls it.

No real implementation exists yet — every connector type resolves to
StubConnectorWriter, which never makes a network call. This is deliberate:
the platform's first real *external write* is a meaningfully bigger risk
than anything built so far (it can cause something to happen in a client's
live production system), and shouldn't ship silently as a side effect of
generalizing the trigger target to Context Object. See
InstanceCreationTrigger/InsightResolutionTrigger model docstrings.
"""
from typing import Protocol


class ConnectorWriter(Protocol):
    """
    Protocol for creating a new record in an external connector-backed
    system. Any real implementation (NetSuiteWriter, CoupaWriter, ...) must
    implement this — callers depend only on the Protocol, never a concrete
    class, same convention as SourceConnector and FileStorage.
    """

    async def create_record(self, object_type: str, fields: dict[str, str]) -> dict:
        """
        Create a new record of object_type with the given fields in the
        external system.

        Args:
            object_type: The system's own object type (e.g. "purchaseorder"
                for NetSuite) — same vocabulary as
                ContextObject.source_object_type / CONNECTOR_TYPE_REGISTRY.
            fields: The field values to write, already resolved from the
                trigger's field_mapping.

        Returns:
            A dict describing the outcome — at minimum {"status": str}.
            A real implementation would also include the external system's
            own id/reference for the created record.
        """
        ...


class StubConnectorWriter:
    """
    The only ConnectorWriter implementation that exists today. Never makes
    a network call — records what it *would* have sent so the attempt is
    visible (see ExternalWriteAttempt), same "persisted, visible stub, not
    a real integration for now" reasoning already used for Notification's
    Slack/email stub.
    """

    def __init__(self, connector_type: str):
        self.connector_type = connector_type

    async def create_record(self, object_type: str, fields: dict[str, str]) -> dict:
        return {
            "status": "stubbed",
            "connector_type": self.connector_type,
            "object_type": object_type,
        }


def get_connector_writer(connector_type: str) -> ConnectorWriter:
    """
    Return the ConnectorWriter for a given connector type. Every type
    resolves to the stub today — adding a real implementation (e.g.
    NetSuite, once sandbox credentials exist) means branching here, same
    shape as app/storage/get_storage()'s storage_backend switch.
    """
    return StubConnectorWriter(connector_type)
