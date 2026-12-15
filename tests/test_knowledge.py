from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from agno.knowledge.document import Document as AgnoDocument

from lkthink_agent.knowledge.config import KnowledgeConfig
from lkthink_agent.knowledge.service import KnowledgeService
from lkthink_agent.vectorstores.pgvector import SearchDocument


class FakeVectorStore:
    def __init__(self) -> None:
        self.upsert_calls: list[dict[str, Any]] = []
        self.search_calls: list[dict[str, Any]] = []
        self.resultados_busca: list[SearchDocument] = [
            SearchDocument(
                id="doc-001",
                content="Composição COMP-MT-041 cruzeta polimérica 2400 mm.",
                metadata={"tenant_id": "energisa-ms", "source": "ndu-001.md"},
                score=0.78,
            ),
            SearchDocument(
                id="doc-002",
                content="Composição COMP-MT-028 estrutura tangente CE1.",
                metadata={"tenant_id": "energisa-ms", "source": "ndu-001.md"},
                score=0.85,
            ),
        ]

    async def upsert_chunks(
        self,
        *,
        chunks: list[str],
        source: str,
        tenant_id: str = "default",
        metadata: dict[str, Any] | None = None,
        replace_source: bool = True,
    ) -> int:
        self.upsert_calls.append(
            {
                "chunks": chunks,
                "source": source,
                "tenant_id": tenant_id,
                "metadata": dict(metadata or {}),
                "replace_source": replace_source,
            }
        )
        return len(chunks)

    upsert = upsert_chunks

    async def search(
        self,
        *,
        query: str,
        limit: int = 15,
        tenant_id: str = "default",
        hybrid: bool = True,
        vector_weight: float = 0.7,
    ) -> list[SearchDocument]:
        self.search_calls.append(
            {
                "query": query,
                "limit": limit,
                "tenant_id": tenant_id,
                "hybrid": hybrid,
                "vector_weight": vector_weight,
            }
        )
        return list(self.resultados_busca[:limit])


@pytest.fixture
def fake_store() -> FakeVectorStore:
    return FakeVectorStore()


@pytest.mark.asyncio
async def test_search_sem_reranker_respeita_tenant_e_max_results(
    fake_store: FakeVectorStore,
) -> None:
    config = KnowledgeConfig(max_results=1, enable_reranking=False)
    service = KnowledgeService(vector_store=fake_store, config=config)

    resultados = await service.search(query="cruzeta polimérica", tenant_id="energisa-ms")

    assert len(resultados) == 1
    assert resultados[0].id == "doc-001"
    assert fake_store.search_calls[-1]["tenant_id"] == "energisa-ms"
    assert fake_store.search_calls[-1]["limit"] == 1


@pytest.mark.asyncio
async def test_search_com_reranker_amplia_pool_e_reordena(
    fake_store: FakeVectorStore,
) -> None:
    reranker = MagicMock()
    reranker.search_limit.return_value = 6
    reranker.arerank = AsyncMock(
        return_value=[
            AgnoDocument(
                id="doc-002",
                content="Composição COMP-MT-028 estrutura tangente CE1.",
                meta_data={"tenant_id": "energisa-ms", "_vector_score": 0.85},
                reranking_score=0.96,
            ),
            AgnoDocument(
                id="doc-001",
                content="Composição COMP-MT-041 cruzeta polimérica 2400 mm.",
                meta_data={"tenant_id": "energisa-ms", "_vector_score": 0.78},
                reranking_score=0.62,
            ),
        ]
    )

    config = KnowledgeConfig(max_results=2, enable_reranking=True)
    service = KnowledgeService(vector_store=fake_store, config=config, reranker=reranker)

    resultados = await service.search(query="estrutura tangente", tenant_id="energisa-ms")

    reranker.search_limit.assert_called_once_with(2)
    assert fake_store.search_calls[-1]["limit"] == 6
    assert [r.id for r in resultados] == ["doc-002", "doc-001"]
    assert resultados[0].score == pytest.approx(0.96)


@pytest.mark.asyncio
async def test_search_retorna_vazio_sem_chamar_reranker_quando_store_vazio(
    fake_store: FakeVectorStore,
) -> None:
    fake_store.resultados_busca = []
    reranker = MagicMock()
    reranker.search_limit.return_value = 6
    reranker.arerank = AsyncMock()

    config = KnowledgeConfig(max_results=2, enable_reranking=True)
    service = KnowledgeService(vector_store=fake_store, config=config, reranker=reranker)

    resultados = await service.search(query="inexistente", tenant_id="energisa-mt")

    assert resultados == []
    reranker.arerank.assert_not_awaited()


@pytest.mark.asyncio
async def test_ingest_text_divide_em_chunks_e_envia_tenant_e_metadados(
    fake_store: FakeVectorStore,
) -> None:
    service = KnowledgeService(vector_store=fake_store)

    qtd = await service.ingest_text(
        text="Parágrafo 1 sobre poste duplo T.\n\nParágrafo 2 sobre aterramento.",
        source="ndu-001.md",
        tenant_id="energisa-ms",
        metadata={"norma": "NDU-001"},
        replace_source=True,
    )

    assert qtd >= 1
    chamada = fake_store.upsert_calls[-1]
    assert chamada["source"] == "ndu-001.md"
    assert chamada["tenant_id"] == "energisa-ms"
    assert chamada["metadata"]["norma"] == "NDU-001"
    assert chamada["replace_source"] is True


@pytest.mark.asyncio
async def test_ingest_file_le_arquivo_e_persiste_chunks(
    fake_store: FakeVectorStore,
    tmp_path: Path,
) -> None:
    arquivo = tmp_path / "composicao.md"
    arquivo.write_text("# COMP-MT-041\nCruzeta polimérica 2400 mm.", encoding="utf-8")

    service = KnowledgeService(vector_store=fake_store)

    qtd = await service.ingest_file(
        file_path=str(arquivo),
        source="composicao.md",
        tenant_id="energisa-mt",
        metadata={"origem": "arquivo"},
    )

    assert qtd >= 1
    chamada = fake_store.upsert_calls[-1]
    assert chamada["source"] == "composicao.md"
    assert chamada["tenant_id"] == "energisa-mt"
    assert chamada["metadata"]["origem"] == "arquivo"