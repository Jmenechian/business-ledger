#!/usr/bin/env bash
# Business Ledger: abre el visor en Firefox, esperando a que esté listo.
set -euo pipefail

URL="${BL_URL:-http://127.0.0.1:8080/}"
UNIDADES=(business-ledger-update.service business-ledger-snapshot.service business-ledger-viewer.service)
ESPERA_MINIMA=90

listo() {
    curl -fsS -o /dev/null --connect-timeout 1 --max-time 3 "$URL" 2>/dev/null
}

preparando() {
    # Verdadero mientras alguna etapa del arranque sigue en curso
    # (por ejemplo, instalando una actualización en un disco lento).
    local u
    for u in "${UNIDADES[@]}"; do
        [[ "$(systemctl --user is-active "$u" 2>/dev/null || true)" == "activating" ]] && return 0
    done
    return 1
}

esperar() {
    local fin=$((SECONDS + ESPERA_MINIMA))
    until listo; do
        if preparando; then
            fin=$((SECONDS + ESPERA_MINIMA))
        elif ((SECONDS >= fin)); then
            return 1
        fi
        echo "# Preparando las cuentas, espere un momento..."
        sleep 2
    done
}

avisar_error() {
    local texto="No se pudieron abrir las cuentas. Reinicie la computadora; si sigue sin funcionar, avise."
    if command -v zenity >/dev/null 2>&1; then
        zenity --error --title="Cuentas" --text="$texto" 2>/dev/null || true
    elif command -v notify-send >/dev/null 2>&1; then
        notify-send "Cuentas" "$texto" || true
    fi
}

main() {
    if ! listo; then
        if [[ "$(systemctl --user is-active business-ledger-viewer.service 2>/dev/null || true)" != "active" ]] &&
            ! preparando; then
            systemctl --user start --no-block business-ledger-viewer.service 2>/dev/null || true
        fi
        # El resultado se comprueba después con listo(): el estado de la
        # ventana de progreso no importa.
        if command -v zenity >/dev/null 2>&1; then
            { esperar || true; } | zenity --progress --pulsate --auto-close --no-cancel \
                --title="Cuentas" --text="Preparando las cuentas, espere un momento..." \
                2>/dev/null || true
        else
            esperar >/dev/null || true
        fi
        if ! listo; then
            avisar_error
            exit 1
        fi
    fi
    if command -v firefox >/dev/null 2>&1; then
        exec firefox --new-window "$URL"
    fi
    exec xdg-open "$URL"
}

main "$@"
