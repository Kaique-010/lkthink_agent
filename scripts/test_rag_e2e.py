import asyncio
import hashlib
import math
import os
import time
import aiohttp
from dotenv import load_dotenv

from lkthink_agent.embeddings.base import BaseEmbedder
from lkthink_agent.embeddings.jina import JinaEmbedder
from lkthink_agent.knowledge.config import KnowledgeConfig
from lkthink_agent.knowledge.service import KnowledgeService
from lkthink_agent.vectorstores.pgvector import PgVectorStore

load_dotenv()

IN_DOCKER = os.path.exists("/.dockerenv")
DB_URL = (
    "postgresql+asyncpg://lkthink:lkthink_password@postgres:5432/lkthink_agents"
    if IN_DOCKER
    else "postgresql+asyncpg://lkthink:lkthink_password@localhost:5440/lkthink_agents"
)
API_URL = "http://localhost:8000/v1/agents/assistente-geral/run"
TENANT_ID = "empresa-01"


class DeterministicFallbackEmbedder(BaseEmbedder):
    """Embedder local determinístico para testar PgVector sem precisar de chave externa."""

    def __init__(self, dimensions: int = 1024) -> None:
        self._dimensions = dimensions

    @property
    def dimensions(self) -> int:
        return self._dimensions

    async def embed(self, text: str) -> list[float]:
        vectors = await self.embed_batch([text])
        return vectors[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        batch_vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self._dimensions
            for token in text.lower().split():
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                idx = int.from_bytes(digest[:4], "big") % self._dimensions
                vec[idx] += 1.0
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            batch_vectors.append([v / norm for v in vec])
        return batch_vectors


def build_embedder() -> BaseEmbedder:
    jina_key = os.getenv("JINA_API_KEY", "").strip()
    if jina_key:
        print("-> Usando JinaEmbedder (jina-embeddings-v3) em lote...")
        return JinaEmbedder(api_key=jina_key, dimensions=1024, batch_size=64)
    print("-> JINA_API_KEY ausente: usando DeterministicFallbackEmbedder (1024d)...")
    return DeterministicFallbackEmbedder(dimensions=1024)


def build_reranker():
    cohere_key = os.getenv("CO_API_KEY") or os.getenv("COHERE_API_KEY")
    if cohere_key:
        from agno.knowledge.reranker.cohere import CohereReranker

        print("-> Usando CohereReranker (rerank-multilingual-v3.0)...")
        return CohereReranker(
            model="rerank-multilingual-v3.0",
            api_key=cohere_key,
            candidate_multiplier=3,
        )

    from agno.knowledge.reranker.recency import RecencyReranker

    print("-> CO_API_KEY ausente: usando RecencyReranker local do Agno...")
    return RecencyReranker(half_life_days=30, weight=0.2)


async def main() -> None:
    print(f"-> Ambiente: {'Docker (postgres:5432)' if IN_DOCKER else 'Host (localhost:5440)'}")
    embedder = build_embedder()
    reranker = build_reranker()

    store = PgVectorStore(
        db_url=DB_URL,
        embedder=embedder,
        table_name="lk_knowledge_chunks",
    )

    print("\n[1/4] Inicializando extensão pgvector e tabela...")
    await store.initialize()

    chunks = [
        "O CFOP 5102 refere-se à venda de mercadoria adquirida ou recebida de terceiros dentro do mesmo estado.",
        "O CFOP 6102 refere-se à venda de mercadoria adquirida ou recebida de terceiros para fora do estado (interestadual).",
        "O CSOSN 102 aplica-se à tributação pelo Simples Nacional sem permissão de crédito de ICMS.",
        "A regra de rateio de frete na NF-e deve distribuir proporcionalmente o valor de vFrete entre os itens pelo valor bruto.",
        "Para contingência offline da NFC-e (tpEmis=9), o prazo máximo de transmissão do XML autorizado é de até 24 horas.",
    ]

    print("[2/4] Ingerindo 5 chunks em batch único (sem N+1)...")
    t0 = time.perf_counter()
    inserted = await store.upsert_chunks(
        chunks=chunks,
        source="manual_fiscal_erp.pdf",
        tenant_id=TENANT_ID,
        metadata={"modulo": "fiscal", "versao": "2026.1"},
    )
    print(f"   Upsert concluído: {inserted} chunks em {(time.perf_counter() - t0) * 1000:.1f} ms")

    print("\n[3/4] Executando Busca Híbrida + Reranking...")
    knowledge = KnowledgeService(
        vector_store=store,
        config=KnowledgeConfig(
            max_results=2,
            hybrid_search=True,
            vector_score_weight=0.6,
            enable_reranking=True,
        ),
        reranker=reranker,
    )

    query = "Qual CFOP usar em venda interestadual de mercadoria adquirida de terceiros?"
    results = await knowledge.search(query=query, tenant_id=TENANT_ID, max_results=2)

    for i, doc in enumerate(results, start=1):
        print(f"   #{i} [score={doc.score:.4f}] {doc.content}")

    print("\n[4/4] Consultando o agente via API Docker (/v1/agents/assistente-geral/run)...")
    contexto_rag = "\n".join(f"- {d.content}" for d in results)
    payload = {
        "prompt": f"Com base apenas nas regras abaixo, responda objetivamente:\n{contexto_rag}\n\nPergunta: {query}",
        "tenant_id": TENANT_ID,
        "user_id": "leo",
        "use_memory": False,
        "use_knowledge": True,
    }

    async with aiohttp.ClientSession() as session:
        async with session.post(API_URL, json=payload) as resp:
            resp.raise_for_status()
            data = await resp.json()

    print(f"   Agente: {data['agent_id']} | Tempo API: {data['elapsed_ms']} ms")
    print(f"   Resposta: {data['output']}\n")


if __name__ == "__main__":
    asyncio.run(main())