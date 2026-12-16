"""In-process locks per conversation thread.

بيمنع طلبين approve متزامنين من استئناف نفس الـinterrupt مرتين، وبيتشارك مع
حذف المحادثة عشان الحذف مايحصلش بالتوازي مع resume شغال. in-process — بيحمي
worker واحد؛ عبر workers الـpending check في الداتابيز هو الحاجز (مع race ضيّق
موثّق في PROGRESS Backlog).
"""

import asyncio

_thread_locks: dict[str, asyncio.Lock] = {}


def thread_lock(thread_id: str) -> asyncio.Lock:
    lock = _thread_locks.get(thread_id)
    if lock is None:
        lock = asyncio.Lock()
        _thread_locks[thread_id] = lock
    return lock
