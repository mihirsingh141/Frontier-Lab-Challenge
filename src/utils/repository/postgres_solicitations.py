"""Postgres lookup of the solicitations behind the loaded awards."""

from src.ingest.awards.models import AwardSolicitation
from src.utils.repository.base import SolicitationRepository
from src.utils.repository.postgres_database import PostgresDatabase


class PostgresSolicitationRepository(SolicitationRepository):
    def __init__(self, database: PostgresDatabase) -> None:
        self._database = database

    def solicitations(self, limit: int, only: list[str] | None = None) -> list[AwardSolicitation]:
        # One award per solicitation number (several awards can share one), lowest award id first
        query = """
            SELECT DISTINCT ON (solicitation) award_id, solicitation, awarded_on FROM (
                SELECT award_id,
                       detail -> 'latest_transaction_contract_data' ->> 'solicitation_identifier' AS solicitation,
                       (detail ->> 'date_signed')::date AS awarded_on
                FROM raw.awards
                -- The newest run of every dataset: the newest run alone would hide the others
                WHERE run_id IN (SELECT max(run_id) FROM meta.ingest_runs
                                 WHERE status = 'succeeded' GROUP BY dataset)
            ) a
            WHERE solicitation IS NOT NULL AND solicitation <> ''
              AND (%(only)s::text[] IS NULL OR solicitation = ANY(%(only)s))
            ORDER BY solicitation, award_id
        """
        with self._database.connect() as db:
            rows = db.execute(
                f"SELECT * FROM ({query}) s ORDER BY solicitation LIMIT %(limit)s", {"only": only or None, "limit": limit}
            ).fetchall()
        return [AwardSolicitation(award_id=r["award_id"], solicitation_number=r["solicitation"], awarded_on=r["awarded_on"]) for r in rows]
