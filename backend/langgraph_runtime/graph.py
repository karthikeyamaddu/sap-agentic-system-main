"""
langgraph_runtime/graph.py
==========================
Orchestrates the execution of agents using LangGraph.
Responsible ONLY for wiring nodes together. Contains NO business logic.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Iterator

from agents.formatter_agent import FormatterAgent
from agents.planner_agent import PlannerAgent
from agents.sap_agent import SAPAgent
from agents.supervisor_agent import SupervisorAgent
from langgraph_runtime.state import GraphState
from llm.models import LLMRequest

try:
    from langgraph.graph import END, StateGraph
    _HAS_LANGGRAPH = True
except ImportError:
    _HAS_LANGGRAPH = False


class GraphRuntime:
    """
    Constructs and runs the LangGraph orchestration pipeline.
    Nodes delegate to existing agents; no business logic exists here.
    """

    def __init__(
        self,
        supervisor: SupervisorAgent,
        planner: PlannerAgent,
        sap_agent: SAPAgent,
        formatter: FormatterAgent,
    ) -> None:
        self.supervisor = supervisor
        self.planner = planner
        self.sap_agent = sap_agent
        self.formatter = formatter
        
        self.graph = None

        self._logger = logging.getLogger(self.__class__.__name__)
        if not self._logger.handlers:
            handler = logging.StreamHandler()
            fmt = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
            handler.setFormatter(fmt)
            self._logger.addHandler(handler)
        self._logger.setLevel(logging.INFO)

    def _node_supervisor(self, state: GraphState | dict[str, Any]) -> dict[str, Any]:
        """Delegates to SupervisorAgent."""
        state_obj = state if isinstance(state, GraphState) else GraphState(**state)
        self._logger.info(f"[{state_obj.request_id}] Graph executing Supervisor node")
        
        req = LLMRequest(
            user_prompt=state_obj.user_prompt,
            request_id=state_obj.request_id,
            metadata=state_obj.metadata
        )
        self.supervisor.plan(req)
        
        visited = list(state_obj.visited_nodes)
        visited.append("supervisor")
        
        return {
            "current_node": "supervisor",
            "visited_nodes": tuple(visited)
        }

    def _node_planner(self, state: GraphState | dict[str, Any]) -> dict[str, Any]:
        """Delegates to PlannerAgent."""
        state_obj = state if isinstance(state, GraphState) else GraphState(**state)
        self._logger.info(f"[{state_obj.request_id}] Graph executing Planner node")
        
        req = LLMRequest(
            user_prompt=state_obj.user_prompt,
            request_id=state_obj.request_id,
            metadata=state_obj.metadata
        )
        workflow = self.planner.plan(req)
        
        visited = list(state_obj.visited_nodes)
        visited.append("planner")
        
        return {
            "workflow": workflow,
            "current_node": "planner",
            "visited_nodes": tuple(visited)
        }

    def _node_sap(self, state: GraphState | dict[str, Any]) -> dict[str, Any]:
        """Delegates to SAPAgent."""
        state_obj = state if isinstance(state, GraphState) else GraphState(**state)
        self._logger.info(f"[{state_obj.request_id}] Graph executing SAP node")
        
        errors = list(state_obj.errors)
        exec_result = None
        
        if state_obj.workflow:
            exec_result = self.sap_agent.execute(state_obj.workflow)
        else:
            errors.append("No workflow provided to SAP node")
            
        visited = list(state_obj.visited_nodes)
        visited.append("sap")
        
        return {
            "execution_result": exec_result,
            "current_node": "sap",
            "visited_nodes": tuple(visited),
            "errors": tuple(errors)
        }

    def _node_formatter(self, state: GraphState | dict[str, Any]) -> dict[str, Any]:
        """Delegates to FormatterAgent."""
        state_obj = state if isinstance(state, GraphState) else GraphState(**state)
        self._logger.info(f"[{state_obj.request_id}] Graph executing Formatter node")
        
        errors = list(state_obj.errors)
        fmt_result = None
        
        if state_obj.execution_result:
            req = LLMRequest(
                user_prompt=state_obj.user_prompt,
                request_id=state_obj.request_id,
                metadata=state_obj.metadata
            )
            fmt_result = self.formatter.execute(state_obj.execution_result, req)
        else:
            errors.append("No execution_result provided to Formatter node")
            
        visited = list(state_obj.visited_nodes)
        visited.append("formatter")
        
        return {
            "formatted_response": fmt_result,
            "current_node": "formatter",
            "visited_nodes": tuple(visited),
            "errors": tuple(errors)
        }

    def compile(self) -> Any:
        """
        Builds the execution graph, registers nodes/edges, and compiles.
        """
        self._logger.info("Compiling GraphRuntime...")

        if not _HAS_LANGGRAPH:
            self._logger.warning("langgraph package not found. Using fallback mock compilation.")
            self.graph = "mocked_compiled_graph"
            return self.graph

        workflow = StateGraph(GraphState)

        # Register nodes
        workflow.add_node("supervisor", self._node_supervisor)
        workflow.add_node("planner", self._node_planner)
        workflow.add_node("sap", self._node_sap)
        workflow.add_node("formatter", self._node_formatter)

        # Register edges
        workflow.set_entry_point("supervisor")
        workflow.add_edge("supervisor", "planner")
        workflow.add_edge("planner", "sap")
        workflow.add_edge("sap", "formatter")
        workflow.add_edge("formatter", END)

        self.graph = workflow.compile()
        return self.graph

    def invoke(self, state: GraphState | dict[str, Any]) -> GraphState:
        """
        Executes the graph synchronously from start to end.
        """
        if self.graph is None:
            self.compile()

        if not _HAS_LANGGRAPH:
            self._logger.info("Using mocked invocation (sequential fallback).")
            import dataclasses
            
            # Convert to object for mocked processing
            s = state if isinstance(state, GraphState) else GraphState(**state)
            
            # Manually pipe state through nodes
            updates = self._node_supervisor(s)
            s = dataclasses.replace(s, **updates, updated_at=time.time())
            
            updates = self._node_planner(s)
            s = dataclasses.replace(s, **updates, updated_at=time.time())
            
            updates = self._node_sap(s)
            s = dataclasses.replace(s, **updates, updated_at=time.time())
            
            updates = self._node_formatter(s)
            s = dataclasses.replace(s, **updates, updated_at=time.time())
            
            return s

        res = self.graph.invoke(state)
        if isinstance(res, dict):
            return GraphState(**res)
        return res

    def stream(self, state: GraphState | dict[str, Any]) -> Iterator[GraphState]:
        """
        Streams the state transformations as the graph executes.
        """
        if self.graph is None:
            self.compile()

        if not _HAS_LANGGRAPH:
            self._logger.info("Using mocked streaming (single yield).")
            yield self.invoke(state)
            return

        for chunk in self.graph.stream(state, stream_mode="values"):
            if isinstance(chunk, dict):
                yield GraphState(**chunk)
            elif isinstance(chunk, GraphState):
                yield chunk
            else:
                yield chunk

    def visualize(self) -> str:
        """
        Returns a string representation of the graph (e.g., Mermaid syntax).
        """
        if self.graph is None:
            self.compile()

        if not _HAS_LANGGRAPH:
            return "supervisor -> planner -> sap -> formatter -> END"

        try:
            return self.graph.get_graph().draw_mermaid()
        except Exception as e:
            return f"Visualization unavailable: {e}"
