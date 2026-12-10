from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import hashlib
import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from lkthink_agent.embeddings.base import BaseEmbedder


@dataclass(slots=True)
class SearchDocument:
    id: str
    content: str
    metadata: dict[str, Any]
    score: float


class PgVectorStore:
    """Repositório vetorial PostgreSQL/pgvector com bulk upsert e busca híbrida."""

    def __init__(
        self,
        db_url: str,
        embedder: BaseEmbedder,
        table_name: str = "lk_knowledge_chunks",
        fts_language: str = "portuguese",
    ) -> None:
        self._engine: AsyncEngine = create_async_engine(db_url, pool_pre_ping=True)
        self._embedder = embedder
        self._table_name = table_name
        self._fts_language = fts_language

    async def initialize(self) -> None:
        dim = self._embedder.dimensions
        statements = [
            "CREATE EXTENSION IF NOT EXISTS vector;",
            f"""
            CREATE TABLE IF NOT EXISTS {self._table_name} (
                id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL DEFAULT 'default',
                source TEXT NOT NULL,
                content TEXT NOT NULL,
                metadata JSONB NOT NULL DEFAULT '{{}}'::jsonb,
                embedding vector({dim}) NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """,
            f"""
            CREATE INDEX IF NOT EXISTS idx_{self._table_name}_tenant
                ON {self._table_name} (tenant_id);
            """,
            f"""
            CREATE INDEX IF NOT EXISTS idx_{self._table_name}_fts
                ON {self._table_name} USING GIN (to_tsvector('{self._fts_language}', content));
            """,
        ]
        async with self._engine.begin() as conn:
            for stmt in statements:
                await conn.execute(text(stmt))

    async def upsert_chunks(
        self,
        chunks: list[str],
        source: str,
        tenant_id: str = "default",
        metadata: dict[str, Any] | None = None,
    ) -> int:
        if not chunks:
            return 0

        vectors = await self._embedder.embed_batch(chunks)
        base_meta = metadata or {}

        rows = []
        for idx, (content, vec) in enumerate(zip(chunks, vectors, strict=True)):
            doc_id = hashlib.sha256(f"{tenant_id}:{source}:{idx}:{content}".encode()).hexdigest()
            rows.append(
                {
                    "id": doc_id,
                    "tenant_id": tenant_id,
                    "source": source,
                    "content": content,
                    "metadata": json.dumps({**base_meta, "chunk_index": idx, "source": source}),
                    "embedding": "[" + ",".join(f"{x:.8f}" for x in vec) + "]",
                }
            )

        stmt = text(f"""
            INSERT INTO {self._table_name} (id, tenant_id, source, content, metadata, embedding, updated_at)
            VALUES (:id, :tenant_id, :source, :content, CAST(:metadata AS jsonb), CAST(:embedding AS vector), NOW())
            ON CONFLICT (id) DO UPDATE SET
                content = EXCLUDED.content,
                metadata = EXCLUDED.metadata,
                embedding = EXCLUDED.embedding,
                updated_at = NOW()
        """)

        async with self._engine.begin() as conn:
            await conn.execute(stmt, rows)

        return len(rows)

    async def search(
        self,
        query: str,
        limit: int = 15,
        tenant_id: str = "default",
        hybrid: bool = True,
        vector_weight: float = 0.7,
    ) -> list[SearchDocument]:
        query_vec = await self._embedder.embed(query)
        vec_literal = "[" + ",".join(f"{x:.8f}" for x in query_vec) + "]"
        lexical_weight = max(0.0, 1.0 - vector_weight)

        if hybrid:
            sql = text(f"""
                WITH candidates AS (
                    SELECT
                        id,
                        content,
                        metadata,
                        (1 - (embedding <=> CAST(:vec AS vector))) AS vec_score,
                        ts_rank_cd(
                            to_tsvector('{self._fts_language}', content),
                            plainto_tsquery('{self._fts_language}', :query)
                        ) AS lex_score
                    FROM {self._table_name}
                    WHERE tenant_id = :tenant_id
                )
                SELECT
                    id,
                    content,
                    metadata,
                    (:vec_w * vec_score + :lex_w * LEAST(lex_score, 1.0)) AS final_score
                FROM candidates
                ORDER BY final_score DESC
                LIMIT :limit
            """)
            params = {
                "vec": vec_literal,
                "query": query,
                "tenant_id": tenant_id,
                "vec_w": vector_weight,
                "lex_w": lexical_weight,
                "limit": limit,
            }
        else:
            sql = text(f"""
                SELECT
                    id,
                    content,
                    metadata,
                    (1 - (embedding <=> CAST(:vec AS vector))) AS final_score
                FROM {self._table_name}
                WHERE tenant_id = :tenant_id
                ORDER BY embedding <=> CAST(:vec AS vector)
                LIMIT :limit
            """)
            params = {"vec": vec_literal, "tenant_id": tenant_id, "limit": limit}

        async with self._engine.connect() as conn:
            result = await conn.execute(sql, params)
            rows = result.fetchall()

        return [
            SearchDocument(
                id=row.id,
                content=row.content,
                metadata=row.metadata if isinstance(row.metadata, dict) else json.loads(row.metadata),
                score=float(row.final_score),
            )
            for row in rows
        ]