"""Every skill must load: Deep Agents reads name and description from the frontmatter to
decide when an analyst should open it."""

import pytest
import yaml

from src.agents.orchestrator import SKILLS_DIR
from src.agents.subagents import SKILLS_BY_AGENT

SKILL_FILES = sorted(SKILLS_DIR.glob("*/*/SKILL.md"))


def frontmatter(path):
    text = path.read_text()
    assert text.startswith("---\n"), f"{path} has no frontmatter"
    return yaml.safe_load(text.split("---\n")[1])


def test_each_analyst_has_at_least_one_skill():
    folders = {path.parent.parent.name for path in SKILL_FILES}
    assert {folder.strip("/") for folder in SKILLS_BY_AGENT.values()} <= folders


@pytest.mark.parametrize("path", SKILL_FILES, ids=lambda p: p.parent.name)
def test_skill_frontmatter_names_its_folder_and_says_when_to_use_it(path):
    meta = frontmatter(path)
    assert meta["name"] == path.parent.name
    assert "Use when" in meta["description"] and len(meta["description"]) <= 1024
