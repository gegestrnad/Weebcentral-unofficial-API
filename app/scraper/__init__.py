"""Scraper package — independent of the FastAPI layer.

The boundary contract is:

    Fetcher (async)  →  Parser (pure)  →  NormalizedModel (pydantic)

The FastAPI service layer wires these together with caching + dedup.
"""
