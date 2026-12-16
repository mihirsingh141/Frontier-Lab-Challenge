from deepagents import SubAgent
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import BaseTool

from src.agents import prompts
from src.models import AnalystReport


# Least privilege: each analyst gets the tools of its own MCP server(s) and its own skill
# folder. Which tools a server offers is decided in src/mcp_server; which servers an analyst
# may use is decided here.
SERVERS_BY_AGENT = {
    "spending-analyst": ["spending"],
    "rules-analyst": ["rules"],
    "document-analyst": ["documents"],
}
SKILLS_BY_AGENT = {
    "spending-analyst": "/spending/",
    "document-analyst": "/documents/",
    "rules-analyst": "/rules/",
}


def build_subagents(
    model: BaseChatModel, tools: dict[str, list[BaseTool]] | None = None, use_skills: bool = False
) -> list[SubAgent]:
    """Agents are split by the tools and context they need."""
    definitions = [
        (
            "spending-analyst",
            "Looks up VA award data: vendor, amounts, dates, description, solicitation number,"
            " cost growth against peers, competition and vendor history. Not needed just to find"
            " something the user already gave.",
            prompts.SPENDING_ANALYST,
        ),
        (
            "document-analyst",
            "Reads solicitation files: scope of work, specifications, amendments, questions and"
            " answers. Needs a solicitation number (not a contract number): if the user gave"
            " one, call this analyst directly. Only a few packages are indexed.",
            prompts.DOCUMENT_ANALYST,
        ),
        (
            "rules-analyst",
            "Finds and quotes FAR and VAAR text. Needs the date to read the rules as of: use the"
            " user's if they gave one, otherwise the award's signing date from the"
            " spending-analyst.",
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
            tools=[t for server in SERVERS_BY_AGENT.get(name, []) for t in (tools or {}).get(server, [])],
            # Short structured facts instead of a free-text report; Deep Agents passes the
            # JSON back to the orchestrator as the task tool's result
            response_format=AnalystReport,
        )
        if use_skills and name in SKILLS_BY_AGENT:
            agent["skills"] = [SKILLS_BY_AGENT[name]]  # path inside the skills backend
        agents.append(agent)
    return agents
