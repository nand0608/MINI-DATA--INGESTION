"""
D. Postgres + pgvector Storage
───────────────────────────────
- Connects via psycopg2 (env-configured)
- Creates 'transactions' table with vector(384) embedding column
- Batch-inserts rows (ON CONFLICT DO NOTHING for idempotency)
- Produces hash-based deterministic embeddings from narration text
- Exposes similarity_search() using cosine distance (pgvector <=>)
- Gracefully degrades to mock mode if Postgres is unavailable
"""

import hashlib
import logging
import os
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

EMBEDDING_DIM = 384


# ─── Embedding helper ─────────────────────────────────────────────────────────

def _text_to_embedding(text: str, dim: int = EMBEDDING_DIM) -> List[float]:
    """
    Hash-based deterministic embedding.
    Produces a consistent unit-norm vector for any string.
    Replace with a real sentence-transformer in production.
    """
    seed = int(hashlib.md5(text.encode("utf-8")).hexdigest(), 16) % (2 ** 32)
    rng = np.random.default_rng(seed)
    vec = rng.standard_normal(dim).astype(np.float32)
    vec /= np.linalg.norm(vec) + 1e-9
    return vec.tolist()


# ─── Connection ───────────────────────────────────────────────────────────────

def get_connection():
    """
    Return a live psycopg2 connection or None (mock mode).
    All credentials come from environment variables.
    """
    try:
        import psycopg2  # noqa: PLC0415

        conn = psycopg2.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", 5432)),
            dbname=os.getenv("DB_NAME", "data_ingestion"),
            user=os.getenv("DB_USER", "postgres"),
            password=os.getenv("DB_PASSWORD", ""),
        )
        logger.info("Postgres connection established.")
        return conn
    except Exception as exc:
        logger.warning(f"Postgres unavailable ({exc}). Running in mock mode.")
        return None


# ─── DDL ──────────────────────────────────────────────────────────────────────

def setup_tables(conn) -> bool:
    """Create pgvector extension + transactions table + indexes."""
    if conn is None:
        logger.info("[MOCK] setup_tables skipped — no DB connection.")
        return True
    try:
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            cur.execute(
                f"""
                CREATE TABLE IF NOT EXISTS transactions (
                    id          SERIAL PRIMARY KEY,
                    txn_id      TEXT UNIQUE NOT NULL,
                    account_id  TEXT,
                    txn_ts      TIMESTAMPTZ,
                    amount      NUMERIC(18, 4),
                    currency    TEXT,
                    narration   TEXT,
                    embedding   vector({EMBEDDING_DIM}),
                    ingested_at TIMESTAMPTZ DEFAULT NOW()
                );
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_txn_account ON transactions(account_id);"
            )
            # IVFFlat index for fast ANN — requires at least one row before building
            cur.execute(
                f"""
                CREATE INDEX IF NOT EXISTS idx_emb_cosine
                    ON transactions
                    USING ivfflat (embedding vector_cosine_ops)
                    WITH (lists = 10);
                """
            )
        conn.commit()
        logger.info("Postgres tables and indexes ready.")
        return True
    except Exception as exc:
        logger.error(f"Table setup failed: {exc}")
        conn.rollback()
        return False


# ─── Insert ───────────────────────────────────────────────────────────────────

def insert_rows(conn, df: pd.DataFrame, batch_size: int = 500) -> int:
    """
    Batch-insert transaction rows with narration embeddings.
    Uses ON CONFLICT DO NOTHING for idempotency.
    Returns number of rows attempted.
    """
    req_cols = ["txn_id", "amount", "narration"]
    if not all(col in df.columns for col in req_cols):
        logger.warning(f"Missing DB columns {req_cols}. Bypassing Postgres insert.")
        return 0

    if conn is None:
        logger.info(f"[MOCK] Would insert {len(df)} rows into Postgres.")
        return len(df)

    from psycopg2.extras import execute_values  # noqa: PLC0415

    sql = """
        INSERT INTO transactions
            (txn_id, account_id, txn_ts, amount, currency, narration, embedding)
        VALUES %s
        ON CONFLICT (txn_id) DO NOTHING;
    """

    rows: list = []
    total = 0

    for _, row in df.iterrows():
        narration = str(row.get("narration", ""))
        embedding = _text_to_embedding(narration)
        rows.append(
            (
                str(row["txn_id"]),
                str(row.get("account_id", "")),
                row.get("txn_ts"),
                float(row.get("amount", 0)),
                str(row.get("currency", "USD")),
                narration,
                embedding,
            )
        )
        if len(rows) >= batch_size:
            with conn.cursor() as cur:
                execute_values(cur, sql, rows)
            conn.commit()
            total += len(rows)
            rows = []

    if rows:
        with conn.cursor() as cur:
            execute_values(cur, sql, rows)
        conn.commit()
        total += len(rows)

    logger.info(f"Inserted {total} rows into 'transactions'.")
    return total


# ─── Similarity search ────────────────────────────────────────────────────────

def similarity_search(conn, query_text: str, top_k: int = 5) -> List[Dict]:
    """
    Return top-k transactions whose narration embedding is closest to query_text.
    Uses cosine distance (pgvector <=>).
    """
    if conn is None:
        return [
            {
                "mock": True,
                "query": query_text,
                "note": "Connect Postgres to enable real similarity search.",
            }
        ]

    query_embedding = _text_to_embedding(query_text)
    with conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT txn_id, account_id, narration, amount,
                   1 - (embedding <=> %s::vector) AS cosine_similarity
            FROM transactions
            ORDER BY embedding <=> %s::vector
            LIMIT %s;
            """,
            (query_embedding, query_embedding, top_k),
        )
        rows = cur.fetchall()

    results = [
        {
            "txn_id": r[0],
            "account_id": r[1],
            "narration": r[2],
            "amount": float(r[3]),
            "similarity": float(r[4]),
        }
        for r in rows
    ]
    logger.info(f"Similarity search '{query_text}' → {len(results)} results")
    return results
