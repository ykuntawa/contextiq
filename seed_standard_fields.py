"""Seed standard fields into the database, per tenant."""
import asyncio

from sqlalchemy import select

from app.db import async_session_factory
from app.models import StandardField, Tenant

STANDARD_FIELDS = [
    ("vendor_id", "string", "Vendor identifier, shared across connectors and Applications"),
    ("vendor_name", "string", "Vendor display name"),
    ("effective_date", "date", "Date a contract/PO takes effect"),
    ("contract_value", "number", "Total contract value"),
    ("unit_price", "number", "Price per unit, used to match invoice line items"),
    ("quantity", "number", "Quantity, used to match invoice line items"),
]


async def seed_standard_fields():
    """Populate standard_fields for every existing tenant."""

    async with async_session_factory() as session:
        tenants = (await session.execute(select(Tenant))).scalars().all()

        for tenant in tenants:
            existing = (
                await session.execute(
                    select(StandardField).where(StandardField.tenant_id == tenant.id)
                )
            ).scalars().all()

            if existing:
                print(f"✅ Standard fields already seeded for {tenant.name}. Found {len(existing)}:")
                for field in existing:
                    print(f"  - {field.name}: {field.field_type}")
                continue

            fields_to_seed = [
                StandardField(tenant_id=tenant.id, name=name, field_type=field_type, description=description)
                for name, field_type, description in STANDARD_FIELDS
            ]
            session.add_all(fields_to_seed)
            await session.commit()

            print(f"✅ Standard fields seeded for {tenant.name}:")
            for name, field_type, _ in STANDARD_FIELDS:
                print(f"  - {name}: {field_type}")


if __name__ == "__main__":
    asyncio.run(seed_standard_fields())
