"""The single entry point the API calls. Also where the real objects are wired together."""

import logging

from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from src.agents.graph import build_review_graph, new_turn
from src.agents.orchestrator import DeepAgentOrchestrator
from src.agents.verifier import CitationVerifier, CompositeVerifier, FigureVerifier
from src.config import load_app_config, settings
from src.models import ReviewResult
from src.utils.checkpointer.conversation_store import ConversationStore
from src.utils.llm_provider import create_chat_model
from src.utils.tracing import BaseTracer
from src.utils.tracing.none_tracer import NoTracer

logger = logging.getLogger(__name__)


class ReviewService:
    def __init__(
        self,
        graph: CompiledStateGraph,
        conversations: ConversationStore | None = None,
        tracer: BaseTracer | None = None,
    ) -> None:
        self._graph, self._conversations = graph, conversations
        self._tracer = tracer or NoTracer(settings, load_app_config())

    async def review(self, question: str, conversation_id: str) -> ReviewResult:
        # thread_id tells the checkpointer which conversation's state to load and save
        config = {"configurable": {"thread_id": conversation_id}}
        with self._tracer.conversation(conversation_id):  # the trace is filed under this conversation
            state = await self._graph.ainvoke(new_turn(question), config)
        result = ReviewResult(
            answer=state["answer"], findings=state["verified"], rejected=state["rejected"],
            sources=state["sources"],
        )
        if self._conversations is not None:
            try:
                await self._conversations.add_turn(conversation_id, question, result)
            except Exception:
                # The agent already remembers this turn; losing it from the list is not worth
                # failing an answer that took minutes
                logger.exception("Could not save the turn to the conversation list")
        return result


def build_review_service(
    checkpointer: BaseCheckpointSaver,
    tools: list[BaseTool] | None = None,
    conversations: ConversationStore | None = None,
    tracer: BaseTracer | None = None,
) -> ReviewService:
    config = load_app_config()
    model = create_chat_model(config.orchestrator_provider, config.orchestrator_model, settings)
    child = create_chat_model(config.child_agent_provider, config.child_agent_model, settings)
    orchestrator = DeepAgentOrchestrator(
        model, child, config.summarize_at_tokens, config.keep_messages,
        tools=tools, use_skills=True,
    )
    verifier = CompositeVerifier([CitationVerifier(), FigureVerifier()])
    graph = build_review_graph(orchestrator, verifier, checkpointer)
    return ReviewService(graph, conversations, tracer)
