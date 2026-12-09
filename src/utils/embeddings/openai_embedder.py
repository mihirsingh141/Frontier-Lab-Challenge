from langchain_openai import OpenAIEmbeddings

from src.config import AppConfig, Settings
from src.errors import ConfigError
from src.utils.embeddings.base import BaseEmbedder, register_embedder


@register_embedder("openai")
class OpenAIEmbedder(BaseEmbedder):
    def __init__(self, settings: Settings, config: AppConfig) -> None:
        super().__init__(settings, config)
        if settings.openai_api_key is None:
            raise ConfigError("OPENAI_API_KEY is not set (needed for embeddings). Add it to .env.")
        self._model = OpenAIEmbeddings(
            model=self.options.model,
            dimensions=self.options.dimensions,
            api_key=settings.openai_api_key,
            timeout=60,
            max_retries=3,
        )

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._model.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._model.embed_query(text)
