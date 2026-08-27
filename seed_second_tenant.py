"""Seed a second tenant and user for testing tenant isolation."""
import asyncio

from app.auth import hash_password
from app.db import engine, async_session_factory
from app.models import Base, Tenant, User


async def seed():
    """Create second tenant and user."""
    async with async_session_factory() as session:
        # Check if tenant exists
        from sqlalchemy import select
        result = await session.execute(select(Tenant).where(Tenant.name == "Beta Corp"))
        existing = result.scalar()

        if existing:
            print("✓ Tenant 'Beta Corp' already exists (id={})".format(existing.id))
            return

        # Create second tenant
        tenant = Tenant(name="Beta Corp")
        session.add(tenant)
        await session.flush()

        # Create user for second tenant
        user = User(
            tenant_id=tenant.id,
            email="ap-manager@betacorp.com",
            password_hash=hash_password("password123"),
            role="AP Manager",
        )
        session.add(user)

        await session.commit()
        print(f"✓ Created tenant 'Beta Corp' (id={tenant.id}) with user ap-manager@betacorp.com (id={user.id})")


if __name__ == "__main__":
    asyncio.run(seed())
