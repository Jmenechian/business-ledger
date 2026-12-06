"""Read-only snapshot viewer. Run with python -m backend.viewer --snapshot-dir DIR.

The viewer serves one local user on a loopback address without login. It never
creates, migrates or writes a database: it only reads the downloaded snapshot.
"""

import argparse
import ipaddress
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from backend.main import register_error_handlers
from backend.router.frontend import register_frontend
from backend.router.viewer import router
from backend.services.https_boundary import HTTPSBoundary
from backend.services.snapshot import SnapshotDatabase


def loopback_origin(bind: str, port: int) -> str:
    try:
        address = ipaddress.ip_address(bind)
    except ValueError:
        raise ValueError("el visor solo escucha en una IP de loopback explícita") from None
    if not address.is_loopback:
        raise ValueError("el visor solo escucha en una IP de loopback (127.0.0.1 o ::1)")
    if not 1 <= port <= 65535:
        raise ValueError("el puerto debe estar entre 1 y 65535")
    host = f"[{address}]" if address.version == 6 else str(address)
    return f"http://{host}:{port}"


def create_viewer_app(
    snapshot_dir: Path,
    frontend_directory: Path | None = None,
    *,
    origin: str = "http://127.0.0.1:8080",
    clock: dict | None = None,
) -> FastAPI:
    app = FastAPI(
        title="Business Ledger (solo lectura)",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
    )
    app.state.database = SnapshotDatabase(snapshot_dir)
    # Optional now/boot_time overrides for deterministic tests.
    app.state.clock = clock or {}
    app.add_middleware(HTTPSBoundary, origin=origin, allow_http=True)
    register_error_handlers(app)
    app.include_router(router)
    register_frontend(
        app, frontend_directory or Path(__file__).resolve().parent.parent / "frontend" / "dist"
    )
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Visor de solo lectura de Business Ledger")
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--frontend", type=Path, help="Carpeta de la interfaz compilada")
    arguments = parser.parse_args()
    try:
        origin = loopback_origin(arguments.bind, arguments.port)
    except ValueError as error:
        parser.error(str(error))
    configuration = uvicorn.Config(
        create_viewer_app(arguments.snapshot_dir, arguments.frontend, origin=origin),
        host=arguments.bind,
        port=arguments.port,
        loop="backend.services.event_loop:create_server_loop",
        proxy_headers=False,
        access_log=False,
        server_header=False,
        limit_concurrency=32,
        timeout_keep_alive=15,
        timeout_graceful_shutdown=10,
    )
    uvicorn.Server(configuration).run()


if __name__ == "__main__":
    main()
