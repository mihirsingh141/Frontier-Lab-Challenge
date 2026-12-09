# Usage: make api (terminal 1), make ui (terminal 2)
.PHONY: api ui

# Starts the database if it is not running (the API and its MCP tools need it), then the API
api:
	docker compose up -d --wait postgres
	LANGGRAPH_STRICT_MSGPACK=true uv run python -m app.main

ui:
	uv run --extra ui streamlit run ui/streamlit_app.py
