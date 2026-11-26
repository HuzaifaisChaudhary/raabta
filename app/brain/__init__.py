"""BRAIN — Member A (AI: agent loop, prompts, tools, knowledge base/RAG, safety, evals).

Public API:
    handle_message(IncomingMessage) -> AgentReply
    record_staff_message(conversation_id, text)
    claude_available() -> bool
    MODEL
"""

from .agent import MODEL, claude_available, handle_message, record_staff_message

__all__ = ["handle_message", "record_staff_message", "claude_available", "MODEL"]
