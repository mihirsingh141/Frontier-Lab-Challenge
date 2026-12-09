FROM python:3.11-slim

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

ENV API_HOST=0.0.0.0 PATH="/srv/.venv/bin:$PATH"
EXPOSE 8000
CMD ["python", "-m", "app.main"]
