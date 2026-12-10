from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from lkthink_agent.knowledge.service import KnowledgeService
from lkthink_agent.vectorstores.pgvector import SearchDocument


@dataclass(slots=True)
class RetrievedContext:
    memories: list[str]
    documents: list[SearchDocument]


class RetrievalService:
    """Busca memória e knowledge em paralelo (elimina latência sequencial N+1)."""

    def __init__(
        self,
        memory_service: Any | None = None,
        knowledge_service: KnowledgeService | None = None,
    ) -> None:
        self._memory = memory_service
        self._knowledge = knowledge_service

    async def gather_context(
        self,
        query: str,
        tenant_id: str,
        user_id: str,
        use_memory: bool = True,
        use_knowledge: bool = True,
    ) -> RetrievedContext:
        tasks = []

        if use_memory and self._memory is not None:
            tasks.append(self._memory.recall(user_id=user_id, tenant_id=tenant_id, query=query))
        else:
            tasks.append(asyncio.sleep(0, result=[]))

        if use_knowledge and self._knowledge is not None:
            tasks.append(self._knowledge.search(query=query, tenant_id=tenant_id))
        else:
            tasks.append(asyncio.sleep(0, result=[]))

        memories, documents = await asyncio.gather(*tasks)
        return RetrievedContext(memories=memories or [], documents=documents or [])