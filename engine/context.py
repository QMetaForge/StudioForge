"""Execution context: which agent/pipeline is currently calling the LLM.

Lets low layers (streaming LLM progress) emit correctly attributed events
without threading identifiers through every call signature.
"""
from contextvars import ContextVar

current_agent: ContextVar[str] = ContextVar("current_agent", default="")
current_pipeline: ContextVar[str] = ContextVar("current_pipeline", default="")
current_model: ContextVar[str] = ContextVar("current_model", default="")  # per-role override
current_tools: ContextVar[tuple] = ContextVar("current_tools", default=())  # per-node allowlist
