from pydantic import BaseModel


class ViewerInfo(BaseModel):
    solo_lectura: bool
    publicado: str | None
    descargado: str | None
    desactualizado: bool
    sin_copia: bool
    error: str | None
