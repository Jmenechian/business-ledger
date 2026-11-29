"""Run with python -m backend.server from the repository root."""

import argparse
from pathlib import Path

import uvicorn

from backend.main import create_app
from backend.services.passwords import read_credential
from backend.services.transport import Transport


def main() -> None:
    parser = argparse.ArgumentParser(description="Servidor de Business Ledger; HTTPS por defecto")
    parser.add_argument("--db", type=Path, default=Path("data/ledger.db"))
    parser.add_argument("--port", type=int, default=8443)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--origin", required=True)
    parser.add_argument("--tls-cert", type=Path)
    parser.add_argument("--tls-key", type=Path)
    parser.add_argument("--allow-http", action="store_true", help="Permitir HTTP en la red privada")
    parser.add_argument("--password-file", type=Path, default=Path("private/password.json"))
    parser.add_argument("--backup-dir", type=Path, help="Carpeta local de backups automáticos")
    parser.add_argument(
        "--drive-config", type=Path, help="Configuración privada para publicar en Google Drive"
    )
    arguments = parser.parse_args()
    try:
        transport = Transport(
            arguments.bind,
            arguments.port,
            arguments.origin,
            arguments.tls_cert,
            arguments.tls_key,
            allow_http=arguments.allow_http,
        )
        context = transport.ssl_context()
        credential = read_credential(arguments.password_file)
        if arguments.drive_config and not arguments.backup_dir:
            raise ValueError("--drive-config requiere --backup-dir")
    except ValueError as error:
        parser.error(str(error))
    configuration = uvicorn.Config(
        create_app(
            arguments.db,
            origin=arguments.origin,
            credential=credential,
            allow_http=arguments.allow_http,
            backup_directory=arguments.backup_dir,
            drive_config=arguments.drive_config,
        ),
        host=arguments.bind,
        port=arguments.port,
        loop="backend.services.event_loop:create_server_loop",
        ssl_context_factory=(lambda config, factory: context) if context is not None else None,
        proxy_headers=False,
        access_log=False,
        server_header=False,
        limit_concurrency=64,
        timeout_keep_alive=15,
        timeout_graceful_shutdown=10,
    )
    uvicorn.Server(configuration).run()


if __name__ == "__main__":
    main()
