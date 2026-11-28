from pydantic import BaseModel


class BackupStatus(BaseModel):
    activo: bool
    ultimo: str | None
    error: str | None
