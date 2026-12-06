"""Strictly read-only access to a downloaded ledger snapshot.

The snapshot directory holds ``snapshot.db`` (a complete single-file SQLite
ledger) and ``snapshot.json`` (publication metadata). The downloader replaces
both files by atomic rename only and never writes them in place. Every request
opens a new connection, so a replaced copy is used without restarting.

Connections use ``mode=ro&immutable=1``: SQLite opens the file read-only,
takes no locks and creates no ``-wal``/``-shm`` side files, even when the copy
keeps the WAL flag of its source. Immutability holds because a connection
lives for a single request and the file it opened is never modified; a
replacement is a different file. ``PRAGMA query_only`` adds a second barrier.
Migrations and ``Database.initialize`` are never run here.
"""

import json
import os
import sqlite3
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator

from backend.database.connection import APPLICATION_ID, MIGRATIONS
from backend.services.errors import LedgerError

SNAPSHOT_NAME = "snapshot.db"
METADATA_NAME = "snapshot.json"
STALE_AFTER = timedelta(days=7)

MISSING = "Todavía no hay una copia disponible. Conectate a internet y volvé a abrir el visor."
FOREIGN = "La copia descargada no corresponde a este libro de cuentas."
NEWER = "La copia proviene de una versión más nueva del programa. Hay que actualizar el visor."
OLDER = (
    "La copia proviene de una versión anterior del programa. Publicá una copia nueva desde el PC."
)
DAMAGED = "La copia descargada está dañada. Esperá a la próxima actualización."


def supported_schema_version() -> int:
    return len(list(MIGRATIONS.glob("*.sql")))


def snapshot_problem(path: Path) -> str | None:
    """Return a Spanish explanation when the copy cannot be shown, else None."""
    if not path.is_file():
        return MISSING
    try:
        with closing_connection(path) as connection:
            return schema_problem(connection)
    except sqlite3.DatabaseError:
        return DAMAGED


def schema_problem(connection: sqlite3.Connection) -> str | None:
    application = connection.execute("PRAGMA application_id").fetchone()[0]
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    supported = supported_schema_version()
    if application != APPLICATION_ID:
        return FOREIGN
    if version > supported:
        return NEWER
    if version < supported:
        return OLDER
    return None


@contextmanager
def closing_connection(path: Path) -> Iterator[sqlite3.Connection]:
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        connection.execute("PRAGMA foreign_keys=ON")
        yield connection
    finally:
        connection.close()


class SnapshotDatabase:
    """Database-compatible reader for existing read controllers; never writes."""

    def __init__(self, directory: Path):
        self.directory = directory.resolve()
        self.path = self.directory / SNAPSHOT_NAME

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        if not self.path.is_file():
            raise LedgerError(MISSING, 503)
        try:
            with closing_connection(self.path) as connection:
                problem = schema_problem(connection)
                if problem:
                    raise LedgerError(problem, 503)
                yield connection
        except sqlite3.DatabaseError:
            raise LedgerError(DAMAGED, 503) from None

    def transaction(self):
        raise LedgerError("la copia de consulta es de solo lectura", 405)

    def initialize(self) -> None:
        raise LedgerError("la copia de consulta es de solo lectura", 405)


def parse_time(value) -> datetime | None:
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def read_metadata(directory: Path) -> dict:
    try:
        data = json.loads((directory / METADATA_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def system_boot_time() -> datetime | None:
    """Best-effort boot time; None when the platform does not expose it."""
    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/stat").read_text().splitlines():
                if line.startswith("btime "):
                    return datetime.fromtimestamp(int(line.split()[1]), timezone.utc)
        elif os.name == "nt":
            import ctypes

            uptime = ctypes.windll.kernel32.GetTickCount64() / 1000
            return datetime.fromtimestamp(time.time() - uptime, timezone.utc)
    except (OSError, ValueError, AttributeError):
        return None
    return None


@dataclass(frozen=True)
class ViewerStatus:
    published: str | None
    downloaded: str | None
    stale: bool
    missing: bool
    problem: str | None


def viewer_status(
    directory: Path,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    boot_time: Callable[[], datetime | None] = system_boot_time,
) -> ViewerStatus:
    """Describe the local copy.

    The copy is stale when there is no copy, when no successful download or
    check is recorded, when the last one happened before the current system
    boot, or when it is older than seven days. ``checked_at`` is optional: a
    downloader may record it when the published copy was already current.
    """
    path = directory / SNAPSHOT_NAME
    problem = snapshot_problem(path)
    missing = not path.is_file()
    metadata = read_metadata(directory) if not missing else {}
    published = parse_time(metadata.get("published_at"))
    downloaded = parse_time(metadata.get("downloaded_at"))
    checked = parse_time(metadata.get("checked_at"))
    latest = max((moment for moment in (downloaded, checked) if moment), default=None)
    boot = boot_time()
    stale = (
        missing
        or problem is not None
        or latest is None
        or now() - latest > STALE_AFTER
        or (boot is not None and latest < boot)
    )
    return ViewerStatus(
        published=published.isoformat() if published else None,
        downloaded=downloaded.isoformat() if downloaded else None,
        stale=stale,
        missing=missing,
        problem=problem,
    )
