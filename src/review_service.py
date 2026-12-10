"""The single entry point the API calls. Also where the real objects are wired together."""

import asyncio
import logging
from collections.abc import Callable

from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from src.agents.graph import build_review_graph, new_turn
from src.agents.orchestrator import DeepAgentOrchestrator
from src.agents.progress import ProgressStep, ProgressTracker
from src.agents.turn_log import TurnLog
from src.agents.verifier import CitationVerifier, EvidenceVerifier, Verification, Verifier
from src.config import load_app_config, settings
from src.models import ReviewResult
from src.utils.checkpointer.conversation_store import ConversationStore
from src.utils.llm_provider import create_chat_model
from src.utils.tracing import BaseTracer
from src.utils.tracing.none_tracer import NoTracer

logger = logging.getLogger(__name__)
STOPPED = "Stopped before the answer was finished."


class ReviewService:
    def __init__(
        self,
        graph: CompiledStateGraph,
        conversations: ConversationStore | None = None,
        tracer: BaseTracer | None = None,
        verification: Verification = "simple",
    ) -> None:
        self._graph, self._conversations = graph, conversations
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
        tracker, turn_log, state = ProgressTracker(self._deep), TurnLog(conversation_id, question), None
        try:
            with self._tracer.conversation(conversation_id):  # the trace is filed under this conversation
                # Same run as ainvoke, but every step (including inside the sub-agents) is also
                # reported as an event, which is how the UI shows progress and the terminal logs
                async for event in self._graph.astream_events(new_turn(question), config, version="v2"):
                    if not event.get("parent_ids") and event["event"] == "on_chain_end":
                        state = event["data"]["output"]  # the outermost run ending: the final state
                        continue
                    step = tracker.step(event)
                    turn_log.event(event, step)
                    if on_step is not None and step is not None:
                        on_step(step)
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

    async def _record_stopped(self, question: str, conversation_id: str, config: dict) -> None:
        try:
            # Ends the half-finished turn (as if the report step ran) and remembers the
            # question, so the agent is told about it at the start of the next turn
            await self._graph.aupdate_state(config, {"stopped": question}, as_node="report")
        except Exception:
            logger.exception("Could not record the stopped turn in the checkpointer")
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
    tools: list[BaseTool] | None = None,
    conversations: ConversationStore | None = None,
    tracer: BaseTracer | None = None,
    choice: str | None = None,
    verification: Verification = "simple",
) -> ReviewService:
    """choice: "provider/model" from config.models; the default if None. The same model runs
    the orchestrator, the analysts and the deep verifier (a separate client each, so their
    settings can differ). verification: "simple" (citations) or "deep" (citations, then a
    model checks each finding against its cited records)."""
    config = load_app_config()
    provider, model_name = (choice or config.models.default).split("/", 1)
    model = create_chat_model(provider, model_name, settings)
    child = create_chat_model(provider, model_name, settings)
    orchestrator = DeepAgentOrchestrator(
        model, child, config.summarize_at_tokens, config.keep_messages,
        tools=tools, use_skills=True,
    )
    verifier: Verifier = (
        EvidenceVerifier(create_chat_model(provider, model_name, settings))
        if verification == "deep" else CitationVerifier()
    )
    graph = build_review_graph(orchestrator, verifier, checkpointer)
    return ReviewService(graph, conversations, tracer, verification)
