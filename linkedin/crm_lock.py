"""Cross-host serialization for the CRM refresh workflow.

The CRM publisher mutates several related worksheet views.  A session-level
PostgreSQL advisory lock keeps two scheduler nodes from importing and
publishing the same workbook concurrently.  Tests and local SQLite runs use a
process-local non-blocking lock so accidental re-entry still fails closed.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from django.db import OperationalError, connections
from psycopg.errors import ConnectionTimeout


class CrmRefreshAlreadyRunning(RuntimeError):
    """Raised when another CRM refresh owns the global publisher lock."""


_LOCAL_LOCK = threading.Lock()
_CONNECT_RETRY_DELAYS = (5, 15)
logger = logging.getLogger(__name__)


def _connect_before_lock(lock_connection) -> None:
    """Retry typed connection timeouts only, before any lock SQL or body work.

    Once acquisition is attempted, even a timeout may hide a granted lock.
    Neither that SQL, the protected body nor release may be replayed here.
    """
    options = dict(lock_connection.settings_dict.get("OPTIONS", {}))
    timeout = int(options.get("connect_timeout") or 10)
    options["connect_timeout"] = min(timeout, 10) if timeout > 0 else 10
    lock_connection.settings_dict["OPTIONS"] = options
    for attempt in range(len(_CONNECT_RETRY_DELAYS) + 1):
        try:
            lock_connection.ensure_connection()
            return
        except OperationalError as exc:
            if (
                not isinstance(exc.__cause__, ConnectionTimeout)
                or attempt == len(_CONNECT_RETRY_DELAYS)
            ):
                raise
            lock_connection.close()
            delay = _CONNECT_RETRY_DELAYS[attempt]
            logger.warning(
                "CRM publisher connection timed out before lock acquisition; "
                "retrying in %ss (attempt %s of %s)",
                delay, attempt + 2, len(_CONNECT_RETRY_DELAYS) + 1,
            )
            time.sleep(delay)


def advisory_lock_key() -> int:
    digest = hashlib.blake2b(
        b"openoutreach:refresh-crm",
        digest_size=8,
    ).digest()
    return int.from_bytes(digest, byteorder="big", signed=True)


@contextmanager
def crm_refresh_lock() -> Iterator[None]:
    """Hold the CRM refresh lock for the complete import/publish cycle."""
    lock_connection = connections["default"].copy(alias="refresh_crm_lock")
    try:
        if lock_connection.vendor != "postgresql":
            if not _LOCAL_LOCK.acquire(blocking=False):
                raise CrmRefreshAlreadyRunning(
                    "Another CRM refresh is already running"
                )
            try:
                yield
            finally:
                _LOCAL_LOCK.release()
            return

        _connect_before_lock(lock_connection)
        key = advisory_lock_key()
        with lock_connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
            acquired = bool(cursor.fetchone()[0])
        if not acquired:
            raise CrmRefreshAlreadyRunning(
                "Another CRM refresh is already running"
            )
        try:
            yield
        finally:
            with lock_connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [key])
    finally:
        lock_connection.close()
