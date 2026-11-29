"""Google Drive publication of the latest verified backup (scope drive.file only).

The PC uploads one file and afterwards updates the same file id; a read-only
viewer downloads it, verifies it and only then replaces its local snapshot.
Only the standard library is used; the HTTP opener and clock are injectable so
tests never contact Google.
"""

import base64
import hashlib
import json
import os
import secrets
import sqlite3
import stat
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from backend.services.backups import BackupError, BackupService, utc_now, verify

SCOPE = "https://www.googleapis.com/auth/drive.file"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
FILES_URL = "https://www.googleapis.com/drive/v3/files"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
FILE_NAME = "business-ledger-snapshot.db"
APP = "business-ledger"
FIELDS = "id,modifiedTime,appProperties,trashed"
SEARCH = (
    f"name='{FILE_NAME}' and appProperties has {{ key='app' and value='{APP}' }} and trashed=false"
)
SNAPSHOT = "snapshot.db"
SNAPSHOT_INFO = "snapshot.json"
STATE = "publicacion.json"
REVOKED = "la autorización de Google Drive venció o fue revocada; ejecutá autorizar de nuevo"

# (request) -> (status, body). Non-2xx responses are returned, not raised.
Opener = Callable[[urllib.request.Request], tuple[int, bytes]]


class DriveError(Exception):
    pass


def urllib_opener(request: urllib.request.Request) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except (urllib.error.URLError, OSError) as error:
        raise DriveError("no se pudo conectar con Google Drive") from error


def write_atomic(path: Path, data: bytes) -> None:
    """Replace path in one step, keeping the mode of an existing file."""
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if path.exists():
            os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def write_json(path: Path, value: dict) -> None:
    write_atomic(path, (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def schema_version(path: Path) -> int:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        return connection.execute("PRAGMA user_version").fetchone()[0]


@dataclass(frozen=True)
class RemoteFile:
    id: str
    modified: str
    properties: dict[str, str]


class DriveClient:
    def __init__(
        self,
        config_path: Path,
        opener: Opener = urllib_opener,
        clock: Callable[[], datetime] = utc_now,
    ):
        self.config_path = config_path
        self.opener = opener
        self.clock = clock
        self.token: str | None = None
        self.expires = datetime.min.replace(tzinfo=timezone.utc)

    # Configuration -----------------------------------------------------

    def config(self) -> dict:
        try:
            value = json.loads(self.config_path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise DriveError("no existe la configuración de Google Drive") from error
        except (OSError, ValueError) as error:
            raise DriveError("la configuración de Google Drive no es válida") from error
        if not isinstance(value, dict) or not value.get("client_id"):
            raise DriveError("la configuración de Google Drive no tiene client_id")
        if not value.get("client_secret"):
            raise DriveError("la configuración de Google Drive no tiene client_secret")
        return value

    def save(self, **changes) -> None:
        value = self.config()
        for key, item in changes.items():
            if item is None:
                value.pop(key, None)
            else:
                value[key] = item
        write_json(self.config_path, value)

    # HTTP --------------------------------------------------------------

    def request(self, method: str, url: str, body: bytes | None = None, headers=None):
        request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
        return self.opener(request)

    def token_request(self, fields: dict[str, str]) -> dict:
        body = urllib.parse.urlencode(fields).encode("ascii")
        status, data = self.request(
            "POST", TOKEN_URL, body, {"Content-Type": "application/x-www-form-urlencoded"}
        )
        try:
            answer = json.loads(data or b"{}")
        except ValueError:
            answer = {}
        if status == 200 and isinstance(answer, dict) and answer.get("access_token"):
            return answer
        if isinstance(answer, dict) and answer.get("error") == "invalid_grant":
            raise DriveError(REVOKED)
        raise DriveError(f"Google rechazó la autorización (HTTP {status})")

    def access_token(self) -> str:
        now = self.clock()
        if self.token and now < self.expires:
            return self.token
        config = self.config()
        if not config.get("refresh_token"):
            raise DriveError("Google Drive no está autorizado; ejecutá autorizar")
        answer = self.token_request(
            {
                "client_id": config["client_id"],
                "client_secret": config["client_secret"],
                "refresh_token": config["refresh_token"],
                "grant_type": "refresh_token",
            }
        )
        self.token = answer["access_token"]
        lifetime = int(answer.get("expires_in", 3600))
        self.expires = now + timedelta(seconds=max(lifetime - 60, 0))
        return self.token

    def api(self, method: str, url: str, body: bytes | None = None, headers=None):
        merged = {"Authorization": f"Bearer {self.access_token()}", **(headers or {})}
        status, data = self.request(method, url, body, merged)
        if status == 401:
            # Token revoked or expired early: refresh once.
            self.token = None
            merged["Authorization"] = f"Bearer {self.access_token()}"
            status, data = self.request(method, url, body, merged)
        return status, data

    def json_api(self, method: str, url: str, body=None, headers=None) -> dict | None:
        status, data = self.api(method, url, body, headers)
        if status == 404:
            return None
        if not 200 <= status < 300:
            raise DriveError(f"Google Drive respondió con un error (HTTP {status})")
        try:
            return json.loads(data)
        except ValueError as error:
            raise DriveError("Google Drive devolvió una respuesta no válida") from error

    # Locating ----------------------------------------------------------

    def metadata(self, file_id: str) -> RemoteFile | None:
        url = f"{FILES_URL}/{urllib.parse.quote(file_id, safe='')}?fields={FIELDS}"
        answer = self.json_api("GET", url)
        if answer is None or answer.get("trashed"):
            return None
        return remote_file(answer)

    def search(self) -> RemoteFile | None:
        query = urllib.parse.urlencode(
            {
                "q": SEARCH,
                "spaces": "drive",
                "orderBy": "modifiedTime desc",
                "pageSize": "1",
                "fields": f"files({FIELDS})",
            }
        )
        answer = self.json_api("GET", f"{FILES_URL}?{query}") or {}
        files = answer.get("files") or []
        return remote_file(files[0]) if files else None

    def remote(self) -> RemoteFile | None:
        """The published file: stored id first, else the newest matching file."""
        file_id = self.config().get("file_id")
        found = self.metadata(file_id) if file_id else None
        if found is None:
            found = self.search()
            if found and found.id != file_id:
                self.save(file_id=found.id)
        return found

    # Upload ------------------------------------------------------------

    def upload(self, path: Path, sha256: str, published_at: str, schema_version: int) -> str:
        return self.upload_bytes(path.read_bytes(), sha256, published_at, schema_version)

    def upload_bytes(self, data: bytes, sha256: str, published_at: str, schema_version: int) -> str:
        if hashlib.sha256(data).hexdigest() != sha256:
            raise DriveError("el backup cambió durante la publicación")
        properties = {
            "app": APP,
            "sha256": sha256,
            "published_at": published_at,
            "schema_version": str(schema_version),
        }
        found = self.remote()
        if found:
            url = f"{UPLOAD_URL}/{urllib.parse.quote(found.id, safe='')}"
            if self.multipart("PATCH", url, {"appProperties": properties}, data) is not None:
                return found.id
            # Deleted since it was located: create a fresh one below.
        metadata = {
            "name": FILE_NAME,
            "mimeType": "application/octet-stream",
            "appProperties": properties,
        }
        answer = self.multipart("POST", UPLOAD_URL, metadata, data)
        if not answer or not answer.get("id"):
            raise DriveError("Google Drive no devolvió el archivo creado")
        self.save(file_id=answer["id"])
        return answer["id"]

    def multipart(self, method: str, url: str, metadata: dict, data: bytes) -> dict | None:
        boundary = uuid.uuid4().hex
        separator = f"--{boundary}\r\n".encode()
        body = b"".join(
            [
                separator,
                b"Content-Type: application/json; charset=UTF-8\r\n\r\n",
                json.dumps(metadata).encode("utf-8"),
                b"\r\n",
                separator,
                b"Content-Type: application/octet-stream\r\n\r\n",
                data,
                f"\r\n--{boundary}--\r\n".encode(),
            ]
        )
        headers = {"Content-Type": f"multipart/related; boundary={boundary}"}
        return self.json_api(method, f"{url}?uploadType=multipart&fields=id", body, headers)

    # Download ----------------------------------------------------------

    def download(self, destination_dir: Path) -> Path:
        """Replace destination_dir/snapshot.db only with a fully verified copy."""
        destination_dir.mkdir(parents=True, exist_ok=True)
        found = self.remote()
        if found is None:
            raise DriveError("no hay ningún snapshot publicado en Google Drive")
        expected = found.properties.get("sha256", "")
        if found.properties.get("app") != APP or len(expected) != 64:
            raise DriveError("el archivo de Google Drive no es un snapshot de Business Ledger")
        url = f"{FILES_URL}/{urllib.parse.quote(found.id, safe='')}?alt=media"
        status, data = self.api("GET", url)
        if status != 200:
            raise DriveError(f"no se pudo descargar el snapshot (HTTP {status})")
        if hashlib.sha256(data).hexdigest() != expected:
            raise DriveError("el snapshot descargado no coincide con su verificación SHA-256")
        final = destination_dir / SNAPSHOT
        descriptor, name = tempfile.mkstemp(dir=destination_dir, prefix=".snapshot.", suffix=".db")
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            try:
                verify(temporary)
            except BackupError as error:
                raise DriveError(f"el snapshot descargado fue rechazado: {error}") from error
            version = schema_version(temporary)
            if str(version) != found.properties.get("schema_version"):
                raise DriveError("el snapshot descargado no coincide con su versión de esquema")
            os.replace(temporary, final)
        finally:
            temporary.unlink(missing_ok=True)
        write_json(
            destination_dir / SNAPSHOT_INFO,
            {
                "published_at": found.properties.get("published_at"),
                "sha256": expected,
                "schema_version": version,
                "downloaded_at": self.clock().astimezone(timezone.utc).isoformat(),
            },
        )
        return final

    # Installed-app authorization ---------------------------------------

    def authorization(self, redirect_uri: str) -> "Authorization":
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        state = secrets.token_urlsafe(32)
        query = urllib.parse.urlencode(
            {
                "client_id": self.config()["client_id"],
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": SCOPE,
                "code_challenge": challenge.rstrip(b"=").decode("ascii"),
                "code_challenge_method": "S256",
                "state": state,
                "access_type": "offline",
                "prompt": "consent",
            }
        )
        return Authorization(f"{AUTH_URL}?{query}", redirect_uri, state, verifier)

    def complete(self, authorization: "Authorization", code: str) -> None:
        config = self.config()
        answer = self.token_request(
            {
                "client_id": config["client_id"],
                "client_secret": config["client_secret"],
                "code": code,
                "code_verifier": authorization.verifier,
                "redirect_uri": authorization.redirect_uri,
                "grant_type": "authorization_code",
            }
        )
        if not answer.get("refresh_token"):
            raise DriveError("Google no entregó un token de actualización; autorizá de nuevo")
        self.token = None
        self.save(refresh_token=answer["refresh_token"])


@dataclass(frozen=True)
class Authorization:
    url: str
    redirect_uri: str
    state: str
    verifier: str


def remote_file(answer: dict) -> RemoteFile:
    properties = answer.get("appProperties") or {}
    return RemoteFile(str(answer["id"]), str(answer.get("modifiedTime", "")), dict(properties))


class DrivePublisher:
    """Publishes the latest local backup; state survives restarts in publicacion.json."""

    def __init__(
        self,
        backups: BackupService,
        client: DriveClient,
        clock: Callable[[], datetime] = utc_now,
    ):
        self.backups = backups
        self.client = client
        self.clock = clock
        self.state_path = backups.directory / STATE
        self.lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.worker: threading.Thread | None = None
        self.requested = False

    def state(self) -> dict:
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def status(self) -> dict:
        state = self.state()
        return {key: state.get(key) for key in ("estado", "sha256", "intento", "error")}

    def record(self, estado: str, sha256: str | None, error: str | None) -> dict:
        value = {
            "estado": estado,
            "sha256": sha256,
            "intento": self.clock().astimezone(timezone.utc).isoformat(),
            "error": error,
        }
        with self.state_lock:
            self.backups.directory.mkdir(parents=True, exist_ok=True)
            write_json(self.state_path, value)
        return value

    def schedule(self) -> None:
        """Mark pending synchronously, upload in a background thread."""
        try:
            latest = self.backups.latest()
            if latest is None:
                return
            state, sha256 = self.state(), latest.checksum()
            if state.get("sha256") == sha256 and state.get("estado") == "publicado":
                return
            if state.get("sha256") != sha256 or state.get("estado") != "pendiente":
                self.record("pendiente", sha256, None)
        except OSError:
            pass  # The worker records the failure; never disturb the caller.
        with self.lock:
            self.requested = True
            if self.worker and self.worker.is_alive():
                return
            self.worker = threading.Thread(target=self.run, name="drive-publisher", daemon=True)
            self.worker.start()

    def run(self) -> None:
        while True:
            with self.lock:
                if not self.requested:
                    self.worker = None
                    return
                self.requested = False
            self.publish()

    def wait(self, timeout: float | None = None) -> bool:
        worker = self.worker
        if worker:
            worker.join(timeout)
        return not (self.worker and self.worker.is_alive())

    def publish(self) -> dict:
        """Upload the latest backup unless Drive already holds the same content."""
        sha256 = None
        try:
            with self.backups.lock:
                latest = self.backups.latest()
                if latest is None:
                    return self.state()
                sha256 = latest.checksum()
                data = latest.path.read_bytes()
                version = schema_version(latest.path)
            if not sha256 or hashlib.sha256(data).hexdigest() != sha256:
                return self.record("error", sha256, "el backup local no supera su verificación")
            state = self.state()
            if state.get("estado") == "publicado" and state.get("sha256") == sha256:
                return state
            self.record("pendiente", sha256, None)
            found = self.client.remote()
            if not (found and found.properties.get("sha256") == sha256):
                self.client.upload_bytes(data, sha256, latest.created_at.isoformat(), version)
            return self.record("publicado", sha256, None)
        except DriveError as error:
            return self.safe_record(sha256, str(error))
        except Exception:
            return self.safe_record(sha256, "no se pudo publicar en Google Drive")

    def safe_record(self, sha256: str | None, message: str) -> dict:
        print(f"Google Drive: {message}", flush=True)
        try:
            return self.record("error", sha256, message)
        except OSError:
            return {"estado": "error", "sha256": sha256, "error": message}
