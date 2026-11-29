import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.controllers import client_controller
from backend.database.connection import Database
from backend.main import create_app
from backend.models.client import ClientCreate
from backend.services.backups import SAFETY_PREFIX, BackupError, BackupService, verify


class Clock:
    def __init__(self, start: datetime):
        self.now = start

    def __call__(self) -> datetime:
        return self.now


def names(database: Database) -> list[str]:
    with database.connect() as connection:
        return [row["name"] for row in connection.execute("SELECT name FROM clients ORDER BY id")]


def add_client(database: Database, name: str) -> None:
    client_controller.create_client(database, ClientCreate(nombre=name))


def service(database: Database, tmp_path: Path, clock: Clock) -> BackupService:
    return BackupService(database.path, tmp_path / "backups", clock=clock)


def test_backup_is_single_verified_file_with_checksum(database, tmp_path):
    add_client(database, "Cuenta sintética")
    backup = service(database, tmp_path, Clock(datetime(2026, 11, 28, 15, tzinfo=timezone.utc)))
    created = backup.create()
    verify(created.path)
    assert len(created.checksum()) == 64
    assert sorted(p.name for p in created.path.parent.iterdir()) == [
        created.path.name,
        created.path.name + ".sha256",
    ]
    with sqlite3.connect(created.path) as copy:
        assert copy.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
        assert copy.execute("SELECT name FROM clients").fetchall() == [("Cuenta sintética",)]
    assert backup.status() == {"ultimo": "2026-11-28T15:00:00+00:00", "error": None}


def test_unchanged_ledger_reuses_latest_backup(database, tmp_path):
    clock = Clock(datetime(2026, 11, 28, 15, tzinfo=timezone.utc))
    backup = service(database, tmp_path, clock)
    first = backup.create()
    clock.now += timedelta(hours=2)
    assert backup.create() == first
    add_client(database, "Cambio sintético")
    second = backup.create()
    # Same week: only the latest copy is retained.
    assert second != first and backup.available() == [second]


def test_retention_keeps_latest_and_last_week_month_and_year(database, tmp_path):
    clock = Clock(datetime(2025, 6, 4, 15, tzinfo=timezone.utc))  # Wednesday
    backup = service(database, tmp_path, clock)
    made = {}
    # Weekly use for well over a year; every backup has a real change.
    for week in range(80):
        add_client(database, f"Cuenta sintética {week}")
        made[clock.now] = backup.create().path
        clock.now += timedelta(days=7)
    clock.now -= timedelta(days=7)
    kept = {b.created_at for b in backup.available()}
    assert clock.now == datetime(2026, 12, 9, 15, tzinfo=timezone.utc)
    assert kept == {
        clock.now,
        datetime(2026, 12, 2, 15, tzinfo=timezone.utc),  # newest before this week
        datetime(2026, 11, 25, 15, tzinfo=timezone.utc),  # newest before December
        datetime(2025, 12, 31, 15, tzinfo=timezone.utc),  # newest before 2026
    }
    for created, path in made.items():
        assert path.exists() == (created in kept)
        assert Path(str(path) + ".sha256").exists() == (created in kept)


def test_retention_never_drops_a_slot_between_sparse_backups(database, tmp_path):
    clock = Clock(datetime(2026, 1, 10, 15, tzinfo=timezone.utc))
    backup = service(database, tmp_path, clock)
    for step in (0, 3, 40, 1, 1, 60, 200):
        clock.now += timedelta(days=step)
        add_client(database, f"Cuenta sintética {clock.now:%Y%m%d}")
        backup.create()
        listed = backup.available()
        assert listed[0].created_at == clock.now
        assert len(listed) <= 4


def test_failure_is_reported_without_raising_from_safe_path(tmp_path):
    missing = BackupService(tmp_path / "missing.db", tmp_path / "backups")
    assert missing.create_safely() is None
    assert missing.status()["error"] == "no existe la base de datos a respaldar"
    assert not (tmp_path / "missing.db").exists()


def test_restore_round_trip_keeps_safety_copy(database, tmp_path):
    clock = Clock(datetime(2026, 11, 28, 15, tzinfo=timezone.utc))
    backup = service(database, tmp_path, clock)
    add_client(database, "Antes")
    saved = backup.create()
    add_client(database, "Después")
    clock.now += timedelta(minutes=5)
    safety = backup.restore(saved.path.name)
    assert names(database) == ["Antes"]
    assert safety.name.startswith(SAFETY_PREFIX)
    with sqlite3.connect(safety) as copy:
        assert [r[0] for r in copy.execute("SELECT name FROM clients ORDER BY id")] == [
            "Antes",
            "Después",
        ]
    # Safety copies are outside retention and never listed as regular backups.
    assert [b.path for b in backup.available()] == [saved.path]
    reopened = Database(database.path)
    reopened.initialize()
    add_client(reopened, "Nuevo tras restaurar")
    assert names(reopened) == ["Antes", "Nuevo tras restaurar"]


def test_restore_rejects_altered_or_unknown_backups(database, tmp_path):
    backup = service(database, tmp_path, Clock(datetime(2026, 11, 28, tzinfo=timezone.utc)))
    add_client(database, "Original")
    saved = backup.create()
    with pytest.raises(BackupError, match="no existe"):
        backup.restore("otro.db")
    with saved.path.open("r+b") as file:
        file.seek(200)
        file.write(b"\x00alterado")
    with pytest.raises(BackupError, match="alterado"):
        backup.restore(saved.path.name)
    assert names(database) == ["Original"]


def test_api_backs_up_on_start_finish_and_shutdown(tmp_path, credential, synthetic_password):
    directory = tmp_path / "backups"
    app = create_app(
        tmp_path / "synthetic-api.db",
        origin="https://localhost:8443",
        credential=credential,
        backup_directory=directory,
    )
    with TestClient(
        app, base_url="https://localhost:8443", headers={"Origin": "https://localhost:8443"}
    ) as client:
        assert len(app.state.backups.available()) == 1
        assert client.post("/api/auth/login", json={"password": synthetic_password}).is_success
        status = client.get("/api/backups/status").json()
        assert status["activo"] and status["error"] is None and status["ultimo"]
        group = client.post("/api/work-sessions", headers={"Idempotency-Key": "g1"}).json()
        client.post(
            "/api/clients",
            json={"nombre": "Cuenta sintética"},
            headers={"X-Work-Session": str(group["id"])},
        )
        startup = app.state.backups.latest()
        assert client.post(f"/api/work-sessions/{group['id']}/finish").is_success
        latest = app.state.backups.latest()
        assert latest != startup and app.state.backups.available() == [latest]
        with sqlite3.connect(latest.path) as copy:
            ended = copy.execute("SELECT ended_at FROM work_sessions WHERE id=?", (group["id"],))
            assert ended.fetchone()[0]
    assert app.state.backups.latest() == latest  # shutdown: no change, no duplicate


def test_status_requires_login_and_reports_disabled(client, anonymous_client):
    assert client.get("/api/backups/status").json() == {
        "activo": False,
        "ultimo": None,
        "error": None,
        "publicacion": None,
    }
    client.post("/api/auth/logout")
    assert anonymous_client.get("/api/backups/status").status_code == 401
