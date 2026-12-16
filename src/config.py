from datetime import date
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "config.yaml"


class Settings(BaseSettings):
    """Secrets and deployment settings, from environment variables or .env."""

    # env_ignore_empty: a blank "OPENAI_API_KEY=" copied from .env.example means "not set"
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    # SecretStr keeps keys out of logs and error messages
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    sam_api_key: SecretStr | None = None  # only the sam_api document source needs it
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    # Overrides postgres.host from config.yaml (Compose reaches it by service name)
    postgres_host: str | None = None
    # Same idea for the rules search service
    opensearch_host: str | None = None
    # And for the MLflow server (Compose reaches it as http://mlflow:5000)
    mlflow_tracking_uri: str | None = None


class PostgresConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str
    port: int
    database: str
    user: str
    # SecretStr still keeps it out of logs, even though it is in a committed file
    password: SecretStr
    readonly_user: str
    readonly_password: SecretStr


class IngestionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str = "https://api.usaspending.gov/api/v2"
    # What to load. dataset names the comparison set; a newer successful run of it replaces it
    dataset: str = Field(default="va", pattern=r"^[a-z][a-z0-9_]{1,40}$")
    agency: str = "Department of Veterans Affairs"
    # Contract types: A BPA call, B purchase order, C delivery order, D definitive
    award_type_codes: list[Literal["A", "B", "C", "D"]] = Field(default=["D"], min_length=1)
    # Awards first signed in this range
    start_date: date = date(2021, 10, 1)
    end_date: date = date(2024, 9, 30)
    workers: PositiveInt = 10
    # Self-imposed: the API publishes no limit that we found
    requests_per_second: PositiveFloat = 8
    max_retries: int = 5  # per request
    # After the first pass, how many more times to go over awards that still failed
    award_retry_rounds: int = 3
    timeout_seconds: PositiveFloat = 30

    @model_validator(mode="after")
    def check_dates(self) -> "IngestionConfig":
        if self.start_date < date(2007, 10, 1):
            raise ValueError("USAspending search starts at 2007-10-01")
        if self.end_date < self.start_date:
            raise ValueError("end_date is before start_date")
        return self


class EmbeddingsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = "openai"
    model: str = "text-embedding-3-small"
    dimensions: PositiveInt = 1536


class LexicalStoreConfig(BaseModel):
    """Keyword (BM25) search. Which fields apply depends on the backend."""

    model_config = ConfigDict(extra="forbid")

    backend: str = "opensearch"
    host: str = "127.0.0.1"
    port: PositiveInt = 9200
    index: str = "rules-lexical"


class VectorStoreConfig(BaseModel):
    """Semantic (nearest-neighbour) search. Which fields apply depends on the backend."""

    model_config = ConfigDict(extra="forbid")

    backend: str = "opensearch"
    host: str = "127.0.0.1"
    port: PositiveInt = 9200
    index: str = "rules-vector"
    space_type: str = "cosinesimil"  # how vector closeness is measured


class ChunkingConfig(BaseModel):
    """How long text is split before it is embedded and indexed (rules and documents alike)."""

    model_config = ConfigDict(extra="forbid")

    strategy: str = "paragraph"
    chunk_chars: PositiveInt = 1500  # long text is split so matches stay precise


class RulesSearchConfig(BaseModel):
    """How the two searches are blended, and how the rules index is built."""

    model_config = ConfigDict(extra="forbid")

    # Reciprocal rank fusion constant: larger values make the rank gap between 1st and 5th matter less
    rrf_k: PositiveInt = 60
    chunks_per_section: PositiveInt = 3  # most excerpts a search returns of one section
    # eCFR takes seconds per request, so parts are fetched in parallel, but it answers
    # 429 (too many requests) when pushed: 8 workers at 4 requests/second was too much
    fetch_workers: PositiveInt = 4
    fetch_requests_per_second: PositiveFloat = 2


class DocumentsConfig(BaseModel):
    """Solicitation documents (bid packages from SAM.gov): where files come from and how they are indexed."""

    model_config = ConfigDict(extra="forbid")

    # "folder" reads files already in `folder` (no network); "sam_api" downloads them there first
    source: str = "folder"
    folder: str = "data/documents"  # one subfolder per solicitation number
    # How many awards (distinct solicitations) to read from the database. Keeps a run small.
    max_awards: PositiveInt = 5
    # Index these solicitations only (still capped by max_awards); empty means the first ones found
    solicitations: list[str] = []
    max_file_mb: PositiveFloat = 25  # larger files are skipped
    # A PDF page with less text than this is treated as an image (a scan or a drawing)
    min_chars_per_page: PositiveInt = 40
    # How file types are labelled: "decisions" (OpenAI Decisions API, falls back to rules) or "rules"
    classifier: str = "decisions"
    classifier_model: str = "gpt-6-luna"  # the only model the Decisions API supports
    classifier_max_chars: PositiveInt = 4000  # of the first pages, sent with the file name
    # Below this the model's label is not trusted and the rule-based one is used. A starting
    # point: set it from labelled examples once we have them.
    classifier_min_confidence: float = 0.6
    lexical_index: str = "documents-lexical"
    vector_index: str = "documents-vector"
    sam_base_url: str = "https://api.sam.gov/opportunities/v2"
    # Self-imposed and low: SAM.gov allows few requests a day for a personal key
    requests_per_second: PositiveFloat = 0.5


class ToolsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cache_ttl_hours: PositiveFloat = 24
    sql_max_rows: PositiveInt = 50
    sql_timeout_seconds: PositiveFloat = 5
    text_max_chars: PositiveInt = 300
    max_transactions: PositiveInt = 200
    rule_max_chars: PositiveInt = 8000  # one regulation section, longer is cut
    rule_excerpt_chars: PositiveInt = 300  # of each search hit
    document_search_results: PositiveInt = 8
    document_excerpt_chars: PositiveInt = 500  # of each search hit
    document_max_pages: PositiveInt = 5  # read_document_pages returns at most this many pages
    document_max_chars: PositiveInt = 12000  # and at most this much text in all
    ecfr_base_url: str = "https://www.ecfr.gov/api"


class TracingConfig(BaseModel):
    """Traces of agent runs: model calls, tool calls, timings and tokens, per conversation."""

    model_config = ConfigDict(extra="forbid")

    backend: str = "none"  # "mlflow" or "none"
    tracking_uri: str = "http://127.0.0.1:5001"
    experiment: str = "contract-review"


class ModelsConfig(BaseModel):
    """The models a user can pick in the chat, grouped by provider. One model runs every
    agent in a turn (orchestrator and analysts). A choice is written "provider/model"."""

    model_config = ConfigDict(extra="forbid")

    default: str  # used when a request names no model
    choices: dict[str, list[str]]  # provider -> models, in the order the picker shows them

    @model_validator(mode="after")
    def default_is_a_choice(self) -> "ModelsConfig":
        if self.default not in self.all():
            raise ValueError(f"models.default {self.default!r} is not one of models.choices")
        return self

    def all(self) -> list[str]:
        return [f"{provider}/{model}" for provider, models in self.choices.items() for model in models]


class TokenBudgetConfig(BaseModel):
    """The token limit for one answer. Counted from each model call's reported usage (input plus output),
    for the orchestrator, the analysts and the verifier together."""

    # One answer: a runaway loop is stopped before its next model call
    turn_limit: PositiveInt = 500_000


class AppConfig(BaseModel):
    """Everything in config/config.yaml."""

    # forbid: a misspelled key fails loudly instead of being ignored
    model_config = ConfigDict(extra="forbid")

    database_backend: str = "postgres"
    # Where chat history is kept: the agent's memory (LangGraph checkpoints) and the
    # conversation list. "postgres" survives restarts; "memory" is lost when the API stops.
    checkpointer: str = "postgres"
    models: ModelsConfig
    # Orchestrator history is summarized past this size, keeping the latest messages
    summarize_at_tokens: PositiveInt = 60_000
    keep_messages: PositiveInt = 10
    token_budget: TokenBudgetConfig = TokenBudgetConfig()
    postgres: PostgresConfig
    ingestion: IngestionConfig = IngestionConfig()
    tools: ToolsConfig = ToolsConfig()
    embeddings: EmbeddingsConfig = EmbeddingsConfig()
    chunking: ChunkingConfig = ChunkingConfig()
    lexical_store: LexicalStoreConfig = LexicalStoreConfig()
    vector_store: VectorStoreConfig = VectorStoreConfig()
    rules_search: RulesSearchConfig = RulesSearchConfig()
    documents: DocumentsConfig = DocumentsConfig()
    tracing: TracingConfig = TracingConfig()


def load_app_config(path: Path = CONFIG_PATH) -> AppConfig:
    return AppConfig.model_validate(yaml.safe_load(path.read_text()))


settings = Settings()
