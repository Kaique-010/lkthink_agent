from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
import time
import warnings

from lkthink_agent.agents.services.prompt_builder import PromptBuilderService
from lkthink_agent.agents.services.retrieval_service import RetrievalService
from lkthink_agent.observability.context import ExecutionContext, reset_context, set_context


@dataclass(slots=True)
class ExecutionResult:
    agent_id: str
    output: str
    elapsed_ms: float
    retrieved_docs_count: int


class AgentRuntime:
    """Orquestra a execução isolada de um agente delegando RAG e prompt a serviços dedicados."""

    def __init__(
        self,
        retrieval_service: RetrievalService | None = None,
        prompt_builder: PromptBuilderService | None = None,
    ) -> None:
        self._retrieval = retrieval_service or RetrievalService()
        self._prompt_builder = prompt_builder or PromptBuilderService()

    async def execute(
        self,
        agent: object,
        prompt: str,
        context: ExecutionContext | None = None,
        use_memory: bool = True,
        use_knowledge: bool = True,
    ) -> ExecutionResult:
        ctx = context or ExecutionContext()
        token = set_context(ctx)
        started = time.perf_counter()

        try:
            retrieved = await self._retrieval.gather_context(
                query=prompt,
                tenant_id=ctx.tenant_id,
                user_id=ctx.user_id,
                use_memory=use_memory,
                use_knowledge=use_knowledge,
            )
            final_prompt = self._prompt_builder.build_augmented_prompt(prompt, retrieved)

            # Executa o agente através do contrato AgentProtocol.
            response = await agent.executar(final_prompt, user_id=ctx.user_id)  # type: ignore[attr-defined]
            output_text = getattr(response, "content", str(response))

            elapsed_ms = (time.perf_counter() - started) * 1000
            return ExecutionResult(
                agent_id=self._resolve_agent_id(agent),
                output=output_text,
                elapsed_ms=round(elapsed_ms, 2),
                retrieved_docs_count=len(retrieved.documents),
            )
        finally:
            reset_context(token)

    async def stream(
        self,
        agent: object,
        prompt: str,
        context: ExecutionContext | None = None,
    ) -> AsyncIterator[str]:
        ctx = context or ExecutionContext()
        token = set_context(ctx)
        try:
            retrieved = await self._retrieval.gather_context(
                query=prompt,
                tenant_id=ctx.tenant_id,
                user_id=ctx.user_id,
            )
            final_prompt = self._prompt_builder.build_augmented_prompt(prompt, retrieved)

            async for chunk in agent.stream(final_prompt, user_id=ctx.user_id):  # type: ignore[attr-defined]
                content = getattr(chunk, "content", None)
                if content:
                    yield content
        finally:
            reset_context(token)

    @staticmethod
    def _resolve_agent_id(agent: object) -> str:
        """Resolve o ID a partir da identidade do agente (AgentProtocol)."""
        identity = getattr(agent, "identity", None)
        return getattr(identity, "id", None) or getattr(agent, "id", "unknown")

    async def executar(self, *args, **kwargs) -> ExecutionResult:
        """Alias legado mantido para compatibilidade com v0.1.x."""
        warnings.warn(
            "AgentRuntime.executar() está depreciado e será removido na v0.3.0. Use execute().",
            DeprecationWarning,
            stacklevel=2,
        )
        return await self.execute(*args, **kwargs)