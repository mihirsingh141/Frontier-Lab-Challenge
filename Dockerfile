# Two images from one file: `ui` (the Streamlit chat) and `api` (the default, as the last stage).

# The UI only talks to the API over HTTP, so it needs streamlit and httpx, not the agent stack.
# Versions still come from uv.lock: the lock is exported as constraints for the two packages.
FROM python:3.11-slim AS ui

ENV PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir uv

WORKDIR /srv

COPY pyproject.toml uv.lock ./
RUN uv export --frozen --no-dev --extra ui --no-hashes --no-emit-project > constraints.txt \
    && uv pip install --system --no-cache -c constraints.txt streamlit httpx

COPY ui ./ui

RUN useradd --create-home appuser
USER appuser

EXPOSE 8501
CMD ["streamlit", "run", "ui/streamlit_app.py", "--server.address=0.0.0.0", "--server.port=8501", \
     "--server.headless=true", "--browser.gatherUsageStats=false"]


FROM python:3.11-slim AS api

ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1
RUN pip install --no-cache-dir uv

WORKDIR /srv

# Dependencies first, so code edits don't reinstall them
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY app ./app
COPY src ./src
COPY config ./config

# Run as a non-root user
RUN useradd --create-home appuser
USER appuser

ENV PATH="/srv/.venv/bin:$PATH"
EXPOSE 8000
# All interfaces inside the container; Compose publishes the port on localhost only
CMD ["python", "-m", "app.main", "--host", "0.0.0.0"]
