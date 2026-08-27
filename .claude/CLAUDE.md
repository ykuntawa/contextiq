# CLAUDE.md — ContextIQ

Guidance for Claude Code when working in this repo. Read this before generating or modifying code.

## Platform vs. Vertical — read this first

**ContextIQ is a platform. Vendor Contract is the first vertical, built to prove the platform — not a purpose-built app.**

Before implementing any model, schema, or endpoint, ask: *"Would this work if the next vertical were Insurance Claims or Purchase Orders, with zero code changes — only new Admin-UI configuration?"* If the answer is no, the design is too specific to this vertical and needs to be generalized.

Concretely, this means:
- Document types (Vendor Contract, Purchase Order, Insurance Claim, ...) are **data**, not separate Python models. A Purchase Order is not a new table — it's a second `Application` instance using the exact same generic pipeline as Vendor Contract.
- Extraction schemas (which fields a document type has) are **data**, defined via Admin UI, not hardcoded columns.
- State machines (Draft → Legal Review → ... ) are **data**, defined per Application via Admin UI, not a fixed Python enum.
- Insight rules operate on generic reference objects, not on a hardcoded "contract" parameter.

The test for whether Vendor Contract POC work is done right: standing up Purchase Order as a second document type should require **zero new backend code** — only new Admin config (new Application definition, new field definitions, new state flow). If it requires a new model or a new enum, that's a signal the design leaked vertical-specific assumptions into the platform layer.

## What ContextIQ is

AI reasoning platform with two entry points that both produce **context objects** in one relationship graph:
- **EP1** — connect existing SaaS apps (ServiceNow, Salesforce, Workday) and reason across them
- **EP2** — upload documents; AI infers structure and produces a governed app with state flow + approvals, all defined as configuration, not code

First vertical / POC: **contract compliance** — upload vendor contracts, check every incoming invoice against contract terms **and/or purchase orders**, flag discrepancies before payment. Competitors (Coupa, SAP, HighRadius) check invoice vs. PO only. Nobody checks invoice vs. contract — and nobody flags PO vs. contract disagreements either, which the same generic reference-checking design gets for free.

## Stack

- **Language:** Python (3.12+)
- **Framework:** FastAPI (async)
- **ORM:** SQLAlchemy 2.0 (async engine, `AsyncSession`)
- **Primary DB:** PostgreSQL
- **Vector store:** pgvector (Postgres extension — no separate service). Reassess only if embedding volume outgrows it; Qdrant is the fallback, not the default.
- **Cache / queue backing store:** Redis
- **Task queue:** Arq (async, Redis-backed). Do not introduce Celery or use FastAPI `BackgroundTasks` for anything that needs retries, scheduling, or persistence (state transitions, expiry checks, notification delivery).
- **Auth:** Custom JWT (`python-jose` or `PyJWT`) + `passlib` for hashing, with tenant-scoped RBAC. No managed auth vendor (Auth0/Clerk) — roles are domain-specific (AP Manager, CFO, Legal, Admin) and resolved dynamically (see Identity fields below), which off-the-shelf auth doesn't model.
- **File storage:** local disk by default, behind a `FileStorage` Protocol (`app/storage/`) so an S3-compatible backend can be swapped in later via `storage_backend` config with no endpoint changes. No S3/MinIO client added yet — flag before adding one.

All choices above are open source / self-hostable by requirement — don't substitute a hosted/paid service without asking first.

## Repo conventions

- Package manager: **uv**, Python 3.12 (`uv venv --python 3.12 .venv`, `uv pip install -e ".[dev]"`).
- Migrations: **Alembic** — never edit a migration that's already been applied/merged; always create a new one. Still generate a migration for every schema change, even pre-v1 — it's what makes a bad design decision cleanly reversible via `alembic downgrade` instead of hand-written recovery SQL. But **pre-v1, migration *history* is disposable, not sacred**: freely delete migration files for reverted/abandoned changes (after confirming via `grep down_revision` that nothing else in `migrations/versions/` depends on them), don't try to keep the chain "clean" through every design experiment, and squash the whole chain into one baseline migration as an explicit step right before v1 ships — that's when a reproducible, permanent history actually starts to matter (real environments, real data to upgrade).
- Async everywhere: routes, DB calls, and Arq jobs should all be `async def`. No sync SQLAlchemy sessions in request handlers.
- Config via environment variables + `pydantic-settings`, not hardcoded values.
- Folder layout so far: `app/api` (routers), `app/connectors` (SourceConnector protocol + implementations), `app/auth.py`, `app/config.py`, `app/db.py`, `app/models.py` flat for now — split into `app/services`, `app/workers` as those get built.
- Test runner: **pytest** (+ `pytest-asyncio`, `httpx` for endpoint tests), `asyncio_mode = "auto"` set in `pyproject.toml`. Tests live in `tests/`.
- Lint/format/type-check: **ruff**, **black**, **mypy** — installed via the `dev` extra.
- Fixture files (`fixtures/*.json`) are flat JSON lists of record dicts — object type is supplied by the caller, not embedded in the file. Use `MockConnector.from_fixture_file(path, object_type)` to load one.

## Domain model — must stay consistent

- **Application** — a document type definition (name, description) + its extraction schema + state machine + approval rules (EP2). Configured in Admin, **stored as data**:
  - Extraction schema → `FieldDefinition` rows (application_id, field_name, field_type, is_required) — not hardcoded columns per document type.
  - State machine → state/transition definitions stored as data per Application (table or JSON column), not a fixed Python enum. A new vertical with a different lifecycle must not require a code change.
  - An uploaded document's extracted values live in `ExtractedField` (EAV-style: application_instance_id, field_name, value, confidence) — already generic, keep it that way.
  - **Purchase Order is a second Application instance, not a new model.** If adding it requires new tables beyond config rows, something has leaked vertical-specific logic into the platform layer.
- **Context Object** — a reasoning object with an identity key, relationships to other objects, and reasoning queries. Can originate from an Application (EP2) or a connected SaaS source (EP1) — **same node type, same traversal rules** either way.
- **Connector** — a connected external system (ServiceNow, Salesforce, Workday, NetSuite AP, etc.) that supplies live data to Context Objects.
- **Identity field** — a field on a Context Object marked as representing a *person* (not data), used to auto-resolve who to notify/approve. Distinct from the record's identity **key** (which links data across sources for the same entity).
- **Insight** — what the product surfaces to end users (never call this "Findings" or "Alerts" in code, comments, or API responses). Has a severity (`high`/`medium`/`low`), a plain-language description, and a citation (which source field(s) it's grounded in).

## Insight rules — reference-agnostic by design

An Insight rule compares an Invoice against **whichever reference objects are connected** for that vendor/transaction — Contract, PO, or both. Never write a rule signature as `check_x(contract, invoice)`. Use the generalized form instead:

```python
def check_rate_mismatch(invoice: Invoice, references: list[ReferenceObject]) -> Insight | None:
    ...
```

This is what makes two things possible without extra rule types:
- If only a PO is connected, checks run against PO; if only a contract, against contract; if both, against both.
- A **PO-vs-contract disagreement** (PO price doesn't match the negotiated contract rate) is itself a distinct, valuable Insight — nobody else surfaces this, and it falls out of the same generic design rather than needing bespoke logic.

## Non-negotiable architecture rule

**AI-suggested relationships between Context Objects are never auto-applied.** The AI proposes a field-match relationship with a confidence score; a human must confirm before the system traverses it. This is a deliberate trust-vs-convenience tradeoff, not a v1 shortcut — do not build or suggest an "auto-confirm above threshold X" path unless explicitly asked.

Corollary: any endpoint or job that traverses a relationship must check a `confirmed_at` (or equivalent) flag before pulling cross-object data.

## Multi-tenancy & roles

- Every table that holds tenant data needs a `tenant_id` and every query must be tenant-scoped — no cross-tenant leakage, including in background jobs.
- Roles referenced in mockups/docs: AP Manager, CFO, Legal (often a group, not one user), Procurement Manager, Admin. Role resolution can come from a directory sync (e.g. Workday) or be set manually — model both.

## Frontend reference (already built, HTML/CSS/JS mockups)

Not the production frontend stack, but authoritative for product conventions the API needs to support:
- Shell: top nav (Workspace / Admin) → sidebar → main content, `contextiq_product.html`
- Signature UI pattern: insight card = severity bar + plain-language title + monospace citation line (`contract.section_4_2 → invoice.line_3.unit_price`) — the API's insight response shape should map cleanly to this (severity, title, citation array of `{source, field}`).
- Admin config flows are 3–4 step wizards (Applications: document type → extraction prompt → state flow → approvals; Context Objects: connect sources → define object/relationships → mark identity fields) — mirror this shape in any config-related API (e.g. draft vs. live status per step). These wizard steps are exactly what writes the `FieldDefinition` and state-machine config rows described above — the Admin UI is the authoring tool for platform config, not a settings page bolted onto a fixed schema.

## Workflow

- Work off `TASKS.md`, one unchecked item at a time — don't scaffold multiple sections ahead of what's been verified.
- Each task in `TASKS.md` has a stated pass/fail check. After implementing a task, run/demonstrate that check and report the result before moving to the next task — don't mark it done on the basis that the code "looks right."
- If a task turns out bigger than it looked once you're in it, stop and split it into smaller tasks in `TASKS.md` rather than pushing through unverified.
- Update `TASKS.md` as you go: check off completed items, and log anything that changed from the original plan (a rule got relaxed, a fixture shape changed, a task got split) in its Notes section — so `CLAUDE.md` and `TASKS.md` don't silently drift from what's actually true.
- The one exception to "one task at a time": a model + its migration + the endpoint that uses it are a single verifiable unit even when listed as separate lines — use judgment, don't fragment things that can't be checked independently.

## Things Claude Code should not do

- Don't auto-apply relationship traversals (see above).
- Don't add a managed auth/vector/queue service in place of the open-source choices above without flagging it first.
- Don't rename core vocabulary (Insight, Context Object, Application, Connector, Identity field) — these are used in the pitch deck and technical design doc, not just the code.
- Don't write sync DB code in async request handlers.
- Don't create a new Python model or table for a new document type or vertical (e.g. `PurchaseOrder`, `InsuranceClaim`) — that belongs in `Application` + `FieldDefinition` + `ExtractedField` as config/data, not schema.
- Don't hardcode a document type's field list, state list, or transition rules in Python — they must be readable/writable as data so the Admin UI wizard is the actual source of truth.

---
*Living document — correct anything above that doesn't match reality, and extend it as new platform-vs-vertical judgment calls come up.*
