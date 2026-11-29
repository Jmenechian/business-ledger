"""Google Drive commands: python -m backend.drive autorizar|publicar|descargar."""

import argparse
import http.server
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path
from typing import Callable

from backend.services.backups import BackupError, BackupService
from backend.services.drive import DriveClient, DriveError, DrivePublisher

AUTHORIZATION_SECONDS = 300
PAGE = (
    "<!doctype html><meta charset='utf-8'><title>Business Ledger</title>"
    "<p>{}</p><p>Ya podés cerrar esta ventana.</p>"
)


def authorize(
    client: DriveClient,
    open_browser: Callable[[str], object] = webbrowser.open,
    timeout: float = AUTHORIZATION_SECONDS,
) -> None:
    """Installed-app loopback flow with PKCE and state check on 127.0.0.1."""
    client.config()  # Fails early without client_id/client_secret.
    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if not query.get("state") and not query.get("code") and not query.get("error"):
                self.send_error(404)
                return
            if query.get("state", [""])[0] != authorization.state:
                result.setdefault("error", "la respuesta de Google no coincide con esta solicitud")
            elif query.get("error"):
                result.setdefault("error", "la autorización fue cancelada o rechazada")
            else:
                result.setdefault("code", query.get("code", [""])[0])
            message = "Autorización recibida." if "code" in result else "La autorización falló."
            body = PAGE.format(message).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass  # The query string carries the authorization code.

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    try:
        authorization = client.authorization(f"http://127.0.0.1:{server.server_port}")
        print("Abrí esta dirección en el navegador para autorizar Google Drive:")
        print(authorization.url, flush=True)
        threading.Thread(target=open_browser, args=(authorization.url,), daemon=True).start()
        server.timeout = 1
        deadline = time.monotonic() + timeout
        while not result and time.monotonic() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    if "error" in result:
        raise DriveError(result["error"])
    if not result.get("code"):
        raise DriveError("no se recibió la autorización a tiempo")
    client.complete(authorization, result["code"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publicación en Google Drive de Business Ledger")
    commands = parser.add_subparsers(dest="accion", required=True)
    authorize_command = commands.add_parser("autorizar", help="Autorizar este equipo una vez")
    authorize_command.add_argument("--config", type=Path, required=True)
    publish = commands.add_parser("publicar", help="Crear un backup y publicarlo")
    publish.add_argument("--config", type=Path, required=True)
    publish.add_argument("--db", type=Path, required=True)
    publish.add_argument("--dir", type=Path, required=True)
    download = commands.add_parser("descargar", help="Descargar el último snapshot publicado")
    download.add_argument("--config", type=Path, required=True)
    download.add_argument("--dest", type=Path, required=True)
    arguments = parser.parse_args(argv)
    client = DriveClient(arguments.config)
    try:
        if arguments.accion == "autorizar":
            authorize(client)
            print("Google Drive quedó autorizado en este equipo.")
        elif arguments.accion == "publicar":
            backups = BackupService(arguments.db, arguments.dir)
            backup = backups.create()
            state = DrivePublisher(backups, client).publish()
            if state.get("estado") != "publicado":
                raise DriveError(state.get("error") or "no se pudo publicar en Google Drive")
            print(f"Publicado en Google Drive: {backup.path.name}")
        else:
            path = client.download(arguments.dest)
            print(f"Snapshot actualizado: {path}")
    except (DriveError, BackupError) as error:
        print(f"Error: {error}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
