from collections.abc import Sequence
from dataclasses import dataclass


@dataclass
class SourceFile:
    """One file in a solicitation's bid package, before it is read."""

    solicitation_number: str
    name: str | None  # SAM.gov only tells us the name when the file is downloaded
    notice_id: str = ""
    posted_date: str = ""  # of the notice the file belongs to
    uri: str = ""  # where the source finds it again: a path, or a download link


@dataclass
class FetchedFile:
    name: str
    data: bytes


@dataclass
class Page:
    number: int  # 1-based; Word files have no pages, so they are one page
    text: str


@dataclass
class DocumentChunk:
    solicitation_number: str
    notice_id: str
    posted_date: str
    file_name: str
    doc_type: str  # specification, amendment, drawing...
    classified_by: str  # rules or decisions, so labels can be audited
    page: int
    chunk: int
    text: str
    text_extracted: bool  # False for scans and drawings: only a placeholder is indexed
    embedding: Sequence[float]

    @property
    def record_id(self) -> str:
        """What the agent cites. Stable: the same file and position always give the same id."""
        return f"doc:{self.solicitation_number}:{self.file_name}:p{self.page}:c{self.chunk}"
