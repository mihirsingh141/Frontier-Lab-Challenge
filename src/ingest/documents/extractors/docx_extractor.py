import io

from docx import Document

from src.ingest.documents.extractors.base import TextExtractor, register_extractor
from src.ingest.documents.models import Page


@register_extractor("docx")
class DocxExtractor(TextExtractor):
    def extract(self, data: bytes) -> list[Page]:
        document = Document(io.BytesIO(data))
        lines = [p.text for p in document.paragraphs]
        for table in document.tables:  # forms and schedules are often tables
            lines += [" | ".join(cell.text.strip() for cell in row.cells) for row in table.rows]
        # Word stores no page numbers, so the whole file is one page; chunk numbers locate text
        return [Page(1, "\n".join(line for line in lines if line.strip()))]
