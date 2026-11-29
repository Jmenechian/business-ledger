import hashlib
import os
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend.controllers import report_controller
from backend.main import create_app
from backend.services import snapshot
from backend.services.errors import LedgerError
from backend.services.passwords import create_credential
from backend.tests.viewer_fixture import build_ledger, publish_snapshot
from backend.viewer import create_viewer_app, loopback_origin

ORIGIN = "http://127.0.0.1:8080"
NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
BOOT = datetime(2026, 11, 28, 8, 0, tzinfo=UTC)


def viewer(directory, frontend=None, now=NOW, boot=BOOT):
    app = create_viewer_app(
        directory, frontend, origin=ORIGIN, clock={"now": lambda: now, "boot_time": lambda: boot}
    )
    return TestClient(
        app, base_url=ORIGIN, headers={"Origin": ORIGIN}, raise_server_exceptions=False
    )


@pytest.fixture
def ledger(tmp_path):
    return build_ledger(tmp_path / "writer" / "synthetic.db")


@pytest.fixture
def snapshot_dir(tmp_path, ledger):
    publish_snapshot(ledger, tmp_path / "viewer copy #1 %")
    return tmp_path / "viewer copy #1 %"


@pytest.fixture
def frontend(tmp_path):
    directory = tmp_path / "build"
    (directory / "assets").mkdir(parents=True)
    (directory / "index.html").write_text("<html>Visor sintético</html>", encoding="utf-8")
    (directory / "assets" / "app.js").write_text('console.info("synthetic");', encoding="utf-8")
    return directory


def directory_state(directory):
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.iterdir())
    }


def test_info_reports_read_only_fresh_copy(snapshot_dir):
    with viewer(snapshot_dir) as client:
        info = client.get("/api/viewer/info").json()
    assert info == {
        "solo_lectura": True,
        "publicado": "2026-11-27T21:30:00+00:00",
        "descargado": "2026-11-28T09:00:00+00:00",
        "desactualizado": False,
        "sin_copia": False,
        "error": None,
    }


@pytest.mark.parametrize(
    "now, boot, downloaded",
    [
        (NOW, datetime(2026, 11, 28, 10, 0, tzinfo=UTC), "2026-11-28T09:00:00+00:00"),
        (datetime(2026, 12, 6, tzinfo=UTC), None, "2026-11-28T09:00:00+00:00"),
        (NOW, BOOT, None),
        (NOW, BOOT, "no es una fecha"),
    ],
    ids=["before-boot", "older-than-7-days", "never-downloaded", "invalid-date"],
)
def test_info_marks_stale_copies(tmp_path, ledger, now, boot, downloaded):
    directory = tmp_path / "stale"
    publish_snapshot(ledger, directory, downloaded_at=downloaded)
    with viewer(directory, now=now, boot=boot) as client:
        info = client.get("/api/viewer/info").json()
        assert info["desactualizado"] is True and info["sin_copia"] is False
        # A stale copy is still shown: it is the last valid download.
        assert len(client.get("/api/clients").json()) == 2


def test_recent_check_without_new_download_is_not_stale(tmp_path, ledger):
    directory = tmp_path / "checked"
    publish_snapshot(ledger, directory, downloaded_at="2026-11-01T09:00:00+00:00")
    metadata = (directory / "snapshot.json").read_text(encoding="utf-8")
    (directory / "snapshot.json").write_text(
        metadata[:-1] + ', "checked_at": "2026-11-28T09:00:00Z"}', encoding="utf-8"
    )
    with viewer(directory) as client:
        assert client.get("/api/viewer/info").json()["desactualizado"] is False


def test_missing_snapshot_is_explicit_and_creates_nothing(tmp_path, frontend):
    directory = tmp_path / "empty"
    directory.mkdir()
    with viewer(directory, frontend) as client:
        info = client.get("/api/viewer/info").json()
        assert info["sin_copia"] is True and info["desactualizado"] is True
        assert info["publicado"] is None and info["error"] == snapshot.MISSING
        response = client.get("/api/clients")
        assert response.status_code == 503
        assert response.json() == {"error": snapshot.MISSING}
        assert client.get("/").status_code == 200
        assert client.get("/api/health").json() == {"estado": "ok"}
    assert list(directory.iterdir()) == []


def set_pragma(path, name, value):
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(f"PRAGMA {name}={value}")
        connection.commit()


@pytest.mark.parametrize(
    "pragma, value, message",
    [
        ("application_id", 1234, snapshot.FOREIGN),
        ("user_version", snapshot.supported_schema_version() + 1, snapshot.NEWER),
        ("user_version", snapshot.supported_schema_version() - 1, snapshot.OLDER),
    ],
)
def test_incompatible_snapshot_is_rejected_without_migrating(snapshot_dir, pragma, value, message):
    set_pragma(snapshot_dir / "snapshot.db", pragma, value)
    before = directory_state(snapshot_dir)
    with viewer(snapshot_dir) as client:
        info = client.get("/api/viewer/info").json()
        assert info["error"] == message and info["desactualizado"] is True
        for path in ("/api/clients", "/api/clients/1/movements"):
            response = client.get(path)
            assert response.status_code == 503 and response.json() == {"error": message}
    assert directory_state(snapshot_dir) == before


def test_damaged_snapshot_is_reported(snapshot_dir):
    (snapshot_dir / "snapshot.db").write_bytes(b"no es una base SQLite" * 100)
    with viewer(snapshot_dir) as client:
        assert client.get("/api/viewer/info").json()["error"] == snapshot.DAMAGED
        assert client.get("/api/clients").json() == {"error": snapshot.DAMAGED}


def concrete(path):
    return re.sub(r"\{[^}]+\}", "1", path)


def writer_paths(tmp_path, credential):
    app = create_app(tmp_path / "unused.db", origin="https://localhost:8443", credential=credential)
    return {concrete(path): set(operations) for path, operations in app.openapi()["paths"].items()}


VIEWER_READS = {
    "/api/clients",
    "/api/clients/1/movements",
    "/api/clients/1/reports/statement.pdf",
    "/api/health",
}


def test_every_write_path_fails_and_snapshot_bytes_are_unchanged(
    tmp_path, snapshot_dir, credential, frontend
):
    before = directory_state(snapshot_dir)
    paths = writer_paths(tmp_path, credential)
    writes = {method for operations in paths.values() for method in operations} - {"get"}
    assert writes == {"post", "put", "delete"}
    with viewer(snapshot_dir, frontend) as client:
        # A complete read session first.
        accounts = client.get("/api/clients").json()
        assert [account["nombre"] for account in accounts] == [
            "Cuenta archivada",
            "Cuenta sintética Ñandú",
        ]
        assert accounts[0]["archived"] is True
        rows = client.get("/api/clients/1/movements").json()
        assert [row["saldo"] for row in rows] == [31.5, 3032, 2032]
        for row in rows:
            pdf = client.get(f"/api/clients/1/reports/statement.pdf?from_movement_id={row['id']}")
            assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
        assert client.get("/api/viewer/info").status_code == 200
        assert client.get("/").status_code == client.get("/assets/app.js").status_code == 200
        readable = VIEWER_READS | {"/api/viewer/info", "/", "/assets/app.js"}
        for path in [*paths, "/api/viewer/info", "/", "/assets/app.js"]:
            for method in ("POST", "PUT", "PATCH", "DELETE"):
                response = client.request(method, path, json={"nombre": "x", "archived": True})
                expected = 405 if path in readable else 404
                assert response.status_code == expected, (method, path)
        for path in set(paths) - VIEWER_READS:
            # Writer-only reads (sessions, suggestions, backups, one client) are absent.
            assert client.get(path).status_code == 404, path
        # Without the expected Origin, unsafe requests stop at the boundary.
        assert client.post("/api/clients", headers={"Origin": ""}).status_code == 403
    assert directory_state(snapshot_dir) == before
    with pytest.raises(LedgerError):
        client.app.state.database.transaction()


def test_snapshot_connection_refuses_writes(snapshot_dir):
    database = snapshot.SnapshotDatabase(snapshot_dir)
    with database.connect() as connection:
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("UPDATE clients SET name='x'")
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("PRAGMA user_version=99")


def test_host_and_origin_protections(snapshot_dir):
    with viewer(snapshot_dir) as client:
        assert client.get("/api/clients", headers={"Host": "evil.invalid"}).status_code == 403
        assert client.get("/api/clients", headers={"Origin": "http://evil"}).status_code == 403
        assert (
            client.get("/api/clients", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
        )


def test_replaced_snapshot_is_used_without_restart(tmp_path, snapshot_dir):
    with viewer(snapshot_dir) as client:
        assert client.get("/api/clients").json()[1]["nombre"] == "Cuenta sintética Ñandú"
        newer = build_ledger(tmp_path / "writer-2" / "synthetic.db", suffix=" 2")
        publish_snapshot(newer, snapshot_dir, published_at="2026-11-28T11:00:00+00:00")
        assert client.get("/api/clients").json()[1]["nombre"] == "Cuenta sintética Ñandú 2"
        assert client.get("/api/viewer/info").json()["publicado"] == "2026-11-28T11:00:00+00:00"
        os.remove(snapshot_dir / "snapshot.db")
        assert client.get("/api/clients").status_code == 503


class FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 11, 28, 15, 30, tzinfo=UTC)


def test_viewer_pdf_matches_writer_pdf(ledger, snapshot_dir, monkeypatch):
    import reportlab.rl_config

    monkeypatch.setattr(report_controller, "datetime", FrozenDatetime)
    monkeypatch.setattr(reportlab.rl_config, "invariant", 1)
    password = "Contraseña sintética del visor 42"

    writer_app = create_app(
        ledger.path,
        origin="https://localhost:8443",
        credential=create_credential(password),
    )
    with (
        TestClient(
            writer_app,
            base_url="https://localhost:8443",
            headers={"Origin": "https://localhost:8443"},
        ) as writer,
        viewer(snapshot_dir) as reader,
    ):
        assert writer.post("/api/auth/login", json={"password": password}).status_code == 200
        rows = writer.get("/api/clients/1/movements").json()
        assert reader.get("/api/clients/1/movements").json() == rows
        for row in rows:
            path = f"/api/clients/1/reports/statement.pdf?from_movement_id={row['id']}"
            original, copy = writer.get(path), reader.get(path)
            assert copy.status_code == 200
            assert copy.headers["content-disposition"] == original.headers["content-disposition"]
            assert "Resumen%20Cuenta%20sint" in copy.headers["content-disposition"]
            assert copy.content == original.content
            texts = [
                [page.extract_text() for page in PdfReader(BytesIO(body)).pages]
                for body in (original.content, copy.content)
            ]
            assert texts[0] == texts[1] and "28-Nov-2026" in texts[0][0]


@pytest.mark.parametrize("bind", ["0.0.0.0", "192.168.1.10", "localhost", "::"])
def test_viewer_binds_only_loopback(bind):
    with pytest.raises(ValueError):
        loopback_origin(bind, 8080)


def test_loopback_origins():
    assert loopback_origin("127.0.0.1", 8080) == "http://127.0.0.1:8080"
    assert loopback_origin("::1", 9000) == "http://[::1]:9000"
