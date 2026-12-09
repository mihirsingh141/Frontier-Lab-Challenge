"""What the stores exchange. Generic on purpose: nothing here knows about regulations."""

from dataclasses import dataclass, field


@dataclass
class Document:
    id: str
    title: str  # searched with extra weight
    text: str
    # Exact-match fields used for filtering, e.g. {"rulebook": "FAR"}
    metadata: dict[str, str | int] = field(default_factory=dict)


@dataclass
class VectorDocument(Document):
    vector: list[float] = field(default_factory=list)


@dataclass
class StoreHit:
    id: str
    score: float  # only comparable within one store's results
    title: str
    text: str
    metadata: dict[str, str | int]
