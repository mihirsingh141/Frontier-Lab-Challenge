from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass

from src.config import AppConfig, Settings
from src.errors import ConfigError

# Every classifier answers with one of these. The descriptions are also sent to the model.
DOC_TYPES: dict[str, str] = {
    "solicitation": "The main solicitation or bid form: what is bought, how offers are evaluated, terms and deadlines.",
    "specification": "Technical specifications, statement of work or scope: what the contractor must build or do.",
    "amendment": "An amendment or modification to the solicitation that changes scope, dates or terms.",
    "qa": "Questions from bidders and the government's answers, including RFI responses.",
    "drawing": "Construction drawings, plans, layouts or sheets.",
    "wage_rates": "Wage determinations: required minimum pay rates for the work's location.",
    "form": "Forms, certifications, site-visit sheets, safety or administrative requirements.",
    "other": "Anything that fits none of the types above.",
}


@dataclass(frozen=True)
class FileSample:
    """What a classifier looks at: the name and the start of the content."""

    name: str
    text: str = ""  # the first pages' text; empty when none could be extracted
    image_png: bytes | None = None  # the first page as a picture, for PDFs without text


@dataclass(frozen=True)
class Classification:
    doc_type: str  # one of DOC_TYPES
    method: str  # which classifier decided, kept so labels can be audited
    confidence: float | None = None  # only the model gives one


class DocumentClassifier(ABC):
    """Labels a file with one of DOC_TYPES. Chosen by documents.classifier in config.yaml."""

    def __init__(self, settings: Settings, config: AppConfig) -> None:
        self.settings = settings
        self.options = config.documents

    @abstractmethod
    def classify(self, sample: FileSample) -> Classification: ...


_REGISTRY: dict[str, type[DocumentClassifier]] = {}


def register_classifier(name: str) -> Callable[[type[DocumentClassifier]], type[DocumentClassifier]]:
    def decorator(cls: type[DocumentClassifier]) -> type[DocumentClassifier]:
        if name in _REGISTRY:
            raise ValueError(f"Document classifier '{name}' is registered twice.")
        _REGISTRY[name] = cls
        return cls

    return decorator


def registered_classifiers() -> list[str]:
    return sorted(_REGISTRY)


def create_classifier(settings: Settings, config: AppConfig) -> DocumentClassifier:
    name = config.documents.classifier
    if name not in _REGISTRY:
        raise ConfigError(f"Unknown documents.classifier '{name}'. Choose from: {', '.join(registered_classifiers())}.")
    return _REGISTRY[name](settings, config)
