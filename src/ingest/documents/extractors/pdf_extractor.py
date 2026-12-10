import io

from pypdf import PdfReader

from src.ingest.documents.extractors.base import TextExtractor, register_extractor
from src.ingest.documents.models import Page


@register_extractor("pdf")
class PdfExtractor(TextExtractor):
    may_be_scanned = True

    def extract(self, data: bytes) -> list[Page]:
        reader = PdfReader(io.BytesIO(data))
        # Scanned pages give empty text here; the indexer decides what that means
        return [Page(number, (page.extract_text() or "").strip()) for number, page in enumerate(reader.pages, 1)]
