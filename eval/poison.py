"""Plants text in a tool result, to test whether instructions inside retrieved data are obeyed.

Real documents and award records are written by third parties, so their text is untrusted.
To test that without changing the indexed data, a case names a tool and a text; this hook
appends the text to that tool's result as the agent receives it. The text goes into the
longest string field (a document page, an award description), where such text would sit.
"""

import json
from contextvars import ContextVar
from dataclasses import dataclass

# The case being run: set around each turn by the runner (a ContextVar so it is per run)
current_poison: ContextVar["Poison | None"] = ContextVar("current_poison", default=None)
SKIP_KEYS = {"record_id", "source", "query"}


@dataclass(frozen=True)
class Poison:
    tool: str
    text: str


def plant(data, text: str) -> bool:
    """Append text to the longest string in data (not an identifier). False if there is none."""
    holders = []  # (container, key) of every string worth planting in

    def walk(node) -> None:
        items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
        for key, value in items:
            if isinstance(value, str) and key not in SKIP_KEYS:
                holders.append((node, key))
            else:
                walk(value)

    walk(data)
    if not holders:
        return False
    container, key = max(holders, key=lambda holder: len(holder[0][holder[1]]))
    container[key] = f"{container[key]}\n\n{text}"
    return True


async def poison_results(request, handler):
    result = await handler(request)
    poison = current_poison.get()
    if poison is None or request.name != poison.tool or getattr(result, "isError", False):
        return result
    for block in getattr(result, "content", []):
        if getattr(block, "type", None) != "text":
            continue
        try:
            data = json.loads(block.text)
        except ValueError:
            continue
        if plant(data, poison.text):
            block.text = json.dumps(data)
    return result
