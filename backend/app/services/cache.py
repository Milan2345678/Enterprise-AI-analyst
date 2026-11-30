"""Short-lived optional Redis caching for repeat dashboard aggregates."""

import json
import logging
from collections.abc import Callable
from functools import lru_cache
from typing import Any, TypeVar

from redis import Redis
from redis.exceptions import RedisError

from app.config import settings

logger = logging.getLogger(__name__)
Value = TypeVar("Value")


@lru_cache(maxsize=1)
def _client() -> Redis | None:
    if not settings.redis_url:
        return None
    return Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=1,
    )


def cached_value(key: str, loader: Callable[[], Value], ttl_seconds: int = 30) -> Value:
    """Read or populate a cache entry while keeping Redis optional."""
    client = _client()
    if client is None:
        return loader()

    try:
        cached = client.get(key)
    except RedisError:
        logger.warning("Redis cache read failed; querying PostgreSQL.")
        return loader()
    if cached is not None:
        try:
            return json.loads(cached)
        except json.JSONDecodeError:
            logger.warning("Redis cache entry was malformed; refreshing it.")

    value = loader()
    try:
        client.setex(key, ttl_seconds, json.dumps(value, default=str))
    except RedisError:
        logger.warning("Redis cache write failed; returning the PostgreSQL result.")
    return value
