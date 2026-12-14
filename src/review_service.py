"""The single entry point the API calls. Also where the real objects are wired together."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import aclosing

from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from src.agents.graph import build_report, build_review_graph, new_turn
from src.agents.orchestrator import DeepAgentOrchestrator, SingleAgentOrchestrator
from src.agents.progress import ProgressStep, ProgressTracker
from src.agents.sources import number_sources
from src.agents.token_budget import TokenMeter, TurnLimitReached
from src.agents.turn_log import TurnLog
from src.agents.verifier import CitationVerifier, EvidenceVerifier, Verification, Verifier
from src.config import TokenBudgetConfig, load_app_config, settings
from src.models import AgentMode, ReviewResult
from src.utils.checkpointer.conversation_store import ConversationStore
from src.utils.llm_provider import create_chat_model
from src.utils.tracing import BaseTracer
from src.utils.tracing.none_tracer import NoTracer

logger = logging.getLogger(__name__)
STOPPED = "Stopped before the answer was finished."
TURN_LIMIT_NOTICE = (
    "This answer was stopped at the token limit for one answer ({limit:,} tokens). {shown} "
    "Try a narrower question."
)


class ReviewService:
    def __init__(
        self,
        graph: CompiledStateGraph,
        conversations: ConversationStore | None = None,
        tracer: BaseTracer | None = None,
        verification: Verification = "simple",
        budget: TokenBudgetConfig | None = None,
    ) -> None:
        self._graph, self._conversations = graph, conversations
        self._budget = budget or TokenBudgetConfig()
        self._deep = verification == "deep"
        self._tracer = tracer or NoTracer(settings, load_app_config())

    async def review(
        self,
        question: str,
        conversation_id: str,
        on_step: Callable[[ProgressStep], None] | None = None,
    ) -> ReviewResult:
        # thread_id tells the checkpointer which conversation's state to load and save
        config = {"configurable": {"thread_id": conversation_id}}
        meter = TokenMeter(self._budget.turn_limit)
        tracker, turn_log, state = ProgressTracker(self._deep), TurnLog(conversation_id, question, meter), None
        try:
            with self._tracer.conversation(conversation_id):  # the trace is filed under this conversation
                # Same run as ainvoke, but every step (including inside the sub-agents) is also
                # reported as an event, which is how the UI shows progress and the terminal logs.
                # aclosing: leaving the loop early (token limit) also ends the run behind it.
                async with aclosing(self._graph.astream_events(new_turn(question), config, version="v2")) as events:
                    async for event in events:
                        if not event.get("parent_ids") and event["event"] == "on_chain_end":
                            state = event["data"]["output"]  # the outermost run ending: the final state
                            continue
                        meter.observe(event)  # may stop the turn before its next model call
                        step = tracker.step(event)
                        turn_log.event(event, step)
                        if on_step is not None and step is not None:
                            on_step(step)
        except TurnLimitReached as error:
            turn_log.limit_reached(error)
            return await self._stop_at_limit(question, conversation_id, config)
        except asyncio.CancelledError:
            # The user pressed Stop. The agent's own steps up to here are already in the
            # checkpointer; close the turn and record it, then let the cancellation finish.
            turn_log.stopped()
            await self._record_stopped(question, conversation_id, config)
            raise
        except Exception as error:
            turn_log.failed(error)
            raise
        if state is None:
            raise RuntimeError("The review graph ended without a final state")
        turn_log.finished(state)
        result = ReviewResult(
            answer=state["answer"], findings=state["verified"], rejected=state["rejected"],
            sources=state["sources"],
        )
        await self._save_turn(conversation_id, question, result)
        return result

    async def _mark_stopped(self, config: dict, question: str) -> None:
        """Ends a half-finished turn (as if the report step ran) and remembers the question,
        so the agent is told about it at the start of the next turn."""
        try:
            await self._graph.aupdate_state(config, {"stopped": question}, as_node="report")
        except Exception:
            logger.exception("Could not record the stopped turn in the checkpointer")

    async def _stop_at_limit(self, question: str, conversation_id: str, config: dict) -> ReviewResult:
        """The turn used its token limit: show what already passed verification, say why it ends."""
        values = (await self._graph.aget_state(config)).values or {}
        verified = values.get("verified", [])  # reset at the start of each turn, so this turn's own
        sources = number_sources(verified, values.get("evidence", {}))
        shown = (
            "Only the findings that passed verification are shown."
            if verified else "Nothing had been verified yet, so nothing is shown."
        )
        notice = TURN_LIMIT_NOTICE.format(limit=self._budget.turn_limit, shown=shown)
        answer = f"{notice}\n\n{build_report('', verified, sources)}" if verified else notice
        result = ReviewResult(
            answer=answer, findings=verified, rejected=[], sources=sources, limit_reached="turn_limit",
        )
        await self._mark_stopped(config, question)
        await self._save_turn(conversation_id, question, result)
        return result

    async def _record_stopped(self, question: str, conversation_id: str, config: dict) -> None:
        await self._mark_stopped(config, question)
        await self._save_turn(conversation_id, question, ReviewResult(answer=STOPPED, findings=[], rejected=[]))

    async def _save_turn(self, conversation_id: str, question: str, result: ReviewResult) -> None:
        if self._conversations is not None:
            try:
                await self._conversations.add_turn(conversation_id, question, result)
            except Exception:
                # The agent already remembers this turn; losing it from the list is not worth
                # failing an answer that took minutes
                logger.exception("Could not save the turn to the conversation list")


def build_review_service(
    checkpointer: BaseCheckpointSaver,
    tools: dict[str, list[BaseTool]] | None = None,  # MCP tools by server name
    conversations: ConversationStore | None = None,
    tracer: BaseTracer | None = None,
    choice: str | None = None,
    verification: Verification = "simple",
    agent_mode: AgentMode = "multi",
) -> ReviewService:
    """choice: "provider/model" from config.models; the default if None. The same model runs
    the orchestrator, the analysts and the deep verifier (a separate client each, so their
    settings can differ). verification: "simple" (citations) or "deep" (citations, then a
    model checks each finding against its cited records)."""
    config = load_app_config()
    provider, model_name = (choice or config.models.default).split("/", 1)
    model = create_chat_model(provider, model_name, settings)
    child = create_chat_model(provider, model_name, settings)
    design = SingleAgentOrchestrator if agent_mode == "single" else DeepAgentOrchestrator
    orchestrator = design(
        model, child, config.summarize_at_tokens, config.keep_messages,
        tools=tools, use_skills=True,
    )
    verifier: Verifier = (
        EvidenceVerifier(create_chat_model(provider, model_name, settings))
        if verification == "deep" else CitationVerifier()
    )
    graph = build_review_graph(orchestrator, verifier, checkpointer)
    return ReviewService(graph, conversations, tracer, verification, config.token_budget)
