"""Seed roles into the database."""
import asyncio

from sqlalchemy import select

from app.db import async_session_factory
from app.models import Role


async def seed_roles():
    """Populate the roles table with standard roles."""
    
    roles_to_seed = [
        Role(name="AP Manager", description="Accounts Payable Manager"),
        Role(name="CFO", description="Chief Financial Officer"),
        Role(name="Legal", description="Legal Department"),
        Role(name="Admin", description="System Administrator"),
    ]

    async with async_session_factory() as session:
        # Check if roles already exist
        result = await session.execute(select(Role))
        existing_roles = result.scalars().all()
        
        if existing_roles:
            print(f"✅ Roles already seeded. Found {len(existing_roles)} roles:")
            for role in existing_roles:
                print(f"  - {role.name}: {role.description}")
            return

        # Insert roles
        session.add_all(roles_to_seed)
        await session.commit()
        
        print("✅ Roles seeded successfully:")
        for role in roles_to_seed:
            print(f"  - {role.name}: {role.description}")


if __name__ == "__main__":
    asyncio.run(seed_roles())
