"""Seed Legal/CFO test users for Acme Corp, for testing approval-gated transitions."""
import asyncio

from sqlalchemy import select

from app.auth import hash_password
from app.db import async_session_factory
from app.models import Tenant, User

USERS = [
    ("legal@acme.com", "Legal"),
    ("cfo@acme.com", "CFO"),
]


async def seed():
    async with async_session_factory() as session:
        tenant = (
            await session.execute(select(Tenant).where(Tenant.name == "Acme Corp"))
        ).scalar()

        for email, role in USERS:
            existing = (await session.execute(select(User).where(User.email == email))).scalar()
            if existing:
                print(f"✓ {email} already exists")
                continue

            user = User(
                tenant_id=tenant.id,
                email=email,
                password_hash=hash_password("password123"),
                role=role,
            )
            session.add(user)
            print(f"✓ Created {email} ({role})")

        await session.commit()


if __name__ == "__main__":
    asyncio.run(seed())
