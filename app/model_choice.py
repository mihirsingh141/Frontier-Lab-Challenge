"""Which model answers a message: the user picks one per message from config.models.

One ReviewService per model, built the first time that model is used and then reused
(building takes about 0.1 s). A conversation can switch model between messages: its memory
is in the checkpointer, not in the service.
"""

from collections.abc import Callable

from src.config import ModelsConfig, Settings
from src.review_service import ReviewService

PROVIDER_LABELS = {"openai": "OpenAI", "anthropic": "Anthropic"}


class UnknownModel(Exception):
    """Not in config.models, or its provider has no API key."""


class ReviewServices:
    def __init__(
        self, build: Callable[[str], ReviewService], models: ModelsConfig, settings: Settings
    ) -> None:
        self._build, self._models, self._settings = build, models, settings
        self._services: dict[str, ReviewService] = {}

    def available(self) -> dict[str, list[str]]:
        """provider -> models, only for providers whose API key is set."""
        return {
            provider: models
            for provider, models in self._models.choices.items()
            if self._has_key(provider)
        }

    def default(self) -> str:
        # The configured default, or the first usable model if its provider has no key
        if self._models.default.split("/", 1)[0] in self.available():
            return self._models.default
        usable = [f"{p}/{m}" for p, models in self.available().items() for m in models]
        if not usable:
            raise UnknownModel("No model provider has an API key set in .env.")
        return usable[0]

    def get(self, choice: str | None) -> ReviewService:
        choice = choice or self.default()
        provider, _, model = choice.partition("/")
        if model not in self.available().get(provider, []):
            # Only listed models: a user cannot pick an untested or expensive one
            raise UnknownModel(f"Unknown or unavailable model {choice!r}. See GET /models.")
        if choice not in self._services:
            self._services[choice] = self._build(choice)
        return self._services[choice]

    def _has_key(self, provider: str) -> bool:
        key = getattr(self._settings, f"{provider}_api_key", None)
        return bool(key and key.get_secret_value().strip())
