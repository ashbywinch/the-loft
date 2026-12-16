"""Probe whether the current thread holds the store's write lock.

The check uses only the public `acquire(blocking=False)` API from another
thread: that attempt fails while this thread holds the lock and succeeds when
the lock is free. The helper is deterministic — an Event synchronises the
probe thread, with no sleeps or timeouts.
"""

from __future__ import annotations

import threading


def lock_held(lock: threading.RLock) -> bool:
    """Whether this thread holds *lock*, asked from a fresh probe thread."""
    done = threading.Event()
    outcome: list[bool] = []

    def attempt() -> None:
        acquired = lock.acquire(blocking=False)
        if acquired:
            lock.release()
        outcome.append(not acquired)
        done.set()

    thread = threading.Thread(target=attempt)
    thread.start()
    done.wait()
    thread.join()
    return outcome[0]
