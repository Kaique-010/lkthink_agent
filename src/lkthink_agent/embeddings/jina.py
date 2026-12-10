from __future__ import annotations

from collections.abc import Sequence
import aiohttp

from lkthink_agent.embeddings.base import BaseEmbedder


class JinaEmbedder(BaseEmbedder):
    """Implementação assíncrona do Jina Embeddings com suporte nativo a batch."""

    API_URL = "https://api.jina.ai/v1/embeddings"

    def __init__(
        self,
        api_key: str,
        model: str = "jina-embeddings-v3",
        dimensions: int = 1024,
        task: str = "retrieval.passage",
        batch_size: int = 64,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not api_key:
            raise ValueError("api_key é obrigatória para JinaEmbedder.")
        self._api_key = api_key
        self._model = model
        self._dimensions = dimensions
        self._task = task
        self._batch_size = batch_size
        self._timeout = aiohttp.ClientTimeout(total=timeout_seconds)

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed(self, text: str) -> list[float]:
        vectors = await self.embed_batch([text])
        return vectors[0]

    async def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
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
                payload = {
                    "model": self._model,
                    "input": chunk,
                    "dimensions": self._dimensions,
                    "task": self._task,
                }
                async with session.post(self.API_URL, json=payload, headers=headers) as resp:
                    resp.raise_for_status()
                    data = await resp.json()

                # Garante a ordem original mesmo se a API responder fora de ordem
                ordered = sorted(data["data"], key=lambda item: item["index"])
                results.extend(item["embedding"] for item in ordered)

        return results

JinaEmbeddingProvider = JinaEmbedder