import psycopg
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from app.dependencies import get_ingest_service
from app.models.ingestion import IngestionStarted
from src.ingest.awards.models import IngestRun, IngestScope
from src.utils.repository import RunInProgress
from src.ingest.awards.service import IngestService, RunNotResumable

router = APIRouter(prefix="/ingestions", tags=["ingestion"])

# These are sync (def) on purpose: FastAPI runs them in a thread, so the blocking
# database calls don't stall the event loop.


def _started(run_id: int) -> IngestionStarted:
    return IngestionStarted(run_id=run_id, status_url=f"/ingestions/{run_id}")


@router.post("", status_code=202, response_model=IngestionStarted)
def start_ingestion(
    scope: IngestScope,
    background: BackgroundTasks,
    service: IngestService = Depends(get_ingest_service),
) -> IngestionStarted:
    try:
        run_id = service.start(scope)
    except RunInProgress as error:
        raise HTTPException(409, str(error)) from error
    except psycopg.OperationalError as error:
        raise HTTPException(503, "The database is not reachable.") from error
    # 202: accepted, still working. Poll the status URL.
    background.add_task(service.run, run_id)
    return _started(run_id)


@router.post("/{run_id}/resume", status_code=202, response_model=IngestionStarted)
def resume_ingestion(
    run_id: int,
    background: BackgroundTasks,
    service: IngestService = Depends(get_ingest_service),
) -> IngestionStarted:
    try:
        service.resume(run_id)
    except (RunInProgress, RunNotResumable) as error:
        raise HTTPException(409, str(error)) from error
    except psycopg.OperationalError as error:
        raise HTTPException(503, "The database is not reachable.") from error
    background.add_task(service.run, run_id)
    return _started(run_id)


@router.get("/{run_id}", response_model=IngestRun)
def get_ingestion(run_id: int, service: IngestService = Depends(get_ingest_service)) -> IngestRun:
    try:
        run = service.status(run_id)
    except psycopg.OperationalError as error:
        raise HTTPException(503, "The database is not reachable.") from error
    if run is None:
        raise HTTPException(404, "No such run.")
    return run
