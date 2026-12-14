from __future__ import annotations

import json
from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from lkthink_agent.agents.manager import AgentManager
from lkthink_agent.execution.runtime import AgentRuntime


class RunRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    tenant_id: str = Field(default="default")
    user_id: str = Field(default="anonymous")
    session_id: str | None = Field(default=None)


class RunResponse(BaseModel):
    agent_id: str
    agent_name: str
    run_id: str
    output: str
    duration_ms: float
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


class MemoryCreateRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    content: str = Field(..., min_length=1)
    session_id: str | None = Field(default=None)
    category: str = Field(default="general")


def create_agent_router(
    manager: AgentManager,
    runtime: AgentRuntime | None = None,
) -> APIRouter:
    """Cria rotas REST e SSE usando o AgentRuntime oficial."""
    router = APIRouter(tags=["Agents"])
    active_runtime = runtime or manager.runtime

    @router.get("/agents")
    async def list_agents() -> dict[str, list[str]]:
        return {"agents": manager.list_ids()}

    @router.post("/agents/{agent_id}/run", response_model=RunResponse)
    async def run_agent(
        agent_id: str,
        body: RunRequest,
        x_tenant_id: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
        x_session_id: str | None = Header(default=None),
    ) -> RunResponse:
        if not manager.exists(agent_id):
            raise HTTPException(status_code=404, detail=f"Agente '{agent_id}' não encontrado.")

        tenant = x_tenant_id or body.tenant_id
        user = x_user_id or body.user_id
        session = x_session_id or body.session_id

        result = await active_runtime.executar(
            manager.get(agent_id),
            body.prompt,
            user_id=user,
            session_id=session,
            tenant_id=tenant,
        )
        return RunResponse(
            agent_id=result.agent_id,
            agent_name=result.agent_name,
            run_id=result.run_id,
            output=str(result.content),
            duration_ms=round(result.duration_ms, 2),
            model=result.model,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            total_tokens=result.total_tokens,
        )

    @router.post("/agents/{agent_id}/memories")
    async def remember_for_agent(
        agent_id: str,
        body: MemoryCreateRequest,
        x_user_id: str | None = Header(default=None),
        x_session_id: str | None = Header(default=None),
    ) -> dict:
        if not manager.exists(agent_id):
            raise HTTPException(status_code=404, detail=f"Agente '{agent_id}' não encontrado.")

        item = await active_runtime.remember(
            manager.get(agent_id),
            user_id=x_user_id or body.user_id,
            content=body.content,
            session_id=x_session_id or body.session_id,
            category=body.category,
        )
        return {
            "id": item.id,
            "agent_id": item.agent_id,
            "user_id": item.user_id,
            "session_id": item.session_id,
            "category": item.category,
            "content": item.content,
        }

    @router.post("/agents/{agent_id}/stream")
    async def stream_agent(
        agent_id: str,
        body: RunRequest,
        x_tenant_id: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
        x_session_id: str | None = Header(default=None),
    ) -> StreamingResponse:
        if not manager.exists(agent_id):
            raise HTTPException(status_code=404, detail=f"Agente '{agent_id}' não encontrado.")

        agent = manager.get(agent_id)
        tenant = x_tenant_id or body.tenant_id
        user = x_user_id or body.user_id
        session = x_session_id or body.session_id

        async def event_generator():
            memorias = await active_runtime._recuperar_memorias(
                agent=agent,
                user_id=user,
                session_id=session,
            )
            prompt_exec = active_runtime._montar_prompt_com_memorias(
                prompt=body.prompt,
                memorias=memorias,
                limite=12000,
            )
            async for chunk in agent.stream(prompt_exec, user_id=user, session_id=session):
                delta = getattr(chunk, "content", None)
                if delta:
                    yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    return router