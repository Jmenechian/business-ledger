"""Consistent local ledger backups with calendar retention and verified restore.

Retention keeps at most four copies: the latest one plus the newest copy made
before the start of the current week, month and year (commercial time zone).
Each kept copy was the overall latest when its boundary passed, so no slot is
ever lost by deleting intermediate copies.
"""

import hashlib
import os
import re
import shutil
import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from backend.database.connection import APPLICATION_ID

NAME = re.compile(r"^ledger-(\d{8}T\d{12})Z\.db$")
STAMP = "%Y%m%dT%H%M%S%f"
SAFETY_PREFIX = "antes-de-restaurar-"
COMMERCIAL_ZONE = "America/Buenos_Aires"


class BackupError(Exception):
    pass


@dataclass(frozen=True)
class Backup:
    path: Path
    created_at: datetime

    @property
    def checksum_path(self) -> Path:
        return checksum_path(self.path)

    def checksum(self) -> str:
        try:
            return self.checksum_path.read_text(encoding="ascii").strip()
        except OSError:
            return ""


def checksum_path(path: Path) -> Path:
    return path.with_name(path.name + ".sha256")


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def verify(path: Path) -> None:
    """Reject copies that are not a healthy ledger of this application."""
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as copy:
            copy.execute("PRAGMA query_only=ON")
            if copy.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
                raise BackupError("la copia no corresponde a un libro de Business Ledger")
            if copy.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise BackupError("la copia no supera la verificación de integridad")
            if copy.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise BackupError("la copia tiene referencias inconsistentes")
    except sqlite3.Error as error:
        raise BackupError("la copia no es una base SQLite válida") from error


def copy_database(source: Path, destination: Path) -> None:
    """Online backup API copy; safe while the server keeps the ledger in WAL mode."""
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=5)) as origin:
        with closing(sqlite3.connect(destination)) as target:
            origin.backup(target)
            # Single self-contained file: no -wal/-shm companions to lose.
            target.execute("PRAGMA journal_mode=DELETE")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class BackupService:
    def __init__(
        self,
        database_path: Path,
        directory: Path,
        clock: Callable[[], datetime] = utc_now,
        zone: str = COMMERCIAL_ZONE,
    ):
        self.database_path = database_path.resolve()
        self.directory = directory.resolve()
        self.clock = clock
        self.zone = ZoneInfo(zone)
        self.lock = threading.Lock()
        self.last_error: str | None = None

    def available(self) -> list[Backup]:
        """Regular backups, newest first. Restore safety copies are not listed."""
        if not self.directory.is_dir():
            return []
        backups = []
        for path in self.directory.iterdir():
            match = NAME.match(path.name)
            if match and path.is_file():
                created = datetime.strptime(match[1], STAMP).replace(tzinfo=timezone.utc)
                backups.append(Backup(path, created))
        return sorted(backups, key=lambda backup: backup.created_at, reverse=True)

    def latest(self) -> Backup | None:
        backups = self.available()
        return backups[0] if backups else None

    def create(self) -> Backup:
        with self.lock:
            try:
                backup = self._create()
            except BackupError as error:
                self.last_error = str(error)
                raise
            except (OSError, sqlite3.Error) as error:
                self.last_error = "no se pudo crear el backup local"
                raise BackupError(self.last_error) from error
            self.last_error = None
            return backup

    def create_safely(self) -> Backup | None:
        """Never lets a backup failure undo or hide an already committed change."""
        try:
            return self.create()
        except BackupError as error:
            print(f"Backup: {error}", flush=True)
            return None

    def _create(self) -> Backup:
        if not self.database_path.is_file():
            raise BackupError("no existe la base de datos a respaldar")
        self.directory.mkdir(parents=True, exist_ok=True)
        now = self.clock().astimezone(timezone.utc)
        final = self.directory / f"ledger-{now.strftime(STAMP)}Z.db"
        temporary = final.with_name(final.name + ".tmp")
        sidecar = checksum_path(final)
        sidecar_temporary = sidecar.with_name(sidecar.name + ".tmp")
        try:
            copy_database(self.database_path, temporary)
            verify(temporary)
            checksum = digest(temporary)
            latest = self.latest()
            if latest and latest.checksum() == checksum:
                # Nothing changed since the latest copy: keep its true timestamp.
                return latest
            if final.exists():
                raise BackupError("ya existe un backup con la misma marca de tiempo")
            # Checksum first: a copy without one is never left as a regular backup.
            sidecar_temporary.write_text(checksum + "\n", encoding="ascii")
            os.replace(sidecar_temporary, sidecar)
            os.replace(temporary, final)
        finally:
            temporary.unlink(missing_ok=True)
            sidecar_temporary.unlink(missing_ok=True)
        self.prune(now)
        return Backup(final, now)

    def retained(self, backups: list[Backup], now: datetime) -> set[Path]:
        if not backups:
            return set()
        local = now.astimezone(self.zone)
        today = local.replace(hour=0, minute=0, second=0, microsecond=0)
        week = today - timedelta(days=today.weekday())
        month = today.replace(day=1)
        year = month.replace(month=1)
        keep = {backups[0].path}
        for boundary in (week, month, year):
            older = next((b for b in backups if b.created_at < boundary), None)
            if older:
                keep.add(older.path)
        return keep

    def prune(self, now: datetime) -> None:
        backups = self.available()
        keep = self.retained(backups, now)
        for backup in backups:
            if backup.path not in keep:
                backup.path.unlink(missing_ok=True)
                backup.checksum_path.unlink(missing_ok=True)
        for sidecar in self.directory.glob("ledger-*.db.sha256"):
            if not sidecar.with_name(sidecar.name.removesuffix(".sha256")).exists():
                sidecar.unlink()

    def status(self) -> dict[str, str | None]:
        latest = self.latest()
        return {
            "ultimo": latest.created_at.isoformat() if latest else None,
            "error": self.last_error,
        }

    def find(self, name: str) -> Backup:
        for backup in self.available():
            if backup.path.name == name:
                return backup
        raise BackupError("no existe ese backup")

    def restore(self, name: str) -> Path | None:
        """Replace the ledger with a verified backup; the server must be stopped.

        Returns the safety copy of the replaced ledger, kept outside retention.
        """
        backup = self.find(name)
        expected = backup.checksum()
        if not expected or digest(backup.path) != expected:
            raise BackupError("el backup fue alterado o le falta su verificación")
        verify(backup.path)
        safety = None
        if self.database_path.exists():
            stamp = self.clock().astimezone(timezone.utc).strftime(STAMP)
            safety = self.directory / f"{SAFETY_PREFIX}{stamp}Z.db"
            try:
                copy_database(self.database_path, safety)
            except sqlite3.Error:
                # A damaged ledger may not open; keep its raw files instead.
                safety.unlink(missing_ok=True)
                for suffix in ("", "-wal", "-shm"):
                    current = Path(str(self.database_path) + suffix)
                    if current.exists():
                        shutil.copy2(current, Path(str(safety) + suffix))
        with closing(sqlite3.connect(backup.path.as_uri() + "?mode=ro", uri=True)) as origin:
            with closing(sqlite3.connect(self.database_path, timeout=0)) as target:
                try:
                    target.execute("BEGIN EXCLUSIVE")
                    target.rollback()
                except sqlite3.OperationalError as error:
                    raise BackupError("la base está en uso; detené el servidor") from error
                origin.backup(target)
        verify_live(self.database_path)
        return safety


def verify_live(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection:
        if connection.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise BackupError("la base restaurada no supera la verificación de integridad")
