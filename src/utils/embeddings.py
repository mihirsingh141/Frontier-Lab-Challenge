"""Text to vectors. A base class so tests (and another provider) can replace OpenAI."""

from abc import ABC, abstractmethod

from langchain_openai import OpenAIEmbeddings

from src.config import AppConfig, Settings
from src.errors import ConfigError


class Embedder(ABC):
    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    def embed_query(self, text: str) -> list[float]: ...


class OpenAIEmbedder(Embedder):
    def __init__(self, settings: Settings, config: AppConfig) -> None:
        if settings.openai_api_key is None:
            raise ConfigError("OPENAI_API_KEY is not set (needed for rule embeddings).")
        self._model = OpenAIEmbeddings(
            model=config.search.embedding_model,
            dimensions=config.search.embedding_dimensions,
            api_key=settings.openai_api_key,
            timeout=60,
            max_retries=3,
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._model.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._model.embed_query(text)
