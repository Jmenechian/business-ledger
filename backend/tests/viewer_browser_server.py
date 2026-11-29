"""Isolated read-only viewer for browser tests, over a new synthetic snapshot."""

import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from backend.tests.viewer_fixture import build_ledger, publish_snapshot
from backend.viewer import create_viewer_app, loopback_origin

PORT = 4178


def main():
    with TemporaryDirectory(prefix="ledger-synthetic-viewer-") as folder:
        directory = Path(folder)
        ledger = build_ledger(directory / "writer" / "synthetic.db")
        publish_snapshot(
            ledger,
            directory / "snapshot",
            downloaded_at=datetime.now(timezone.utc).isoformat(),
        )
        frontend = os.environ.get("LEDGER_TEST_FRONTEND")
        app = create_viewer_app(
            directory / "snapshot",
            Path(frontend) if frontend else None,
            origin=loopback_origin("127.0.0.1", PORT),
        )
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=PORT,
            loop="backend.services.event_loop:create_server_loop",
            proxy_headers=False,
            access_log=False,
            log_level="warning",
        )
        uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
