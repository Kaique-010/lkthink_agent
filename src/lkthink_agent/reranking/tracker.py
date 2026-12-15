from __future__ import annotations

import asyncio
import hashlib
import inspect
import os
import time
from typing import Any

from agno.knowledge.document import Document
from agno.knowledge.reranker.base import Reranker

from lkthink_agent.observability.events import (
    EventName,
    LogLevel,
    criar_evento,
)
from lkthink_agent.reranking.jina import JinaReranker
from lkthink_agent.reranking.models import (
    ItemRastreioRecuperacao,
    RelatorioRecuperacao,
)


def criar_reranker_padrao(top_n: int | None = None) -> Reranker:
    """Seleciona automaticamente o melhor reranker disponível no ambiente."""
    if os.getenv("JINA_API_KEY"):
        return JinaReranker(top_n=top_n)

    chave_cohere = os.getenv("CO_API_KEY") or os.getenv("COHERE_API_KEY")
    if chave_cohere:
        from agno.knowledge.reranker.cohere import CohereReranker

        return CohereReranker(
            model="rerank-multilingual-v3.0",
            api_key=chave_cohere,
        )

    from agno.knowledge.reranker.recency import RecencyReranker

    return RecencyReranker(half_life_days=30, weight=0.2)


def _assinatura_doc(doc: Document) -> str:
    meta = doc.meta_data or {}
    return str(
        meta.get("hash_conteudo")
        or doc.id
        or hashlib.sha256(doc.content.encode("utf-8")).hexdigest()
    )


def _emitir(
    observer: Any | None,
    *,
    event: EventName | str,
    message: str,
    component: str,
    operation: str,
    status: str,
    level: LogLevel = LogLevel.INFO,
    duration_ms: float | None = None,
    metadata: dict[str, Any] | None = None,
    error: Exception | None = None,
) -> None:
    if observer is None:
        return
    evento = criar_evento(
        event=event,
        message=message,
        level=level,
        component=component,
        operation=operation,
        status=status,
        duration_ms=duration_ms,
        metadata=metadata,
        error=error,
    )
    if hasattr(observer, "emit"):
        observer.emit(evento)
    elif hasattr(observer, "export"):
        observer.export(evento.to_dict())


def _normalizar_para_agno_doc(item: Any) -> Document:
    if isinstance(item, Document):
        return item
    meta = dict(getattr(item, "metadata", None) or {})
    score = getattr(item, "score", None)
    if score is not None:
        meta["score"] = score
    return Document(
        id=str(getattr(item, "id", "")),
        name=str(meta.get("fonte") or meta.get("source") or ""),
        content=str(getattr(item, "content", "")),
        meta_data=meta,
    )


def _filtrar_por_metadados(
    docs: list[Document],
    filtros_extras: dict[str, Any] | None,
) -> list[Document]:
    if not filtros_extras:
        return docs
    return [
        doc
        for doc in docs
        if all((doc.meta_data or {}).get(k) == v for k, v in filtros_extras.items())
    ]


async def _chamar_busca_compat(
    alvo_search: Any,
    *,
    consulta: str,
    num_candidatos: int,
    tenant_id: str,
    filtros_extras: dict[str, Any] | None,
) -> list[Document]:
    sig = inspect.signature(alvo_search)
    params = sig.parameters
    aceita_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())

    kwargs: dict[str, Any] = {
        "query": consulta,
        "limit": num_candidatos,
    }
    if "tenant_id" in params or aceita_var_kw:
        kwargs["tenant_id"] = tenant_id
    if "hybrid" in params:
        kwargs["hybrid"] = True

    suporta_metadata_filter = "metadata_filter" in params or aceita_var_kw
    if suporta_metadata_filter and filtros_extras is not None:
        kwargs["metadata_filter"] = filtros_extras

    brutos = await alvo_search(**kwargs)
    docs = [_normalizar_para_agno_doc(d) for d in brutos]

    if not suporta_metadata_filter and filtros_extras:
        docs = _filtrar_por_metadados(docs, filtros_extras)

    return docs


async def buscar_com_rastreio(
    knowledge: Any,
    *,
    consulta: str,
    tenant_id: str = "default",
    limite: int = 4,
    multiplicador_candidatos: int = 3,
    reranker: Reranker | None = None,
    filtros_extras: dict[str, Any] | None = None,
    observer: Any | None = None,
) -> RelatorioRecuperacao:
    """Executa busca híbrida + reranking devolvendo o raio-x completo das posições."""
    t0 = time.perf_counter()
    num_candidatos = max(limite, limite * multiplicador_candidatos)
    filtros = {"tenant_id": tenant_id, **(filtros_extras or {})}

    _emitir(
        observer,
        event=EventName.RAG_RETRIEVAL_STARTED,
        message=f"Buscando até {num_candidatos} candidatos para: '{consulta[:70]}'",
        component="rag",
        operation="hybrid_search",
        status="started",
        metadata={"tenant_id": tenant_id, "candidatos_solicitados": num_candidatos},
    )

    try:
        store = getattr(knowledge, "_store", None)
        if store is not None and hasattr(store, "search"):
            candidatos = await _chamar_busca_compat(
                store.search,
                consulta=consulta,
                num_candidatos=num_candidatos,
                tenant_id=tenant_id,
                filtros_extras=filtros_extras,
            )
        elif hasattr(knowledge, "search") and hasattr(knowledge, "upsert_chunks"):
            candidatos = await _chamar_busca_compat(
                knowledge.search,
                consulta=consulta,
                num_candidatos=num_candidatos,
                tenant_id=tenant_id,
                filtros_extras=filtros_extras,
            )
        else:
            vector_db = getattr(knowledge, "vector_db", None)
            if vector_db is not None and hasattr(vector_db, "async_search"):
                candidatos = await vector_db.async_search(
                    query=consulta,
                    limit=num_candidatos,
                    filters=filtros,
                )
            elif hasattr(knowledge, "async_search"):
                candidatos = await knowledge.async_search(
                    query=consulta,
                    max_results=num_candidatos,
                    filters=filtros,
                )
            else:
                candidatos = knowledge.search(
                    query=consulta,
                    max_results=num_candidatos,
                    filters=filtros,
                )
    except Exception as exc:
        _emitir(
            observer,
            event=EventName.RAG_RETRIEVAL_FAILED,
            message=f"Falha na recuperação vetorial: {exc}",
            component="rag",
            operation="hybrid_search",
            status="failed",
            level=LogLevel.ERROR,
            duration_ms=round((time.perf_counter() - t0) * 1000, 2),
            error=exc,
        )
        raise

    t_busca = time.perf_counter()
    busca_ms = round((t_busca - t0) * 1000, 2)

    _emitir(
        observer,
        event=EventName.RAG_RETRIEVAL_COMPLETED,
        message=f"Recuperação inicial retornou {len(candidatos)} candidato(s)",
        component="rag",
        operation="hybrid_search",
        status="completed",
        duration_ms=busca_ms,
        metadata={"candidatos_encontrados": len(candidatos)},
    )

    mapa_original: dict[str, tuple[int, float | None]] = {}
    for pos, doc in enumerate(candidatos, start=1):
        meta = doc.meta_data or {}
        score_ini = meta.get("score") or getattr(doc, "reranking_score", None)
        mapa_original[_assinatura_doc(doc)] = (
            pos,
            round(float(score_ini), 4) if score_ini is not None else None,
        )

    if reranker is not None and candidatos:
        nome_reranker = type(reranker).__name__
        _emitir(
            observer,
            event=EventName.RAG_RERANKING_STARTED,
            message=f"Reordenando {len(candidatos)} candidato(s) com {nome_reranker}",
            component="reranking",
            operation="rerank",
            status="started",
            metadata={"reranker": nome_reranker},
        )
        try:
            if hasattr(reranker, "arerank"):
                reordenados = await reranker.arerank(consulta, candidatos)
            else:
                reordenados = await asyncio.to_thread(reranker.rerank, consulta, candidatos)
            finais = reordenados[:limite]
        except Exception as exc:
            _emitir(
                observer,
                event=EventName.RAG_RERANKING_FAILED,
                message=f"Falha no reranking ({nome_reranker}): {exc}",
                component="reranking",
                operation="rerank",
                status="failed",
                level=LogLevel.ERROR,
                duration_ms=round((time.perf_counter() - t_busca) * 1000, 2),
                error=exc,
            )
            raise

        rerank_ms = round((time.perf_counter() - t_busca) * 1000, 2)
        _emitir(
            observer,
            event=EventName.RAG_RERANKING_COMPLETED,
            message=f"Reranking finalizado ({len(finais)} trechos selecionados)",
            component="reranking",
            operation="rerank",
            status="completed",
            duration_ms=rerank_ms,
            metadata={"reranker": nome_reranker, "retornados": len(finais)},
        )
    else:
        nome_reranker = "Nenhum (apenas busca híbrida)"
        finais = candidatos[:limite]
        rerank_ms = 0.0

    t_fim = time.perf_counter()

    itens: list[ItemRastreioRecuperacao] = []
    for pos_depois, doc in enumerate(finais, start=1):
        assinatura = _assinatura_doc(doc)
        pos_antes, score_antes = mapa_original.get(assinatura, (None, None))
        variacao = (pos_antes - pos_depois) if pos_antes is not None else None

        meta = dict(doc.meta_data or {})
        score_rerank_bruto = meta.get("rerank_score") or getattr(doc, "reranking_score", None)
        score_rerank = (
            round(float(score_rerank_bruto), 4)
            if score_rerank_bruto is not None
            else None
        )

        itens.append(
            ItemRastreioRecuperacao(
                indice_final=pos_depois - 1,
                posicao_antes=pos_antes,
                posicao_depois=pos_depois,
                variacao_posicao=variacao,
                fonte=str(meta.get("fonte") or meta.get("source") or doc.name or "base_conhecimento"),
                score_antes=score_antes,
                score_rerank=score_rerank,
                conteudo=doc.content,
                metadados=meta,
            )
        )

    return RelatorioRecuperacao(
        consulta=consulta,
        tenant_id=tenant_id,
        reranker_utilizado=nome_reranker,
        total_candidatos=len(candidatos),
        total_retornados=len(itens),
        tempo_busca_ms=busca_ms,
        tempo_rerank_ms=rerank_ms,
        tempo_total_ms=round((t_fim - t0) * 1000, 2),
        itens=itens,
    )