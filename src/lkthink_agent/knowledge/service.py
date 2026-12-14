from __future__ import annotations

from typing import Any
from agno.knowledge.document import Document as AgnoDocument
from agno.knowledge.reranker.base import Reranker

from lkthink_agent.knowledge.chunking import criar_estrategia_chunking
from lkthink_agent.knowledge.config import KnowledgeConfig
from lkthink_agent.vectorstores.pgvector import PgVectorStore, SearchDocument


class KnowledgeService:
    """Serviço de RAG com busca híbrida e reranking nativo."""

    def __init__(
        self,
        vector_store: PgVectorStore,
        config: KnowledgeConfig | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        self._store = vector_store
        self._config = config or KnowledgeConfig()
        self._reranker = reranker

    async def search(
        self,
        query: str,
        tenant_id: str = "default",
        max_results: int | None = None,
    ) -> list[SearchDocument]:
        top_k = max_results or self._config.max_results

        # Amplia o pool de candidatos conforme recomendação oficial do Agno
        if self._reranker and self._config.enable_reranking:
            pool_limit = self._reranker.search_limit(top_k)
        else:
            pool_limit = top_k

        candidates = await self._store.search(
            query=query,
            limit=pool_limit,
            tenant_id=tenant_id,
            hybrid=self._config.hybrid_search,
            vector_weight=self._config.vector_score_weight,
        )

        if not candidates or not self._reranker or not self._config.enable_reranking:
            return candidates[:top_k]

        # Converte para Document do Agno e executa arerank() sem bloquear o event loop
        agno_docs = [
            AgnoDocument(
                id=doc.id,
                content=doc.content,
                meta_data={**doc.metadata, "_vector_score": doc.score},
            )
            for doc in candidates
        ]
        reranked_docs = await self._reranker.arerank(query=query, documents=agno_docs)

        final_docs: list[SearchDocument] = []
        for rdoc in reranked_docs[:top_k]:
            score = (
                rdoc.reranking_score
                if getattr(rdoc, "reranking_score", None) is not None
                else rdoc.meta_data.get("_vector_score", 0.0)
            )
            final_docs.append(
                SearchDocument(
                    id=rdoc.id or "",
                    content=rdoc.content,
                    metadata=rdoc.meta_data,
                    score=float(score),
                )
            )
        return final_docs
    
    async def ingest_text(
        self, 
        text: str,
        source: str,
        tenant_id: str = "default",
        metadata: dict[str, Any] | None = None,
        replace_source: bool = True,
    ) -> int:
        """Ingesta texto em chunks e os insere no vetor."""
        strategy = criar_estrategia_chunking(self._config)
        from agno.knowledge.document import Document as AgnoDocument
        
        docs = strategy.chunk(AgnoDocument(content=text, meta_data=metadata or {}), name=source)
        chunks =[doc.content for doc in docs if doc.content.strip()]
        
        return await self._store.upsert(
            chunks=chunks,
            source=source,
            tenant_id=tenant_id,
            metadata=metadata,
            replace_source=replace_source,
        )

    async def ingest_file(
        self, 
        file_path: str,
        source: str,
        tenant_id: str = "default",
        metadata: dict[str, Any] | None = None,
        replace_source: bool = True,
    ) -> int:
        """Ingesta arquivo em chunks e os insere no vetor."""
        path = Path(file_path)
        reader = criar_text_reader(self._config)
        docs = await reader.async_read(path)
        chunks = [doc.content for doc in docs if doc.content.strip()]
        
        return await self._store.upsert(
            chunks=chunks,
            source=source,
            tenant_id=tenant_id,
            metadata=metadata,
            replace_source=replace_source,
        )