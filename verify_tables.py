"""Verify tables were created in the database."""
import asyncio
from sqlalchemy import inspect, text

from app.db import engine


async def verify_tables():
    """Check what tables exist."""
    async with engine.begin() as conn:
        result = await conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"))
        tables = result.fetchall()
        print("✅ Tables in database:")
        for (table_name,) in tables:
            print(f"  - {table_name}")


if __name__ == "__main__":
    asyncio.run(verify_tables())
