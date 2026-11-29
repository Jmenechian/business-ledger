#!/usr/bin/env bash
# Business Ledger: instalación del visor de solo lectura en Linux Mint / Ubuntu.
#
# Ejecutar una vez como la usuaria del equipo (no como root); pide sudo
# solo para paquetes del sistema, /opt, SSH y linger. Se puede repetir sin
# riesgo para reinstalar unidades, accesos directos o scripts.
#
# Uso: bash instalar.sh [--abrir-al-iniciar] [--sin-descargar]
set -euo pipefail

APP_DIR="/opt/business-ledger"
DATOS="$HOME/.local/share/business-ledger"
ORIGEN="$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIDADES_DIR="$HOME/.config/systemd/user"
APLICACIONES_DIR="$HOME/.local/share/applications"
LANZADOR="business-ledger-cuentas.desktop"
SCRIPTS=(actualizar.sh descargar-datos.sh abrir-cuentas.sh autorizar-drive.sh)
UNIDADES=(business-ledger-update.service business-ledger-snapshot.service
    business-ledger-viewer.service business-ledger-snapshot.timer)
PAQUETES=(python3 python3-venv git curl ca-certificates openssh-server
    libnotify-bin zenity)

ABRIR_AL_INICIAR=0
DESCARGAR=1

paso() { printf '\n==> %s\n' "$*"; }
aviso() { printf 'AVISO: %s\n' "$*" >&2; }
error() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

leer_opciones() {
    local opcion
    for opcion in "$@"; do
        case "$opcion" in
        --abrir-al-iniciar) ABRIR_AL_INICIAR=1 ;;
        --sin-descargar) DESCARGAR=0 ;;
        -h | --help)
            sed -n '2,9p' "${BASH_SOURCE[0]}"
            exit 0
            ;;
        *) error "Opción desconocida: $opcion" ;;
        esac
    done
}

comprobar() {
    [[ "$(uname -s)" == "Linux" ]] || error "Este instalador es solo para Linux."
    [[ "$EUID" -ne 0 ]] || error "Ejecútelo como la usuaria del equipo, sin sudo. Pedirá la contraseña cuando haga falta."
    command -v sudo >/dev/null 2>&1 || error "Falta sudo."
    command -v apt-get >/dev/null 2>&1 || error "Se requiere un sistema basado en apt (Linux Mint / Ubuntu)."
    local f
    for f in "${SCRIPTS[@]}" "desktop/$LANZADOR"; do
        [[ -f "$ORIGEN/$f" ]] || error "Falta $ORIGEN/$f."
    done
    for f in "${UNIDADES[@]}"; do
        [[ -f "$ORIGEN/systemd/$f" ]] || error "Falta $ORIGEN/systemd/$f."
    done
}

instalar_paquetes() {
    paso "Instalando paquetes del sistema"
    # Las dependencias de Python (cryptography, ReportLab, argon2) se instalan
    # como wheels precompiladas: no hacen falta compiladores ni cabeceras.
    sudo apt-get update
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${PAQUETES[@]}"
    paso "Activando el acceso remoto por SSH"
    sudo systemctl enable --now ssh
}

preparar_directorios() {
    paso "Preparando $APP_DIR"
    local grupo
    grupo="$(id -gn)"
    sudo install -d -o "$USER" -g "$grupo" -m 755 "$APP_DIR"
    install -d -m 755 "$APP_DIR/bin" "$APP_DIR/versions" "$APP_DIR/venvs"
    local s
    for s in "${SCRIPTS[@]}"; do
        install -m 755 "$ORIGEN/$s" "$APP_DIR/bin/.$s.tmp"
        mv -f "$APP_DIR/bin/.$s.tmp" "$APP_DIR/bin/$s"
    done

    paso "Preparando datos privados en $DATOS"
    install -d -m 700 "$DATOS" "$DATOS/config" "$DATOS/snapshot"
    chmod 700 "$DATOS" "$DATOS/config" "$DATOS/snapshot"
}

instalar_unidades() {
    paso "Instalando servicios de usuario (systemd)"
    install -d -m 755 "$UNIDADES_DIR"
    local u
    for u in "${UNIDADES[@]}"; do
        install -m 644 "$ORIGEN/systemd/$u" "$UNIDADES_DIR/$u"
    done
    # Linger: el administrador de servicios de la usuaria arranca con el
    # equipo, antes del inicio de sesión, y sigue disponible por SSH.
    sudo loginctl enable-linger "$USER"
    systemctl --user daemon-reload
    systemctl --user enable "${UNIDADES[@]}"
}

instalar_lanzador() {
    paso "Creando el acceso directo «Cuentas»"
    install -d -m 755 "$APLICACIONES_DIR"
    install -m 755 "$ORIGEN/desktop/$LANZADOR" "$APLICACIONES_DIR/$LANZADOR"

    local escritorio
    escritorio="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
    if [[ -z "$escritorio" || "$escritorio" == "$HOME" ]]; then
        escritorio="$HOME/Escritorio"
        [[ -d "$escritorio" ]] || escritorio="$HOME/Desktop"
    fi
    install -d -m 755 "$escritorio"
    install -m 755 "$ORIGEN/desktop/$LANZADOR" "$escritorio/$LANZADOR"
    # Xfce solo ejecuta lanzadores del escritorio marcados como confiables.
    # Requiere la sesión gráfica; por SSH puede fallar (ver README).
    if command -v gio >/dev/null 2>&1; then
        gio set -t string "$escritorio/$LANZADOR" metadata::xfce-exe-checksum \
            "$(sha256sum "$escritorio/$LANZADOR" | awk '{ print $1 }')" 2>/dev/null ||
            aviso "No se pudo marcar el acceso directo como confiable; hágalo desde el escritorio la primera vez."
    fi

    local autoinicio="$HOME/.config/autostart/$LANZADOR"
    if [[ "$ABRIR_AL_INICIAR" -eq 1 ]]; then
        install -d -m 755 "$HOME/.config/autostart"
        install -m 644 "$ORIGEN/desktop/$LANZADOR" "$autoinicio"
        printf '%s\n' "Las cuentas se abrirán automáticamente al iniciar sesión."
    elif [[ -f "$autoinicio" ]]; then
        printf '%s\n' "Se mantiene la apertura automática existente ($autoinicio)."
    fi
}

primera_version() {
    [[ "$DESCARGAR" -eq 1 ]] || return 0
    paso "Descargando la última versión del visor"
    if ! BL_ESPERA_RED=30 "$APP_DIR/bin/actualizar.sh"; then
        aviso "No se pudo instalar la versión publicada; revise la salida anterior."
    fi
    if [[ -e "$APP_DIR/current" ]]; then
        # Los scripts de la versión publicada pueden ser más nuevos.
        "$APP_DIR/bin/actualizar.sh" --estado
        systemctl --user restart business-ledger-viewer.service || true
    else
        aviso "Todavía no hay una versión instalada."
    fi
}

siguientes_pasos() {
    local ip
    ip="$(hostname -I 2>/dev/null | awk '{ print $1 }')"
    cat <<EOF

Instalación terminada.

Próximos pasos:
  1. Autorizar el acceso de solo lectura a Google Drive (una sola vez):
       $APP_DIR/bin/autorizar-drive.sh
     La configuración queda en $DATOS/config (permisos 700).
  2. Activar el inicio de sesión automático y revisar GRUB (ver README).
  3. Reiniciar: sudo reboot

Acceso remoto: ssh $USER@${ip:-<ip-del-equipo>}
Registros:     journalctl --user -u business-ledger-viewer -u business-ledger-snapshot -u business-ledger-update
EOF
}

main() {
    leer_opciones "$@"
    comprobar
    instalar_paquetes
    preparar_directorios
    instalar_unidades
    instalar_lanzador
    primera_version
    siguientes_pasos
}

main "$@"
