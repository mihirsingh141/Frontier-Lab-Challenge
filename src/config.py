from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, PositiveFloat, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "config.yaml"


class Settings(BaseSettings):
    """Secrets and deployment settings, from environment variables or .env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # SecretStr keeps keys out of logs and error messages
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    api_host: str = "127.0.0.1"
    api_port: int = 8000

    # Where chat history is kept: "memory" or "postgres"
    checkpointer: str = "memory"
    # Overrides postgres.host from config.yaml (Compose reaches it by service name)
    postgres_host: str | None = None
    # Same idea for the rules search service
    opensearch_host: str | None = None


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
    workers: PositiveInt = 10
    # Self-imposed: the API publishes no limit that we found
    requests_per_second: PositiveFloat = 8
    max_retries: int = 5  # per request
    # After the first pass, how many more times to go over awards that still failed
    award_retry_rounds: int = 3
    timeout_seconds: PositiveFloat = 30


class SearchConfig(BaseModel):
    """Rules search: OpenSearch holds keyword (BM25) and vector search in one index."""

    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: PositiveInt = 9200
    index: str = "rules"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: PositiveInt = 1536
    # How much each side counts when the two scores are combined
    keyword_weight: PositiveFloat = 0.4
    vector_weight: PositiveFloat = 0.6
    chunk_chars: PositiveInt = 1500  # long sections are split so matches stay precise
    # eCFR takes seconds per request, so parts are fetched in parallel, but it answers
    # 429 (too many requests) when pushed: 8 workers at 4 requests/second was too much
    fetch_workers: PositiveInt = 4
    fetch_requests_per_second: PositiveFloat = 2


class ToolsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cache_ttl_hours: PositiveFloat = 24
    sql_max_rows: PositiveInt = 50
    sql_timeout_seconds: PositiveFloat = 5
    text_max_chars: PositiveInt = 300
    max_transactions: PositiveInt = 200
    rule_max_chars: PositiveInt = 8000  # one regulation section, longer is cut
    ecfr_base_url: str = "https://www.ecfr.gov/api"


class AppConfig(BaseModel):
    """Everything in config/config.yaml."""

    # forbid: a misspelled key fails loudly instead of being ignored
    model_config = ConfigDict(extra="forbid")

    database_backend: str = "postgres"
    orchestrator_provider: str
    orchestrator_model: str
    child_agent_provider: str
    child_agent_model: str
    # Orchestrator history is summarized past this size, keeping the latest messages
    summarize_at_tokens: PositiveInt = 60_000
    keep_messages: PositiveInt = 10
    postgres: PostgresConfig
    ingestion: IngestionConfig = IngestionConfig()
    tools: ToolsConfig = ToolsConfig()
    search: SearchConfig = SearchConfig()


def load_app_config(path: Path = CONFIG_PATH) -> AppConfig:
    return AppConfig.model_validate(yaml.safe_load(path.read_text()))


settings = Settings()
