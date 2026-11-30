"""Optional cache behavior without a running Redis service."""

from redis.exceptions import ConnectionError

from app.services import cache


def test_cache_falls_back_to_loader_when_redis_is_disabled(monkeypatch) -> None:
    monkeypatch.setattr(cache.settings, "redis_url", None)
    cache._client.cache_clear()
    called = []

    result = cache.cached_value("kpis", lambda: called.append(True) or {"orders": 3})

    assert result == {"orders": 3}
    assert called == [True]


def test_cache_falls_back_to_loader_when_redis_is_unavailable(monkeypatch) -> None:
    class UnavailableRedis:
        def get(self, _key: str) -> None:
            raise ConnectionError("unavailable")

    loaded = []

    def loader() -> dict[str, int]:
        loaded.append(True)
        return {"value": 7}

    monkeypatch.setattr(cache, "_client", lambda: UnavailableRedis())

    assert cache.cached_value("test-key", loader) == {"value": 7}
    assert loaded == [True]
