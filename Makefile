# Usage: make api-ui (both), or make api and make ui in two terminals
.PHONY: api ui api-ui ingest-awards index-rules index-documents

# Starts what the API uses if it is not running: the database, the search index (rules and
# documents) and MLflow (traces), then the API
api:
	docker compose up -d --wait postgres opensearch mlflow
	LANGGRAPH_STRICT_MSGPACK=true uv run python -m app.main

ui:
	uv run --extra ui streamlit run ui/streamlit_app.py

# Both at once; Ctrl-C stops both
api-ui:
	$(MAKE) -j2 api ui

# The three ingestion commands behave alike: ARGS passes flags (ARGS="--help" lists them),
# progress is logged, a summary is printed, and a failure gives a non-zero exit code.

# Load the award baseline from USAspending (about 30 minutes).
# What it loads is set under `ingestion` in config/config.yaml
ingest-awards:
	docker compose up -d --wait postgres
	uv run python -m src.ingest.awards.build_awards $(ARGS)

# Rebuild the rules search index from eCFR (about 30 minutes, uses OpenAI embeddings)
index-rules:
	docker compose up -d --wait opensearch
	uv run python -m src.ingest.rules.build_rules $(ARGS)

# Rebuild the document index for the first few awards (documents.max_awards in config).
# Reads files already in data/documents/<solicitation number>/ unless documents.source is sam_api.
# One-off overrides: make index-documents ARGS="--max-awards 3 --source sam_api"
index-documents:
	docker compose up -d --wait postgres opensearch
	uv run python -m src.ingest.documents.build_documents $(ARGS)
