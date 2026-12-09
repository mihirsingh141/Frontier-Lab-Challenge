# Usage: make api-ui (both), or make api and make ui in two terminals
.PHONY: api ui api-ui index-rules

# Starts the database if it is not running (the API and its MCP tools need it), then the API
api:
	docker compose up -d --wait postgres
	LANGGRAPH_STRICT_MSGPACK=true uv run python -m app.main

ui:
	uv run --extra ui streamlit run ui/streamlit_app.py

# Both at once; Ctrl-C stops both
api-ui:
	$(MAKE) -j2 api ui

# Rebuild the rules search index from eCFR (several minutes, uses OpenAI embeddings)
index-rules:
	docker compose up -d --wait opensearch
	uv run python -m src.ingest.rules.build_index
