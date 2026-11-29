"""Synthetic ledger snapshots for viewer tests; never touches real data."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from backend.controllers import client_controller, movement_controller
from backend.database.connection import Database
from backend.models.client import ClientCreate
from backend.models.movement import DeliveryCreate, PaymentCreate
from backend.services.snapshot import supported_schema_version


def build_ledger(path: Path, suffix: str = "") -> Database:
    database = Database(path)
    database.initialize()
    first = client_controller.create_client(
        database, ClientCreate(nombre=f"Cuenta sintética Ñandú{suffix}")
    )
    with database.transaction() as connection:
        connection.execute(
            """INSERT INTO movements
            (client_id,origin,kind,description,quantity,unit_price,business_date,debit,credit,balance)
            VALUES (?,'imported','historical','Producto histórico sintético',3,NULL,'2001-02-03',
            31,0,31.5)""",
            (first.id,),
        )
    movement_controller.add_delivery(
        database,
        first.id,
        "synthetic-viewer-delivery",
        DeliveryCreate(detalle="Entrega sintética", cant=2, precio_unitario=1500, n_remito="R-1"),
    )
    movement_controller.add_payment(
        database,
        first.id,
        "synthetic-viewer-payment",
        PaymentCreate(haber=1000, fecha="2026-10-26", detalle="Pago sintético"),
    )
    second = client_controller.create_client(database, ClientCreate(nombre="Cuenta archivada"))
    client_controller.archive_client(database, second.id, True)
    return database


def publish_snapshot(
    source: Database,
    directory: Path,
    *,
    published_at: str = "2026-11-27T21:30:00+00:00",
    downloaded_at: str | None = "2026-11-28T09:00:00+00:00",
) -> Path:
    """Copy the ledger the way the downloader does: complete file, atomic rename."""
    directory.mkdir(parents=True, exist_ok=True)
    staging = directory / "snapshot.db.part"
    with closing(sqlite3.connect(source.path)) as origin, closing(sqlite3.connect(staging)) as copy:
        # The backup API keeps the source's WAL header flag: the hardest case
        # for a read-only open, which must still create no side files.
        origin.backup(copy)
    os.replace(staging, directory / "snapshot.db")
    metadata = {
        "published_at": published_at,
        "sha256": "sintético",
        "schema_version": supported_schema_version(),
    }
    if downloaded_at is not None:
        metadata["downloaded_at"] = downloaded_at
    (directory / "snapshot.json").write_text(json.dumps(metadata), encoding="utf-8")
    return directory / "snapshot.db"
