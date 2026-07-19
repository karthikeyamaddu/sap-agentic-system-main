"""
langgraph_runtime/state.py
==========================
Immutable state models that flow through the LangGraph runtime.
Contains NO LangGraph logic, routing logic, or business logic.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Mapping

from agents.formatter_agent import FormattedResponse
from agents.planner_agent import ExecutionWorkflow
from agents.sap_agent import ExecutionResult


@dataclass(frozen=True)
class ExecutionState:
    """Represents the execution progress of an individual agent or step."""
    completed: bool
    current_step: int
    total_steps: int
    step_results: tuple[Any, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize ExecutionState to a dictionary."""
        return {
            "completed": self.completed,
            "current_step": self.current_step,
            "total_steps": self.total_steps,
            "step_results": list(self.step_results),
        }

    def __repr__(self) -> str:
        return f"ExecutionState(completed={self.completed}, step={self.current_step}/{self.total_steps})"


@dataclass(frozen=True)
class NodeResult:
    """Represents the immutable output of a single graph node execution."""
    node_name: str
    success: bool
    duration_ms: float
    output: Any
    error: str | None = None
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        """Serialize NodeResult to a dictionary."""
        # Note: output might be a complex object, but we assume it's JSON serializable 
        # or has a to_dict() method. If not, it falls back to string representation.
        out_dict = self.output
        if hasattr(self.output, "to_dict"):
            out_dict = self.output.to_dict()
            
        return {
            "node_name": self.node_name,
            "success": self.success,
            "duration_ms": self.duration_ms,
            "output": out_dict,
            "error": self.error,
            "timestamp": self.timestamp,
        }

    def __repr__(self) -> str:
        return f"NodeResult(node='{self.node_name}', success={self.success}, duration={self.duration_ms:.1f}ms)"


@dataclass(frozen=True)
class GraphState:
    """
    The master state object that flows through the LangGraph pipeline.
    Represents the complete context and trajectory of a single user request.
    """
    request_id: str
    user_prompt: str
    metadata: Mapping[str, Any] = field(default_factory=dict)
    
    workflow: ExecutionWorkflow | None = None
    execution_result: ExecutionResult | None = None
    formatted_response: FormattedResponse | None = None
    
    current_node: str | None = None
    visited_nodes: tuple[str, ...] = field(default_factory=tuple)
    errors: tuple[str, ...] = field(default_factory=tuple)
    
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        """Serialize GraphState to a dictionary."""
        return {
            "request_id": self.request_id,
            "user_prompt": self.user_prompt,
            "metadata": dict(self.metadata),
            "workflow": self.workflow.to_dict() if self.workflow else None,
            "execution_result": self.execution_result.to_dict() if self.execution_result else None,
            "formatted_response": self.formatted_response.to_dict() if self.formatted_response else None,
            "current_node": self.current_node,
            "visited_nodes": list(self.visited_nodes),
            "errors": list(self.errors),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def __repr__(self) -> str:
        return (
            f"GraphState(request_id='{self.request_id}', "
            f"current_node='{self.current_node}', "
            f"visited={len(self.visited_nodes)})"
        )
