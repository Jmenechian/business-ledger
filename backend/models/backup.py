from pydantic import BaseModel


class PublicationStatus(BaseModel):
    estado: str | None
    sha256: str | None
    intento: str | None
    error: str | None


class BackupStatus(BaseModel):
    activo: bool
    ultimo: str | None
    error: str | None
    # None when Google Drive publication is not configured.
    publicacion: PublicationStatus | None = None
