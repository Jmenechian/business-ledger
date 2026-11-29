#!/usr/bin/env bash
# Business Ledger: descarga la última copia publicada de los datos.
#
# El módulo backend.drive verifica la copia antes de reemplazar la anterior;
# si algo falla, el visor sigue mostrando la última copia válida.
set -euo pipefail

APP_DIR="${BL_APP_DIR:-/opt/business-ledger}"
DATOS="${BL_DATOS:-$HOME/.local/share/business-ledger}"
CONFIG="$DATOS/config/drive.json"
DESTINO="$DATOS/snapshot"
ESPERA_RED="${BL_ESPERA_RED:-5}"
UNIDAD_VISOR="business-ledger-viewer.service"

log() { printf '%s\n' "$*"; }
error() { printf 'ERROR: %s\n' "$*" >&2; }

huella() {
    # Identifica la copia actual para saber si cambió tras la descarga.
    local f
    for f in "$DESTINO/snapshot.json" "$DESTINO/snapshot.db"; do
        if [[ -f "$f" ]]; then
            sha256sum "$f" | awk '{ print $1 }'
            return 0
        fi
    done
}

esperar_red() {
    local fin=$((SECONDS + ESPERA_RED))
    until timeout 5 getent hosts www.googleapis.com >/dev/null 2>&1; do
        if ((SECONDS >= fin)); then
            return 1
        fi
        sleep 1
    done
}

main() {
    umask 077
    if [[ ! -x "$APP_DIR/current/.venv/bin/python" ]]; then
        error "El visor no está instalado. Ejecute instalar.sh."
        exit 1
    fi
    if [[ ! -f "$CONFIG" ]]; then
        error "Falta $CONFIG. Ejecute autorizar-drive.sh."
        exit 1
    fi
    mkdir -p "$DESTINO"
    chmod 700 "$DATOS" "$DATOS/config" "$DESTINO"

    if ! esperar_red; then
        log "Sin conexión a Internet; se conserva la última copia de los datos."
        exit 1
    fi

    local antes despues
    antes="$(huella)"
    # -P: resolver "current" una sola vez aunque cambie durante la descarga.
    cd -P "$APP_DIR/current"
    if ! timeout 180 ./.venv/bin/python -m backend.drive descargar \
        --config "$CONFIG" --dest "$DESTINO"; then
        error "No se pudo descargar la copia; se conserva la anterior."
        exit 1
    fi
    despues="$(huella)"
    if [[ "$antes" != "$despues" ]]; then
        log "Datos actualizados."
        # Si el visor ya está corriendo, reiniciarlo para que lea la copia nueva.
        if systemctl --user is-active --quiet "$UNIDAD_VISOR"; then
            systemctl --user try-restart --no-block "$UNIDAD_VISOR" || true
        fi
    else
        log "Los datos ya estaban al día."
    fi
}

main "$@"
