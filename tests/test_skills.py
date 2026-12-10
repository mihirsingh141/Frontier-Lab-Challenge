"""Every skill must load: Deep Agents reads name and description from the frontmatter to
decide when an analyst should open it."""

import os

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


def skill_columns(path):
    """{table: {column, ...}} from the skill's '### agent.<table>' sections and their tables."""
    tables, current = {}, None
    for line in path.read_text().splitlines():
        if line.startswith("### agent."):
            current = tables.setdefault(line.removeprefix("### agent.").strip(), set())
        elif line.startswith("## "):
            current = None
        elif current is not None and line.startswith("| ") and not line.startswith(("| column", "|---")):
            current.add(line.split("|")[1].strip())
    return tables


@pytest.mark.skipif(not os.getenv("TEST_POSTGRES"), reason="needs the database (TEST_POSTGRES=1)")
def test_the_award_database_skill_matches_the_real_schema():
    """The analyst queries from the skill's column list, so a renamed or added column must
    show up here rather than as failed queries in the logs."""
    from src.config import load_app_config, settings
    from src.utils.repository import create_backend

    query = ("SELECT table_name, column_name FROM information_schema.columns "
             "WHERE table_schema = 'agent' AND column_name NOT IN ('dataset', 'run_id')")
    backend = create_backend(settings, load_app_config())
    rows = backend.read_only_sql().run(query, 500, 10).rows
    real = {}
    for table, column in rows:
        real.setdefault(table, set()).add(column)
    assert skill_columns(SKILLS_DIR / "spending" / "award-database" / "SKILL.md") == real
