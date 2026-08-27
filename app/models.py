"""SQLAlchemy ORM models."""
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, JSON, String, ForeignKey, UniqueConstraint
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Tenant(Base):
    """Tenant model — represents an organization/workspace."""

    __tablename__ = "tenants"

    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False, unique=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    users = relationship("User", back_populates="tenant")

    def __repr__(self):
        return f"<Tenant(id={self.id}, name={self.name!r})>"


class User(Base):
    """
    User model — represents a person with access to a tenant.

    `role` is a plain string (e.g. "AP Manager", "CFO"), not a DB enum or FK
    — validated against that tenant's Role catalog at the API layer when a
    user is created/updated (app/api/users.py), same "string + app-layer
    validation" pattern as field_type/state names elsewhere in this schema.
    It's baked into the JWT at login (app/auth.py) and never re-checked
    against the DB mid-session — a role change via the API takes effect the
    user's *next* login, not immediately (deliberate: no DB roundtrip on
    every authenticated request).

    `source` distinguishes how this user came to exist — "manual" (created
    via the Admin API, the only path today) vs. a future "directory_sync"
    once an external directory (e.g. Workday) is wired up, per CLAUDE.md's
    "role resolution can come from a directory sync or be set manually —
    model both." No sync logic exists yet; this just avoids a schema change
    when it does.
    """

    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tenant_id", "email", name="uq_users_tenant_id_email"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    email = Column(String(255), nullable=False)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(50), nullable=False)  # e.g., "AP Manager", "CFO", "Legal", "Admin"
    source = Column(String(50), nullable=False, default="manual", server_default="manual")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant", back_populates="users")

    def __repr__(self):
        return f"<User(id={self.id}, email={self.email!r}, role={self.role!r}, tenant_id={self.tenant_id})>"


class Role(Base):
    """
    One tenant's catalog of valid `User.role` / `TransitionRule.approver_role`
    values (e.g. "CFO", "Legal"). Tenant-scoped, not global — each tenant
    defines its own roles via the Admin API (app/api/roles.py); the 4
    originally-seeded roles (AP Manager, CFO, Legal, Admin) were backfilled
    per-tenant, not shared across tenants, since role names are exactly the
    kind of tenant-owned config CLAUDE.md's multi-tenancy rule covers.
    """

    __tablename__ = "roles"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_roles_tenant_id_name"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String(100), nullable=False)
    description = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<Role(id={self.id}, tenant_id={self.tenant_id}, name={self.name!r})>"


class Application(Base):
    """
    Application model (EP2) — a document type + its extraction schema + state
    machine + approval rules, configured in Admin.

    `status` here is the Admin config-publish status (draft/live) of the
    Application definition itself — distinct from the per-instance
    ApplicationState (Draft/Legal Review/CFO Approval/...) added later.

    `extraction_prompt` is tenant/admin-authored guidance for this document
    type (e.g. "dates are in the header"), appended to a system-defined base
    extraction prompt at call time — not a replacement for it.
    """

    __tablename__ = "applications"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String(255), nullable=False)
    doc_type_name = Column(String(255), nullable=True)
    description = Column(String, nullable=True)
    status = Column(String(50), nullable=False, default="draft", server_default="draft")
    extraction_prompt = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<Application(id={self.id}, name={self.name!r}, status={self.status!r}, tenant_id={self.tenant_id})>"


class ApplicationInstance(Base):
    """
    One real record governed by an Application definition — e.g. one
    specific vendor's contract, as opposed to the "Vendor Contract"
    Application definition/schema itself. A single Application definition
    has many instances; each instance has its own documents, extracted
    field values, and state.

    `state` is a plain string, not a fixed enum — it's expected to match a
    `StateDefinition.name` for the instance's Application. Deliberately has
    no column default: every creation path must explicitly resolve and set
    it from the Application's `is_initial` StateDefinition (see
    app/api/applications.py) — an earlier hardcoded `"draft"` default here
    silently started every instance in a state that matched no real
    StateDefinition, which is exactly the bug is_initial fixes. Fail fast
    (NOT NULL violation) beats silently starting an instance in a bogus state.

    `is_test` marks an instance created to validate an Application's
    extraction_prompt/FieldDefinitions against a sample document during
    config (before publishing), as opposed to a real governed record. Test
    instances use the exact same document-upload/extract endpoints as real
    ones — no separate "sample document" concept needed.
    """

    __tablename__ = "application_instances"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    application_id = Column(Integer, ForeignKey("applications.id"), nullable=False)
    state = Column(String(50), nullable=False)
    is_test = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    application = relationship("Application")
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<ApplicationInstance(id={self.id}, application_id={self.application_id}, state={self.state!r})>"


class ApplicationDocument(Base):
    """
    A file uploaded to an ApplicationInstance (e.g. one vendor's contract PDF).

    `file_path` is a storage key/path as returned by the configured
    FileStorage backend (app/storage/) — opaque to the caller, not
    necessarily a local filesystem path once a non-local backend is added.
    """

    __tablename__ = "application_documents"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    application_instance_id = Column(Integer, ForeignKey("application_instances.id"), nullable=False)
    filename = Column(String(255), nullable=False)
    file_path = Column(String, nullable=False)
    content_type = Column(String(255), nullable=True)
    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    application_instance = relationship("ApplicationInstance")
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<ApplicationDocument(id={self.id}, application_instance_id={self.application_instance_id}, filename={self.filename!r})>"


class DocumentChunk(Base):
    """
    One chunked, embedded slice of an ApplicationDocument's plain-text
    content — the retrieval unit for /ask (app/api/ask.py). Deliberately
    NOT part of the Insight-verification trust story (see
    app/services/insight_verification.py): semantic similarity can't be
    independently re-checked against structured field values the way an
    Insight citation is, so /ask is a separate, honestly-labeled surface.

    `embedding` is 768-dim, produced by Ollama's `nomic-embed-text`
    (app/llm/ollama.py) — a hardcoded platform choice, not tenant-
    configurable, same "platform config lives in code" precedent as
    app/llm/pricing.py. A tenant must have `nomic-embed-text` pulled
    separately from their configured chat model.

    A scanned/no-text-layer PDF (prepare_document_for_llm falls back to raw
    application/pdf bytes for those) produces zero rows here — no OCR in
    v1; the embedding job logs and skips rather than pretending.
    """

    __tablename__ = "document_chunks"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    application_document_id = Column(Integer, ForeignKey("application_documents.id"), nullable=False)
    chunk_index = Column(Integer, nullable=False)
    text = Column(String, nullable=False)
    embedding = Column(Vector(768), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    application_document = relationship("ApplicationDocument")
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<DocumentChunk(id={self.id}, application_document_id={self.application_document_id}, chunk_index={self.chunk_index})>"


class StandardField(Base):
    """
    A reusable field definition (e.g. "vendor_id") that any Application's
    FieldDefinitions can pin to, so the same field means the same name/type
    across every Application/vertical instead of drifting per-Application.
    Matters for cross-Application joins (Vendor Contract <-> Purchase Order,
    Context Object relationships) later.
    """

    __tablename__ = "standard_fields"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String(255), nullable=False)
    field_type = Column(String(50), nullable=False)
    description = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<StandardField(id={self.id}, name={self.name!r}, field_type={self.field_type!r})>"


class FieldDefinition(Base):
    """
    One field of an Application's extraction schema — data, not a hardcoded
    column. A document type's field list is entirely defined by rows in this
    table (see CLAUDE.md: Platform vs. Vertical).

    `field_type` is a plain string (e.g. "string", "number", "date"), not a
    DB enum — new field types must not require a migration.

    `standard_field_id` is optional: when set, `field_name`/`field_type` are
    taken from the referenced StandardField (enforced at the API layer) so
    the field is guaranteed consistent across every Application that uses it.

    `extraction_prompt` is per-field guidance on how to extract this
    specific field from a document (e.g. "check the letterhead" for
    vendor_name vs. "look in Section 3" for contract_value) — more precise
    than one prompt covering the whole document. Combined with
    Application.extraction_prompt (overall document context) at call time.

    `is_duplicate_match_field` marks a field as part of this Application's
    duplicate-payment fingerprint (see app/services/duplicate_detection.py)
    — e.g. vendor_id + po_number + total for Invoice. Generic per-Application
    config, same "config lives in data" precedent as is_required: a
    different vertical's duplicate signal (an Insurance Claim's
    policy_number + claim_amount) needs zero code change, just different
    checkboxes.
    """

    __tablename__ = "field_definitions"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    application_id = Column(Integer, ForeignKey("applications.id"), nullable=False)
    standard_field_id = Column(Integer, ForeignKey("standard_fields.id"), nullable=True)
    field_name = Column(String(255), nullable=False)
    field_type = Column(String(50), nullable=False)
    is_required = Column(Boolean, nullable=False, default=False, server_default="false")
    is_duplicate_match_field = Column(Boolean, nullable=False, default=False, server_default="false")
    extraction_prompt = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    application = relationship("Application")
    tenant = relationship("Tenant")
    standard_field = relationship("StandardField")

    def __repr__(self):
        return f"<FieldDefinition(id={self.id}, application_id={self.application_id}, field_name={self.field_name!r}, field_type={self.field_type!r})>"


class TenantLLMConfig(Base):
    """
    A tenant's BYOK LLM configuration — one config per tenant, shared across
    all of that tenant's Applications (see CLAUDE.md discussion: per-tenant,
    not per-Application, so a customer's own contract/key applies uniformly).

    `api_key_encrypted` is ciphertext (see app/crypto.py) — never store or
    return the raw key. Nullable: local providers (e.g. Ollama) run
    unauthenticated on the tenant's own machine/network, no key at all.
    `base_url` is for providers with a configurable server address (Ollama)
    — unused for hosted providers, which call a fixed SDK-default endpoint.
    `provider` is a plain string, not a DB enum; only providers with a
    concrete LLMProvider implementation (app/llm/) are actually usable,
    enforced at the API layer, not the schema.

    `max_output_tokens`/`max_citations` are tenant-editable safety knobs for
    the Insight-generation call specifically (see TASKS.md's "why maxItems
    fixes the repetition-loop bug" entry) — nullable, falling back to each
    provider's own built-in default when unset (2000/6 for Ollama, 1536/6
    for Anthropic) so an existing config with neither set keeps working
    unchanged. Deliberately scoped to generate_insight only, not
    extract_fields/answer_prompt — those have their own, different size
    needs (a large field-count extraction can legitimately need far more
    output room than a single Insight claim) and were never the source of
    the runaway-cost bug this was built to let tenants tune.

    No equivalent field for computation operand count: insight_verification.py's
    three operations (elapsed_hours/numeric_difference/percentage_of) are
    all written for exactly 2 operands — that's the arithmetic itself, not
    a tunable limit, so it stays fixed in code rather than becoming a
    setting someone could set to a value verification would then reject.
    """

    __tablename__ = "tenant_llm_configs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, unique=True)
    provider = Column(String(50), nullable=False)
    model = Column(String(100), nullable=False)
    api_key_encrypted = Column(String, nullable=True)
    base_url = Column(String, nullable=True)
    max_output_tokens = Column(Integer, nullable=True)
    max_citations = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<TenantLLMConfig(id={self.id}, tenant_id={self.tenant_id}, provider={self.provider!r}, model={self.model!r})>"


class ExtractedField(Base):
    """
    One extracted field value for an ApplicationInstance — EAV-style
    (application_instance_id, field_name, value, confidence), deliberately
    not FK'd to FieldDefinition so it stays generic across any Application's
    schema (see CLAUDE.md: Platform vs. Vertical). `value` is always a
    string; field_type-specific parsing happens at read time if needed.
    """

    __tablename__ = "extracted_fields"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    application_instance_id = Column(Integer, ForeignKey("application_instances.id"), nullable=False)
    field_name = Column(String(255), nullable=False)
    value = Column(String, nullable=False)
    confidence = Column(Float, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    application_instance = relationship("ApplicationInstance")
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<ExtractedField(id={self.id}, application_instance_id={self.application_instance_id}, field_name={self.field_name!r}, value={self.value!r})>"


class LLMUsageRecord(Base):
    """
    One LLM API call's token usage — one row per call (one call per document
    for extraction, not per field). Summed per application_id or
    application_instance_id for usage endpoints. `estimated_cost_usd` is
    computed at write time from a maintained-in-code price table
    (app/llm/pricing.py) — platform config, not tenant data, doesn't live in
    the DB.

    `purpose` distinguishes what the call was for — "extraction" today;
    future callers (reasoning, insight_generation, ask) write their own
    purpose value into this same table rather than needing a new one, so
    cost can eventually be broken down by purpose, not just by instance.
    Plain string, not a DB enum, for the same reason field_type isn't one.

    `application_id`/`application_instance_id` are nullable: a reasoning
    call whose owning Context Object is connector-backed (EP1) has no
    Application/ApplicationInstance to attach to at all — usage still gets
    tracked (a real call costs real money regardless), just without those
    two FKs populated. Usage-summary endpoints filter by exact equality on
    these columns, so NULL rows correctly never show up under an
    Application's usage summary, which is the right behavior since they
    aren't associated with one.
    """

    __tablename__ = "llm_usage_records"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    application_id = Column(Integer, ForeignKey("applications.id"), nullable=True)
    application_instance_id = Column(Integer, ForeignKey("application_instances.id"), nullable=True)
    purpose = Column(String(50), nullable=False, default="extraction", server_default="extraction")
    provider = Column(String(50), nullable=False)
    model = Column(String(100), nullable=False)
    input_tokens = Column(Integer, nullable=False)
    output_tokens = Column(Integer, nullable=False)
    estimated_cost_usd = Column(Float, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    application = relationship("Application")
    application_instance = relationship("ApplicationInstance")
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<LLMUsageRecord(id={self.id}, application_id={self.application_id}, "
            f"model={self.model!r}, input_tokens={self.input_tokens}, output_tokens={self.output_tokens})>"
        )


class StateDefinition(Base):
    """
    One state in an Application's state machine (e.g. "Draft", "Legal
    Review") — data, not a fixed Python enum, so a different Application
    (Purchase Order, a future vertical) can define an entirely different
    flow with zero code changes (see CLAUDE.md: Platform vs. Vertical).

    `name` is expected to match values used in ApplicationInstance.state and
    TransitionRule.from_state/to_state for the same application_id — not
    FK-enforced (they're plain strings there too), consistency is an API-layer
    concern.

    `is_rejection_state`: at most one state per Application should have this
    set — the target the reject endpoint routes an instance to when a
    pending approval is rejected, instead of the TransitionRule's normal
    to_state. Enforced as "at most one" at the API layer (unsetting any
    previous holder), not a DB constraint.

    `is_initial`: exactly one state per Application should have this set —
    the state new ApplicationInstances are created in. Same "at most one,
    unset any previous holder" enforcement as is_rejection_state. Instance
    creation 400s if an Application has none marked.
    """

    __tablename__ = "state_definitions"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    application_id = Column(Integer, ForeignKey("applications.id"), nullable=False)
    name = Column(String(50), nullable=False)
    is_terminal = Column(Boolean, nullable=False, default=False, server_default="false")
    is_rejection_state = Column(Boolean, nullable=False, default=False, server_default="false")
    is_initial = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    application = relationship("Application")
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<StateDefinition(id={self.id}, application_id={self.application_id}, name={self.name!r}, is_terminal={self.is_terminal})>"


class TransitionRule(Base):
    """
    One allowed transition in an Application's state machine, e.g.
    Legal Review -> CFO Approval when contract_value > 50000.

    `condition_expr` is a plain string expression (nullable — no condition
    means the transition is unconditionally allowed), evaluated against the
    instance's ExtractedField values by the transition rule engine. Lives in
    the DB, not Python, so a different Application's rules need no code change.

    `requires_approval`/`approver_role`: not every transition needs a human
    sign-off (e.g. Draft -> Legal Review can just happen), but some do (e.g.
    Legal Review -> CFO Approval). Set per-rule rather than on the from_state
    — deliberately, since a state can have several outgoing transitions
    where only some need approval (e.g. an auto-escalate path alongside a
    needs-approval completion path); gating the whole state would force
    both to be gated together. When true, the engine computes this as the
    correct next transition but does NOT apply it until an Approval row for
    it exists, created by someone with the matching role.
    """

    __tablename__ = "transition_rules"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    application_id = Column(Integer, ForeignKey("applications.id"), nullable=False)
    from_state = Column(String(50), nullable=False)
    to_state = Column(String(50), nullable=False)
    condition_expr = Column(String, nullable=True)
    requires_approval = Column(Boolean, nullable=False, default=False, server_default="false")
    approver_role = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    application = relationship("Application")
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<TransitionRule(id={self.id}, application_id={self.application_id}, from_state={self.from_state!r}, to_state={self.to_state!r})>"


class Approval(Base):
    """
    Records that a specific person approved or rejected a specific pending
    transition for a specific instance. A TransitionRule with
    requires_approval=True cannot actually apply (ApplicationInstance.state
    cannot advance) until a matching Approval row exists — created via API,
    not implied by anything else (same "human must confirm" pattern as
    Relationship.confirmed_at).

    `decision`: "approved" (state moves to the TransitionRule's to_state) or
    "rejected" (state moves to the Application's is_rejection_state state
    instead). Plain string, not a DB enum, consistent with the rest of the
    schema's field_type/purpose columns. Defaults to "approved" so existing
    rows (all written before rejection existed) remain correct.
    """

    __tablename__ = "approvals"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    application_instance_id = Column(Integer, ForeignKey("application_instances.id"), nullable=False)
    transition_rule_id = Column(Integer, ForeignKey("transition_rules.id"), nullable=False)
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    decision = Column(String(20), nullable=False, default="approved", server_default="approved")
    approved_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    application_instance = relationship("ApplicationInstance")
    transition_rule = relationship("TransitionRule")
    approved_by = relationship("User")
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<Approval(id={self.id}, application_instance_id={self.application_instance_id}, "
            f"transition_rule_id={self.transition_rule_id}, approved_by_user_id={self.approved_by_user_id})>"
        )


class Connector(Base):
    """
    A connected external system (ServiceNow, Salesforce, Workday, ...) that
    supplies data to Context Objects — EP1's counterpart to an Application
    (EP2). For this POC, "connected" means backed by static fixture data via
    `MockConnector` (see app/connectors/mock.py), not a live OAuth/API
    integration — that's real, separate future work, deliberately not built
    here (CLAUDE.md: flag a new external service before adding one; this
    isn't calling any external service at all yet).

    `type` identifies the *system/credential* — one Connector represents
    one integration (e.g. "our Salesforce org"), the same way a real
    OAuth connection or API key would grant access to everything in that
    org, not just one object type. Which specific object type a given
    Context Object reads *through* this Connector (Cases vs. Deals vs.
    some custom object, all from the same Salesforce login) is a property
    of the Context Object (`ContextObject.source_object_type`), not of
    the Connector — see `CONNECTOR_TYPE_REGISTRY` in
    app/services/context_objects.py, keyed by `type` -> {label,
    object_types: {key -> {label, fixture_path}}}. A single Connector row
    can back multiple Context Objects reading different object types,
    same as a single Application can have many instances.
    """

    __tablename__ = "connectors"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String(255), nullable=False)
    type = Column(String(50), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<Connector(id={self.id}, name={self.name!r}, type={self.type!r})>"


class ConnectorAttribute(Base):
    """
    One attribute the admin has explicitly selected for a Connector to read
    from its external system — EP1's counterpart to `FieldDefinition`
    (EP2). A Connector's raw source (a fixture, for this POC) may expose
    many fields, but a Context Object wrapping it only ever sees the ones
    selected here — same principle as an Application only ever extracting
    values for its defined FieldDefinitions, never arbitrary document
    content. `attribute_name` is a plain string, not FK'd to anything (the
    source has no local schema table to reference), same pattern as
    `Relationship.related_object_name`.

    `object_type` scopes the selection to one of the Connector's available
    object types (see Connector docstring — one Connector/credential can
    expose several, e.g. Salesforce Cases vs. Deals) — required because
    two object types from the same system rarely share a field
    vocabulary; a Case's fields and a Deal's fields need their own
    selections even though both come from the same Connector row.
    """

    __tablename__ = "connector_attributes"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    connector_id = Column(Integer, ForeignKey("connectors.id"), nullable=False)
    object_type = Column(String(100), nullable=False)
    attribute_name = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    connector = relationship("Connector")

    def __repr__(self):
        return f"<ConnectorAttribute(id={self.id}, connector_id={self.connector_id}, attribute_name={self.attribute_name!r})>"


class ContextObject(Base):
    """
    A reasoning object — an identity key, relationships to other objects,
    and reasoning instructions — that participates in ContextIQ's one
    relationship graph. Can originate from an Application (EP2, source_type
    "application", source_id -> Application.id) or a connected SaaS source
    (EP1, source_type "connector", source_id -> Connector.id) — same node
    type, same traversal rules either way (see CLAUDE.md: both entry points
    produce context objects in one graph).

    `identity_key` is the field NAME (e.g. "vendor_id") used to link this
    object's records to the same real-world entity across sources — not a
    specific value. Distinct from an `IdentityField` (added later), which
    marks a field as representing a *person* for stakeholder routing, not
    as the object's join key.

    `source_type`/`source_id`: source_id is deliberately not a DB foreign
    key — it's polymorphic, pointing at a different table depending on
    source_type, the same pattern already used elsewhere in this schema
    (e.g. TransitionRule.from_state/to_state are plain strings, not FKs).

    `status` mirrors Application's draft/live config-publish status.

    `review_role_label` is who *owns* this reference-object type for
    stakeholder-routing purposes — e.g. Purchase_Order -> "Procurement
    Manager", Vendor_Contract -> "Legal", Invoice -> "AP Manager". Distinct
    from `IdentityField` (a person *named in a specific record's data*,
    e.g. a contract's escalation contact): this is a role that reviews any
    Insight citing this object *type*, regardless of which record. Same
    "plain string, admin-set, matched against tenant Users.role at
    resolution time" convention as TransitionRule.approver_role — not a
    DB FK to Role, and not validated against the Role catalog at write
    time (see TransitionRuleCreate for precedent). Nullable: most Context
    Objects won't set this, and stakeholder routing simply skips any
    object type with nothing configured (see
    app/services/stakeholder_routing.py).

    `self_reasoning_prompt` is the same idea as `Relationship.reasoning_prompt`
    but for a check that needs no related object at all — e.g. "flag if
    seats_active is meaningfully below seat_count" on a Software License
    record, comparing two fields on the *same* record. Every other Insight
    so far compares data across a Relationship; this is what lets a Context
    Object generate one from its own fields alone (see
    generate_self_insight_endpoint) — same verified-citation pipeline,
    just no traversal involved. Nullable: most Context Objects won't need
    this either.

    `source_object_type` is only meaningful when source_type="connector" —
    which of that Connector's available object types this Context Object
    reads (see Connector docstring: one Connector/credential, several
    possible object types, e.g. Salesforce Cases vs. Deals). Null for
    source_type="application", where there's only ever one "object type"
    (the Application's own extraction schema).
    """

    __tablename__ = "context_objects"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String(255), nullable=False)
    identity_key = Column(String(255), nullable=False)
    source_type = Column(String(50), nullable=False)
    source_id = Column(Integer, nullable=False)
    source_object_type = Column(String(100), nullable=True)
    status = Column(String(50), nullable=False, default="draft", server_default="draft")
    review_role_label = Column(String(255), nullable=True)
    self_reasoning_prompt = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<ContextObject(id={self.id}, name={self.name!r}, "
            f"source_type={self.source_type!r}, source_id={self.source_id})>"
        )


class ContextObjectAttribute(Base):
    """
    One attribute an admin has selected as relevant for this Context
    Object's reasoning, with an optional description of what it means —
    an opt-in curation/enrichment layer on top of whatever the source
    (Application FieldDefinition / Connector's selected ConnectorAttribute)
    already technically exposes. Distinct from `identity_key` (the join
    field) and from `ConnectorAttribute`/`FieldDefinition` (which gate what
    exists at all): this is about which of those fields matter for *this*
    reasoning object and what they mean, so a reasoning prompt sees
    `priority (the incident's urgency level): High` instead of a bare
    `priority: High`.

    Deliberately opt-in, not opt-out: a Context Object with zero rows here
    falls back to showing everything the source already allows, unchanged
    — narrowing/enriching only kicks in once an admin has actually
    selected something, so this never silently breaks an object that
    hasn't been configured with it yet.
    """

    __tablename__ = "context_object_attributes"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    context_object_id = Column(Integer, ForeignKey("context_objects.id"), nullable=False)
    attribute_name = Column(String(255), nullable=False)
    description = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    context_object = relationship("ContextObject")

    def __repr__(self):
        return (
            f"<ContextObjectAttribute(id={self.id}, context_object_id={self.context_object_id}, "
            f"attribute_name={self.attribute_name!r})>"
        )


class Insight(Base):
    """
    A verified finding surfaced to the end user (see CLAUDE.md: always
    "Insight," never "Finding"/"Alert"). Only ever created after
    app/services/insight_verification.py's Python pass has independently
    re-checked every citation and any claimed computation against real
    data — an LLM's raw claim never becomes an Insight by itself, no
    matter how confident it reads.

    `citations` (JSON array of {source, field, value}) and `computation`
    (JSON {operation, operands, result}, nullable) store the *verified*
    structures, not free text — citations match the Admin mockup's
    monospace citation-line convention (severity bar + plain-language
    title + `source.field` citation).

    `source_record_id` is a plain string (an ApplicationInstance id or a
    connector's natural record id, whichever produced this Insight) — same
    polymorphic-by-necessity pattern as ContextObject.source_id, since
    which kind of id it is depends on the owning Context Object's
    source_type.

    `relationship_id` is nullable: a "self-check" Insight (see
    ContextObject.self_reasoning_prompt) compares fields on its own
    source record, not across a Relationship, so there's no relationship
    to point at. A "duplicate" Insight (see insight_type) also leaves this
    null — it compares two instances of the *same* Application, not a
    Relationship to a different Context Object.

    `insight_type` distinguishes "comparison" (relationship/self checks —
    citations are source.field pairs across different object types) from
    "duplicate" (app/services/duplicate_detection.py — citations are the
    same field on two sibling instances of one Application, e.g. two
    Invoices). Lets the frontend render each shape appropriately without
    inferring it from relationship_id being null two different ways.
    """

    __tablename__ = "insights"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    context_object_id = Column(Integer, ForeignKey("context_objects.id"), nullable=False)
    relationship_id = Column(Integer, ForeignKey("relationships.id"), nullable=True)
    source_record_id = Column(String(255), nullable=False)
    insight_type = Column(String(20), nullable=False, default="comparison", server_default="comparison")
    claim = Column(String, nullable=False)
    severity = Column(String(20), nullable=False)
    citations = Column(JSON, nullable=False)
    computation = Column(JSON, nullable=True)
    status = Column(String(20), nullable=False, default="open", server_default="open")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    context_object = relationship("ContextObject")
    tenant = relationship("Tenant")

    def __repr__(self):
        return f"<Insight(id={self.id}, severity={self.severity!r}, status={self.status!r})>"


class IdentityField(Base):
    """
    Marks a field on a Context Object as representing a *person* — distinct
    from `ContextObject.identity_key` (see CLAUDE.md: identity_key links a
    record to the same real-world entity across sources; an IdentityField
    is about who to notify/approve, not which entity a record is). E.g.
    Vendor_Contract.escalation_contact or Incident.assigned_to might each
    be marked, with `role_label` as the admin-authored description of who
    that person is in context ("Vendor Escalation Contact", not just a bare
    email) — used for stakeholder routing (a later task).

    No separate `is_identity` boolean: existence of a row here already
    means "this field is an identity field," the same "existence =
    selected" pattern already used by `ContextObjectAttribute` and
    `ConnectorAttribute` — a redundant boolean would just be a second way
    to express the same thing.
    """

    __tablename__ = "identity_fields"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    context_object_id = Column(Integer, ForeignKey("context_objects.id"), nullable=False)
    field_name = Column(String(255), nullable=False)
    role_label = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    context_object = relationship("ContextObject")

    def __repr__(self):
        return f"<IdentityField(id={self.id}, field_name={self.field_name!r}, role_label={self.role_label!r})>"


class Notification(Base):
    """
    A stakeholder-routing record — who was identified as needing to know
    about a high-severity Insight, and why. Two distinct routing paths
    populate this table (see app/services/stakeholder_routing.py):

    1. Named-in-the-data person, via `IdentityField` — `identity_field_id`
       set, `role_label` carried over from the IdentityField at routing
       time so this stays meaningful even if the IdentityField is later
       edited/deleted. `recipient_name`/`recipient_email` are populated
       when resolution found a real directory match (see
       app/services/identity.py); `matched_directory=False` means the raw
       field value (often an external contact) is all that's known.
    2. Role-owner, via `ContextObject.review_role_label` — `identity_field_id`
       is null (there's no field being resolved, just a tenant Users
       lookup by role), `raw_value` holds the role_label that triggered
       routing, and `matched_directory` is always True (an internal User
       row was actually found, not a raw external value).

    The actual send (Slack/email) is deliberately stubbed: `channel` stays
    `"stub"` and `sent` stays `False` — no external service is called yet
    (see CLAUDE.md: flag a new external service before adding one). This
    row existing and being visible in the UI is what makes routing
    verifiable end-to-end without needing a real integration first.
    """

    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    insight_id = Column(Integer, ForeignKey("insights.id"), nullable=False)
    identity_field_id = Column(Integer, ForeignKey("identity_fields.id"), nullable=True)
    role_label = Column(String(255), nullable=False)
    raw_value = Column(String(255), nullable=False)
    recipient_name = Column(String(255), nullable=True)
    recipient_email = Column(String(255), nullable=True)
    matched_directory = Column(Boolean, nullable=False, default=False, server_default="false")
    channel = Column(String(50), nullable=False, default="stub", server_default="stub")
    sent = Column(Boolean, nullable=False, default=False, server_default="false")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")
    insight = relationship("Insight")

    def __repr__(self):
        return f"<Notification(id={self.id}, role_label={self.role_label!r}, matched_directory={self.matched_directory})>"


class Relationship(Base):
    """
    One directed edge in the Context Object graph, e.g. Incident ->
    Vendor_Contract joined on vendor_id, traversed only when SLA breach is
    imminent. Attached to `context_object_id` (the owning side); the other
    side is named, not FK'd — `related_object_name` matches a
    ContextObject.name, plain string like TransitionRule.from_state/to_state
    or StateDefinition.name, so relationships stay data, not rigid schema.

    `join_condition` is a plain descriptive string for now (e.g.
    "affected_ci.vendor_id = contract.vendor_id") — the traversal function
    that actually evaluates it is a later task; this column just carries
    the intended join, authored by an admin or an AI suggestion.

    `traverse_condition` is a plain string, not a DB enum ("always",
    "last_24h", "on_breach_risk", ...) — new traverse semantics never need
    a migration, only a traversal-function code change (or eventually,
    config) to interpret a new value.

    `confirmed_at`: NULL by default, always — even for a relationship an
    Admin authored by hand. This is CLAUDE.md's non-negotiable rule: no
    relationship traverses, regardless of origin or confidence, until a
    human explicitly confirms it. Corollary: any traversal function must
    check this before pulling cross-object data.

    `suggested_by`/`confidence`: "admin" (manual, confidence always null) or
    "ai" (a proposed match from sampled field-value overlap between two
    Context Objects, confidence set). Once confirmed, the two are
    indistinguishable to the traversal engine — confirmation is what makes
    them behave identically, not the origin.

    `reasoning_prompt`: admin-authored guidance for what to check using
    *this specific* relationship (e.g. "flag if unit_price differs from the
    contract's negotiated rate") — one prompt per relationship rather than
    one big prompt per Context Object (user decision 2026-08-17, see
    TASKS.md Notes: each relationship is already one concrete comparison,
    so it's simpler to reason about — and to verify — than a single prompt
    trying to cover every connection at once). Same "prompt is data, not
    code" pattern as `FieldDefinition.extraction_prompt` — nullable, since a
    relationship can exist (and even traverse) before anyone's written what
    to do with the data it resolves.
    """

    __tablename__ = "relationships"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    context_object_id = Column(Integer, ForeignKey("context_objects.id"), nullable=False)
    related_object_name = Column(String(255), nullable=False)
    join_condition = Column(String, nullable=False)
    traverse_condition = Column(String(50), nullable=True)
    confirmed_at = Column(DateTime, nullable=True)
    suggested_by = Column(String(20), nullable=False, default="admin", server_default="admin")
    confidence = Column(Float, nullable=True)
    reasoning_prompt = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    context_object = relationship("ContextObject")
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<Relationship(id={self.id}, context_object_id={self.context_object_id}, "
            f"related_object_name={self.related_object_name!r}, confirmed_at={self.confirmed_at})>"
        )


class InstanceCreationTrigger(Base):
    """
    Config: when an instance of source_application_id reaches
    source_state_name, automatically create a new instance of whatever
    target_context_object_id wraps — e.g. an approved Vendor Contract
    spawning a Software License renewal record. This is the platform's
    first "write" capability: every reasoning feature up to this point
    only reads and compares (Insight, traversal); this is the first thing
    that creates a new record on its own.

    Targets a Context Object, not an Application directly — the same
    "same node type, same rules either way" unification CLAUDE.md already
    establishes for Application-backed (EP2) vs. connector-backed (EP1)
    Context Objects. When the target wraps an Application
    (`source_type="application"`), this creates an ApplicationInstance,
    same as always. When it wraps a Connector (`source_type="connector"`),
    this is meant to write a new record into that external system instead
    — a genuinely different, higher-risk capability (a real outbound API
    call, not just an internal write) that isn't implemented yet; see
    `app/workers/worker.py`'s creation-trigger job for the current
    NotImplementedError placeholder on that branch.

    `source_state_name` is a plain string, not FK'd to StateDefinition —
    same convention as TransitionRule.from_state/to_state: a trigger
    doesn't hard-break if the state gets renamed, it just stops matching
    (soft-invalidated), consistent with how a deleted/renamed state
    already affects TransitionRule.

    `field_mapping` (JSON: {target_field_name: source_field_name}) — which
    of the new instance's fields get populated from which of the
    triggering instance's ExtractedFields. A target field with no mapping,
    or whose mapped source field isn't present on that particular
    instance, is simply left unpopulated — same "partial field_values is
    fine" tolerance ApplicationInstanceCreate already has.

    Fires via Arq (see app/workers/worker.py's
    create_triggered_instance_job), not inline in the request handler —
    same "a state transition that kicks off further work belongs in the
    background worker" rule CLAUDE.md already establishes for extraction,
    not a new exception carved out just for this.

    Checked after /advance, /approve, and auto_advance_instance's loop —
    not after a manual /state override, /reject, or /cancel. Those are
    explicit admin/exception paths, not the governed flow this automates;
    firing a "real" creation off an admin override or a rejection would be
    surprising, not helpful.
    """

    __tablename__ = "instance_creation_triggers"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    source_application_id = Column(Integer, ForeignKey("applications.id"), nullable=False)
    source_state_name = Column(String(255), nullable=False)
    target_context_object_id = Column(Integer, ForeignKey("context_objects.id"), nullable=False)
    field_mapping = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<InstanceCreationTrigger(id={self.id}, source_application_id={self.source_application_id}, "
            f"source_state_name={self.source_state_name!r}, target_context_object_id={self.target_context_object_id})>"
        )


class InsightResolutionTrigger(Base):
    """
    Config: when an Insight generated from source_context_object_id gets
    resolved (status="resolved", specifically — never "disputed", since
    disputing an Insight means "this isn't actually real," the opposite of
    a reason to act on it), automatically create an instance of whatever
    target_context_object_id wraps. The second "write" capability, after
    InstanceCreationTrigger — that one reacts to a state change, this one
    reacts to a stakeholder confirming a finding, e.g. Procurement
    resolving an "N seats unused" Insight generating a requisition to
    right-size the license at renewal.

    Same Context-Object-as-target generalization as
    InstanceCreationTrigger — an Application-backed target creates an
    ApplicationInstance; a connector-backed target is meant to write into
    that external system instead (not yet implemented).

    `field_mapping` ({target_field_name: source_reference}) is the same
    idea as InstanceCreationTrigger.field_mapping, but source_reference
    has a slightly richer, still-fixed vocabulary — because what's worth
    carrying into the new record often isn't a field the triggering
    record already has (the *point* of a right-sizing requisition is a
    number nothing else stored):
      - a plain field name -> the triggering record's own field (same as
        InstanceCreationTrigger)
      - "$citations.<field_name>" -> the value of the Insight's own
        citation with that field name (first match) — e.g. a related
        object's real usage figure the Insight cited
      - "$computation.result" -> the Insight's verified computation result
      - "$claim" -> the Insight's plain-language claim text
    Deliberately a small, fixed set (see app/workers/worker.py's
    resolver) — same "restricted safe vocabulary, not free-form
    expressions" reasoning as InsightComputation.operation.
    """

    __tablename__ = "insight_resolution_triggers"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    source_context_object_id = Column(Integer, ForeignKey("context_objects.id"), nullable=False)
    target_context_object_id = Column(Integer, ForeignKey("context_objects.id"), nullable=False)
    field_mapping = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<InsightResolutionTrigger(id={self.id}, source_context_object_id={self.source_context_object_id}, "
            f"target_context_object_id={self.target_context_object_id})>"
        )


class ExternalWriteAttempt(Base):
    """
    A record of a trigger (InstanceCreationTrigger or InsightResolutionTrigger)
    firing against a connector-backed target Context Object — the write-side
    counterpart to Notification's "persisted, visible stub, not a real
    integration for now" pattern. No real external write exists yet (see
    app/connectors/writer.py); this row is what makes a connector-backed
    trigger firing verifiable end-to-end without one — the same reasoning
    that made Notification's stubbed Slack/email send visible rather than a
    silent log line.

    `trigger_type` is a plain string ("instance_creation" |
    "insight_resolution"), not a foreign key — the two trigger tables have
    no shared parent to point at, and this is purely descriptive, same
    "small fixed vocabulary, not a hard reference" reasoning already used
    elsewhere (e.g. InsightComputation.operation).

    `payload` is exactly the field_values the trigger resolved (its
    field_mapping already applied) — what would have been sent, had a real
    writer existed. `status` mirrors whatever the (currently always-stub)
    ConnectorWriter returned — "stubbed" today, would become "sent"/"failed"
    once a real implementation exists.
    """

    __tablename__ = "external_write_attempts"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    target_context_object_id = Column(Integer, ForeignKey("context_objects.id"), nullable=False)
    trigger_type = Column(String(50), nullable=False)
    trigger_id = Column(Integer, nullable=False)
    payload = Column(JSON, nullable=False)
    status = Column(String(50), nullable=False, default="stubbed")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<ExternalWriteAttempt(id={self.id}, target_context_object_id={self.target_context_object_id}, "
            f"trigger_type={self.trigger_type!r}, status={self.status!r})>"
        )


class TenantReasoningSchedule(Base):
    """
    Per-tenant configuration for the scheduled reasoning sweep (see
    app/workers/worker.py's run_scheduled_reasoning_job) — same "config is
    data, not code" shape as TenantLLMConfig: a single row per tenant,
    admin-editable via the Admin UI instead of a fixed hour/minute in
    Python.

    No row for a tenant means "use the default" (enabled, 02:00 UTC) —
    same permissive-when-unconfigured convention as
    ContextObjectAttribute's empty selection, so a tenant that's never
    touched this setting still gets a working nightly sweep.

    hour/minute are UTC, matching datetime.utcnow() elsewhere in this
    codebase. arq's cron_jobs list is fixed at worker-process-startup from
    Python code — it can't be re-registered per tenant at runtime — so a
    per-tenant, admin-editable time is honored by having the job itself
    fire on a tighter fixed tick (every 15 minutes) and self-check each
    tenant's configured hour/minute against the current UTC time, rather
    than hour/minute driving arq's own schedule directly.
    """

    __tablename__ = "tenant_reasoning_schedules"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, unique=True)
    enabled = Column(Boolean, nullable=False, default=True, server_default="true")
    hour = Column(Integer, nullable=False, default=2, server_default="2")
    minute = Column(Integer, nullable=False, default=0, server_default="0")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<TenantReasoningSchedule(tenant_id={self.tenant_id}, enabled={self.enabled}, "
            f"hour={self.hour}, minute={self.minute})>"
        )


class ReasoningJobRun(Base):
    """
    One row per tenant per sweep of the scheduled reasoning job (scheduled,
    manual "Run now", or immediate per-instance extraction-triggered — see
    `trigger`) — a persisted, visible execution history, same "persisted,
    visible record of what happened" pattern as Notification/
    ExternalWriteAttempt. Distinct from Insight itself: this records the
    *sweep*, not any one finding it produced.

    `trigger` ("scheduled" | "manual" | "extraction") distinguishes a
    cron-driven run, an Admin's manual "Run now" click, and an immediate
    run fired right after one instance's document extraction finishes (see
    run_reasoning_for_new_instance) — all three go through the same
    per-record check logic, this only records which one asked for it.

    `status` ("running" | "completed" | "failed"): the row is created with
    "running" the moment a sweep starts (committed immediately, before any
    checks run) so an Admin watching history sees it appear right away,
    not only once everything's done — then flipped to "completed"/"failed"
    at the end. `error_summary` is set only for "failed" — a whole
    tenant's sweep can still fail outside the per-record LLMProviderError
    handling every individual candidate already gets, and this is recorded
    here instead of only in server logs, so an Admin looking at history
    isn't left guessing why a run shows zero counts.

    `log` (JSON list of {at, message}) is a running, human-readable trace
    of what the sweep actually did — appended to (and committed) as each
    candidate is checked, not just written once at the end, so a details
    view can show live progress on a still-`running` row, not only a
    final summary.
    """

    __tablename__ = "reasoning_job_runs"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    trigger = Column(String(20), nullable=False)
    started_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    finished_at = Column(DateTime, nullable=True)
    candidates_checked = Column(Integer, nullable=False, default=0, server_default="0")
    insights_created = Column(Integer, nullable=False, default=0, server_default="0")
    insights_rejected = Column(Integer, nullable=False, default=0, server_default="0")
    status = Column(String(20), nullable=False, default="running", server_default="running")
    error_summary = Column(String, nullable=True)
    log = Column(JSON, nullable=False, default=list, server_default="[]")

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<ReasoningJobRun(id={self.id}, tenant_id={self.tenant_id}, trigger={self.trigger!r}, "
            f"status={self.status!r}, created={self.insights_created})>"
        )


class ReasoningCheckAttempt(Base):
    """
    The last time a specific (context_object, relationship-or-self,
    record) combination was actually checked — one row per combination,
    updated in place, not a history log (see ReasoningJobRun.log for that).
    This is what makes a check run genuinely *once* per data state instead
    of every sweep forever (user request 2026-08-20): "was this exact
    triple already checked, and has the record's data changed since?" —
    if not changed, skip; a scheduled/manual sweep re-asking the same
    question against unchanged data can only ever get the same answer.

    `outcome` ("created" | "rejected") is recorded whichever way
    generate_verified_insight came out — including "rejected," which
    itself is never otherwise persisted anywhere (a rejected draft leaves
    no Insight row at all). Deliberately NOT recorded for an LLMProviderError
    (an infra failure, e.g. Ollama unreachable) — that's not a real answer,
    so the next sweep should try again rather than treat it as settled.

    Applies uniformly regardless of whether an Insight from a prior
    "created" outcome is still open or has since been resolved/disputed —
    superseding an earlier decision this session that let a *resolved*
    Insight be re-flagged on unchanged data ("resolving is an
    acknowledgment, not a fix"). Reversed by explicit user request: once
    checked, stays settled until the data actually changes, regardless of
    what a human did with the earlier finding.

    `relationship_id` is nullable (self-check, mirrors Insight.relationship_id).
    No DB-level uniqueness constraint on the (tenant, context_object,
    relationship, record) tuple — relationship_id being nullable makes a
    partial/expression index awkward for little benefit; upserted via a
    plain select-then-insert-or-update in application code instead (see
    app/workers/worker.py's _record_check_attempt).
    """

    __tablename__ = "reasoning_check_attempts"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    context_object_id = Column(Integer, ForeignKey("context_objects.id"), nullable=False)
    relationship_id = Column(Integer, ForeignKey("relationships.id"), nullable=True)
    source_record_id = Column(String(255), nullable=False)
    checked_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    outcome = Column(String(20), nullable=False)

    # Relationships
    tenant = relationship("Tenant")

    def __repr__(self):
        return (
            f"<ReasoningCheckAttempt(context_object_id={self.context_object_id}, "
            f"relationship_id={self.relationship_id}, source_record_id={self.source_record_id!r}, "
            f"outcome={self.outcome!r})>"
        )
