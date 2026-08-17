"""Redis Streams transport (step 3): events across machines.

Включается переменной STUDIO_REDIS_URL (например redis://127.0.0.1:6379/0).
Файловая шина (events.jsonl) остаётся всегда — она источник истины и replay
проекта; Redis — транспорт для распределённых консьюмеров. Протокол событий
не меняется: в стрим кладётся тот же JSON.

  producer:  RedisSink — подписчик EventBus, XADD в stream "studio:events"
  consumer:  tail_stream() — XREAD с блокировкой, генератор строк JSON
"""
from __future__ import annotations

import os
from typing import Iterator

STREAM = os.environ.get("STUDIO_REDIS_STREAM", "studio:events")
MAXLEN = int(os.environ.get("STUDIO_REDIS_MAXLEN", "100000"))


def redis_url() -> "str | None":
    return os.environ.get("STUDIO_REDIS_URL")


class RedisSink:
    """EventBus sink: every Studio event goes to the shared stream."""

    def __init__(self, url: str):
        import redis
        self.client = redis.Redis.from_url(url)
        self.client.ping()

    def __call__(self, event) -> None:  # StudioEvent
        self.client.xadd(STREAM, {"e": event.to_json()},
                         maxlen=MAXLEN, approximate=True)


def tail_stream(url: str, replay: bool = True,
                block_ms: int = 1000) -> "Iterator[str]":
    """Yield event JSON strings: full history (optional), then live."""
    import redis
    client = redis.Redis.from_url(url)
    last_id = "0" if replay else "$"
    while True:
        batches = client.xread({STREAM: last_id}, block=block_ms, count=500)
        for _stream, entries in batches or []:
            for entry_id, fields in entries:
                last_id = entry_id.decode()
                yield fields[b"e"].decode()
