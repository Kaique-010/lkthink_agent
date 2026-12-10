from __future__ import annotations

from lkthink_agent.agents.services.retrieval_service import RetrievedContext


class PromptBuilderService:
    """Monta o prompt enriquecido com memória e chunks recuperados."""

    def build_augmented_prompt(self, user_prompt: str, context: RetrievedContext) -> str:
        sections: list[str] = []

        if context.memories:
            mem_lines = "\n".join(f"- {m}" for m in context.memories)
            sections.append(f"<user_memory>\n{mem_lines}\n</user_memory>")

        if context.documents:
            doc_blocks = []
            for idx, doc in enumerate(context.documents, start=1):
                source = doc.metadata.get("source", "knowledge_base")
                doc_blocks.append(f"[{idx}] (fonte: {source} | score: {doc.score:.3f})\n{doc.content}")
            sections.append("<retrieved_knowledge>\n" + "\n\n".join(doc_blocks) + "\n</retrieved_knowledge>")

        if not sections:
            return user_prompt

        context_block = "\n\n".join(sections)
        return f"{context_block}\n\n<user_request>\n{user_prompt}\n</user_request>"