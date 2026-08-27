"""
Seed one Admin user per existing tenant.

Bootstraps around a real gap: creating a user or assigning a role requires
being an Admin (app/api/users.py, app/api/roles.py), but no seeded user has
ever had the Admin role — so there was no way to reach the Admin-only
Users/Roles/Settings controls at all. Idempotent — safe to re-run.
"""
import asyncio

from sqlalchemy import select

from app.auth import hash_password
from app.db import async_session_factory
from app.models import Tenant, User

ADMIN_PASSWORD = "admin123"


async def seed_admin_users():
    async with async_session_factory() as session:
        result = await session.execute(select(Tenant))
        tenants = result.scalars().all()

        for tenant in tenants:
            slug = tenant.name.lower().replace(" ", "")
            email = f"admin@{slug}.com"

            existing = await session.execute(
                select(User).where(User.tenant_id == tenant.id, User.email == email)
            )
            if existing.scalar() is not None:
                print(f"✅ Admin already exists for {tenant.name}: {email}")
                continue

            user = User(
                tenant_id=tenant.id,
                email=email,
                password_hash=hash_password(ADMIN_PASSWORD),
                role="Admin",
            )
            session.add(user)
            print(f"✅ Created Admin for {tenant.name}: {email} / {ADMIN_PASSWORD}")

        await session.commit()


if __name__ == "__main__":
    asyncio.run(seed_admin_users())
