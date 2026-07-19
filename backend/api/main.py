"""
api/main.py
===========
Thin FastAPI layer for the Enterprise SAP AI Copilot.

Responsibility: HTTP ↔ EnterpriseCopilot bridge.
Contains ZERO business logic, planning, formatting, or SAP routing.

Flow
----
    HTTP request
        ↓
    FastAPI endpoint
        ↓
    EnterpriseCopilot.create(...).run(message)
        ↓
    _build_response(CopilotResponse) → JSON DTOs
        ↓
    HTTP response
"""
from __future__ import annotations

import logging
import os
import pathlib
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Depends
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import text
from database.session import get_db
from database.repository import ConversationRepository

from api.models import (
    ChatRequest,
    ChatResponse,
    ExecutionDTO,
    ExecutionStepDTO,
    HealthResponse,
    LLMUsageDTO,
    ModelsResponse,
    ProvidersResponse,
    SAPCallDTO,
    WorkflowStepDTO,
    LLMCallTraceDTO,
    AgentsResponse,
    AgentDTO,
)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

import logging.handlers

log_dir = pathlib.Path("logs")
log_dir.mkdir(exist_ok=True)

# File handler with rotation (10 MB per file, keep 5 backups)
file_handler = logging.handlers.RotatingFileHandler(
    log_dir / "copilot.log",
    maxBytes=10 * 1024 * 1024,
    backupCount=5
)
file_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))

# Console handler
console_handler = logging.StreamHandler()
console_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))

logging.basicConfig(
    level=logging.INFO,
    handlers=[file_handler, console_handler]
)
logger = logging.getLogger("api.main")

# ---------------------------------------------------------------------------
# Load Settings
# ---------------------------------------------------------------------------

from config.settings import settings

# ---------------------------------------------------------------------------
# SSL / certificate fix (required by Gemini gRPC client in some environments)
# ---------------------------------------------------------------------------

try:
    import certifi
    ca = certifi.where()
    os.environ.setdefault("SSL_CERT_FILE", ca)
    os.environ.setdefault("REQUESTS_CA_BUNDLE", ca)
    os.environ.setdefault("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", ca)
except Exception:
    pass

# ---------------------------------------------------------------------------
# Lazy backend import (after env is loaded)
# ---------------------------------------------------------------------------

from runtime.copilot import EnterpriseCopilot  # noqa: E402

# ---------------------------------------------------------------------------
# Known models per provider  (used by GET /models)
# ---------------------------------------------------------------------------

_PROVIDER_MODELS: dict[str, list[str]] = {
    "gemini": [
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        "gemini-1.5-pro",
        "gemini-1.5-flash",
    ],
    "groq": [
        "llama-3.3-70b-versatile",
        "llama-3.1-70b-versatile",
        "llama-3.1-8b-instant",
        "gemma2-9b-it",
        "mixtral-8x7b-32768",
    ],
    "openrouter": [
        "meta-llama/llama-3.3-70b-instruct",
        "anthropic/claude-3.5-sonnet",
        "openai/gpt-4o",
        "google/gemini-2.5-flash",
        "deepseek/deepseek-chat",
    ],
}

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
from contextlib import asynccontextmanager
from database.session import init_db
from api.history import router as history_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize the DB tables on startup
    init_db()
    yield


app = FastAPI(
    title="Enterprise SAP AI Copilot API",
    description="Thin HTTP gateway to EnterpriseCopilot.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.include_router(history_router)

# Allow the Vite dev server (and any origin in dev) to call the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# DTO conversion helpers  (pure functions, no business logic)
# ---------------------------------------------------------------------------

def _safe_serialize(obj: Any) -> Any:
    """
    Recursively convert any Python object into a JSON-serialisable value.
    Tries to_dict(), then __dict__, then str() as last resort.
    """
    if obj is None:
        return None
    if isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return {k: _safe_serialize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_safe_serialize(i) for i in obj]
    if hasattr(obj, "to_dict") and callable(obj.to_dict):
        try:
            return _safe_serialize(obj.to_dict())
        except Exception:
            pass
    if hasattr(obj, "__dict__"):
        return _safe_serialize(obj.__dict__)
    return str(obj)


def _count_rows(result: Any) -> int:
    """Estimate the number of SAP rows returned from a tool result."""
    if result is None:
        return 0
    # SAPResponseResult or similar objects with a .data list
    data = getattr(result, "data", None)
    if isinstance(data, (list, tuple)):
        return len(data)
    if isinstance(result, (list, tuple)):
        return len(result)
    # Try dict with 'value' or 'results' key (OData pattern)
    if isinstance(result, dict):
        for key in ("value", "results", "data"):
            val = result.get(key)
            if isinstance(val, list):
                return len(val)
    return 1  # at least one record came back


def _derive_http_method(operation: str) -> str:
    """Map a SAP operation name to an approximate HTTP verb for display."""
    op = (operation or "").lower()
    if any(op.startswith(p) for p in ("create", "post", "add", "insert")):
        return "POST"
    if any(op.startswith(p) for p in ("update", "patch", "modify")):
        return "PATCH"
    if any(op.startswith(p) for p in ("delete", "remove")):
        return "DELETE"
    return "GET"


def _build_pipeline(success: bool) -> list[ExecutionStepDTO]:
    """
    Build the 4-node pipeline DTO.
    If the copilot returned successfully, all 4 nodes completed.
    """
    nodes = [
        ("supervisor", "Supervisor"),
        ("planner", "Planner"),
        ("sap", "SAP Agent"),
        ("formatter", "Formatter"),
    ]
    status = "completed" if success else "failed"
    return [
        ExecutionStepDTO(id=node_id, name=name, status=status)
        for node_id, name in nodes
    ]


def _build_workflow(copilot_response: Any) -> list[WorkflowStepDTO]:
    """Convert ExecutionWorkflow.steps → list[WorkflowStepDTO]."""
    workflow = getattr(copilot_response, "workflow", None)
    if workflow is None:
        return []
    steps = getattr(workflow, "steps", ())
    result = []
    for i, step in enumerate(steps, start=1):
        result.append(WorkflowStepDTO(
            id=getattr(step, "step_id", f"step-{i}"),
            step_number=i,
            title=getattr(step, "title", f"Step {i}"),
            description=getattr(step, "description", ""),
            agent=getattr(step, "target_agent", "sap_agent"),
            status="completed",
        ))
    return result


def _build_sap_calls(copilot_response: Any) -> list[SAPCallDTO]:
    """Convert ExecutionResult.step_results → list[SAPCallDTO]."""
    exec_result = getattr(copilot_response, "execution_result", None)
    if exec_result is None:
        return []
    step_results = getattr(exec_result, "step_results", ())
    calls = []
    for step_res in step_results:
        operation = getattr(step_res, "operation", "unknown")
        success = getattr(step_res, "success", False)
        result = getattr(step_res, "result", None)
        calls.append(SAPCallDTO(
            id=getattr(step_res, "step_id", ""),
            endpoint=operation,
            method=_derive_http_method(operation),
            status_code=200 if success else 500,
            latency_ms=round(getattr(step_res, "duration_ms", 0.0), 2),
            rows_returned=_count_rows(result) if success else 0,
            response_body=_safe_serialize(result),
        ))
    return calls


def _build_usage(copilot: EnterpriseCopilot, duration_ms: float) -> LLMUsageDTO:
    """Extract cumulative session token usage from the provider."""
    provider = copilot.supervisor.provider
    return LLMUsageDTO(
        provider=getattr(provider, "_provider_name", "unknown"),
        model=getattr(provider, "_default_model", "unknown"),
        prompt_tokens=getattr(provider, "_session_prompt_tokens", 0),
        completion_tokens=getattr(provider, "_session_completion_tokens", 0),
        total_tokens=getattr(provider, "_session_total_tokens", 0),
        latency_ms=round(getattr(provider, "_session_latency_ms", duration_ms), 2),
    )


def _build_llm_calls(copilot: EnterpriseCopilot) -> list[LLMCallTraceDTO]:
    """Convert tracked LLM traces into DTOs."""
    provider = copilot.supervisor.provider
    if not hasattr(provider, "get_llm_calls"):
        return []
    
    traces = provider.get_llm_calls()
    return [
        LLMCallTraceDTO(
            id=t.id,
            provider=t.provider,
            model=t.model,
            system_prompt=t.system_prompt,
            user_prompt=t.user_prompt,
            response=t.response,
            prompt_tokens=t.prompt_tokens,
            completion_tokens=t.completion_tokens,
            latency_ms=round(t.latency_ms, 2),
            timestamp=t.timestamp,
        )
        for t in traces
    ]


def _build_response(
    copilot: EnterpriseCopilot,
    copilot_response: Any,
    duration_ms: float,
) -> ChatResponse:
    """Convert CopilotResponse → ChatResponse DTO. Zero business logic."""
    # Strip the appended usage summary from the text — keep only the
    # formatted content before the "---" separator the copilot appends.
    raw_text: str = getattr(copilot_response, "text", "")
    response_text = raw_text.split("\n\n---\n\n")[0].strip() if "\n\n---\n\n" in raw_text else raw_text

    return ChatResponse(
        success=True,
        request_id=getattr(copilot_response, "request_id", ""),
        response=response_text,
        execution=ExecutionDTO(
            pipeline=_build_pipeline(success=True),
            workflow=_build_workflow(copilot_response),
            sap_calls=_build_sap_calls(copilot_response),
            llm_calls=_build_llm_calls(copilot),
        ),
        usage=_build_usage(copilot, duration_ms),
        duration_ms=round(duration_ms, 2),
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

from sqlalchemy import text
from llm.factory import LLMFactory

@app.get("/health", response_model=HealthResponse, tags=["System"])
async def health(db: Session = Depends(get_db)) -> HealthResponse:
    """Detailed health check for DB, SAP, and LLM."""
    # 1. DB Check
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception as e:
        db_status = f"error: {str(e)}"
        
    # 2. SAP Check (Mocked for now)
    sap_status = "ok (mocked)"
    
    # 3. LLM Check
    llm_status = "ok"
    try:
        provider = LLMFactory.create(settings.DEFAULT_PROVIDER)
        is_healthy = provider.health()
        if not is_healthy:
            llm_status = "unhealthy"
    except Exception as e:
        llm_status = f"error: {str(e)}"
        
    overall_status = "ok" if (db_status == "ok" and llm_status == "ok" and "ok" in sap_status) else "degraded"

    return HealthResponse(
        status=overall_status,
        db_status=db_status,
        sap_status=sap_status,
        llm_status=llm_status
    )


@app.get("/providers", response_model=ProvidersResponse, tags=["System"])
async def providers() -> ProvidersResponse:
    """Return all known LLM provider names."""
    return ProvidersResponse(providers=sorted(_PROVIDER_MODELS.keys()))


@app.get("/models", response_model=ModelsResponse, tags=["System"])
async def models(
    provider: str = Query("gemini", description="Provider name, e.g. 'gemini'")
) -> ModelsResponse:
    """
    Return the known model list for a given provider.

    Example: GET /models?provider=gemini
    """
    provider_key = provider.strip().lower()
    model_list = _PROVIDER_MODELS.get(provider_key, [])
    if not model_list:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown provider '{provider}'. Known providers: {sorted(_PROVIDER_MODELS.keys())}",
        )
    return ModelsResponse(provider=provider_key, models=model_list)

@app.get("/agents", response_model=AgentsResponse, tags=["System"])
async def get_agents() -> AgentsResponse:
    """Return a list of all active agents."""
    agents = [
        AgentDTO(
            id="supervisor",
            name="Supervisor",
            description="Orchestrates the workflow and delegates tasks to specialized agents.",
            tools=[],
            prompt="Analyze the user request and generate an execution plan.",
            model=settings.DEFAULT_MODEL
        ),
        AgentDTO(
            id="planner",
            name="Planner",
            description="Analyzes request complexity and refines the execution workflow.",
            tools=[],
            prompt="Given a user request, generate a sequence of step-by-step instructions.",
            model=settings.DEFAULT_MODEL
        ),
        AgentDTO(
            id="sap_agent",
            name="SAP Agent",
            description="Interacts with SAP systems to fetch data and execute operations.",
            tools=["read_sales_orders", "read_purchase_orders", "read_customers"],
            prompt="You are an expert SAP assistant. Execute the assigned step using SAP tools.",
            model=settings.DEFAULT_MODEL
        ),
        AgentDTO(
            id="formatter",
            name="Formatter",
            description="Formats the final response into professional markdown with tables.",
            tools=[],
            prompt="Format the SAP data into a professional markdown report.",
            model=settings.DEFAULT_MODEL
        )
    ]
    return AgentsResponse(agents=agents)

import json

@app.post("/chat/stream", tags=["Chat"])
async def chat_stream(request: ChatRequest, db: Session = Depends(get_db)):
    """
    Stream Copilot execution via Server-Sent Events (SSE).
    """
    t_start = time.perf_counter()
    provider_name = (request.provider or settings.LLM_PROVIDER).strip().lower()
    model_name = (request.model or "").strip() or settings.DEFAULT_MODEL or None

    repo = ConversationRepository(db)
    conv_id = request.conversation_id
    if not conv_id:
        conv = repo.create_conversation(title=request.message[:50])
        conv_id = conv.id

    repo.add_message(
        conversation_id=conv_id,
        role="user",
        content=request.message,
        provider=None,
        model=None
    )

    async def event_generator():
        try:
            copilot = EnterpriseCopilot.create(
                provider=provider_name,
                model=model_name,
            )
            
            for state in copilot.stream(request.message):
                duration_ms = (time.perf_counter() - t_start) * 1000
                
                # Mock a response object using the current GraphState
                # We can reuse _build_response if we wrap GraphState in a dummy CopilotResponse
                # Or just build ChatResponse manually.
                
                pipeline = _build_pipeline(success=True)
                # Update pipeline status based on current_node
                if state.current_node:
                    for p in pipeline:
                        if p.id == state.current_node:
                            p.status = "pending"
                        elif p.id in state.visited_nodes:
                            p.status = "completed"
                        else:
                            p.status = "pending"
                
                # Build partial text
                text = ""
                if state.formatted_response:
                    text = state.formatted_response.content
                elif state.current_node:
                    text = f"**Agent Execution:** *{state.current_node} is working...*"
                
                resp = ChatResponse(
                    success=True,
                    request_id=state.request_id,
                    response=text,
                    execution=ExecutionDTO(
                        pipeline=pipeline,
                        workflow=_build_workflow(state),
                        sap_calls=_build_sap_calls(state),
                        llm_calls=_build_llm_calls(copilot),
                    ),
                    usage=_build_usage(copilot, duration_ms),
                    duration_ms=round(duration_ms, 2),
                    conversation_id=conv_id
                )
                
                yield f"data: {resp.model_dump_json()}\n\n"
            
            # End of stream — Save final message
            if state.formatted_response:
                repo.add_message(
                    conversation_id=conv_id,
                    role="assistant",
                    content=state.formatted_response.content,
                    provider=provider_name,
                    model=model_name
                )
                
                # Send one final update to mark everything completed
                duration_ms = (time.perf_counter() - t_start) * 1000
                final_resp = ChatResponse(
                    success=True,
                    request_id=state.request_id,
                    response=state.formatted_response.content,
                    execution=ExecutionDTO(
                        pipeline=_build_pipeline(success=True),
                        workflow=_build_workflow(state),
                        sap_calls=_build_sap_calls(state),
                        llm_calls=_build_llm_calls(copilot),
                    ),
                    usage=_build_usage(copilot, duration_ms),
                    duration_ms=round(duration_ms, 2),
                    conversation_id=conv_id
                )
                yield f"data: {final_resp.model_dump_json()}\n\n"
            
            yield "data: [DONE]\n\n"

        except Exception as exc:
            duration_ms = (time.perf_counter() - t_start) * 1000
            logger.error("SSE stream failed: %s", exc, exc_info=True)
            error_msg = f"**Error:** {type(exc).__name__}: {exc}"
            
            repo.add_message(
                conversation_id=conv_id,
                role="assistant",
                content=error_msg,
                provider=provider_name,
                model=model_name
            )
            
            err_resp = ChatResponse(
                success=False,
                request_id="",
                response=error_msg,
                execution=ExecutionDTO(
                    pipeline=_build_pipeline(success=False),
                    workflow=[],
                    sap_calls=[],
                    llm_calls=[],
                ),
                usage=LLMUsageDTO(
                    provider=provider_name,
                    model=model_name or "",
                    prompt_tokens=0,
                    completion_tokens=0,
                    latency_ms=round(duration_ms, 2),
                ),
                duration_ms=round(duration_ms, 2),
                conversation_id=conv_id,
                error=error_msg
            )
            yield f"data: {err_resp.model_dump_json()}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.post("/chat", response_model=ChatResponse, tags=["Chat"])
async def chat(request: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    """
    Send a message to the Enterprise SAP AI Copilot.

    FastAPI → EnterpriseCopilot.create().run() → JSON DTOs.
    No routing, planning, or formatting logic here.
    """
    t_start = time.perf_counter()
    provider_name = (request.provider or settings.LLM_PROVIDER).strip().lower()
    model_name = (request.model or "").strip() or settings.DEFAULT_MODEL or None

    logger.info(
        "POST /chat | provider=%s model=%s message=%.60s",
        provider_name,
        model_name or "<default>",
        request.message,
    )

    repo = ConversationRepository(db)
    conv_id = request.conversation_id
    if not conv_id:
        conv = repo.create_conversation(title=request.message[:50])
        conv_id = conv.id
        
    repo.add_message(
        conversation_id=conv_id,
        role="user",
        content=request.message,
        provider=None,
        model=None
    )

    try:
        copilot = EnterpriseCopilot.create(
            provider=provider_name,
            model=model_name,
        )
        copilot_response = copilot.run(request.message)
        duration_ms = (time.perf_counter() - t_start) * 1000
        
        repo.add_message(
            conversation_id=conv_id,
            role="assistant",
            content=copilot_response.text,
            provider=provider_name,
            model=model_name
        )

        logger.info("POST /chat completed in %.0fms", duration_ms)
        resp = _build_response(copilot, copilot_response, duration_ms)
        resp.conversation_id = conv_id
        return resp

    except Exception as exc:
        duration_ms = (time.perf_counter() - t_start) * 1000
        logger.error("POST /chat failed after %.0fms: %s", duration_ms, exc, exc_info=True)
        
        error_msg = f"**Error:** {type(exc).__name__}: {exc}"
        repo.add_message(
            conversation_id=conv_id,
            role="assistant",
            content=error_msg,
            provider=provider_name,
            model=model_name
        )
        
        resp = ChatResponse(
            success=False,
            request_id="",
            response=error_msg,
            execution=ExecutionDTO(
                pipeline=_build_pipeline(success=False),
                workflow=[],
                sap_calls=[],
                llm_calls=[],
            ),
            usage=LLMUsageDTO(
                provider=provider_name,
                model=model_name or "",
                prompt_tokens=0,
                completion_tokens=0,
                latency_ms=round(duration_ms, 2),
            ),
            duration_ms=round(duration_ms, 2),
            error=f"{type(exc).__name__}: {exc}",
        )
        resp.conversation_id = conv_id
        return resp
