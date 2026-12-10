from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class KnowledgeConfig:
    max_results: int = 5
    chunk_size: int = 1000
    chunk_overlap: int = 150
    hybrid_search: bool = True
    vector_score_weight: float = 0.7
    enable_reranking: bool = True