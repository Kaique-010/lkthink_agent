from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence


class BaseEmbedder(ABC):
    """Contrato agnóstico para provedores de embeddings."""

    @property
    @abstractmethod
    def dimensions(self) -> int:
        """Dimensão dos vetores gerados pelo modelo."""

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """Gera o embedding para um único texto."""

    @abstractmethod
    async def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        """Gera embeddings em lote para múltiplos textos em chamadas otimizadas."""