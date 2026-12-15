from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from agno.knowledge.document import Document

from lkthink_agent.reranking.jina import JinaReranker
from lkthink_agent.reranking.tracker import buscar_com_rastreio
from lkthink_agent.vectorstores.pgvector import PgVectorStore


# ---------------------------------------------------------------------------
# Fakes / Helpers para simular SearchDocument (com slots=True) e Embedder
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class FakeSearchDocument:
    """Espelha o contrato do SearchDocument do PgVectorStore (usa .metadata e .score)."""

    id: str
    content: str
    metadata: dict[str, Any]
    score: float = 0.0
    source: str = ""


class FakeEmbedder:
    dimensions: int = 1024

    async def embed(self, text: str) -> list[float]:
        return [0.0] * self.dimensions


# ---------------------------------------------------------------------------
# 1. Patch PgVectorStore.initialize() — DDL separado por instrução (asyncpg)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pgvector_initialize_executa_ddls_individualmente() -> None:
    """Garante que nenhum conn.execute() recebe múltiplos comandos DDL com ';'."""
    comandos_executados: list[str] = []

    conn_mock = AsyncMock()

    async def _registrar_execute(stmt: Any, *args: Any) -> None:
        comandos_executados.append(str(stmt).strip())

    conn_mock.execute.side_effect = _registrar_execute

    begin_cm = MagicMock()
    begin_cm.__aenter__ = AsyncMock(return_value=conn_mock)
    begin_cm.__aexit__ = AsyncMock(return_value=False)

    engine_mock = MagicMock()
    engine_mock.begin.return_value = begin_cm

    store = PgVectorStore(
        db_url="postgresql+asyncpg://user:pass@localhost:5432/testdb",
        embedder=FakeEmbedder(),
        table_name="test_composicoes_vec",
        engine=engine_mock,
    )

    await store.initialize()

    assert len(comandos_executados) == 4
    for sql in comandos_executados:
        # asyncpg falha se houver múltiplos statements separados por ';'
        assert ";" not in sql.rstrip(";")

    assert "CREATE EXTENSION IF NOT EXISTS vector" in comandos_executados[0]
    assert "CREATE TABLE IF NOT EXISTS test_composicoes_vec" in comandos_executados[1]
    assert "idx_test_composicoes_vec_tenant" in comandos_executados[2]
    assert "idx_test_composicoes_vec_fts" in comandos_executados[3]

# ---------------------------------------------------------------------------
# 2. Patch buscar_com_rastreio() — Compatibilidade com PgVectorStore.search()
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_buscar_com_rastreio_nao_envia_metadata_filter_quando_store_nao_suporta() -> None:
    """Garante que stores sem metadata_filter (como PgVectorStore) não lançam TypeError."""
    chamadas_search: list[dict[str, Any]] = []

    class StoreEstiloPgVector:
        async def search(
            self,
            query: str,
            limit: int = 15,
            tenant_id: str = "default",
            hybrid: bool = True,
            vector_weight: float = 0.7,
        ) -> list[FakeSearchDocument]:
            chamadas_search.append(
                {
                    "query": query,
                    "limit": limit,
                    "tenant_id": tenant_id,
                    "hybrid": hybrid,
                }
            )
            return [
                FakeSearchDocument(
                    id="chunk-1",
                    content="Poste duplo T 11/600 engastamento 1,70 m",
                    metadata={"source": "ndu-001.md", "categoria": "poste"},
                    score=0.61,
                    source="ndu-001.md",
                ),
                FakeSearchDocument(
                    id="chunk-2",
                    content="Cruzeta polimérica 2400 mm torque 85 N.m",
                    metadata={"source": "ndu-001.md", "categoria": "cruzeta"},
                    score=0.72,
                    source="ndu-001.md",
                ),
            ]

    knowledge_mock = MagicMock()
    knowledge_mock._store = StoreEstiloPgVector()

    # Reranker falso que inverte a ordem para validar rastreio de posições
    reranker_mock = MagicMock()
    reranker_mock.arerank = AsyncMock(
        side_effect=lambda q, docs: [
            Document(
                id=d.id,
                name=d.name,
                content=d.content,
                meta_data={**(d.meta_data or {}), "rerank_score": 0.95 - idx * 0.2},
                reranking_score=0.95 - idx * 0.2,
            )
            for idx, d in enumerate(reversed(docs))
        ]
    )

    relatorio = await buscar_com_rastreio(
        knowledge_mock,
        consulta="engastamento poste 11/600",
        tenant_id="energisa-ms",
        limite=2,
        multiplicador_candidatos=3,
        reranker=reranker_mock,
        filtros_extras={"categoria": "poste"},
    )

    # 1. Confirmou chamada limpa sem metadata_filter
    assert len(chamadas_search) == 1
    assert chamadas_search[0]["tenant_id"] == "energisa-ms"
    assert chamadas_search[0]["limit"] == 6
    assert "metadata_filter" not in chamadas_search[0]

    # 2. Confirmou filtragem em memória de filtros_extras quando o store não suporta
    assert relatorio.total_candidatos == 1
    assert relatorio.total_retornados == 1
    assert relatorio.itens[0].conteudo.startswith("Poste duplo T")
    assert relatorio.itens[0].score_rerank == 0.95


# ---------------------------------------------------------------------------
# 3. Patch JinaReranker — Suporte a SearchDocument (.metadata) e Document (.meta_data)
# ---------------------------------------------------------------------------


def _mock_transport_jina() -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/rerank"
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.9123},
                    {"index": 0, "relevance_score": 0.4321},
                ]
            },
        )

    return httpx.MockTransport(_handler)


_RealHttpxClient = httpx.Client
_RealHttpxAsyncClient = httpx.AsyncClient


def test_jina_reranker_suporta_search_document_com_slots_e_metadata() -> None:
    """Valida JinaReranker.rerank() recebendo FakeSearchDocument (.metadata, slots=True)."""
    docs = [
        FakeSearchDocument(
            id="doc-a",
            content="Trecho genérico de aterramento",
            metadata={"source": "ndu-001.md"},
            score=0.70,
        ),
        FakeSearchDocument(
            id="doc-b",
            content="Engastamento poste duplo T 11/600 = 1,70 m",
            metadata={"source": "ndu-001.md"},
            score=0.55,
        ),
    ]

    reranker = JinaReranker(api_key="jina-test-key")
    transport = _mock_transport_jina()

    with patch(
        "lkthink_agent.reranking.jina.httpx.Client",
        side_effect=lambda **kw: _RealHttpxClient(transport=transport, **kw),
    ):
        resultado = reranker.rerank(query="engastamento poste 11/600", documents=docs)

    assert len(resultado) == 2
    assert resultado[0].id == "doc-b"
    assert resultado[0].score == pytest.approx(0.9123)
    assert resultado[0].metadata["score_antes_rerank"] == pytest.approx(0.55)
    assert resultado[0].metadata["rerank_score"] == pytest.approx(0.9123)


@pytest.mark.asyncio
async def test_jina_reranker_arerank_suporta_agno_document_com_meta_data() -> None:
    """Valida JinaReranker.arerank() recebendo Document do Agno (.meta_data)."""
    docs = [
        Document(id="agno-1", content="Texto A", meta_data={"score": 0.60, "source": "a.md"}),
        Document(id="agno-2", content="Texto B", meta_data={"score": 0.50, "source": "b.md"}),
    ]

    reranker = JinaReranker(api_key="jina-test-key")
    transport = _mock_transport_jina()

    with patch(
        "lkthink_agent.reranking.jina.httpx.AsyncClient",
        side_effect=lambda **kw: _RealHttpxAsyncClient(transport=transport, **kw),
    ):
        resultado = await reranker.arerank(query="consulta", documents=docs)

    assert len(resultado) == 2
    assert resultado[0].id == "agno-2"
    assert resultado[0].reranking_score == pytest.approx(0.9123)
    assert resultado[0].meta_data["score_antes_rerank"] == pytest.approx(0.50)
    assert resultado[0].meta_data["rerank_score"] == pytest.approx(0.9123)