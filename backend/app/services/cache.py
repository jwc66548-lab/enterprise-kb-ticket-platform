"""缓存抽象：Redis（生产） / 进程内内存（本地零依赖），含 TTL 与简单统计。"""

from __future__ import annotations

import json
import threading
import time
from abc import ABC, abstractmethod
from typing import Any

from app.core.logging import get_logger

logger = get_logger("app.cache")


class BaseCache(ABC):
    backend: str = "base"

    @abstractmethod
    def get(self, key: str) -> str | None: ...

    @abstractmethod
    def set(self, key: str, value: str, ttl: int = 3600) -> None: ...

    @abstractmethod
    def delete(self, key: str) -> None: ...

    @abstractmethod
    def incr(self, key: str) -> int: ...

    @abstractmethod
    def get_int(self, key: str) -> int: ...

    # ---- JSON 便捷方法 ----
    def get_json(self, key: str) -> Any | None:
        raw = self.get(key)
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("缓存值无法解析为 JSON: key=%s", key)
            return None

    def set_json(self, key: str, value: Any, ttl: int = 3600) -> None:
        self.set(key, json.dumps(value, ensure_ascii=False), ttl)

    def ping(self) -> bool:
        return True

    def close(self) -> None:
        return None


class MemoryCache(BaseCache):
    """线程安全的进程内缓存（TTL + 容量上限），用于本地开发 / 测试 / Redis 不可用时的降级。"""

    backend = "memory"

    def __init__(self, max_items: int = 4096):
        self._data: dict[str, tuple[str, float | None]] = {}
        self._counters: dict[str, int] = {}
        self._lock = threading.RLock()
        self._max_items = max_items

    def _purge_expired(self, now: float) -> None:
        expired = [k for k, (_, exp) in self._data.items() if exp is not None and exp <= now]
        for key in expired:
            self._data.pop(key, None)

    def get(self, key: str) -> str | None:
        now = time.time()
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return None
            value, expires_at = item
            if expires_at is not None and expires_at <= now:
                self._data.pop(key, None)
                return None
            return value

    def set(self, key: str, value: str, ttl: int = 3600) -> None:
        now = time.time()
        with self._lock:
            if len(self._data) >= self._max_items:
                self._purge_expired(now)
                if len(self._data) >= self._max_items:
                    # 简单淘汰：移除最早过期的 10% 或最旧条目
                    for k in list(self._data.keys())[: max(1, self._max_items // 10)]:
                        self._data.pop(k, None)
            expires_at = now + ttl if ttl and ttl > 0 else None
            self._data[key] = (value, expires_at)

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def incr(self, key: str) -> int:
        with self._lock:
            self._counters[key] = self._counters.get(key, 0) + 1
            return self._counters[key]

    def get_int(self, key: str) -> int:
        with self._lock:
            return self._counters.get(key, 0)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._counters.clear()


class RedisCache(BaseCache):
    backend = "redis"

    def __init__(self, url: str):
        import redis  # 延迟导入，未启用 Redis 时无需安装

        self._client = redis.from_url(url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2)
        self._client.ping()

    def get(self, key: str) -> str | None:
        return self._client.get(key)

    def set(self, key: str, value: str, ttl: int = 3600) -> None:
        self._client.setex(key, max(1, ttl), value) if ttl and ttl > 0 else self._client.set(key, value)

    def delete(self, key: str) -> None:
        self._client.delete(key)

    def incr(self, key: str) -> int:
        return int(self._client.incr(key))

    def get_int(self, key: str) -> int:
        value = self._client.get(key)
        return int(value) if value is not None else 0

    def ping(self) -> bool:
        try:
            return bool(self._client.ping())
        except Exception:
            return False

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass


def build_cache(redis_url: str | None) -> BaseCache:
    if redis_url:
        try:
            cache = RedisCache(redis_url)
            logger.info("已连接 Redis 缓存: %s", redis_url)
            return cache
        except Exception as exc:  # Redis 不可用时自动降级，不阻塞主流程
            logger.warning("Redis 不可用，降级为内存缓存: %s", exc)
    return MemoryCache()
