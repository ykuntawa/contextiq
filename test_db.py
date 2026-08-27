"""Throwaway script to test SQLAlchemy async engine with Postgres."""
import asyncio
from sqlalchemy import text

from app.db import engine


async def test_connection():
    """Test a simple SELECT 1 query."""
    async with engine.begin() as conn:
        result = await conn.execute(text("SELECT 1"))
        value = result.scalar()
        print(f"✅ Connection successful. SELECT 1 returned: {value}")


if __name__ == "__main__":
    asyncio.run(test_connection())
