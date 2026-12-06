#!/usr/bin/env bash
# Business Ledger: autorización única del acceso de solo lectura a Google Drive.
set -euo pipefail

APP_DIR="${BL_APP_DIR:-/opt/business-ledger}"
DATOS="${BL_DATOS:-$HOME/.local/share/business-ledger}"
CONFIG="$DATOS/config/drive.json"

umask 077
mkdir -p "$DATOS/config"
chmod 700 "$DATOS" "$DATOS/config"
if [[ ! -x "$APP_DIR/current/.venv/bin/python" ]]; then
    printf 'ERROR: %s\n' "El visor no está instalado. Ejecute instalar.sh." >&2
    exit 1
fi
cd -P "$APP_DIR/current"
./.venv/bin/python -m backend.drive autorizar --config "$CONFIG"
printf '%s\n' "Autorización completada. Descargando los datos..."
systemctl --user start business-ledger-snapshot.service || true
systemctl --user restart business-ledger-viewer.service || true
