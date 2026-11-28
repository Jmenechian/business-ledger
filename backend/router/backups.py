from fastapi import APIRouter

from backend.models.backup import BackupStatus
from backend.router.dependencies import BackupsDependency

router = APIRouter(prefix="/backups", tags=["Backups"])


@router.get("/status", response_model=BackupStatus)
def status(backups: BackupsDependency):
    if backups is None:
        return BackupStatus(activo=False, ultimo=None, error=None)
    return BackupStatus(activo=True, **backups.status())
