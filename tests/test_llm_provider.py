import pytest
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI

from src.config import Settings, load_app_config
from src.errors import ConfigError
from src.utils.llm_provider import create_chat_model, registered_providers

# _env_file=None: never read the developer's real .env in tests
SETTINGS = Settings(_env_file=None, anthropic_api_key="test-key", openai_api_key="test-key")


@pytest.mark.parametrize("provider, expected", [("anthropic", ChatAnthropic), ("openai", ChatOpenAI)])
def test_builds_provider_model(provider, expected):
    assert isinstance(create_chat_model(provider, "some-model", SETTINGS), expected)


def test_unknown_provider():
    with pytest.raises(ConfigError, match="Unknown provider"):
        create_chat_model("nope", "m", SETTINGS)


def test_missing_key():
    empty = Settings(_env_file=None, anthropic_api_key="")
    with pytest.raises(ConfigError, match="ANTHROPIC_API_KEY"):
        create_chat_model("anthropic", "m", empty)


def test_committed_config_is_valid():
    config = load_app_config()
    assert set(config.models.choices) <= set(registered_providers())
    assert config.models.default in config.models.all()
