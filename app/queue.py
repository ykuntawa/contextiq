"""Shared Arq Redis connection pool for enqueueing background jobs from request handlers."""
from arq import ArqRedis, create_pool
from arq.connections import RedisSettings

from app.config import settings

_pool: ArqRedis | None = None


async def get_arq_pool() -> ArqRedis:
    """FastAPI dependency: lazily create (once) and return the Arq connection pool."""
    global _pool
    if _pool is None:
        _pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    return _pool
