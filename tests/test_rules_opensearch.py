"""The two OpenSearch stores and the rank fusion, on scratch indices. Needs TEST_OPENSEARCH=1."""

import os

import pytest

from src.config import RulesSearchConfig, Settings, load_app_config
from src.ingest.rules.index import HybridRuleIndex, RuleChunk
from src.utils.store.lexical_store import create_lexical_store
from src.utils.store.vector_store import create_vector_store
from src.config import AppConfig
from tests.test_rules import FakeEmbedder

pytestmark = pytest.mark.skipif(not os.getenv("TEST_OPENSEARCH"), reason="set TEST_OPENSEARCH=1")

SETTINGS = Settings(_env_file=None, openai_api_key="test-key")


def chunk(section, heading, text, vector, rulebook="FAR"):
    return RuleChunk(section, f"{rulebook} {section}", rulebook, section.split(".")[0], heading, text, 0, vector)


def test_keyword_vector_and_hybrid_modes_on_scratch_indices():
    tag = os.urandom(3).hex()
    cfg = load_app_config().model_dump()
    cfg["lexical_store"]["index"], cfg["vector_store"]["index"] = f"lex-test-{tag}", f"vec-test-{tag}"
    cfg["embeddings"]["dimensions"] = 3
    cfg = AppConfig.model_validate(cfg)
    lexical, vector = create_lexical_store(SETTINGS, cfg), create_vector_store(SETTINGS, cfg)
    embedder = FakeEmbedder()
    embedder.embed_query = lambda text: [0.0, 0.0, 1.0]  # a 3-number vector, to match the scratch index
    index = HybridRuleIndex(lexical, vector, embedder, RulesSearchConfig())
    try:
        index.replace_all([
            chunk("1.1", "Changes clause", "The contracting officer may order changes in the work.", [1, 0, 0]),
            chunk("2.2", "Site conditions", "Notify promptly of differing subsurface conditions.", [0, 1, 0]),
            chunk("3.3", "Sole source", "Only one responsible source can satisfy the requirement.", [0, 0, 1], "VAAR"),
        ])
        assert index.count() == 3 and vector.count() == 3 and index.rulebooks() == ["FAR", "VAAR"]
        # keyword finds exact words; vector finds by meaning even with no shared words
        assert [h.section for h in index.search("subsurface", None, 3, mode="keyword")][0] == "2.2"
        assert vector.search([0, 0, 1], 3)[0].metadata["section"] == "3.3"
        # filters apply to both stores
        assert all(h.rulebook == "VAAR" for h in index.search("source", "VAAR", 3))
        assert lexical.search("changes", 3, {"rulebook": "VAAR"}) == []
    finally:
        for store in (lexical, vector):
            store._client.indices.delete(index=f"{store._alias}*", ignore=[404])
