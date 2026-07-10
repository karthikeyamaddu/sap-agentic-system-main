"""
agents/formatter_agent.py
=========================
The FormatterAgent converts raw ExecutionResult objects (containing raw
OData JSON) into clean, enterprise-grade responses suitable for end users.

It performs NO planning, NO SAP execution, and NO routing.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from agents.base_agent import BaseAgent
from agents.sap_agent import ExecutionResult
from llm.base import BaseLLMProvider
from llm.models import FinishReason, GenerationConfig, LLMRequest, LLMResponse, ResponseFormat, TokenUsage
from llm.prompt_manager import PromptManager


class FormatType(str, Enum):
    """Supported output formats."""
    MARKDOWN = "markdown"
    PLAIN_TEXT = "plain_text"
    JSON = "json"
    SUMMARY = "summary"
    TABLE = "table"


@dataclass(frozen=True)
class FormattedResponse:
    """Immutable final formatted response."""
    request_id: str
    format: FormatType
    content: str
    sections: tuple[str, ...]
    metadata: Mapping[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary."""
        return {
            "request_id": self.request_id,
            "format": self.format.value,
            "content": self.content,
            "sections": list(self.sections),
            "metadata": dict(self.metadata),
            "timestamp": self.timestamp,
        }


class FormatterAgent(BaseAgent):
    """
    Converts raw ExecutionResult JSON payloads into human-readable text,
    markdown, summary tables, or clean JSON structures.
    """

    def __init__(
        self,
        provider: BaseLLMProvider,
        prompt_manager: PromptManager,
    ) -> None:
        super().__init__(
            name="formatter",
            description="Formats raw SAP execution results into clean enterprise responses.",
            provider=provider,
            prompt_manager=prompt_manager,
        )

    def plan(self, request: LLMRequest, *args: Any, **kwargs: Any) -> Any:
        """FormatterAgent performs NO planning."""
        raise NotImplementedError("FormatterAgent performs NO planning.")

    def execute(
        self,
        result: ExecutionResult,
        original_request: LLMRequest,
        format_type: FormatType = FormatType.MARKDOWN,
        *args: Any,
        **kwargs: Any
    ) -> FormattedResponse:
        """
        Generate a formatted response from the ExecutionResult.
        Delegates the formatting logic to the BaseLLMProvider.
        """
        t_start = time.perf_counter()
        req_id = result.request_id
        self._logger.info(f"[{req_id}] FormatterAgent starting execution (format: {format_type.name}).")

        try:
            system_prompt = self.render_prompt(
                "formatter_prompt",
                format_type=format_type.value,
                user_intent=original_request.user_prompt
            )
        except Exception:
            # Fallback for mocking/testing without real templates
            system_prompt = (
                f"You are the FormatterAgent. Format the provided raw JSON data "
                f"as {format_type.value} based on the user's intent: "
                f"'{original_request.user_prompt}'."
            )

        # Convert execution result into raw context string
        # using a safe serialization in case objects lack to_dict or are complex
        try:
            raw_context = json.dumps(result.to_dict())
        except Exception:
            raw_context = str(result)

        format_config = GenerationConfig()
        if format_type == FormatType.JSON:
            format_config = GenerationConfig(response_format=ResponseFormat.JSON)

        fmt_req = LLMRequest(
            user_prompt=raw_context,
            system_prompt=system_prompt,
            request_id=req_id,
            generation_config=format_config,
            metadata=original_request.metadata,
        )

        # Perform the actual formatting with the LLM
        if format_type == FormatType.JSON:
            resp = self.generate_json(fmt_req)
        else:
            resp = self.generate(fmt_req)

        generated_text = resp.text or ""
        
        # Simple extraction of sections if it's markdown
        sections = []
        if generated_text:
            lines = generated_text.splitlines()
            current_section = []
            for line in lines:
                if line.startswith("#"):
                    if current_section:
                        sections.append("\n".join(current_section).strip())
                        current_section = []
                current_section.append(line)
            if current_section:
                sections.append("\n".join(current_section).strip())

        elapsed_ms = (time.perf_counter() - t_start) * 1000
        self._logger.info(f"[{req_id}] Formatting complete in {elapsed_ms:.1f}ms. Generated {len(sections)} sections.")

        tokens_used = resp.usage.total_tokens if resp.usage else 0

        return FormattedResponse(
            request_id=req_id,
            format=format_type,
            content=generated_text,
            sections=tuple(sections),
            metadata={"latency_ms": elapsed_ms, "tokens_used": tokens_used},
        )

    def run(self, result_or_request: ExecutionResult | LLMRequest, *args: Any, **kwargs: Any) -> FormattedResponse | LLMResponse:
        """
        Main entry point.
        Receives an ExecutionResult (direct) or LLMRequest containing serialized ExecutionResult.
        """
        # Read optional kwargs
        format_type_arg = kwargs.get("format_type", FormatType.MARKDOWN)

        # Form 1: Direct ExecutionResult ingestion (as requested in "RUN() Receive ExecutionResult.")
        if isinstance(result_or_request, ExecutionResult):
            req_id = result_or_request.request_id
            self._logger.info(f"[{req_id}] FormatterAgent run() received ExecutionResult directly.")
            dummy_req = LLMRequest(user_prompt="Format the data", request_id=req_id)
            return self.execute(result_or_request, dummy_req, format_type_arg)

        # Form 2: LLMRequest containing raw JSON (Standard BaseAgent signature)
        elif isinstance(result_or_request, LLMRequest):
            req_id = result_or_request.request_id
            self._logger.info(f"[{req_id}] FormatterAgent run() received LLMRequest. Parsing ExecutionResult...")

            try:
                # Reconstruct a dummy execution result to fulfill signature
                # In a real system, the Supervisor might pass the ExecutionResult via metadata
                if result_or_request.metadata and "execution_result" in result_or_request.metadata:
                    result_obj = result_or_request.metadata["execution_result"]
                else:
                    data = json.loads(result_or_request.user_prompt)
                    
                    from agents.planner_agent import ExecutionWorkflow, Complexity
                    wf = ExecutionWorkflow(
                        request_id=req_id,
                        steps=(),
                        estimated_step_count=0,
                        estimated_complexity=Complexity.UNKNOWN
                    )
                    
                    result_obj = ExecutionResult(
                        request_id=data.get("request_id", req_id),
                        workflow=wf,
                        step_results=(),
                        successful_steps=data.get("successful_steps", 0),
                        failed_steps=data.get("failed_steps", 0),
                        duration_ms=data.get("duration_ms", 0.0)
                    )

                # Execute format
                formatted = self.execute(result_obj, result_or_request, format_type_arg)

                # Return as LLMResponse
                return LLMResponse(
                    text=json.dumps(formatted.to_dict()),
                    model=self._provider.default_model,
                    provider=self._provider.provider_name,
                    request_id=req_id,
                    finish_reason=FinishReason.STOP,
                    usage=TokenUsage(),
                    latency_ms=0.0
                )

            except Exception as e:
                self._logger.error(f"[{req_id}] Failed to parse ExecutionResult from request: {e}")
                return LLMResponse(
                    text=f"FormatterAgent Error: {e}",
                    model=self._provider.default_model,
                    provider=self._provider.provider_name,
                    request_id=req_id,
                    finish_reason=FinishReason.ERROR,
                    usage=TokenUsage(),
                    latency_ms=0.0
                )
        else:
            raise TypeError("FormatterAgent.run() expects LLMRequest or ExecutionResult.")
