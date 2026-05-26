"""Seed disease catalog loader with search-by-name/synonym/id."""

from __future__ import annotations

import json
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "diseases.json"


class DiseaseCatalog:
    def __init__(self, path: Path = DATA_FILE):
        self._diseases: list[dict] = json.loads(path.read_text())
        self._by_id: dict[str, dict] = {d["id"]: d for d in self._diseases}

    def all(self) -> list[dict]:
        return list(self._diseases)

    def get(self, disease_id: str) -> dict | None:
        return self._by_id.get(disease_id)

    def search(self, query: str, limit: int = 10) -> list[dict]:
        q = query.strip().lower()
        if not q:
            return []
        scored: list[tuple[int, dict]] = []
        for d in self._diseases:
            name = d["name"].lower()
            synonyms = [s.lower() for s in d.get("synonyms", [])]
            score = 0
            if q == name or q in synonyms:
                score = 100
            elif name.startswith(q) or any(s.startswith(q) for s in synonyms):
                score = 80
            elif q in name or any(q in s for s in synonyms):
                score = 50
            elif q == d["id"].lower():
                score = 100
            if score:
                scored.append((score, d))
        scored.sort(key=lambda x: -x[0])
        return [d for _, d in scored[:limit]]


_catalog: DiseaseCatalog | None = None


def catalog() -> DiseaseCatalog:
    global _catalog
    if _catalog is None:
        _catalog = DiseaseCatalog()
    return _catalog
