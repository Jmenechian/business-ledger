"""Local backup commands: python -m backend.backup listar|crear|restaurar."""

import argparse
from datetime import timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from backend.services.backups import COMMERCIAL_ZONE, BackupError, BackupService


def main() -> None:
    parser = argparse.ArgumentParser(description="Backups locales de Business Ledger")
    parser.add_argument("accion", choices=["listar", "crear", "restaurar"])
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--archivo", help="Nombre del backup a restaurar")
    arguments = parser.parse_args()
    service = BackupService(arguments.db, arguments.dir)
    zone = ZoneInfo(COMMERCIAL_ZONE)
    try:
        if arguments.accion == "listar":
            backups = service.available()
            if not backups:
                print("No hay backups.")
            for number, backup in enumerate(backups, 1):
                local = backup.created_at.astimezone(timezone.utc).astimezone(zone)
                print(f"{number}. {local:%d-%m-%Y %H:%M}  {backup.path.name}")
        elif arguments.accion == "crear":
            backup = service.create()
            print(f"Backup listo: {backup.path.name}")
        else:
            if not arguments.archivo:
                parser.error("restaurar requiere --archivo")
            safety = service.restore(arguments.archivo)
            print(f"Base restaurada desde {arguments.archivo}.")
            if safety:
                print(f"La base anterior quedó guardada en {safety.name}.")
    except BackupError as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
