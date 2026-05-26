"""Composite similarity scoring across multiple biomedical dimensions.

Each dimension returns a score in [0, 1]. The composite is a weighted
sum; weights default to ones tuned for rare disease cousin discovery
but are overridable per request so a clinician can re-weight on the fly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

DEFAULT_WEIGHTS: dict[str, float] = {
    "genetic": 0.25,
    "phenotype": 0.30,
    "pathway": 0.20,
    "mesh": 0.10,
    "literature": 0.15,
}


@dataclass
class DimensionScore:
    score: float
    overlap: list[str] = field(default_factory=list)
    detail: str = ""


@dataclass
class SimilarityResult:
    target_id: str
    composite: float
    dimensions: dict[str, DimensionScore]


def _jaccard(a: Iterable[str], b: Iterable[str]) -> tuple[float, list[str]]:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 0.0, []
    inter = sa & sb
    union = sa | sb
    return len(inter) / len(union), sorted(inter)


def genetic_score(d1: dict, d2: dict) -> DimensionScore:
    if not d1.get("genes") and not d2.get("genes"):
        # Both non-genetic: shared etiology gets a small positive signal,
        # but we don't want to penalize as much as treating it like a miss.
        if d1.get("etiology") == d2.get("etiology") and d1.get("etiology") != "genetic":
            return DimensionScore(0.3, [], f"shared etiology: {d1.get('etiology')}")
        return DimensionScore(0.0, [], "no genetic data on either disease")
    score, overlap = _jaccard(d1.get("genes", []), d2.get("genes", []))
    detail = f"{len(overlap)} shared gene(s)" if overlap else "no shared causative genes"
    return DimensionScore(score, overlap, detail)


def phenotype_score(d1: dict, d2: dict) -> DimensionScore:
    hpo_score, hpo_overlap = _jaccard(d1.get("hpo_terms", []), d2.get("hpo_terms", []))
    label_score, label_overlap = _jaccard(d1.get("phenotypes", []), d2.get("phenotypes", []))
    combined = 0.6 * hpo_score + 0.4 * label_score
    overlap = hpo_overlap + label_overlap
    detail = f"{len(hpo_overlap)} shared HPO terms, {len(label_overlap)} shared clinical features"
    return DimensionScore(combined, overlap, detail)


def pathway_score(d1: dict, d2: dict) -> DimensionScore:
    score, overlap = _jaccard(d1.get("pathways", []), d2.get("pathways", []))
    detail = (
        f"shared pathway(s): {', '.join(overlap)}" if overlap else "no shared pathways"
    )
    return DimensionScore(score, overlap, detail)


def mesh_score(d1: dict, d2: dict) -> DimensionScore:
    """MeSH tree proximity: deepest shared prefix across any tree-number pair."""
    trees1 = d1.get("mesh_tree", [])
    trees2 = d2.get("mesh_tree", [])
    if not trees1 or not trees2:
        return DimensionScore(0.0, [], "no MeSH tree numbers")
    best_depth = 0
    best_prefix = ""
    for t1 in trees1:
        for t2 in trees2:
            parts1 = t1.split(".")
            parts2 = t2.split(".")
            depth = 0
            for p1, p2 in zip(parts1, parts2):
                if p1 == p2:
                    depth += 1
                else:
                    break
            if depth > best_depth:
                best_depth = depth
                best_prefix = ".".join(parts1[:depth])
    # Normalize by typical max depth of 6
    score = min(best_depth / 4.0, 1.0)
    detail = (
        f"share MeSH branch {best_prefix} (depth {best_depth})"
        if best_depth
        else "diverge at MeSH root"
    )
    return DimensionScore(score, [best_prefix] if best_prefix else [], detail)


def literature_score(comention: int, d1_count: int, d2_count: int) -> DimensionScore:
    """Normalized pointwise mutual information style score.

    Bounded to [0, 1] via a log-scaled saturation that gives high score
    when the two diseases are co-mentioned often relative to their
    individual frequencies. Robust to the case where PubMed lookup
    failed (counts come in as -1).
    """
    if comention < 0 or d1_count <= 0 or d2_count <= 0:
        return DimensionScore(0.0, [], "literature lookup unavailable")
    if comention == 0:
        return DimensionScore(0.0, [], "no co-mentions in PubMed")
    import math

    # Dice-style coefficient with log dampening
    dice = (2 * comention) / (d1_count + d2_count)
    saturated = math.log1p(comention) / math.log1p(comention + 50)
    score = min(0.5 * dice + 0.5 * saturated, 1.0)
    detail = f"{comention} PubMed co-mentions (d1={d1_count}, d2={d2_count})"
    return DimensionScore(score, [], detail)


def score_pair(
    d1: dict,
    d2: dict,
    *,
    weights: dict[str, float] | None = None,
    literature: tuple[int, int, int] | None = None,
) -> SimilarityResult:
    weights = {**DEFAULT_WEIGHTS, **(weights or {})}
    dims = {
        "genetic": genetic_score(d1, d2),
        "phenotype": phenotype_score(d1, d2),
        "pathway": pathway_score(d1, d2),
        "mesh": mesh_score(d1, d2),
    }
    if literature is not None:
        co, c1, c2 = literature
        dims["literature"] = literature_score(co, c1, c2)
    else:
        dims["literature"] = DimensionScore(0.0, [], "literature not queried")

    total_weight = sum(weights.get(k, 0) for k in dims)
    composite = (
        sum(dims[k].score * weights.get(k, 0) for k in dims) / total_weight
        if total_weight
        else 0.0
    )
    return SimilarityResult(
        target_id=d2["id"], composite=round(composite, 4), dimensions=dims
    )
