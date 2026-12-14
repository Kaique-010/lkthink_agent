from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any

from agno.knowledge.chunking.fixed import FixedSizeChunking
from agno.knowledge.chunking.recursive import RecursiveChunking
from agno.knowledge.chunking.strategy import ChunkingStrategy
from agno.knowledge.document import Document
from agno.knowledge.reader.base import Reader
from agno.knowledge.reader.markdown_reader import MarkdownReader
from agno.knowledge.reader.text_reader import TextReader

from lkthink_agent.ingestion.models import (
    EstrategiaFatiamento,
    PreviaTrecho,
    RelatorioIngestao,
)
from lkthink_agent.observability.events import (
    EventName,
    LogLevel,
    criar_evento,
)


def criar_estrategia_fatiamento(
    estrategia: EstrategiaFatiamento | str = EstrategiaFatiamento.RECURSIVO,
    *,
    tamanho_trecho: int = 900,
    sobreposicao: int = 120,
    embedder: Any | None = None,
) -> ChunkingStrategy:
    """Instancia a ChunkingStrategy nativa do Agno."""
    modo = EstrategiaFatiamento(estrategia)

    match modo:
        case EstrategiaFatiamento.RECURSIVO:
            return RecursiveChunking(chunk_size=tamanho_trecho, overlap=sobreposicao)
        case EstrategiaFatiamento.TAMANHO_FIXO:
            return FixedSizeChunking(chunk_size=tamanho_trecho, overlap=sobreposicao)
        case EstrategiaFatiamento.MARKDOWN:
            try:
                from agno.knowledge.chunking.markdown import MarkdownChunking

                return MarkdownChunking(chunk_size=tamanho_trecho, overlap=sobreposicao)
            except ImportError:
                return RecursiveChunking(chunk_size=tamanho_trecho, overlap=sobreposicao)
        case EstrategiaFatiamento.SEMANTICO:
            from agno.knowledge.chunking.semantic import SemanticChunking

            return SemanticChunking(embedder=embedder, chunk_size=tamanho_trecho)


def resolver_leitor_arquivo(
    caminho: Path,
    *,
    chunking_strategy: ChunkingStrategy,
    usar_docling: bool = False,
) -> Reader:
    """Seleciona automaticamente o Reader nativo do Agno pela extensão do arquivo."""
    extensao = caminho.suffix.lower()

    if usar_docling:
        from agno.knowledge.reader.docling_reader import DoclingReader

        return DoclingReader(chunking_strategy=chunking_strategy)

    match extensao:
        case ".md" | ".markdown":
            return MarkdownReader(chunking_strategy=chunking_strategy)
        case ".pdf":
            from agno.knowledge.reader.pdf_reader import PDFReader

            return PDFReader(chunking_strategy=chunking_strategy)
        case ".docx":
            from agno.knowledge.reader.docx_reader import DocxReader

            return DocxReader(chunking_strategy=chunking_strategy)
        case ".csv":
            from agno.knowledge.reader.csv_reader import CSVReader

            return CSVReader(chunking_strategy=chunking_strategy)
        case _:
            return TextReader(chunking_strategy=chunking_strategy)


class PipelineIngestao:
    """Fachada de ingestão compatível com PgVectorStore, KnowledgeService e Knowledge."""

    def __init__(
        self,
        knowledge: Any,
        *,
        estrategia: EstrategiaFatiamento | str = EstrategiaFatiamento.RECURSIVO,
        tamanho_trecho: int = 900,
        sobreposicao: int = 120,
        pular_duplicados: bool = True,
        observer: Any | None = None,
    ) -> None:
        self.knowledge = knowledge
        self.estrategia = EstrategiaFatiamento(estrategia)
        self.tamanho_trecho = tamanho_trecho
        self.sobreposicao = sobreposicao
        self.pular_duplicados = pular_duplicados
        self.observer = observer

    def _resolver_store(self) -> Any | None:
        if hasattr(self.knowledge, "upsert_chunks"):
            return self.knowledge
        if hasattr(self.knowledge, "_store") and hasattr(self.knowledge._store, "upsert_chunks"):
            return self.knowledge._store
        return None

    def _emitir_evento(
        self,
        *,
        event: EventName | str,
        message: str,
        level: LogLevel = LogLevel.INFO,
        status: str | None = None,
        operation: str = "ingest",
        duration_ms: float | None = None,
        metadata: dict[str, Any] | None = None,
        error: Exception | None = None,
    ) -> None:
        if self.observer is None:
            return

        evento = criar_evento(
            event=event,
            message=message,
            level=level,
            component="ingestion",
            operation=operation,
            status=status,
            duration_ms=duration_ms,
            metadata=metadata,
            error=error,
        )

        if hasattr(self.observer, "emit"):
            self.observer.emit(evento)
        elif hasattr(self.observer, "export"):
            self.observer.export(evento.to_dict())

    def _construir_estrategia(self) -> ChunkingStrategy:
        store = self._resolver_store()
        embedder = (
            getattr(store, "embedder", None)
            or getattr(getattr(self.knowledge, "vector_db", None), "embedder", None)
        )
        return criar_estrategia_fatiamento(
            self.estrategia,
            tamanho_trecho=self.tamanho_trecho,
            sobreposicao=self.sobreposicao,
            embedder=embedder,
        )

    @staticmethod
    def _gerar_previas(
        documentos: list[Document],
        limite: int,
    ) -> list[PreviaTrecho]:
        previas: list[PreviaTrecho] = []
        for idx, doc in enumerate(documentos[:limite]):
            texto = doc.content.strip()
            recorte = (
                f"{texto[:140].replace(chr(10), ' ')}..."
                if len(texto) > 140
                else texto.replace("\n", " ")
            )
            previas.append(
                PreviaTrecho(
                    indice=idx,
                    titulo_secao=(doc.meta_data or {}).get("header") or doc.name,
                    caracteres=len(texto),
                    tokens_estimados=max(1, len(texto) // 4),
                    previa=recorte,
                )
            )
        return previas

    async def _persistir_trechos(
        self,
        *,
        trechos: list[Document],
        fonte: str,
        tenant_id: str,
        metadados: dict[str, Any],
        leitor: Reader,
        texto: str | None = None,
        caminho: str | None = None,
    ) -> None:
        store = self._resolver_store()
        if store is not None:
            conteudos = [d.content for d in trechos if d.content and d.content.strip()]
            await store.upsert_chunks(
                chunks=conteudos,
                source=fonte,
                tenant_id=tenant_id,
                metadata=metadados,
                replace_source=self.pular_duplicados,
            )
            return

        kwargs: dict[str, Any] = {
            "name": fonte,
            "reader": leitor,
            "metadata": metadados,
            "skip_if_exists": self.pular_duplicados,
        }
        if texto is not None:
            kwargs["text_content"] = texto
        if caminho is not None:
            kwargs["path"] = caminho

        if hasattr(self.knowledge, "ainsert"):
            await self.knowledge.ainsert(**kwargs)
        elif hasattr(self.knowledge, "add_content_async"):
            await self.knowledge.add_content_async(**kwargs)
        elif hasattr(self.knowledge, "insert"):
            await asyncio.to_thread(self.knowledge.insert, **kwargs)
        else:
            await asyncio.to_thread(self.knowledge.add_content, **kwargs)

    async def ingerir_texto(
        self,
        conteudo: str,
        *,
        fonte: str,
        tenant_id: str = "default",
        metadados: dict[str, Any] | None = None,
        limite_previa: int = 25,
    ) -> RelatorioIngestao:
        """Fatia texto via Agno, injeta tenant_id e indexa no PgVectorStore."""
        t0 = time.perf_counter()
        self._emitir_evento(
            event=EventName.INGESTION_STARTED,
            message=f"Iniciando ingestão de texto '{fonte}' (estratégia={self.estrategia.value})",
            status="started",
            operation="ingest_text",
            metadata={"fonte": fonte, "tenant_id": tenant_id},
        )

        try:
            estrategia_chunk = self._construir_estrategia()
            meta_completa = {**(metadados or {}), "tenant_id": tenant_id, "fonte": fonte}

            doc_base = Document(
                name=fonte,
                content=conteudo,
                meta_data=meta_completa,
            )
            trechos = estrategia_chunk.chunk(doc_base)
            t_fatiamento = time.perf_counter()

            await self._persistir_trechos(
                trechos=trechos,
                fonte=fonte,
                tenant_id=tenant_id,
                metadados=meta_completa,
                leitor=TextReader(chunking_strategy=estrategia_chunk),
                texto=conteudo,
            )
            t_fim = time.perf_counter()
            total_ms = round((t_fim - t0) * 1000, 2)

            self._emitir_evento(
                event=EventName.INGESTION_COMPLETED,
                message=f"Ingestão concluída: {len(trechos)} trecho(s) processados de '{fonte}'",
                status="completed",
                operation="ingest_text",
                duration_ms=total_ms,
                metadata={
                    "fonte": fonte,
                    "tenant_id": tenant_id,
                    "total_trechos": len(trechos),
                },
            )

            return RelatorioIngestao(
                fonte=fonte,
                tenant_id=tenant_id,
                estrategia=self.estrategia.value,
                leitor_utilizado="TextReader",
                total_trechos=len(trechos),
                pular_duplicados=self.pular_duplicados,
                tempo_fatiamento_ms=round((t_fatiamento - t0) * 1000, 2),
                tempo_indexacao_ms=round((t_fim - t_fatiamento) * 1000, 2),
                tempo_total_ms=total_ms,
                previa_trechos=self._gerar_previas(trechos, limite_previa),
            )
        except Exception as exc:
            self._emitir_evento(
                event=EventName.INGESTION_FAILED,
                message=f"Falha na ingestão de texto '{fonte}': {exc}",
                level=LogLevel.ERROR,
                status="failed",
                operation="ingest_text",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                error=exc,
            )
            raise

    async def ingerir_arquivo(
        self,
        caminho_arquivo: str | Path,
        *,
        tenant_id: str = "default",
        metadados: dict[str, Any] | None = None,
        usar_docling: bool = False,
        limite_previa: int = 25,
    ) -> RelatorioIngestao:
        """Lê e fatia qualquer arquivo suportado (MD, TXT, PDF, DOCX, CSV ou Docling)."""
        caminho = Path(caminho_arquivo)
        if not caminho.is_file():
            raise FileNotFoundError(f"Arquivo não encontrado: {caminho}")

        t0 = time.perf_counter()
        self._emitir_evento(
            event=EventName.INGESTION_STARTED,
            message=f"Iniciando ingestão do arquivo '{caminho.name}'",
            status="started",
            operation="ingest_file",
            metadata={"arquivo": caminho.name, "tenant_id": tenant_id, "docling": usar_docling},
        )

        try:
            estrategia_chunk = self._construir_estrategia()
            leitor = resolver_leitor_arquivo(
                caminho,
                chunking_strategy=estrategia_chunk,
                usar_docling=usar_docling,
            )
            meta_completa = {**(metadados or {}), "tenant_id": tenant_id, "fonte": caminho.name}

            trechos = (
                await leitor.async_read(caminho)
                if hasattr(leitor, "async_read")
                else leitor.read(caminho)
            )
            t_fatiamento = time.perf_counter()

            await self._persistir_trechos(
                trechos=trechos,
                fonte=caminho.name,
                tenant_id=tenant_id,
                metadados=meta_completa,
                leitor=leitor,
                caminho=str(caminho),
            )
            t_fim = time.perf_counter()
            total_ms = round((t_fim - t0) * 1000, 2)

            self._emitir_evento(
                event=EventName.INGESTION_COMPLETED,
                message=f"Arquivo '{caminho.name}' ingerido com sucesso ({len(trechos)} trechos)",
                status="completed",
                operation="ingest_file",
                duration_ms=total_ms,
                metadata={
                    "arquivo": caminho.name,
                    "leitor": type(leitor).__name__,
                    "total_trechos": len(trechos),
                },
            )

            return RelatorioIngestao(
                fonte=caminho.name,
                tenant_id=tenant_id,
                estrategia=self.estrategia.value,
                leitor_utilizado=type(leitor).__name__,
                total_trechos=len(trechos),
                pular_duplicados=self.pular_duplicados,
                tempo_fatiamento_ms=round((t_fatiamento - t0) * 1000, 2),
                tempo_indexacao_ms=round((t_fim - t_fatiamento) * 1000, 2),
                tempo_total_ms=total_ms,
                previa_trechos=self._gerar_previas(trechos, limite_previa),
            )
        except Exception as exc:
            self._emitir_evento(
                event=EventName.INGESTION_FAILED,
                message=f"Falha ao ingerir arquivo '{caminho.name}': {exc}",
                level=LogLevel.ERROR,
                status="failed",
                operation="ingest_file",
                duration_ms=round((time.perf_counter() - t0) * 1000, 2),
                error=exc,
            )
            raise