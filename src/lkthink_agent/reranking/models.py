from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True, frozen=True)
class ItemRastreioRecuperacao:
    """Representa um trecho recuperado com a comparação antes vs. depois do reranking."""

    indice_final: int
    posicao_antes: int | None
    posicao_depois: int
    variacao_posicao: int | None  # +2 (subiu 2 posições), -1 (desceu 1), 0 (manteve)
    fonte: str
    score_antes: float | None
    score_rerank: float | None
    conteudo: str
    metadados: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class RelatorioRecuperacao:
    """Raio-X completo da busca híbrida e do impacto do reranking."""

    consulta: str
    tenant_id: str
    reranker_utilizado: str
    total_candidatos: int
    total_retornados: int
    tempo_busca_ms: float
    tempo_rerank_ms: float
    tempo_total_ms: float
    itens: list[ItemRastreioRecuperacao] = field(default_factory=list)

    def para_dict(self) -> dict[str, Any]:
        return asdict(self)