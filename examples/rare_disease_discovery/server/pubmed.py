"""NCBI E-utilities client for PubMed co-mention and co-authorship signals.

Uses ESearch with usehistory=n and rettype=count to get hit counts cheaply.
Results are cached on disk so repeated similarity requests don't re-query
NCBI. No API key required for low-volume use, but NCBI_API_KEY is read
from the environment if present to raise the rate limit to 10 req/sec.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Optional

import httpx

EUTILS_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
CACHE_DIR = Path(__file__).resolve().parent.parent / "cache"
CACHE_DIR.mkdir(exist_ok=True)
PUBMED_CACHE_FILE = CACHE_DIR / "pubmed_counts.json"

_cache: dict[str, int] = {}
_cache_loaded = False
_cache_lock = asyncio.Lock()


def _load_cache() -> None:
    global _cache, _cache_loaded
    if _cache_loaded:
        return
    if PUBMED_CACHE_FILE.exists():
        try:
            _cache = json.loads(PUBMED_CACHE_FILE.read_text())
        except json.JSONDecodeError:
            _cache = {}
    _cache_loaded = True


def _save_cache() -> None:
    PUBMED_CACHE_FILE.write_text(json.dumps(_cache, indent=2, sort_keys=True))


def _query_terms(disease: dict) -> str:
    """Build an OR query that covers the name and synonyms.

    PubMed treats quoted strings as exact phrases. We pick at most 3
    synonyms to keep the URL short.
    """
    candidates = [disease["name"]] + (disease.get("synonyms") or [])[:2]
    # Strip parentheticals and trailing acronyms
    cleaned = []
    for c in candidates:
        c = re.sub(r"\s*\(.*?\)", "", c).strip()
        if c and c not in cleaned:
            cleaned.append(c)
    return " OR ".join(f'"{c}"[tiab]' for c in cleaned[:3])


async def _esearch_count(client: httpx.AsyncClient, term: str) -> int:
    params = {
        "db": "pubmed",
        "term": term,
        "rettype": "count",
        "retmode": "json",
    }
    api_key = os.environ.get("NCBI_API_KEY")
    if api_key:
        params["api_key"] = api_key
    try:
        r = await client.get(f"{EUTILS_BASE}/esearch.fcgi", params=params, timeout=10.0)
        r.raise_for_status()
        data = r.json()
        return int(data.get("esearchresult", {}).get("count", 0))
    except (httpx.HTTPError, ValueError, KeyError):
        return -1


async def get_counts(d1: dict, d2: dict) -> tuple[int, int, int]:
    """Return (co_mention, d1_count, d2_count). Returns -1 on lookup failure."""
    async with _cache_lock:
        _load_cache()

    q1 = _query_terms(d1)
    q2 = _query_terms(d2)
    co_key = f"co::{d1['id']}::{d2['id']}"
    if d1["id"] > d2["id"]:
        co_key = f"co::{d2['id']}::{d1['id']}"
    k1, k2 = f"single::{d1['id']}", f"single::{d2['id']}"

    needed = [k for k in (co_key, k1, k2) if k not in _cache]
    if not needed:
        return _cache[co_key], _cache[k1], _cache[k2]

    async with httpx.AsyncClient() as client:
        tasks = {}
        if co_key not in _cache:
            tasks[co_key] = _esearch_count(client, f"({q1}) AND ({q2})")
        if k1 not in _cache:
            tasks[k1] = _esearch_count(client, q1)
        if k2 not in _cache:
            tasks[k2] = _esearch_count(client, q2)
        results = await asyncio.gather(*tasks.values())
        for key, val in zip(tasks.keys(), results):
            _cache[key] = val

    async with _cache_lock:
        _save_cache()

    return _cache[co_key], _cache[k1], _cache[k2]


async def get_top_coauthors(disease: dict, *, limit: int = 5) -> list[str]:
    """Fetch the most prolific authors writing on this disease.

    Returns a list of "Last FM" strings. Best-effort; returns [] on
    any error. Cached per disease id.
    """
    async with _cache_lock:
        _load_cache()
    cache_key = f"authors::{disease['id']}"
    if cache_key in _cache and isinstance(_cache[cache_key], list):
        return _cache[cache_key][:limit]

    term = _query_terms(disease)
    api_key = os.environ.get("NCBI_API_KEY")
    try:
        async with httpx.AsyncClient() as client:
            params = {
                "db": "pubmed",
                "term": term,
                "retmax": 50,
                "retmode": "json",
                "sort": "pub_date",
            }
            if api_key:
                params["api_key"] = api_key
            r = await client.get(f"{EUTILS_BASE}/esearch.fcgi", params=params, timeout=10.0)
            r.raise_for_status()
            ids = r.json().get("esearchresult", {}).get("idlist", [])
            if not ids:
                authors: list[str] = []
            else:
                params2 = {"db": "pubmed", "id": ",".join(ids), "retmode": "json"}
                if api_key:
                    params2["api_key"] = api_key
                r2 = await client.get(
                    f"{EUTILS_BASE}/esummary.fcgi", params=params2, timeout=10.0
                )
                r2.raise_for_status()
                result = r2.json().get("result", {})
                tally: dict[str, int] = {}
                for pid in ids:
                    entry = result.get(pid, {})
                    for a in entry.get("authors", []):
                        name = a.get("name")
                        if name:
                            tally[name] = tally.get(name, 0) + 1
                authors = sorted(tally, key=lambda n: -tally[n])
    except (httpx.HTTPError, ValueError, KeyError):
        authors = []

    _cache[cache_key] = authors
    async with _cache_lock:
        _save_cache()
    return authors[:limit]


def coauthor_overlap(authors1: list[str], authors2: list[str]) -> list[str]:
    return sorted(set(authors1) & set(authors2))
