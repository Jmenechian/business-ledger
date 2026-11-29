"""Read-only viewer routes: only GET handlers, reused from the writer API.

Write routes are never registered, so every mutation is rejected by routing
(405 on a known read path, 404 elsewhere) before any handler or database code.
"""

from fastapi import APIRouter, Request

from backend.models.client import Client
from backend.models.movement import Movement
from backend.models.viewer import ViewerInfo
from backend.router import clients, movements, reports
from backend.services.snapshot import viewer_status

router = APIRouter(prefix="/api")
router.add_api_route("/clients", clients.get_clients, methods=["GET"], response_model=list[Client])
router.add_api_route(
    "/clients/{client_id}/movements",
    movements.get_movements,
    methods=["GET"],
    response_model=list[Movement],
)
router.add_api_route(
    "/clients/{client_id}/reports/statement.pdf",
    reports.download_statement,
    methods=["GET"],
)


@router.get("/health")
def health() -> dict[str, str]:
    return {"estado": "ok"}


@router.get("/viewer/info", response_model=ViewerInfo)
def info(request: Request) -> ViewerInfo:
    status = viewer_status(request.app.state.database.directory, **request.app.state.clock)
    return ViewerInfo(
        solo_lectura=True,
        publicado=status.published,
        descargado=status.downloaded,
        desactualizado=status.stale,
        sin_copia=status.missing,
        error=status.problem,
    )
