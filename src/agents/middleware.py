"""Middleware for the orchestrator agent."""

import logging

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

logger = logging.getLogger(__name__)


class AnalystFailureMiddleware(AgentMiddleware):
    """A failed hand-off becomes a tool result the orchestrator can read, instead of ending
    the turn. Seen live: an analyst wrote a report so long it was cut off, its JSON could
    not be parsed, and the whole answer failed although the other analyst had succeeded.

    Only the task tool (hand-offs) is caught. Cancellation (Stop) is not an Exception, so it
    still goes through.
    """

    async def awrap_tool_call(self, request, handler):
        try:
            return await handler(request)
        except Exception as error:
            call = request.tool_call
            if call["name"] != "task":
                raise
            analyst = call.get("args", {}).get("subagent_type", "analyst")
            logger.exception("The %s failed", analyst)
            return ToolMessage(
                content=(
                    f"The {analyst} failed and returned nothing ({type(error).__name__}). "
                    "Answer with what you have, delegate again with a narrower task, or say "
                    "in the reply what could not be found."
                ),
                tool_call_id=call["id"],
                name="task",
                status="error",
            )
