from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class EstrategiaFatiamento(StrEnum):
    """Estratégias nativas de chunking do Agno suportadas pelo pipeline."""

    MARKDOWN = "markdown"
    RECURSIVO = "recursivo"
    SEMANTICO = "semantico"
    TAMANHO_FIXO = "tamanho_fixo"


@dataclass(slots=True, frozen=True)
class PreviaTrecho:
    """Resumo visual de cada trecho fatiado antes/depois da indexação."""

    indice: int
    titulo_secao: str | None
    caracteres: int
    tokens_estimados: int
    previa: str


@dataclass(slots=True)
class RelatorioIngestao:
    """Relatório estruturado e auditável de uma execução de ingestão."""

    fonte: str
    tenant_id: str
    estrategia: str
    leitor_utilizado: str
    total_trechos: int
    pular_duplicados: bool
    tempo_fatiamento_ms: float
    tempo_indexacao_ms: float
    tempo_total_ms: float
    previa_trechos: list[PreviaTrecho] = field(default_factory=list)

    def para_dict(self) -> dict[str, Any]:
        return asdict(self)