import base64
import hashlib
import json
import sqlite3
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import backend.drive as drive_cli
from backend.controllers import client_controller
from backend.database.connection import Database
from backend.main import create_app
from backend.models.client import ClientCreate
from backend.services.backups import BackupService
from backend.services.drive import (
    FILE_NAME,
    FILES_URL,
    REVOKED,
    SCOPE,
    STATE,
    TOKEN_URL,
    UPLOAD_URL,
    DriveClient,
    DriveError,
    DrivePublisher,
)

ORIGIN = "https://localhost:8443"
SECRET = "synthetic-client-secret"


class FakeGoogle:
    """In-memory stand-in for the OAuth token endpoint and Drive v3 (drive.file)."""

    def __init__(self):
        self.files: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []
        self.token_error: str | None = None
        self.offline = False
        self.upload_gate: threading.Event | None = None
        self.tokens = 0
        self.verifiers: list[str] = []
        self.clock = 0

    def __call__(self, request: urllib.request.Request) -> tuple[int, bytes]:
        method = request.get_method()
        url = urllib.parse.urlsplit(request.full_url)
        base = f"{url.scheme}://{url.netloc}{url.path}"
        query = dict(urllib.parse.parse_qsl(url.query))
        self.calls.append((method, base))
        if self.offline:
            raise DriveError("no se pudo conectar con Google Drive")
        if base == TOKEN_URL:
            return self.token(dict(urllib.parse.parse_qsl(request.data.decode())))
        assert request.get_header("Authorization", "").startswith("Bearer access-")
        if base.startswith(UPLOAD_URL):
            if self.upload_gate:
                assert self.upload_gate.wait(10)
            return self.upload(method, base.removeprefix(UPLOAD_URL).strip("/"), request)
        file_id = base.removeprefix(FILES_URL).strip("/")
        if not file_id:
            return self.search(query["q"])
        entry = self.files.get(file_id)
        if entry is None:
            return 404, b'{"error": {"code": 404}}'
        if query.get("alt") == "media":
            return 200, entry["data"]
        return 200, json.dumps(self.metadata(file_id)).encode()

    def token(self, form: dict) -> tuple[int, bytes]:
        assert form["client_secret"] == SECRET
        if self.token_error:
            return 400, json.dumps({"error": self.token_error}).encode()
        if form["grant_type"] == "authorization_code":
            self.verifiers.append(form["code_verifier"])
            assert form["code"] == "synthetic-code"
            return 200, json.dumps(
                {"access_token": "access-new", "refresh_token": "refresh-new"}
            ).encode()
        assert form["refresh_token"].startswith("refresh-")
        self.tokens += 1
        return 200, json.dumps(
            {"access_token": f"access-{self.tokens}", "expires_in": 3599}
        ).encode()

    def metadata(self, file_id: str) -> dict:
        entry = self.files[file_id]
        return {
            "id": file_id,
            "modifiedTime": entry["modifiedTime"],
            "appProperties": entry["appProperties"],
            "trashed": entry.get("trashed", False),
        }

    def search(self, q: str) -> tuple[int, bytes]:
        assert f"name='{FILE_NAME}'" in q and "value='business-ledger'" in q
        found = [
            self.metadata(file_id)
            for file_id, entry in self.files.items()
            if entry["name"] == FILE_NAME
            and entry["appProperties"].get("app") == "business-ledger"
            and not entry.get("trashed")
        ]
        found.sort(key=lambda item: item["modifiedTime"], reverse=True)
        return 200, json.dumps({"files": found[:1]}).encode()

    def upload(self, method: str, file_id: str, request) -> tuple[int, bytes]:
        boundary = request.get_header("Content-type").split("boundary=")[1].encode()
        parts = request.data.split(b"--" + boundary)
        metadata = json.loads(parts[1].partition(b"\r\n\r\n")[2][:-2])
        data = parts[2].partition(b"\r\n\r\n")[2][:-2]
        self.clock += 1
        stamp = f"2026-11-28T15:00:{self.clock:02d}.000Z"
        if method == "POST":
            file_id = f"file-{len(self.files) + 1}"
            self.files[file_id] = {"name": metadata["name"], "appProperties": {}}
        elif file_id not in self.files:
            return 404, b'{"error": {"code": 404}}'
        entry = self.files[file_id]
        entry["appProperties"] = {**entry["appProperties"], **metadata["appProperties"]}
        entry["data"] = data
        entry["modifiedTime"] = stamp
        return 200, json.dumps({"id": file_id}).encode()

    def uploads(self) -> list[str]:
        return [method for method, url in self.calls if url.startswith(UPLOAD_URL)]


def write_config(path: Path, **extra) -> Path:
    config = {
        "client_id": "synthetic.apps.googleusercontent.com",
        "client_secret": SECRET,
        "refresh_token": "refresh-synthetic",
        **extra,
    }
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def read_config(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def add_client(database: Database, name: str) -> None:
    client_controller.create_client(database, ClientCreate(nombre=name))


@pytest.fixture
def google():
    return FakeGoogle()


@pytest.fixture
def pc(database, tmp_path, google):
    backups = BackupService(database.path, tmp_path / "backups")
    client = DriveClient(write_config(tmp_path / "pc-drive.json"), opener=google)
    return DrivePublisher(backups, client)


def laptop(tmp_path: Path, google: FakeGoogle, **extra) -> DriveClient:
    clock = lambda: datetime(2026, 11, 28, 18, tzinfo=timezone.utc)  # noqa: E731
    return DriveClient(write_config(tmp_path / "laptop.json", **extra), opener=google, clock=clock)


def test_first_publication_creates_file_and_later_ones_update_it(pc, database, google):
    pc.backups.create()
    first = pc.publish()
    assert first["estado"] == "publicado" and first["error"] is None
    file_id = read_config(pc.client.config_path)["file_id"]
    assert list(google.files) == [file_id] == ["file-1"]
    add_client(database, "Cuenta sintética")
    latest = pc.backups.create()
    assert pc.publish()["sha256"] == latest.checksum()
    assert list(google.files) == [file_id]
    assert google.uploads() == ["POST", "PATCH"]
    entry = google.files[file_id]
    assert entry["data"] == latest.path.read_bytes()
    assert entry["appProperties"] == {
        "app": "business-ledger",
        "sha256": latest.checksum(),
        "published_at": latest.created_at.isoformat(),
        "schema_version": str(sqlite_version(latest.path)),
    }
    stored = read_config(pc.client.config_path)
    assert "access" not in json.dumps(stored)  # Only the refresh token is persisted.


def sqlite_version(path: Path) -> int:
    with sqlite3.connect(path) as connection:
        return connection.execute("PRAGMA user_version").fetchone()[0]


def test_deleted_drive_file_is_recreated(pc, database, google):
    pc.client.save(file_id="removed-by-user")
    pc.backups.create()
    assert pc.publish()["estado"] == "publicado"
    assert read_config(pc.client.config_path)["file_id"] == "file-1"
    google.files.clear()
    add_client(database, "Cambio sintético")
    pc.backups.create()
    assert pc.publish()["estado"] == "publicado"
    assert list(google.files) == ["file-1"] and google.uploads() == ["POST", "POST"]


def test_revoked_authorization_has_clear_message(pc, google, tmp_path):
    google.token_error = "invalid_grant"
    pc.backups.create()
    state = pc.publish()
    assert state["estado"] == "error" and state["error"] == REVOKED
    assert json.loads((pc.backups.directory / STATE).read_text("utf-8"))["estado"] == "error"
    with pytest.raises(DriveError, match="venció o fue revocada; ejecutá autorizar de nuevo"):
        laptop(tmp_path, google).download(tmp_path / "viewer")


def test_laptop_downloads_verified_snapshot_and_replaces_it_atomically(
    pc, database, google, tmp_path
):
    pc.backups.create()
    pc.publish()
    viewer = tmp_path / "viewer"
    client = laptop(tmp_path, google)
    path = client.download(viewer)
    assert path == viewer / "snapshot.db"
    assert read_config(client.config_path)["file_id"] == "file-1"  # Found by search.
    add_client(database, "Cuenta nueva sintética")
    latest = pc.backups.create()
    pc.publish()
    client.download(viewer)
    assert sorted(p.name for p in viewer.iterdir()) == ["snapshot.db", "snapshot.json"]
    assert path.read_bytes() == latest.path.read_bytes()
    with sqlite3.connect(path) as copy:
        assert copy.execute("SELECT name FROM clients").fetchall() == [("Cuenta nueva sintética",)]
    assert json.loads((viewer / "snapshot.json").read_text("utf-8")) == {
        "published_at": latest.created_at.isoformat(),
        "sha256": latest.checksum(),
        "schema_version": sqlite_version(latest.path),
        "downloaded_at": "2026-11-28T18:00:00+00:00",
    }


def published_snapshot(pc, google, tmp_path) -> tuple[DriveClient, Path, bytes]:
    pc.backups.create()
    pc.publish()
    client = laptop(tmp_path, google)
    viewer = tmp_path / "viewer"
    client.download(viewer)
    return client, viewer, (viewer / "snapshot.db").read_bytes()


def test_checksum_mismatch_keeps_previous_snapshot(pc, google, tmp_path):
    client, viewer, previous = published_snapshot(pc, google, tmp_path)
    info = (viewer / "snapshot.json").read_bytes()
    entry = google.files["file-1"]
    entry["data"] = entry["data"][:-1] + b"\x01"
    with pytest.raises(DriveError, match="SHA-256"):
        client.download(viewer)
    assert (viewer / "snapshot.db").read_bytes() == previous
    assert (viewer / "snapshot.json").read_bytes() == info
    assert sorted(p.name for p in viewer.iterdir()) == ["snapshot.db", "snapshot.json"]


def test_corrupted_database_is_rejected(pc, google, tmp_path):
    client, viewer, previous = published_snapshot(pc, google, tmp_path)
    garbage = b"no es una base SQLite " * 100
    entry = google.files["file-1"]
    entry["data"] = garbage
    entry["appProperties"]["sha256"] = hashlib.sha256(garbage).hexdigest()
    with pytest.raises(DriveError, match="rechazado"):
        client.download(viewer)
    assert (viewer / "snapshot.db").read_bytes() == previous
    assert sorted(p.name for p in viewer.iterdir()) == ["snapshot.db", "snapshot.json"]


def test_unchanged_backup_is_not_uploaded_twice(pc, google):
    pc.backups.create()
    pc.publish()
    calls = len(google.calls)
    pc.publish()
    assert len(google.calls) == calls  # Local state already matches.
    # Crash after the upload but before saving state: Drive's sha256 avoids a re-upload.
    (pc.backups.directory / STATE).unlink()
    assert pc.publish()["estado"] == "publicado"
    assert google.uploads() == ["POST"]


def make_app(tmp_path: Path, credential, google: FakeGoogle):
    app = create_app(
        tmp_path / "synthetic-api.db",
        origin=ORIGIN,
        credential=credential,
        backup_directory=tmp_path / "backups",
        drive_config=tmp_path / "pc-drive.json",
    )
    app.state.publisher.client.opener = google
    return app


def finish_transfer(client: TestClient, password: str, name: str) -> None:
    assert client.post("/api/auth/login", json={"password": password}).is_success
    group = client.post("/api/work-sessions", headers={"Idempotency-Key": "transfer-1"}).json()
    client.post("/api/clients", json={"nombre": name}, headers={"X-Work-Session": str(group["id"])})
    assert client.post(f"/api/work-sessions/{group['id']}/finish").is_success


def test_pending_publication_survives_restart(tmp_path, credential, synthetic_password, google):
    write_config(tmp_path / "pc-drive.json")
    google.offline = True
    app = make_app(tmp_path, credential, google)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        finish_transfer(client, synthetic_password, "Cuenta sintética")
        assert app.state.publisher.wait(10)
        status = client.get("/api/backups/status").json()
        assert status["activo"] and status["error"] is None
        assert status["publicacion"]["estado"] == "error"
        assert status["publicacion"]["error"] == "no se pudo conectar con Google Drive"
    assert not google.files  # The ledger change is kept; nothing was published.
    google.offline = False
    restarted = make_app(tmp_path, credential, google)
    with TestClient(restarted, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        assert restarted.state.publisher.wait(10)
        latest = restarted.state.backups.latest()
        assert client.post("/api/auth/login", json={"password": synthetic_password}).is_success
        publication = client.get("/api/backups/status").json()["publicacion"]
        assert publication["estado"] == "publicado" and publication["sha256"] == latest.checksum()
    assert google.files["file-1"]["data"] == latest.path.read_bytes()
    assert google.uploads() == ["POST"]


def test_finish_does_not_wait_for_upload(tmp_path, credential, synthetic_password, google):
    write_config(tmp_path / "pc-drive.json")
    google.upload_gate = threading.Event()
    app = make_app(tmp_path, credential, google)
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        finish_transfer(client, synthetic_password, "Cuenta sintética")  # Upload is blocked.
        latest = app.state.backups.latest()
        publication = client.get("/api/backups/status").json()["publicacion"]
        assert publication["estado"] == "pendiente"
        assert publication["sha256"] == latest.checksum()
        google.upload_gate.set()
        assert app.state.publisher.wait(10)
        assert app.state.publisher.status()["estado"] == "publicado"
    assert google.files["file-1"]["data"] == latest.path.read_bytes()


def test_drive_requires_backup_directory(tmp_path, credential):
    with pytest.raises(ValueError, match="carpeta de backups"):
        create_app(
            tmp_path / "x.db", origin=ORIGIN, credential=credential, drive_config=tmp_path / "d"
        )


def direct_get(url: str) -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=5) as response:
        response.read()


def test_loopback_authorization_with_pkce_and_state(tmp_path, google, capsys):
    config = write_config(tmp_path / "new.json", refresh_token=None)
    client = DriveClient(config, opener=google)
    seen = {}

    def browser(url: str) -> None:
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        seen.update(query)
        with pytest.raises(urllib.error.HTTPError):
            direct_get(f"{query['redirect_uri']}/favicon.ico")  # Ignored, flow continues.
        direct_get(
            f"{query['redirect_uri']}/?"
            + urllib.parse.urlencode({"code": "synthetic-code", "state": query["state"]})
        )

    drive_cli.authorize(client, open_browser=browser, timeout=10)
    assert seen["scope"] == SCOPE and seen["code_challenge_method"] == "S256"
    assert seen["redirect_uri"].startswith("http://127.0.0.1:")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(google.verifiers[0].encode()).digest())
    assert seen["code_challenge"] == challenge.rstrip(b"=").decode()
    assert read_config(config)["refresh_token"] == "refresh-new"
    assert SECRET not in capsys.readouterr().out


def test_loopback_authorization_rejects_wrong_state(tmp_path, google):
    client = DriveClient(write_config(tmp_path / "new.json", refresh_token=None), opener=google)

    def browser(url: str) -> None:
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        direct_get(f"{query['redirect_uri']}/?code=synthetic-code&state=otro")

    with pytest.raises(DriveError, match="no coincide"):
        drive_cli.authorize(client, open_browser=browser, timeout=10)
    assert not read_config(tmp_path / "new.json").get("refresh_token")


def test_download_command_exit_codes(pc, google, tmp_path, monkeypatch, capsys):
    destination = tmp_path / "viewer"
    missing = tmp_path / "missing.json"
    assert drive_cli.main(["descargar", "--config", str(missing), "--dest", str(destination)]) == 1
    assert "no existe la configuración" in capsys.readouterr().err
    pc.backups.create()
    pc.publish()
    config = write_config(tmp_path / "laptop.json")
    monkeypatch.setattr(drive_cli, "DriveClient", lambda path: DriveClient(path, opener=google))
    assert drive_cli.main(["descargar", "--config", str(config), "--dest", str(destination)]) == 0
    output = capsys.readouterr()
    assert "Snapshot actualizado" in output.out and SECRET not in output.out + output.err
    assert (destination / "snapshot.db").exists()
