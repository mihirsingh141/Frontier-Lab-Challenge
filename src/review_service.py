"""The single entry point the API calls. Also where the real objects are wired together."""

from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph

from src.agents.graph import build_review_graph, new_turn
from src.agents.orchestrator import DeepAgentOrchestrator
from src.agents.verifier import CitationVerifier, CompositeVerifier, FigureVerifier
from src.config import load_app_config, settings
from src.models import ReviewResult
from src.utils.llm_provider import create_chat_model


class ReviewService:
    def __init__(self, graph: CompiledStateGraph) -> None:
        self._graph = graph

    async def review(self, question: str, conversation_id: str) -> ReviewResult:
        # thread_id tells the checkpointer which conversation's state to load and save
        config = {"configurable": {"thread_id": conversation_id}}
        state = await self._graph.ainvoke(new_turn(question), config)
        return ReviewResult(
            answer=state["answer"], findings=state["verified"], rejected=state["rejected"]
        )


def build_review_service(
    checkpointer: BaseCheckpointSaver, tools: list[BaseTool] | None = None
) -> ReviewService:
    config = load_app_config()
    model = create_chat_model(config.orchestrator_provider, config.orchestrator_model, settings)
    child = create_chat_model(config.child_agent_provider, config.child_agent_model, settings)
    orchestrator = DeepAgentOrchestrator(
        model, child, config.summarize_at_tokens, config.keep_messages,
        spending_tools=tools, use_skills=True,
    )
    verifier = CompositeVerifier([CitationVerifier(), FigureVerifier()])
    graph = build_review_graph(orchestrator, verifier, checkpointer)
    return ReviewService(graph)
