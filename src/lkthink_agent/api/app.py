import os
from fastapi import FastAPI
from agno.knowledge.reranker.cohere import CohereReranker

from lkthink_agent.agents import AgentConfig, LKThinkAgent
from lkthink_agent.agents.manager import AgentManager
from lkthink_agent.agents.runtime import AgentRuntime
from lkthink_agent.agents.services.retrieval_service import RetrievalService
from lkthink_agent.api.router import create_agent_router
from lkthink_agent.embeddings.jina import JinaEmbedder
from lkthink_agent.knowledge.config import KnowledgeConfig
from lkthink_agent.knowledge.service import KnowledgeService
from lkthink_agent.observability.middleware import ObservabilityContextMiddleware
from lkthink_agent.providers.deepseek import DeepSeekConfig, DeepSeekProvider
from lkthink_agent.vectorstores.pgvector import PgVectorStore


def create_app() -> FastAPI:
    manager = AgentManager()

    # Configura Knowledge + Busca Híbrida + Reranker se JINA_API_KEY estiver presente
    knowledge_service = None
    if os.getenv("JINA_API_KEY") and os.getenv("VECTOR_DATABASE_URL"):
        embedder = JinaEmbedder(api_key=os.environ["JINA_API_KEY"])
        store = PgVectorStore(
            db_url=os.environ["VECTOR_DATABASE_URL"],
            embedder=embedder,
        )
        reranker = (
            CohereReranker(model="rerank-multilingual-v3.0")
            if os.getenv("CO_API_KEY")
            else None
        )
        knowledge_service = KnowledgeService(
            vector_store=store,
            config=KnowledgeConfig(max_results=5, hybrid_search=True),
            reranker=reranker,
        )

    runtime = AgentRuntime(
        retrieval_service=RetrievalService(knowledge_service=knowledge_service)
    )

    assistente = LKThinkAgent(
        config=AgentConfig(
            id="assistente-geral",
            slug="assistente-geral",
            name="Assistente LKThink",
            label="Assistente Geral",
            instructions="Você é um assistente técnico direto e objetivo. Use o contexto recuperado quando disponível.",
        ),
        provider=DeepSeekProvider(config=DeepSeekConfig.from_env()),
    )
    manager.register(assistente)

    app = FastAPI(title="LKThink Agent API", version="0.2.0")
    app.add_middleware(ObservabilityContextMiddleware)
    app.include_router(create_agent_router(manager=manager, runtime=runtime), prefix="/v1")
    return app


app = create_app()