"""Initialize a private password file from an interactive terminal."""

import argparse
import getpass
import sys
from pathlib import Path

from backend.services.passwords import create_credential, read_credential, write_credential


def main() -> None:
    parser = argparse.ArgumentParser(description="Configurar contraseña de Business Ledger")
    parser.add_argument("--out", type=Path, default=Path("private/password.json"))
    parser.add_argument(
        "--different-from",
        type=Path,
        help="Rechazar una contraseña igual a la de este archivo (p. ej. modo HTTPS)",
    )
    arguments = parser.parse_args()
    if not sys.stdin.isatty():
        parser.error("ejecute en una terminal interactiva para ingresar la contraseña sin eco")
    print("Contraseña: mínimo 4 caracteres y máximo 1024 bytes UTF-8.")
    password = getpass.getpass("Contraseña nueva: ")
    if password != getpass.getpass("Repita la contraseña: "):
        parser.error("las contraseñas no coinciden")
    if arguments.different_from is not None and arguments.different_from.exists():
        try:
            reused = read_credential(arguments.different_from).verify(password)
        except ValueError:
            reused = False
        if reused:
            parser.error("use una contraseña distinta a la del modo HTTPS")
    try:
        write_credential(arguments.out, create_credential(password))
    except ValueError as error:
        parser.error(str(error))
    except FileExistsError:
        parser.error("el archivo de contraseña ya existe; no se sobrescribió")
    except OSError:
        parser.error(
            "no se pudo crear el archivo de contraseña; revise el directorio y sus permisos"
        )
    print("Archivo privado creado. Restrinja sus permisos al usuario del servidor.")


if __name__ == "__main__":
    main()
