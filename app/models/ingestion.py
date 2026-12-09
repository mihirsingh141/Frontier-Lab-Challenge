from pydantic import BaseModel


class IngestionStarted(BaseModel):
    run_id: int
    status_url: str
