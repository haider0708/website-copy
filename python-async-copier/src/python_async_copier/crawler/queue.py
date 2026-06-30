from __future__ import annotations

import asyncio
from dataclasses import dataclass


@dataclass(frozen=True)
class QueuedUrl:
    url: str
    depth: int


class UrlQueue:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[QueuedUrl] = asyncio.Queue()
        self.seen: set[str] = set()

    async def add(self, url: str, depth: int) -> bool:
        if url in self.seen:
            return False
        self.seen.add(url)
        await self._queue.put(QueuedUrl(url=url, depth=depth))
        return True

    async def get(self) -> QueuedUrl:
        return await self._queue.get()

    def task_done(self) -> None:
        self._queue.task_done()

    async def join(self) -> None:
        await self._queue.join()
