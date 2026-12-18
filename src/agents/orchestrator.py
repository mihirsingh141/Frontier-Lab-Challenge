from abc import ABC, abstractmethod
from pathlib import Path

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend, StateBackend
from deepagents.middleware.summarization import SummarizationMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool

from src.agents.middleware import AnalystFailureMiddleware
from src.agents import prompts
from src.agents.evidence import EvidenceRecorder, current_recorder
from src.agents.harness import restrict_default_tools
from src.agents.subagents import SKILLS_BY_AGENT, build_subagents
from src.models import REPLY_REJECTED, InvestigationOutput, InvestigationResult, Rejection
from src.utils.llm_provider import registered_providers

# Guardrail: maximum graph steps for one agent run
MAX_STEPS = 40
SKILLS_DIR = Path(__file__).resolve().parents[1] / "skills"


class Orchestrator(ABC):
    """What the review graph depends on, so tests can swap in a fake."""

    @abstractmethod
    async def investigate(
        self, question: str | None, rejected: list[Rejection]
    ) -> InvestigationResult:
        """Run one attempt, remembering earlier ones in the same conversation.

        question: the new user message, or None when retrying.
        rejected: claims the verifier refused that this agent has not yet been told about.
        """


def verifier_feedback(rejected: list[Rejection], retrying: bool) -> str:
    claims = [r for r in rejected if r.category != REPLY_REJECTED]
    reply = next((r for r in rejected if r.category == REPLY_REJECTED), None)
    parts = ["[Automated verifier, not the user]"]
    if claims:
        problems = "\n".join(f"- {r.finding.claim} ({r.reason})" for r in claims)
        parts.append(f"These claims were rejected and not shown to the user:\n{problems}")
    if reply:
        parts.append(
            f"Your reply was rejected and not shown to the user ({reply.reason}):\n{reply.finding.claim}"
        )
    if not retrying:
        parts.append("Do not repeat them without new evidence.")
    elif reply:
        parts.append(
            "Support rejected claims with evidence or drop them, and return only corrected claims. "
            "Rewrite the reply using only facts from your verified findings or the user's question."
        )
    else:
        parts.append("Support them with evidence or drop them. Return only corrected claims, with an empty reply.")
    return "\n".join(parts)


class DeepAgentOrchestrator(Orchestrator):
    """The multi-agent design: delegates to three analysts and holds no data tools."""

    max_steps = MAX_STEPS

    def __init__(
        self,
        model: BaseChatModel,
        child_model: BaseChatModel,
        summarize_at_tokens: int = 60_000,
        keep_messages: int = 10,
        remember: bool = True,
        tools: dict[str, list[BaseTool]] | None = None,
        use_skills: bool = False,
    ) -> None:
        restrict_default_tools(registered_providers())
        # Replaces Deep Agents' built-in summarizer (same name). Its default waits for
        # 85% of the context window, which on a 1M-token model is far too late.
        summarization = SummarizationMiddleware(
            model=model,
            backend=StateBackend(),
            trigger=("tokens", summarize_at_tokens),
            keep=("messages", keep_messages),
            trim_tokens_to_summarize=None,  # summarize all older history, don't cut it first
        )
        self._agent = create_deep_agent(
            model=model,
            **self._design(child_model, tools or {}, use_skills),
            # Skills are read from disk through this backend. virtual_mode confines it to
            # the skills folder, and every write tool is excluded, so it is read-only.
            backend=FilesystemBackend(root_dir=SKILLS_DIR, virtual_mode=True) if use_skills else None,
            response_format=InvestigationOutput,
            middleware=[summarization, AnalystFailureMiddleware()],
            # True = keep this agent's state per conversation, using the parent graph's
            # checkpointer. A separate saver here would be ignored when nested.
            # Only valid inside a parent graph, so standalone use sets remember=False.
            checkpointer=True if remember else None,
        )

    def _design(
        self, child_model: BaseChatModel, tools: dict[str, list[BaseTool]], use_skills: bool
    ) -> dict:
        """What makes this agent design: its prompt, and who holds the tools. Everything else
        (memory, verification, limits) is the same for every design."""
        return {
            "system_prompt": prompts.ORCHESTRATOR,
            "subagents": build_subagents(child_model, tools, use_skills),
        }

    async def investigate(
        self, question: str | None, rejected: list[Rejection]
    ) -> InvestigationResult:
        messages = []
        if rejected:
            messages.append(HumanMessage(verifier_feedback(rejected, retrying=question is None)))
        if question is not None:
            messages.append(HumanMessage(question))
        recorder = EvidenceRecorder()
        token = current_recorder.set(recorder)
        try:
            state = await self._agent.ainvoke(
                {"messages": messages}, config={"recursion_limit": self.max_steps}
            )
        finally:
            current_recorder.reset(token)
        output = state.get("structured_response")
        return InvestigationResult(
            reply=output.reply if output else "",
            findings=output.findings if output else [],
            evidence=recorder.records,
        )


class SingleAgentOrchestrator(DeepAgentOrchestrator):
    """One agent with every tool and skill and no subagents: the baseline the multi-agent
    design is compared against."""

    # It does the work of four agents in one run, so it gets their combined step budget
    max_steps = MAX_STEPS * 4

    def _design(
        self, child_model: BaseChatModel, tools: dict[str, list[BaseTool]], use_skills: bool
    ) -> dict:
        design = {
            "system_prompt": prompts.SINGLE_AGENT,
            "tools": [tool for server in tools.values() for tool in server],
        }
        if use_skills:
            design["skills"] = sorted(set(SKILLS_BY_AGENT.values()))
        return design
