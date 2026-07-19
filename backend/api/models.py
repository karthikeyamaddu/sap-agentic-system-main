"""
api/models.py
=============
Pydantic DTOs for the FastAPI layer.

These are the ONLY objects that cross the HTTP boundary.
No internal Python dataclasses, enums, or agent objects escape this layer.
Everything is flat, JSON-serialisable, and forward-compatible.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------

class CreateConversationRequest(BaseModel):
    title: str = Field(..., description="Title of the conversation")

class ChatRequest(BaseModel):
    """Payload accepted by POST /chat."""

    message: str = Field(..., min_length=1, description="The user's message.")
    provider: str = Field("gemini", description="LLM provider name, e.g. 'gemini' or 'groq'.")
    model: str = Field("", description="Model identifier. Empty string = provider default.")
    session_id: str = Field("", description="Reserved for MemoryAgent session continuity.")
    conversation_id: str = Field("", description="Reserved for multi-turn conversation tracking.")


# ---------------------------------------------------------------------------
# Response DTOs
# ---------------------------------------------------------------------------

class ExecutionStepDTO(BaseModel):
    """One node in the Supervisor→Planner→SAP Agent→Formatter pipeline."""

    id: str
    name: str
    status: str          # "completed" | "failed" | "pending"
    details: str = ""


class WorkflowStepDTO(BaseModel):
    """One planned step from the PlannerAgent."""

    id: str
    step_number: int
    title: str
    description: str
    agent: str
    status: str          # "completed" | "failed"


class SAPCallDTO(BaseModel):
    """One executed SAP tool call."""

    id: str
    endpoint: str        # operation name used as the logical endpoint
    method: str          # derived HTTP verb ("GET" / "POST")
    status_code: int     # 200 on success, 500 on failure
    latency_ms: float
    rows_returned: int
    response_body: Any   # serialised SAP result


class LLMUsageDTO(BaseModel):
    """Cumulative LLM token usage for the request."""

    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float


class LLMCallTraceDTO(BaseModel):
    """Detailed trace of an individual LLM call."""
    
    id: str
    provider: str
    model: str
    system_prompt: str
    user_prompt: str
    response: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    timestamp: float


class MessageDTO(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    timestamp: str
    provider: str | None = None
    model: str | None = None


class ConversationDTO(BaseModel):
    id: str
    title: str
    created_at: str
    updated_at: str
    messages: list[MessageDTO] = Field(default_factory=list)


class ExecutionDTO(BaseModel):
    """Aggregated execution metadata returned alongside the chat response."""

    pipeline: list[ExecutionStepDTO]   # ExecutionTab
    workflow: list[WorkflowStepDTO]    # WorkflowTab
    sap_calls: list[SAPCallDTO]        # SAPCallsTab
    llm_calls: list[LLMCallTraceDTO]   # LLMTracesTab


class ChatResponse(BaseModel):
    """Full response returned by POST /chat."""

    success: bool
    request_id: str
    response: str                      # final user-facing markdown text
    execution: ExecutionDTO
    usage: LLMUsageDTO
    duration_ms: float
    conversation_id: str | None = None
    error: str | None = None           # populated only on failure


# ---------------------------------------------------------------------------
# Health / Provider / Model responses
# ---------------------------------------------------------------------------

class HealthResponse(BaseModel):
    status: str
    version: str = "1.0.0"
    db_status: str | None = None
    sap_status: str | None = None
    llm_status: str | None = None


class ProvidersResponse(BaseModel):
    providers: list[str]


class ModelsResponse(BaseModel):
    provider: str
    models: list[str]

class AgentDTO(BaseModel):
    id: str
    name: str
    description: str | None = None
    tools: list[str] = []
    prompt: str | None = None
    model: str | None = None

class AgentsResponse(BaseModel):
    agents: list[AgentDTO]
