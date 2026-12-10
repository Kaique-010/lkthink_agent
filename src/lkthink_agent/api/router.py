from __future__ import annotations

import json
from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from lkthink_agent.agents.manager import AgentManager
from lkthink_agent.agents.runtime import AgentRuntime
from lkthink_agent.observability.context import ExecutionContext


class RunRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    tenant_id: str = Field(default="default")
    user_id: str = Field(default="anonymous")
    use_memory: bool = True
    use_knowledge: bool = True


class RunResponse(BaseModel):
    agent_id: str
    output: str
    elapsed_ms: float
    retrieved_docs_count: int


def create_agent_router(manager: AgentManager, runtime: AgentRuntime) -> APIRouter:
    """Cria rotas REST e SSE prontas para qualquer instância de AgentManager."""
    router = APIRouter(tags=["Agents"])

    @router.get("/agents")
    async def list_agents() -> dict[str, list[str]]:
        return {"agents": manager.list_ids()}

    @router.post("/agents/{agent_id}/run", response_model=RunResponse)
    async def run_agent(
        agent_id: str,
        body: RunRequest,
        x_tenant_id: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ) -> RunResponse:
        if not manager.exists(agent_id):
            raise HTTPException(status_code=404, detail=f"Agente '{agent_id}' não encontrado.")

        ctx = ExecutionContext(
            tenant_id=x_tenant_id or body.tenant_id,
            user_id=x_user_id or body.user_id,
        )
        result = await runtime.execute(
            agent=manager.get(agent_id),
            prompt=body.prompt,
            context=ctx,
            use_memory=body.use_memory,
            use_knowledge=body.use_knowledge,
        )
        return RunResponse(
            agent_id=result.agent_id,
            output=result.output,
            elapsed_ms=result.elapsed_ms,
            retrieved_docs_count=result.retrieved_docs_count,
        )

    @router.post("/agents/{agent_id}/stream")
    async def stream_agent(
        agent_id: str,
        body: RunRequest,
        x_tenant_id: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ) -> StreamingResponse:
        if not manager.exists(agent_id):
            raise HTTPException(status_code=404, detail=f"Agente '{agent_id}' não encontrado.")

        ctx = ExecutionContext(
            tenant_id=x_tenant_id or body.tenant_id,
            user_id=x_user_id or body.user_id,
        )

        async def event_generator():
            async for delta in runtime.stream(
                agent=manager.get(agent_id),
                prompt=body.prompt,
                context=ctx,
            ):
                yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    return router