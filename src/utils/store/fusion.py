"""Combining ranked results from different searches."""

from src.utils.store.models import StoreHit


def reciprocal_rank_fusion(ranked_lists: list[list[StoreHit]], k: int) -> list[tuple[StoreHit, float]]:
    """Combine ranked lists by position only: a result scores 1 / (k + rank) in each list it
    appears in (rank 1 = best), and the scores add up.

    Raw scores are ignored on purpose: BM25 and vector similarity are on different scales,
    and a result that both lists rank well beats one that only a single list loves. No weights.
    """
    scores: dict[str, float] = {}
    hits: dict[str, StoreHit] = {}
    for results in ranked_lists:
        for rank, hit in enumerate(results, start=1):
            scores[hit.id] = scores.get(hit.id, 0.0) + 1.0 / (k + rank)
            hits.setdefault(hit.id, hit)
    return sorted(((hits[i], s) for i, s in scores.items()), key=lambda pair: pair[1], reverse=True)
