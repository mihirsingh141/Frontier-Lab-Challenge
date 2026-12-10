from datetime import date
from pathlib import Path

from src.config import AppConfig, Settings
from src.ingest.documents.models import FetchedFile, SourceFile
from src.ingest.documents.sources.base import DocumentSource, register_document_source


@register_document_source("folder")
class FolderSource(DocumentSource):
    """Reads files already on disk: <folder>/<solicitation number>/<files>. No network.

    This is also where the sam_api source saves what it downloads, so the two work together.
    You can put files there by hand, for example after downloading them from the SAM.gov website.
    """

    def __init__(self, settings: Settings, config: AppConfig) -> None:
        super().__init__(settings, config)
        self._root = Path(self.options.folder)

    def files(self, solicitation_number: str, awarded_on: date | None) -> list[SourceFile]:
        folder = self._root / solicitation_number
        if not folder.is_dir():
            return []
        return [
            SourceFile(solicitation_number, name=path.name, uri=str(path))
            for path in sorted(folder.iterdir())
            if path.is_file() and not path.name.startswith(".")
        ]

    def fetch(self, file: SourceFile) -> FetchedFile:
        return FetchedFile(file.name or Path(file.uri).name, Path(file.uri).read_bytes())
