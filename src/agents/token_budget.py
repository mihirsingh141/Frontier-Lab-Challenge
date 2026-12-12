"""Counts the tokens one turn uses and stops it before it spends more than its limit.

Usage is only known after a model call ends, so the check runs before each call starts:
the turn can overshoot by the call already in flight, never by a whole extra loop.
"""


class TurnLimitReached(Exception):
    """The turn used its token limit; the next model call was not made."""


class TokenMeter:
    def __init__(self, turn_limit: int) -> None:
        self._limit = turn_limit
        self.used = 0

    def observe(self, event: dict) -> None:
        """Feed it every event of the turn, in order."""
        if event["event"] == "on_chat_model_end":
            usage = getattr(event.get("data", {}).get("output"), "usage_metadata", None) or {}
            self.used += usage.get("total_tokens", 0)
        elif event["event"] == "on_chat_model_start" and self.used >= self._limit:
            raise TurnLimitReached(f"{self.used:,} tokens used, limit {self._limit:,}")
