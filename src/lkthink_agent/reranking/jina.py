from __future__ import annotations

import os
from typing import Any

import httpx
from agno.knowledge.document import Document
from agno.knowledge.reranker.base import Reranker
from pydantic import Field


def _extrair_metadados(doc: Any) -> dict[str, Any]:
    raw = getattr(doc, "meta_data", None)
    if raw is None:
        raw = getattr(doc, "metadata", None)
    return dict(raw or {})


def _aplicar_metadados_e_score(
    doc: Any,
    meta: dict[str, Any],
    score_rerank: float,
) -> None:
    if hasattr(doc, "meta_data"):
        doc.meta_data = meta
    elif hasattr(doc, "metadata"):
        doc.metadata = meta

    if hasattr(doc, "reranking_score"):
        doc.reranking_score = score_rerank
    elif hasattr(doc, "score"):
        doc.score = score_rerank


class JinaReranker(Reranker):
    """Reranker semântico multilíngue via Jina AI API (reaproveita JINA_API_KEY)."""

    model: str = "jina-reranker-v2-base-multilingual"
    api_key: str | None = Field(default_factory=lambda: os.getenv("JINA_API_KEY"))
    top_n: int | None = None
    base_url: str = "https://api.jina.ai/v1/rerank"
    timeout: float = 15.0

    def model_post_init(self, __context: Any) -> None:
        if not self.api_key:
            raise ValueError(
                "JINA_API_KEY não configurada. Informe api_key ou defina a variável de ambiente."
            )

    def _montar_payload(self, query: str, documents: list[Any]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "query": query,
            "documents": [doc.content for doc in documents],
        }
        if self.top_n is not None:
            payload["top_n"] = min(self.top_n, len(documents))
        return payload

    def _aplicar_resultados(
        self,
        documents: list[Any],
        resultados_api: list[dict[str, Any]],
    ) -> list[Any]:
        reordenados: list[Any] = []
        for item in resultados_api:
            idx = item["index"]
            score_rerank = float(item["relevance_score"])
            doc = documents[idx]

            meta = _extrair_metadados(doc)
            score_anterior = (
                meta.get("score")
                if meta.get("score") is not None
                else getattr(doc, "reranking_score", None)
                if getattr(doc, "reranking_score", None) is not None
                else getattr(doc, "score", None)
            )
            meta["score_antes_rerank"] = score_anterior
            meta["rerank_score"] = round(score_rerank, 4)

            _aplicar_metadados_e_score(doc, meta, score_rerank)
            reordenados.append(doc)
        return reordenados

    def rerank(self, query: str, documents: list[Document]) -> list[Document]:
        if not documents:
            return []

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(
                self.base_url,
                headers=headers,
                json=self._montar_payload(query, documents),
            )
            resp.raise_for_status()
            dados = resp.json()

        return self._aplicar_resultados(documents, dados.get("results", []))

    async def arerank(self, query: str, documents: list[Document]) -> list[Document]:
        if not documents:
            return []

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                self.base_url,
                headers=headers,
                json=self._montar_payload(query, documents),
            )
            resp.raise_for_status()
            dados = resp.json()

        return self._aplicar_resultados(documents, dados.get("results", []))