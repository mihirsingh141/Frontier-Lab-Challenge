"""Hybrid search against a real OpenSearch with a tiny index. Needs TEST_OPENSEARCH=1 and the container."""

import os

import pytest

from src.config import load_app_config, settings
from src.rules.index import OpenSearchRuleIndex, RuleChunk

pytestmark = pytest.mark.skipif(not os.getenv("TEST_OPENSEARCH"), reason="set TEST_OPENSEARCH=1")


def chunk(section, heading, text, vector, rulebook="FAR"):
    return RuleChunk(section, f"{rulebook} {section}", rulebook, section.split(".")[0], heading, text, 0, vector)


def test_keyword_vector_and_hybrid_modes_on_a_scratch_index():
    config = load_app_config()
    config.search.index = f"rules-test-{os.urandom(3).hex()}"
    config.search.embedding_dimensions = 3
    index = OpenSearchRuleIndex(settings, config)
    try:
        index.replace_all([
            chunk("1.1", "Changes clause", "The contracting officer may order changes in the work.", [1, 0, 0]),
            chunk("2.2", "Site conditions", "Notify promptly of differing subsurface conditions.", [0, 1, 0]),
            chunk("3.3", "Sole source", "Only one responsible source can satisfy the requirement.", [0, 0, 1], "VAAR"),
        ])
        assert index.count() == 3 and index.rulebooks() == ["FAR", "VAAR"]
        # keyword finds exact words; vector finds by meaning even with no shared words
        assert index.search("subsurface", [0, 0, 1], None, 3, mode="keyword")[0].section == "2.2"
        assert index.search("zzz", [0, 0, 1], None, 3, mode="vector")[0].section == "3.3"
        hybrid = index.search("subsurface", [1, 0, 0], None, 3)
        assert {h.section for h in hybrid} >= {"1.1", "2.2"}  # one hit from each side
        assert [h.section for h in index.search("changes", [1, 0, 0], "VAAR", 3)] == ["3.3"]  # filter applies to both sides
        assert all(h.rulebook == "VAAR" for h in index.search("source", [0, 0, 1], "VAAR", 3))
    finally:
        index._client.indices.delete(index=f"{config.search.index}*", ignore=[404])
