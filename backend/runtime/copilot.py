"""
runtime/copilot.py
==================
EnterpriseCopilot is the single public entry point of the entire AI system.
It completely coordinates the execution pipeline across all distinct agents.
"""
from __future__ import annotations

import logging
import os
import time
import uuid
from dataclasses import dataclass, field, fields
from typing import Any, Mapping, Iterator

from agents.formatter_agent import FormatType, FormattedResponse, FormatterAgent
from agents.planner_agent import Complexity, ExecutionStep, ExecutionWorkflow, PlannerAgent
from agents.sap_agent import ExecutionResult, ExecutionStepResult, SAPAgent
from agents.supervisor_agent import SupervisorAgent
from langgraph_runtime.graph import GraphRuntime
from langgraph_runtime.state import GraphState
from llm.factory import LLMFactory
from llm.models import GenerationConfig, LLMRequest
from llm.prompt_manager import PromptManager


@dataclass(frozen=True)
class CopilotResponse:
    """Immutable aggregate response representing an entire Copilot interaction."""
    request_id: str
    formatted_response: FormattedResponse
    execution_result: ExecutionResult
    workflow: ExecutionWorkflow
    duration_ms: float
    timestamp: float = field(default_factory=time.time)

    @property
    def text(self) -> str:
        """Return the final user-facing text content."""
        return self.formatted_response.content

    def to_dict(self) -> dict[str, Any]:
        """Serialize CopilotResponse to a dictionary."""
        return {
            "request_id": self.request_id,
            "text": self.text,
            "formatted_response": self.formatted_response.to_dict(),
            "execution_result": self.execution_result.to_dict(),
            "workflow": self.workflow.to_dict(),
            "duration_ms": self.duration_ms,
            "timestamp": self.timestamp,
        }


class EnterpriseCopilot:
    """
    Orchestrates the complete execution pipeline for the Enterprise SAP AI Copilot.
    Contains strictly routing and coordination logic.
    """

    def __init__(
        self,
        supervisor: SupervisorAgent,
        planner: PlannerAgent,
        sap_agent: SAPAgent,
        formatter: FormatterAgent,
    ) -> None:
        """
        Supports dependency injection of all required agent instances.
        """
        self.supervisor = supervisor
        self.planner = planner
        self.sap_agent = sap_agent
        self.formatter = formatter
        
        self.graph_runtime = GraphRuntime(
            supervisor=self.supervisor,
            planner=self.planner,
            sap_agent=self.sap_agent,
            formatter=self.formatter
        )
        
        self._logger = logging.getLogger(self.__class__.__name__)
        # Ensure logger has a handler if it doesn't already
        if not self._logger.handlers:
            handler = logging.StreamHandler()
            formatter_log = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
            handler.setFormatter(formatter_log)
            self._logger.addHandler(handler)
        self._logger.setLevel(logging.INFO)

    @classmethod
    def create(
        cls,
        *,
        provider: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        generation_config: GenerationConfig | None = None,
        prompt_manager: PromptManager | None = None,
        tools: list[Any] | None = None,
    ) -> "EnterpriseCopilot":
        """
        Build a ready-to-run copilot from environment or explicit provider settings.
        """
        _ensure_builtin_provider_registration()

        pm = prompt_manager or PromptManager()
        provider_name = (provider or os.environ.get("LLM_PROVIDER", "gemini")).strip()
        model_name = model or os.environ.get("LLM_MODEL", "").strip() or None

        llm_provider = LLMFactory.create(
            provider_name,
            model=model_name,
            api_key=api_key,
            generation_config=generation_config,
            prompt_manager=pm,
        )

        supervisor = SupervisorAgent(provider=llm_provider, prompt_manager=pm)
        planner = PlannerAgent(provider=llm_provider, prompt_manager=pm)
        sap_agent = SAPAgent(provider=llm_provider, prompt_manager=pm, tools=tools)
        formatter = FormatterAgent(provider=llm_provider, prompt_manager=pm)

        return cls(
            supervisor=supervisor,
            planner=planner,
            sap_agent=sap_agent,
            formatter=formatter,
        )

    def run(self, user_prompt: str, metadata: Mapping[str, Any] | None = None) -> CopilotResponse:
        """
        Executes the entire Copilot pipeline for a user request.
        
        Flow: Supervisor -> Planner -> SAP -> Formatter
        """
        t_start = time.perf_counter()
        req_id = str(uuid.uuid4())
        safe_meta = metadata or {}
        
        self._logger.info(f"[{req_id}] Copilot run started. Prompt: '{user_prompt[:60]}'")
        
        initial_state = GraphState(
            request_id=req_id,
            user_prompt=user_prompt,
            metadata=safe_meta
        )
        
        self._logger.info(f"[{req_id}] Invoking GraphRuntime pipeline...")
        final_state = _coerce_graph_state(self.graph_runtime.invoke(initial_state))
        
        duration = (time.perf_counter() - t_start) * 1000
        self._logger.info(f"[{req_id}] Copilot run completed successfully in {duration:.1f}ms.")
        
        if not final_state.formatted_response or not final_state.execution_result or not final_state.workflow:
            raise RuntimeError(f"[{req_id}] Graph execution failed to populate all required response fields. Errors: {final_state.errors}")
            
        usage_summary = self.supervisor.provider.get_usage_summary()
        new_content = final_state.formatted_response.content + "\n\n---\n\n" + usage_summary
        
        new_fr = FormattedResponse(
            request_id=final_state.formatted_response.request_id,
            format=final_state.formatted_response.format,
            content=new_content,
            sections=final_state.formatted_response.sections,
            metadata=final_state.formatted_response.metadata,
            timestamp=final_state.formatted_response.timestamp
        )
            
        return CopilotResponse(
            request_id=req_id,
            formatted_response=new_fr,
            execution_result=final_state.execution_result,
            workflow=final_state.workflow,
            duration_ms=duration
        )

    def stream(self, user_prompt: str, metadata: Mapping[str, Any] | None = None) -> Iterator[GraphState]:
        """
        Executes the Copilot pipeline and streams state changes as SSE events.
        """
        req_id = str(uuid.uuid4())
        safe_meta = metadata or {}
        
        self._logger.info(f"[{req_id}] Copilot stream started. Prompt: '{user_prompt[:60]}'")
        
        initial_state = GraphState(
            request_id=req_id,
            user_prompt=user_prompt,
            metadata=safe_meta
        )
        
        for state in self.graph_runtime.stream(initial_state):
            yield state
            
        self._logger.info(f"[{req_id}] Copilot stream completed.")
def _coerce_graph_state(value: GraphState | Mapping[str, Any]) -> GraphState:
    """Normalize LangGraph dict output into the runtime's GraphState model."""
    if isinstance(value, GraphState):
        return value
    if not isinstance(value, Mapping):
        raise TypeError(f"GraphRuntime returned unsupported state type: {type(value).__name__}")

    allowed = {f.name for f in fields(GraphState)}
    data = {key: val for key, val in dict(value).items() if key in allowed}
    data["workflow"] = _coerce_workflow(data.get("workflow"))
    data["execution_result"] = _coerce_execution_result(data.get("execution_result"))
    data["formatted_response"] = _coerce_formatted_response(data.get("formatted_response"))
    return GraphState(**data)


def _coerce_workflow(value: Any) -> ExecutionWorkflow | None:
    if value is None or isinstance(value, ExecutionWorkflow):
        return value
    if not isinstance(value, Mapping):
        raise TypeError(f"Invalid workflow state type: {type(value).__name__}")

    steps = tuple(_coerce_execution_step(step) for step in value.get("steps", ()))
    raw_complexity = value.get("estimated_complexity", Complexity.UNKNOWN)
    try:
        complexity = raw_complexity if isinstance(raw_complexity, Complexity) else Complexity(raw_complexity)
    except ValueError:
        complexity = Complexity.UNKNOWN

    return ExecutionWorkflow(
        request_id=value.get("request_id", ""),
        steps=steps,
        estimated_step_count=value.get("estimated_step_count", len(steps)),
        estimated_complexity=complexity,
        timestamp=value.get("timestamp", time.time()),
    )


def _coerce_execution_step(value: Any) -> ExecutionStep:
    if isinstance(value, ExecutionStep):
        return value
    if not isinstance(value, Mapping):
        raise TypeError(f"Invalid execution step type: {type(value).__name__}")

    return ExecutionStep(
        step_id=value.get("step_id", ""),
        title=value.get("title", ""),
        description=value.get("description", ""),
        target_agent=value.get("target_agent", ""),
        inputs=tuple(value.get("inputs", ())),
        outputs=tuple(value.get("outputs", ())),
        depends_on=tuple(value.get("depends_on", ())),
        metadata=value.get("metadata", {}),
    )


def _coerce_execution_result(value: Any) -> ExecutionResult | None:
    if value is None or isinstance(value, ExecutionResult):
        return value
    if not isinstance(value, Mapping):
        raise TypeError(f"Invalid execution_result state type: {type(value).__name__}")

    workflow = _coerce_workflow(value.get("workflow"))
    if workflow is None:
        workflow = ExecutionWorkflow(
            request_id=value.get("request_id", ""),
            steps=(),
            estimated_step_count=0,
            estimated_complexity=Complexity.UNKNOWN,
        )

    return ExecutionResult(
        request_id=value.get("request_id", ""),
        workflow=workflow,
        step_results=tuple(_coerce_step_result(item) for item in value.get("step_results", ())),
        successful_steps=value.get("successful_steps", 0),
        failed_steps=value.get("failed_steps", 0),
        duration_ms=value.get("duration_ms", 0.0),
        timestamp=value.get("timestamp", time.time()),
    )


def _coerce_step_result(value: Any) -> ExecutionStepResult:
    if isinstance(value, ExecutionStepResult):
        return value
    if not isinstance(value, Mapping):
        raise TypeError(f"Invalid execution step result type: {type(value).__name__}")

    return ExecutionStepResult(
        step_id=value.get("step_id", ""),
        target_agent=value.get("target_agent", ""),
        operation=value.get("operation", ""),
        success=value.get("success", False),
        result=value.get("result"),
        error=value.get("error"),
        duration_ms=value.get("duration_ms", 0.0),
    )


def _coerce_formatted_response(value: Any) -> FormattedResponse | None:
    if value is None or isinstance(value, FormattedResponse):
        return value
    if not isinstance(value, Mapping):
        raise TypeError(f"Invalid formatted_response state type: {type(value).__name__}")

    raw_format = value.get("format", FormatType.MARKDOWN)
    try:
        fmt = raw_format if isinstance(raw_format, FormatType) else FormatType(raw_format)
    except ValueError:
        fmt = FormatType.MARKDOWN

    return FormattedResponse(
        request_id=value.get("request_id", ""),
        format=fmt,
        content=value.get("content", ""),
        sections=tuple(value.get("sections", ())),
        metadata=value.get("metadata", {}),
        timestamp=value.get("timestamp", time.time()),
    )


def _ensure_builtin_provider_registration() -> None:
    """Import optional providers so their self-registration hooks run."""
    try:
        import llm.providers.groq  # noqa: F401
    except Exception:
        pass

    try:
        import llm.providers.openrouter  # noqa: F401
    except Exception:
        pass
