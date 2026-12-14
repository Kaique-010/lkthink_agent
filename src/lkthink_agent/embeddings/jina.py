from __future__ import annotations

from collections.abc import Sequence
from typing import Any
import aiohttp

from lkthink_agent.embeddings.base import BaseEmbedder


class JinaEmbedder(BaseEmbedder):
    """Implementação assíncrona do Jina Embeddings com suporte nativo a batch e task assimétrica."""

    API_URL = "https://api.jina.ai/v1/embeddings"

    def __init__(
        self,
        api_key: str,
        model: str = "jina-embeddings-v3",
        dimensions: int = 1024,
        passage_task: str = "retrieval.passage",
        query_task: str = "retrieval.query",
        batch_size: int = 64,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not api_key:
            raise ValueError("api_key é obrigatória para JinaEmbedder.")
        self._api_key = api_key
        self._model = model
        self._dimensions = dimensions
        self._passage_task = passage_task
        self._query_task = query_task
        self._batch_size = batch_size
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed(self, text: str) -> list[float]:
        vectors = await self._request_embeddings([text], task=self._query_task)
        return vectors[0]

    async def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        return await self._request_embeddings(texts, task=self._passage_task)

    async def _request_embeddings(self, texts: Sequence[str], *, task: str) -> list[list[float]]:
        if not texts:
            return []

        results: list[list[float]] = []
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        async with aiohttp.ClientSession(timeout=self._timeout) as session:
            for start in range(0, len(texts), self._batch_size):
                chunk = list(texts[start : start + self._batch_size])
                payload: dict[str, Any] = {
                    "model": self._model,
                    "input": chunk,
                    "dimensions": self._dimensions,
                    "task": task,
                }
                async with session.post(self.API_URL, json=payload, headers=headers) as resp:
                    resp.raise_for_status()
                    data = await resp.json()

                ordered = sorted(data["data"], key=lambda item: item["index"])
                results.extend(item["embedding"] for item in ordered)

        return results


JinaEmbeddingProvider = JinaEmbedder