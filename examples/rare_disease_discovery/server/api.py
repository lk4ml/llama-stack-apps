"""FastAPI routes for the rare disease discovery service."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import pubmed, reasoning
from .data import catalog
from .similarity import DEFAULT_WEIGHTS, score_pair

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="Rare Disease Discovery", version="0.1.0")


class NeighborRequest(BaseModel):
    weights: Optional[dict[str, float]] = None
    top_k: int = 8
    use_literature: bool = True
    explain: bool = True


@app.get("/api/diseases")
def list_diseases():
    return [
        {
            "id": d["id"],
            "name": d["name"],
            "synonyms": d.get("synonyms", []),
            "category": d.get("category"),
        }
        for d in catalog().all()
    ]


@app.get("/api/diseases/search")
def search_diseases(q: str = Query(..., min_length=1), limit: int = 10):
    results = catalog().search(q, limit=limit)
    return [
        {
            "id": d["id"],
            "name": d["name"],
            "synonyms": d.get("synonyms", []),
            "category": d.get("category"),
        }
        for d in results
    ]


@app.get("/api/diseases/{disease_id:path}")
def get_disease(disease_id: str):
    d = catalog().get(disease_id)
    if d is None:
        raise HTTPException(status_code=404, detail=f"Unknown disease id: {disease_id}")
    return d


@app.post("/api/diseases/{disease_id:path}/neighbors")
async def neighbors(disease_id: str, req: NeighborRequest = NeighborRequest()):
    cat = catalog()
    source = cat.get(disease_id)
    if source is None:
        raise HTTPException(status_code=404, detail=f"Unknown disease id: {disease_id}")

    weights = {**DEFAULT_WEIGHTS, **(req.weights or {})}
    candidates = [d for d in cat.all() if d["id"] != source["id"]]

    # Literature counts: gather concurrently and cap per request to keep
    # latency tolerable on first run before the cache warms.
    lit_results: dict[str, tuple[int, int, int]] = {}
    if req.use_literature:
        # First do a structural pre-rank so we only query PubMed for the
        # most promising candidates.
        pre_ranked = sorted(
            candidates,
            key=lambda d: -score_pair(source, d, weights=weights).composite,
        )
        to_query = pre_ranked[: max(req.top_k * 2, 12)]
        tasks = [pubmed.get_counts(source, d) for d in to_query]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for d, r in zip(to_query, results):
            if isinstance(r, Exception):
                lit_results[d["id"]] = (-1, -1, -1)
            else:
                lit_results[d["id"]] = r

    scored = []
    for d in candidates:
        sim = score_pair(
            source,
            d,
            weights=weights,
            literature=lit_results.get(d["id"]),
        )
        scored.append((sim, d))
    scored.sort(key=lambda x: -x[0].composite)
    top = scored[: req.top_k]

    # Co-authorship: only for the top neighbors, and only if literature was
    # requested (saves NCBI calls).
    coauthor_map: dict[str, list[str]] = {}
    source_authors: list[str] = []
    if req.use_literature:
        source_authors = await pubmed.get_top_coauthors(source)
        if source_authors:
            tasks = [pubmed.get_top_coauthors(d) for _, d in top]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for (_, d), r in zip(top, results):
                if isinstance(r, list):
                    coauthor_map[d["id"]] = pubmed.coauthor_overlap(source_authors, r)
                else:
                    coauthor_map[d["id"]] = []

    if req.explain:
        explain_tasks = [reasoning.explain_neighbor(source, d, sim) for sim, d in top]
        explanations = await asyncio.gather(*explain_tasks, return_exceptions=True)
    else:
        explanations = [None] * len(top)

    out_neighbors = []
    for (sim, d), expl in zip(top, explanations):
        out_neighbors.append(
            {
                "id": d["id"],
                "name": d["name"],
                "category": d.get("category"),
                "composite": sim.composite,
                "dimensions": {
                    k: {
                        "score": round(v.score, 4),
                        "overlap": v.overlap,
                        "detail": v.detail,
                    }
                    for k, v in sim.dimensions.items()
                },
                "shared_authors": coauthor_map.get(d["id"], []),
                "explanation": expl if not isinstance(expl, Exception) else None,
            }
        )

    return {
        "source": {
            "id": source["id"],
            "name": source["name"],
            "category": source.get("category"),
            "top_authors": source_authors[:5],
        },
        "weights": weights,
        "neighbors": out_neighbors,
    }


# Static frontend
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")
