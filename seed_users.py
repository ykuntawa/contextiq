"""Seed test users into the database."""
import asyncio

from sqlalchemy import select

from app.auth import hash_password
from app.db import async_session_factory
from app.models import Tenant, User


async def seed_users():
    """Populate the database with test users."""
    
    async with async_session_factory() as session:
        # Check if tenant already exists
        result = await session.execute(select(Tenant).where(Tenant.name == "Acme Corp"))
        tenant = result.scalar()
        
        if not tenant:
            # Create a test tenant
            tenant = Tenant(name="Acme Corp")
            session.add(tenant)
            await session.flush()  # Get the ID
            print(f"✅ Created tenant: {tenant.name} (id={tenant.id})")
        else:
            print(f"✅ Tenant already exists: {tenant.name} (id={tenant.id})")
        
        # Check if user already exists
        result = await session.execute(select(User).where(User.email == "ap-manager@acme.com"))
        existing_user = result.scalar()
        
        if existing_user:
            print(f"✅ User already exists: {existing_user.email} (id={existing_user.id})")
            await session.commit()
            return
        
        # Create test user
        hashed_password = hash_password("password123")
        user = User(
            tenant_id=tenant.id,
            email="ap-manager@acme.com",
            password_hash=hashed_password,
            role="AP Manager",
        )
        session.add(user)
        await session.commit()
        
        print("✅ Test user seeded successfully:")
        print(f"  - Email: ap-manager@acme.com")
        print(f"  - Password: password123")
        print(f"  - Role: AP Manager")
        print(f"  - Tenant: {tenant.name}")


if __name__ == "__main__":
    asyncio.run(seed_users())
