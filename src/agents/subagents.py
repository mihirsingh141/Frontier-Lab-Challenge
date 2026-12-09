from deepagents import SubAgent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import BaseTool

from src.agents import prompts


def build_subagents(
    model: BaseChatModel, spending_tools: list[BaseTool] | None = None, use_skills: bool = False
) -> list[SubAgent]:
    """Agents are split by the tools and context they need.

    Only the spending analyst has tools so far. Each analyst sees only its own skill folder.
    """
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
    agents = []
    for name, description, system_prompt in definitions:
        agent = SubAgent(
            name=name,
            description=description,
            system_prompt=system_prompt,
            model=model,
            # Explicit: an omitted list would inherit the orchestrator's tools
            tools=list(spending_tools or []) if name == "spending-analyst" else [],
        )
        if use_skills and name == "spending-analyst":
            agent["skills"] = ["/spending/"]  # path inside the skills backend
        agents.append(agent)
    return agents
