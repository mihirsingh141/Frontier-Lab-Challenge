"""Splitting long text into pieces small enough to search precisely. Shared by every ingestion."""


def chunk_text(text: str, limit: int) -> list[str]:
    """Split on paragraph boundaries into pieces of about `limit` characters."""
    chunks, current = [], ""
    for paragraph in text.split("\n"):
        if current and len(current) + len(paragraph) + 1 > limit:
            chunks.append(current)
            current = ""
        # A single huge paragraph is cut, so no chunk is unbounded
        while len(paragraph) > limit * 2:
            chunks.append(paragraph[:limit])
            paragraph = paragraph[limit:]
        current = f"{current}\n{paragraph}" if current else paragraph
    if current:
        chunks.append(current)
    return chunks
