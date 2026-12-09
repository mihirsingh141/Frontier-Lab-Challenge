from deepagents import SubAgent
from langchain_core.language_models.chat_models import BaseChatModel

from src.agents import prompts


def build_subagents(model: BaseChatModel) -> list[SubAgent]:
    """Agents are split by the tools and context they need. Skills come later."""
    definitions = [
        (
            "spending-analyst",
            "Award facts, cost growth against peers, competition and vendor history.",
            prompts.SPENDING_ANALYST,
        ),
        (
            "document-analyst",
            "What the solicitation, scope of work and amendments say.",
            prompts.DOCUMENT_ANALYST,
        ),
        (
            "rules-analyst",
            "Which federal acquisition rules apply.",
            prompts.RULES_ANALYST,
        ),
    ]
    return [
        SubAgent(
            name=name,
            description=description,
            system_prompt=system_prompt,
            model=model,
            # Explicit: an omitted list would inherit the orchestrator's tools
            tools=[],
        )
        for name, description, system_prompt in definitions
    ]
