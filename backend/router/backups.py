from fastapi import APIRouter

from backend.models.backup import BackupStatus, PublicationStatus
from backend.router.dependencies import BackupsDependency, PublisherDependency

router = APIRouter(prefix="/backups", tags=["Backups"])


@router.get("/status", response_model=BackupStatus)
def status(backups: BackupsDependency, publisher: PublisherDependency):
    if backups is None:
        return BackupStatus(activo=False, ultimo=None, error=None)
    publication = PublicationStatus(**publisher.status()) if publisher else None
    return BackupStatus(activo=True, **backups.status(), publicacion=publication)
