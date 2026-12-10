from src.utils.chunker.base import BaseChunker, register_chunker


@register_chunker("paragraph")
class ParagraphChunker(BaseChunker):
    """Packs whole paragraphs into pieces of about chunk_chars characters, so a clause or
    sentence group is not cut in the middle. A single huge paragraph is cut so nothing is unbounded."""

    def split(self, text: str) -> list[str]:
        limit = self.options.chunk_chars
        chunks, current = [], ""
        for paragraph in text.split("\n"):
            if current and len(current) + len(paragraph) + 1 > limit:
                chunks.append(current)
                current = ""
            while len(paragraph) > limit * 2:
                chunks.append(paragraph[:limit])
                paragraph = paragraph[limit:]
            current = f"{current}\n{paragraph}" if current else paragraph
        if current:
            chunks.append(current)
        return chunks
