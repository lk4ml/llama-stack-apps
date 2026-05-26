"""LLM-generated reasoning for why one disease is a neighbor of another.

Supports Anthropic (claude-sonnet-4-6 by default) or OpenAI as the
provider. Selection is automatic based on which API key is set in the
environment; users can force a provider via LLM_PROVIDER=anthropic|openai.
If no key is set, falls back to deterministic templated reasoning so the
app stays functional without credentials.
"""

from __future__ import annotations

import json
import os
from typing import Optional

import httpx

ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

SYSTEM_PROMPT = """You are a rare disease similarity analyst helping a clinician
understand why two conditions are nearest neighbors. You are given structured
evidence: shared genes, overlapping phenotypes, shared molecular pathways,
shared MeSH branches, and PubMed literature co-mention counts.

Write a single paragraph (3-5 sentences) that explains the proximity in
clinician-friendly language. Lead with the strongest dimension. Be concrete:
name the shared gene, the shared pathway, or the shared phenotype rather than
saying "they share features". If a dimension contributes nothing, do not
mention it. Do not invent shared features that are not in the evidence."""


def _select_provider() -> Optional[str]:
    forced = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if forced in ("anthropic", "openai"):
        return forced
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    if os.environ.get("OPENAI_API_KEY"):
        return "openai"
    return None


def _build_evidence(d1: dict, d2: dict, sim) -> str:
    lines = [
        f"Query disease: {d1['name']} ({d1['id']})",
        f"  category: {d1.get('category')}, etiology: {d1.get('etiology')}, inheritance: {d1.get('inheritance')}",
        f"  genes: {d1.get('genes') or 'none cataloged'}",
        f"  pathways: {d1.get('pathways') or []}",
        f"Candidate neighbor: {d2['name']} ({d2['id']})",
        f"  category: {d2.get('category')}, etiology: {d2.get('etiology')}, inheritance: {d2.get('inheritance')}",
        f"  genes: {d2.get('genes') or 'none cataloged'}",
        f"  pathways: {d2.get('pathways') or []}",
        "",
        f"Composite similarity: {sim.composite}",
        "Per-dimension evidence:",
    ]
    for name, dim in sim.dimensions.items():
        lines.append(
            f"  - {name}: score={dim.score:.2f}; {dim.detail}"
            + (f"; overlap={dim.overlap}" if dim.overlap else "")
        )
    return "\n".join(lines)


def _fallback_reasoning(d1: dict, d2: dict, sim) -> str:
    ranked = sorted(
        sim.dimensions.items(), key=lambda kv: kv[1].score, reverse=True
    )
    parts = []
    for name, dim in ranked:
        if dim.score < 0.05:
            continue
        if name == "genetic" and dim.overlap:
            parts.append(f"Both involve {', '.join(dim.overlap)}.")
        elif name == "phenotype" and dim.overlap:
            readable = [o for o in dim.overlap if not o.startswith("HP:")]
            picks = readable[:3] if readable else dim.overlap[:3]
            parts.append(f"They share clinical features such as {', '.join(picks)}.")
        elif name == "pathway" and dim.overlap:
            parts.append(
                f"Common pathways: {', '.join(dim.overlap).replace('_', ' ')}."
            )
        elif name == "mesh" and dim.detail:
            parts.append(dim.detail.capitalize() + ".")
        elif name == "literature" and dim.score > 0.1:
            parts.append(dim.detail.capitalize() + ".")
    if not parts:
        return f"{d2['name']} appears in the candidate set with weak signal across all dimensions."
    return " ".join(parts)


async def _call_anthropic(evidence: str) -> str:
    api_key = os.environ["ANTHROPIC_API_KEY"]
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": ANTHROPIC_MODEL,
                "max_tokens": 400,
                "system": SYSTEM_PROMPT,
                "messages": [{"role": "user", "content": evidence}],
            },
        )
        r.raise_for_status()
        data = r.json()
        return data["content"][0]["text"].strip()


async def _call_openai(evidence: str) -> str:
    api_key = os.environ["OPENAI_API_KEY"]
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": OPENAI_MODEL,
                "max_tokens": 400,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": evidence},
                ],
            },
        )
        r.raise_for_status()
        data = r.json()
        return data["choices"][0]["message"]["content"].strip()


async def explain_neighbor(d1: dict, d2: dict, sim) -> dict:
    evidence = _build_evidence(d1, d2, sim)
    provider = _select_provider()
    if provider is None:
        return {
            "provider": "fallback",
            "model": "templated",
            "text": _fallback_reasoning(d1, d2, sim),
        }
    try:
        if provider == "anthropic":
            text = await _call_anthropic(evidence)
            return {"provider": "anthropic", "model": ANTHROPIC_MODEL, "text": text}
        else:
            text = await _call_openai(evidence)
            return {"provider": "openai", "model": OPENAI_MODEL, "text": text}
    except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError) as e:
        return {
            "provider": "fallback",
            "model": "templated",
            "text": _fallback_reasoning(d1, d2, sim),
            "warning": f"LLM call failed: {type(e).__name__}",
        }
