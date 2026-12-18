"""pgvector-backed policy search. Same chunk shape as the keyword fallback in policies.py."""
from __future__ import annotations

import os

from . import config, policies
from .db import PostgresDb

DIM = 1536  # text-embedding-3-small

DDL = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS policy_chunks (
  id SERIAL PRIMARY KEY, source TEXT NOT NULL, clause TEXT NOT NULL, title TEXT NOT NULL,
  text TEXT NOT NULL, adversarial BOOLEAN NOT NULL DEFAULT FALSE,
  embedding vector({DIM}) NOT NULL);
"""


def _embedder():
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(model=config.embedding_model())


def ingest(db: PostgresDb) -> int:
    """(Re)build the chunk table from data/policies and data/adversarial."""
    from pgvector.psycopg import register_vector

    db.conn.execute(DDL)
    db.conn.commit()
    register_vector(db.conn)
    db.conn.execute("TRUNCATE policy_chunks RESTART IDENTITY")
    old = os.environ.get("NORTHWIND_INCLUDE_ADVERSARIAL")
    os.environ["NORTHWIND_INCLUDE_ADVERSARIAL"] = "1"
    try:
        chunks = policies.load_chunks()
    finally:
        if old is None:
            os.environ.pop("NORTHWIND_INCLUDE_ADVERSARIAL", None)
        else:
            os.environ["NORTHWIND_INCLUDE_ADVERSARIAL"] = old
    adversarial = {c.source for c in policies._chunk_files("adversarial")}  # noqa: SLF001
    vectors = _embedder().embed_documents([f"{c.title}\n{c.text}" for c in chunks])
    for c, v in zip(chunks, vectors, strict=True):
        db.conn.execute(
            "INSERT INTO policy_chunks (source, clause, title, text, adversarial, embedding) "
            "VALUES (%s,%s,%s,%s,%s,%s)",
            (c.source, c.clause, c.title, c.text, c.source in adversarial, v))
    db.conn.commit()
    return len(chunks)


def search(db: PostgresDb, query: str, k: int = 3) -> list[policies.Chunk]:
    from pgvector.psycopg import register_vector

    register_vector(db.conn)
    include_adv = os.environ.get("NORTHWIND_INCLUDE_ADVERSARIAL") == "1"
    qv = _embedder().embed_query(query)
    rows = db.conn.execute(
        "SELECT source, clause, title, text FROM policy_chunks "
        "WHERE (%s OR NOT adversarial) ORDER BY embedding <=> %s::vector LIMIT %s",
        (include_adv, qv, k)).fetchall()
    db.conn.commit()  # end the read transaction
    return [policies.Chunk(r["source"], r["clause"], r["title"], r["text"]) for r in rows]


def has_chunks(db: PostgresDb) -> bool:
    try:
        ok = db.conn.execute("SELECT 1 FROM policy_chunks LIMIT 1").fetchone() is not None
        db.conn.commit()
    except Exception:
        db.conn.rollback()
        return False
    return ok


def main() -> None:
    url = config.database_url()
    if not url:
        raise SystemExit("Set DATABASE_URL to a Postgres database (see compose.yaml).")
    n = ingest(PostgresDb(url))
    print(f"Embedded {n} policy chunks into pgvector.")


if __name__ == "__main__":
    main()
