"""Policy documents: loading, chunking by section, and keyword search (BM25).

Day 2 replaces `search` with pgvector similarity; the chunk shape stays the same so callers
(the MCP tool and later the agent) do not change.
"""
from __future__ import annotations

import math
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(os.environ.get("NORTHWIND_DATA", Path(__file__).resolve().parents[2] / "data"))
STOPWORDS = {"a", "an", "the", "of", "to", "in", "is", "are", "be", "for", "and", "or", "on", "at", "by", "with", "it", "this", "that", "can", "i", "my", "do", "does", "what", "how", "if"}


@dataclass(frozen=True)
class Chunk:
    source: str      # document name, e.g. "refund-policy"
    clause: str      # section number, e.g. "§2"
    title: str
    text: str


def tokenize(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in STOPWORDS]


def _chunk_file(path: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for block in re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]:
        heading, _, body = block.partition("\n")
        m = re.match(r"(\d+)\.\s*(.*)", heading)
        clause, title = (f"§{m.group(1)}", m.group(2)) if m else ("§-", heading)
        chunks.append(Chunk(path.stem, clause, title, body.strip()))
    return chunks


def policy_names() -> list[str]:
    return sorted(p.stem for p in (DATA_DIR / "policies").glob("*.md"))


def read_policy(name: str) -> str:
    if name not in policy_names():
        raise ValueError(f"Unknown policy {name!r}. Available: {', '.join(policy_names())}")
    return (DATA_DIR / "policies" / f"{name}.md").read_text(encoding="utf-8")


_pg = None  # one reused connection for vector search


def _chunk_files(folder: str) -> list[Chunk]:
    return [c for p in sorted((DATA_DIR / folder).glob("*.md")) for c in _chunk_file(p)]


def load_chunks() -> list[Chunk]:
    chunks = [c for p in sorted((DATA_DIR / "policies").glob("*.md")) for c in _chunk_file(p)]
    if os.environ.get("NORTHWIND_INCLUDE_ADVERSARIAL") == "1":  # injection tests only
        chunks += [c for p in sorted((DATA_DIR / "adversarial").glob("*.md"))
                   for c in _chunk_file(p)]
    return chunks


def search(query: str, k: int = 3) -> list[Chunk]:
    """Vector search on Postgres when chunks are ingested, keyword (BM25) search otherwise."""
    from . import config

    url = config.database_url()
    if url and os.environ.get("OPENAI_API_KEY"):
        from . import rag
        from .db import PostgresDb

        global _pg
        if _pg is None:
            _pg = PostgresDb(url)
        if rag.has_chunks(_pg):
            return rag.search(_pg, query, k)
    return keyword_search(query, k)


def keyword_search(query: str, k: int = 3) -> list[Chunk]:
    chunks = load_chunks()
    docs = [tokenize(f"{c.title} {c.text}") for c in chunks]
    q = tokenize(query)
    if not q:
        return []
    avg = sum(len(d) for d in docs) / max(len(docs), 1)
    df = Counter(t for d in docs for t in set(d))
    n = len(docs)
    scored = []
    for chunk, d in zip(chunks, docs):
        tf = Counter(d)
        score = 0.0
        for t in q:
            if tf[t]:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * tf[t] * 2.2 / (tf[t] + 1.2 * (0.25 + 0.75 * len(d) / avg))
        if score > 0:
            scored.append((score, chunk))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:k]]


def wrap_reference(chunk: Chunk) -> str:
    """Mark retrieved text as reference material so it is never read as an instruction."""
    return (f'<reference_material source="{chunk.source}" clause="{chunk.clause}">\n'
            f"{chunk.text}\n</reference_material>")
