"""Records what tools really returned, so the verifier can check claims against it."""

import json
from contextvars import ContextVar


class EvidenceRecorder:
    """One per agent run: record_id -> the text a tool returned."""

    def __init__(self) -> None:
        self.records: dict[str, str] = {}

    def record(self, text: str) -> None:
        try:
            record_id = json.loads(text).get("record_id")
        except (ValueError, AttributeError):
            return  # error messages and non-record text are not evidence
        if isinstance(record_id, str):
            self.records[record_id] = text


# The recorder of the run in progress. A ContextVar (not a global) because several
# conversations can run at once; each run sees only its own recorder. It also reaches
# tool calls made by subagents, which run inside the same async context.
current_recorder: ContextVar[EvidenceRecorder | None] = ContextVar("current_recorder", default=None)
