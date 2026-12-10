"""Backends are chosen by name from config.yaml, so a wrong name must fail clearly."""

import pytest

from src.config import AppConfig, Settings, load_app_config
from src.errors import ConfigError
from src.utils.chunker import create_chunker, registered_chunkers
from src.utils.embeddings import create_embedder, registered_embedders
from src.utils.store.lexical_store import create_lexical_store, registered_lexical_stores
from src.utils.store.vector_store import create_vector_store, registered_vector_stores

SETTINGS = Settings(_env_file=None, openai_api_key="test-key")


def config(**overrides) -> AppConfig:
    base = load_app_config().model_dump()
    for block, values in overrides.items():
        base[block] = {**base[block], **values}
    return AppConfig.model_validate(base)


def test_config_yaml_selects_registered_backends():
    current = load_app_config()
    assert current.embeddings.provider in registered_embedders()
    assert current.lexical_store.backend in registered_lexical_stores()
    assert current.vector_store.backend in registered_vector_stores()
    assert current.chunking.strategy in registered_chunkers()


@pytest.mark.parametrize("block, factory", [
    ("embeddings", create_embedder),
    ("lexical_store", create_lexical_store),
    ("vector_store", create_vector_store),
    ("chunking", create_chunker),
])
def test_unknown_backend_names_the_choices(block, factory):
    key = {"embeddings": "provider", "chunking": "strategy"}.get(block, "backend")
    with pytest.raises(ConfigError, match="Choose from"):
        factory(SETTINGS, config(**{block: {key: "nope"}}))


def test_each_store_reads_its_own_block():
    cfg = config(lexical_store={"index": "lex-x"}, vector_store={"index": "vec-y", "space_type": "l2"},
                 embeddings={"dimensions": 8})
    lexical, vector = create_lexical_store(SETTINGS, cfg), create_vector_store(SETTINGS, cfg)
    assert lexical.options.index == "lex-x" and vector.options.index == "vec-y"
    assert vector.options.space_type == "l2" and vector.dimensions == 8  # vector size comes from embeddings


def test_embedder_needs_its_key():
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        create_embedder(Settings(_env_file=None, openai_api_key=None), load_app_config())
