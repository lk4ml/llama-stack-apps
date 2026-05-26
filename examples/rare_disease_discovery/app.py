"""Entry point for the rare disease discovery web app.

Run:
    cd examples/rare_disease_discovery
    pip install -r requirements.txt
    uvicorn app:app --reload --port 8000

Optional environment variables:
    ANTHROPIC_API_KEY  -> use Claude for neighbor explanations
    OPENAI_API_KEY     -> use OpenAI as alternative
    LLM_PROVIDER       -> force "anthropic" or "openai" if both set
    NCBI_API_KEY       -> raise PubMed E-utilities rate limit
"""

from server.api import app

__all__ = ["app"]
