from __future__ import annotations

import os
from typing import Any

import httpx
from agno.knowledge.document import Document
from agno.knowledge.reranker.base import Reranker
from pydantic import Field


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

    def _montar_payload(self, query: str, documents: list[Document]) -> dict[str, Any]:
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
        documents: list[Document],
        resultados_api: list[dict[str, Any]],
    ) -> list[Document]:
        reordenados: list[Document] = []
        for item in resultados_api:
            idx = item["index"]
            score_rerank = float(item["relevance_score"])
            doc = documents[idx]

            meta = dict(doc.meta_data or {})
            meta["score_antes_rerank"] = meta.get("score") or getattr(doc, "reranking_score", None)
            meta["rerank_score"] = round(score_rerank, 4)

            doc.meta_data = meta
            doc.reranking_score = score_rerank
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