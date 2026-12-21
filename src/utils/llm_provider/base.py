from abc import ABC, abstractmethod
from collections.abc import Callable

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import SecretStr

from src.config import Settings
from src.errors import ConfigError

# provider name -> class. Filled by @register_provider, never edited by hand.
_REGISTRY: dict[str, type["BaseChatLLMModel"]] = {}


class BaseChatLLMModel(ABC):
    """One subclass per provider, each marked with @register_provider."""

    provider: str  # set by the decorator

    def __init__(
        self,
        model_name: str,
        api_key: SecretStr | None,
        timeout: float = 60,
        max_retries: int = 3,
        max_tokens: int = 16384,
    ) -> None:
        self.model_name = model_name
        self.api_key = api_key
        self.timeout = timeout
        # The provider SDKs back off between retries
        self.max_retries = max_retries
        # Guardrail: cap on output tokens per model call
        self.max_tokens = max_tokens

    def build(self) -> BaseChatModel:
        # Shared check lives here so no subclass can forget it
        if self.api_key is None or not self.api_key.get_secret_value():
            raise ConfigError(f"{self.provider.upper()}_API_KEY is not set. Add it to .env.")
        return self._create()

    @abstractmethod
    def _create(self) -> BaseChatModel:
        """Return the provider's LangChain chat model."""


def register_provider(name: str) -> Callable[[type[BaseChatLLMModel]], type[BaseChatLLMModel]]:
    """Class decorator. `name` is what config.yaml uses.

    It must also match LangChain's name for the provider, because the tool
    restrictions in src/agents/harness.py are looked up by it.
    """

    def decorator(cls: type[BaseChatLLMModel]) -> type[BaseChatLLMModel]:
        if name in _REGISTRY:
            raise ValueError(f"Provider '{name}' is registered twice.")
        cls.provider = name
        _REGISTRY[name] = cls
        return cls

    return decorator


def registered_providers() -> list[str]:
    return sorted(_REGISTRY)


def create_chat_model(provider: str, model_name: str, settings: Settings) -> BaseChatModel:
    if provider not in _REGISTRY:
        raise ConfigError(
            f"Unknown provider '{provider}'. Choose from: {', '.join(registered_providers())}."
        )
    # Settings fields are named <provider>_api_key
    api_key = getattr(settings, f"{provider}_api_key", None)
    return _REGISTRY[provider](model_name, api_key).build()
