import os
from contextlib import asynccontextmanager
from fastapi import FastAPI

from lkthink_agent.agents import AgentConfig, LKThinkAgent
from lkthink_agent.agents.manager import AgentManager
from lkthink_agent.api.router import create_agent_router
from lkthink_agent.embeddings.jina import JinaEmbedder
from lkthink_agent.execution.runtime import AgentRuntime
from lkthink_agent.knowledge.config import KnowledgeConfig
from lkthink_agent.knowledge.service import KnowledgeService
from lkthink_agent.memory.config import MemoryConfig
from lkthink_agent.memory.service import MemoryService
from lkthink_agent.observability.middleware import ObservabilityContextMiddleware
from lkthink_agent.providers.deepseek import DeepSeekConfig, DeepSeekProvider
from lkthink_agent.vectorstores.pgvector import PgVectorStore


def create_app() -> FastAPI:
    db_url = os.getenv("DATABASE_URL") or os.getenv("VECTOR_DATABASE_URL")
    jina_key = os.getenv("JINA_API_KEY")

    memory_service = MemoryService(db_url, config=MemoryConfig(enabled=True)) if db_url else None

    knowledge_service = None
    vector_store = None
    if jina_key and db_url:
        embedder = JinaEmbedder(api_key=jina_key, dimensions=1024)
        vector_store = PgVectorStore(
            db_url=db_url,
            embedder=embedder,
            table_name=os.getenv("VECTOR_TABLE_NAME", "lk_teste_ingestao"),
        )
        knowledge_service = KnowledgeService(
            vector_store=vector_store,
            config=KnowledgeConfig(max_results=5, hybrid_search=True, enable_reranking=False),
        )

    runtime = AgentRuntime(
        memory_service=memory_service,
        knowledge_service=knowledge_service,
    )
    manager = AgentManager(runtime=runtime)

    assistente = LKThinkAgent(
        config=AgentConfig(
            id="assistente-geral",
            slug="assistente-geral",
            name="Assistente LKThink",
            label="Assistente Geral",
            instructions=(
                "Você é um assistente técnico direto e objetivo. "
                "Utilize as memórias e os documentos recuperados no contexto quando disponíveis."
            ),
        ),
        provider=DeepSeekProvider(config=DeepSeekConfig.from_env()),
    )
    manager.register(assistente)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if memory_service is not None:
            await memory_service.initialize()
        if vector_store is not None:
            await vector_store.initialize()
        yield
        await manager.close_all()
        if memory_service is not None:
            await memory_service.close()

    app = FastAPI(title="LKThink Agent API", version="0.2.0", lifespan=lifespan)
    app.add_middleware(ObservabilityContextMiddleware)
    app.include_router(create_agent_router(manager=manager, runtime=runtime), prefix="/v1")
    return app


app = create_app()