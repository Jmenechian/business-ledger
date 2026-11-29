#!/usr/bin/env bash
# Business Ledger: actualizador del visor de solo lectura para Linux.
#
# Consulta la última versión publicada en GitHub, la descarga, verifica su
# SHA-256, la instala en versions/<tag> y cambia el enlace "current" de forma
# atómica. Ante cualquier fallo conserva la versión que está funcionando.
#
# Uso:
#   actualizar.sh            buscar e instalar la última versión
#   actualizar.sh --forzar   ignorar versión fijada y fallos anteriores
#   actualizar.sh --revertir volver a la versión anterior y fijarla
#   actualizar.sh --liberar  quitar la versión fijada (vuelve a actualizar)
#   actualizar.sh --estado   mostrar versiones instaladas
set -euo pipefail

REPO="${BL_REPO:-Jmenechian/business-ledger}"
APP_DIR="${BL_APP_DIR:-/opt/business-ledger}"
ESPERA_RED="${BL_ESPERA_RED:-15}"
VERSIONS="$APP_DIR/versions"
VENVS="$APP_DIR/venvs"
FIJADA="$APP_DIR/version-fijada"
UNIDAD_VISOR="business-ledger-viewer.service"
SCRIPTS_PROPIOS=(actualizar.sh descargar-datos.sh abrir-cuentas.sh autorizar-drive.sh)

log() { printf '%s\n' "$*"; }
error() { printf 'ERROR: %s\n' "$*" >&2; }

version_de() {
    # Imprime el tag al que apunta un enlace (current/previous) o nada.
    local enlace="$APP_DIR/$1" destino
    destino="$(readlink "$enlace" 2>/dev/null || true)"
    [[ -n "$destino" && -d "$APP_DIR/$destino" ]] && basename "$destino"
    return 0
}

tag_valido() {
    [[ "$1" =~ ^v[0-9A-Za-z._-]{1,64}$ ]]
}

cambiar_enlace() {
    # Reemplazo atómico: crear enlace temporal y renombrarlo encima.
    local nombre="$1" destino="$2"
    ln -sfn "$destino" "$APP_DIR/.$nombre.tmp"
    mv -Tf "$APP_DIR/.$nombre.tmp" "$APP_DIR/$nombre"
}

reiniciar_visor() {
    # Desde systemd (arranque) el visor todavía no corre: no hace falta.
    # --no-block evita esperar trabajos encolados detrás de esta unidad.
    if [[ -z "${INVOCATION_ID:-}" ]]; then
        systemctl --user try-restart --no-block "$UNIDAD_VISOR" 2>/dev/null || true
    fi
}

esperar_red() {
    local fin=$((SECONDS + ESPERA_RED))
    until timeout 5 getent hosts api.github.com >/dev/null 2>&1; do
        if ((SECONDS >= fin)); then
            return 1
        fi
        sleep 2
    done
}

ultimo_tag() {
    curl -fsSL --connect-timeout 5 --max-time 15 \
        -H 'Accept: application/vnd.github+json' \
        "https://api.github.com/repos/$REPO/releases/latest" |
        python3 -I -c 'import json, sys; print(json.load(sys.stdin)["tag_name"])'
}

asegurar_venv() {
    # Un entorno por contenido de requirements.txt: se reutiliza entre
    # versiones mientras las dependencias no cambien.
    local requisitos="$1" hash destino
    hash="$(sha256sum "$requisitos" | cut -c1-16)"
    destino="$VENVS/$hash"
    if [[ -f "$destino/.completo" && -x "$destino/bin/python" ]]; then
        log "Reutilizando dependencias de Python ($hash)." >&2
        printf '%s\n' "$destino"
        return 0
    fi
    # Se llama dentro de "if !": set -e no aplica aquí, cada paso se comprueba.
    rm -rf "$destino" || return 1
    log "Instalando dependencias de Python ($hash); puede tardar varios minutos..." >&2
    python3 -m venv "$destino" >&2 || return 1
    timeout 1500 "$destino/bin/python" -m pip install \
        --disable-pip-version-check --no-input --timeout 30 \
        --only-binary=:all: -r "$requisitos" >&2 || return 1
    touch "$destino/.completo" || return 1
    printf '%s\n' "$destino"
}

limpiar() {
    local actual anterior venv_ok=() d
    actual="$(version_de current)"
    anterior="$(version_de previous)"
    for d in "$VERSIONS"/*/; do
        [[ -d "$d" ]] || continue
        d="$(basename "$d")"
        [[ "$d" == "$actual" || "$d" == "$anterior" ]] && continue
        rm -rf "${VERSIONS:?}/$d"
    done
    for d in "$actual" "$anterior"; do
        [[ -n "$d" && -L "$VERSIONS/$d/.venv" ]] &&
            venv_ok+=("$(basename "$(readlink "$VERSIONS/$d/.venv")")")
    done
    for d in "$VENVS"/*/; do
        [[ -d "$d" ]] || continue
        d="$(basename "$d")"
        [[ " ${venv_ok[*]:-} " == *" $d "* ]] && continue
        rm -rf "${VENVS:?}/$d"
    done
    rm -rf "$APP_DIR"/.tmp.*
}

actualizar_scripts() {
    # Los scripts de arranque viven fuera de versions/ para que una versión
    # defectuosa no pueda impedir la siguiente actualización.
    local s nuevo
    for s in "${SCRIPTS_PROPIOS[@]}"; do
        nuevo="$APP_DIR/current/deploy/linux/$s"
        [[ -f "$nuevo" ]] || continue
        if bash -n "$nuevo"; then
            install -m 755 "$nuevo" "$APP_DIR/bin/.$s.tmp"
            mv -f "$APP_DIR/bin/.$s.tmp" "$APP_DIR/bin/$s"
        fi
    done
}

marcar_fallida() {
    touch "$VERSIONS/.fallida-$1"
    error "La versión $1 no pasó la verificación; se mantiene la actual."
}

instalar_version() {
    local tag="$1" archivo tmp origen esperado real venv
    archivo="business-ledger-$tag.tar.gz"
    tmp="$(mktemp -d "$APP_DIR/.tmp.XXXXXX")"
    # shellcheck disable=SC2064  # expandir ahora: tmp es local
    trap "rm -rf '$tmp'" EXIT

    log "Descargando $archivo..."
    local base="https://github.com/$REPO/releases/download/$tag"
    if ! curl -fsSL --connect-timeout 10 --max-time 600 --retry 2 \
        -o "$tmp/$archivo" "$base/$archivo" ||
        ! curl -fsSL --connect-timeout 10 --max-time 30 --retry 2 \
            -o "$tmp/$archivo.sha256" "$base/$archivo.sha256"; then
        error "No se pudo descargar la versión $tag; se reintentará en el próximo arranque."
        return 0
    fi

    esperado="$(awk 'NR == 1 { print $1 }' "$tmp/$archivo.sha256")"
    real="$(sha256sum "$tmp/$archivo" | awk '{ print $1 }')"
    if [[ ! "$esperado" =~ ^[0-9a-f]{64}$ || "$esperado" != "$real" ]]; then
        marcar_fallida "$tag"
        return 1
    fi

    mkdir "$tmp/ext"
    if ! tar -xzf "$tmp/$archivo" -C "$tmp/ext" --no-same-owner; then
        marcar_fallida "$tag"
        return 1
    fi
    origen="$tmp/ext/business-ledger-$tag"
    if [[ ! -f "$origen/backend/requirements.txt" || ! -f "$origen/frontend/dist/index.html" ]]; then
        marcar_fallida "$tag"
        return 1
    fi

    if ! venv="$(asegurar_venv "$origen/backend/requirements.txt")"; then
        error "Falló la instalación de dependencias; se reintentará en el próximo arranque."
        return 1
    fi
    ln -s "$venv" "$origen/.venv"

    log "Verificando la nueva versión..."
    if ! (cd "$origen" && timeout 300 ./.venv/bin/python -c 'import backend.viewer, backend.drive'); then
        marcar_fallida "$tag"
        return 1
    fi
    # Precompilar ahorra tiempo en el primer arranque con disco HDD.
    (cd "$origen" && timeout 300 ./.venv/bin/python -m compileall -q backend) || true

    rm -rf "${VERSIONS:?}/$tag"
    mv "$origen" "$VERSIONS/$tag"

    local actual
    actual="$(version_de current)"
    if [[ -n "$actual" ]]; then
        cambiar_enlace previous "versions/$actual"
    fi
    cambiar_enlace current "versions/$tag"
    log "Versión $tag activada${actual:+ (anterior: $actual)}."

    actualizar_scripts
    limpiar
    reiniciar_visor
}

estado() {
    log "Actual:   $(version_de current)"
    log "Anterior: $(version_de previous)"
    if [[ -f "$FIJADA" ]]; then
        log "Fijada:   $(cat "$FIJADA")"
    fi
}

revertir() {
    local actual anterior
    actual="$(version_de current)"
    anterior="$(version_de previous)"
    if [[ -z "$anterior" ]]; then
        error "No hay versión anterior disponible."
        exit 1
    fi
    cambiar_enlace current "versions/$anterior"
    [[ -n "$actual" ]] && cambiar_enlace previous "versions/$actual"
    printf '%s\n' "$anterior" >"$FIJADA"
    log "Se volvió a $anterior y quedó fijada. Use --liberar para retomar las actualizaciones."
    reiniciar_visor
}

main() {
    local modo="${1:-actualizar}"
    if [[ ! -d "$VERSIONS" || ! -w "$APP_DIR" ]]; then
        error "No existe $APP_DIR o no tiene permiso de escritura. Ejecute instalar.sh."
        exit 1
    fi
    exec 9>"$APP_DIR/.actualizar.lock"
    if ! flock -n 9; then
        log "Ya hay una actualización en curso."
        exit 0
    fi

    case "$modo" in
    --estado) estado; return 0 ;;
    --revertir) revertir; return 0 ;;
    --liberar) rm -f "$FIJADA"; log "Actualizaciones automáticas retomadas."; return 0 ;;
    --forzar) rm -f "$FIJADA" "$VERSIONS"/.fallida-* ;;
    actualizar) ;;
    *) error "Opción desconocida: $modo"; exit 2 ;;
    esac

    if [[ -f "$FIJADA" ]]; then
        log "Versión fijada en $(cat "$FIJADA"); no se busca actualización."
        return 0
    fi
    if ! esperar_red; then
        log "Sin conexión a Internet; se usa la versión instalada."
        return 0
    fi
    local tag
    if ! tag="$(ultimo_tag)" || ! tag_valido "$tag"; then
        log "No se pudo consultar la última versión; se usa la instalada."
        return 0
    fi
    if [[ "$tag" == "$(version_de current)" ]]; then
        log "El visor ya está actualizado ($tag)."
        return 0
    fi
    if [[ -f "$VERSIONS/.fallida-$tag" ]]; then
        log "La versión $tag falló antes; se omite (use --forzar para reintentar)."
        return 0
    fi
    instalar_version "$tag"
}

main "$@"
