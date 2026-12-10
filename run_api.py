import os
from dotenv import load_dotenv
from fastapi import FastAPI
from agno.agent import Agent
from agno.models.deepseek import DeepSeek

from lkthink_agent.agents.manager import AgentManager
from lkthink_agent.agents.runtime import AgentRuntime
from lkthink_agent.api import create_agent_router
from lkthink_agent.observability.middleware import ObservabilityContextMiddleware

load_dotenv()

# 1. Configura Manager e Runtime
manager = AgentManager()
runtime = AgentRuntime()

# 2. Instancia e registra o agente (ex: DeepSeek via Agno)
assistente = Agent(
    id="assistente-geral",
    name="Assistente LKThink",
    model=DeepSeek(id="deepseek-chat", api_key=os.getenv("DEEPSEEK_API_KEY")),
    instructions="Você é um assistente técnico direto e objetivo.",
)
manager.register(assistente)

# 3. Monta o FastAPI plug-and-play
app = FastAPI(title="LKThink Agent API", version="0.2.0")
app.add_middleware(ObservabilityContextMiddleware)
app.include_router(create_agent_router(manager=manager, runtime=runtime), prefix="/v1")