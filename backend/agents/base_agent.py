"""
agents/base_agent.py
====================
Abstract foundation for all AI agents in the Enterprise SAP AI Copilot.

Every agent inherits from BaseAgent to ensure a consistent lifecycle,
execution model, and interaction with the LLM layer. It mirrors the
adapter patterns of BaseTool and BaseLLMProvider.
"""
from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from typing import Any, Iterator

from llm.base import BaseLLMProvider
from llm.exceptions import LLMError, LLMProviderError
from llm.models import LLMRequest, LLMResponse, ModelInfo, LLMCallTrace
from llm.prompt_manager import PromptManager


class BaseAgent(ABC):
    """
    Abstract base class for all AI agents.

    Provides a standard execution lifecycle and delegates LLM operations
    to the configured BaseLLMProvider.
    """

    def __init__(
        self,
        name: str,
        description: str,
        provider: BaseLLMProvider,
        prompt_manager: PromptManager,
    ) -> None:
        self._name = name
        self._description = description
        self._provider = provider
        self._prompt_manager = prompt_manager
        
        self._logger = logging.getLogger(f"agents.{self._name}")
        self._logger.debug(f"Agent '{self._name}' initialised.")

    @property
    def name(self) -> str:
        """Return the agent's name."""
        return self._name

    @property
    def description(self) -> str:
        """Return the agent's description."""
        return self._description

    @property
    def provider(self) -> BaseLLMProvider:
        """Return the agent's LLM provider."""
        return self._provider

    @property
    def prompt_manager(self) -> PromptManager:
        """Return the agent's PromptManager."""
        return self._prompt_manager

    @abstractmethod
    def plan(self, *args: Any, **kwargs: Any) -> Any:
        """Create an execution plan based on the input."""
        pass

    @abstractmethod
    def execute(self, *args: Any, **kwargs: Any) -> Any:
        """Execute the planned steps."""
        pass

    @abstractmethod
    def run(self, *args: Any, **kwargs: Any) -> Any:
        """Main entry point orchestrating plan() and execute()."""
        pass

    # -- Prompt Helpers --

    def render_prompt(self, prompt_name: str, **kwargs: Any) -> str:
        """Render a prompt template using the agent's PromptManager.
        
        No file I/O should occur outside of the PromptManager.
        """
        try:
            return self._prompt_manager.render(prompt_name, **kwargs)
        except Exception as exc:
            self._logger.error(f"Failed to render prompt '{prompt_name}': {exc}")
            raise

    # -- LLM Delegation Helpers --

    def generate(self, request: LLMRequest) -> LLMResponse:
        """Delegate generation to the provider, with logging.
        
        Ensures only LLMError subclasses escape.
        """
        t_start = time.perf_counter()
        req_id = request.request_id
        self._logger.debug(f"[{req_id}] Generating response.")
        
        try:
            response = self._provider.generate(request)
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            
            self._provider.track_call(LLMCallTrace(
                id=req_id,
                provider=self._provider.provider_name,
                model=self._provider.default_model,
                system_prompt=request.system_prompt or "",
                user_prompt=request.user_prompt or "",
                response=response.text,
                prompt_tokens=response.usage.prompt_tokens,
                completion_tokens=response.usage.completion_tokens,
                latency_ms=elapsed_ms,
                timestamp=time.time()
            ))

            self._logger.info(
                f"[{req_id}] Generation complete in {elapsed_ms:.1f}ms "
                f"(tokens: {response.usage.total_tokens})."
            )
            return response
        except LLMError as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            self._logger.error(f"[{req_id}] Generation failed in {elapsed_ms:.1f}ms: {exc}")
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            self._logger.error(f"[{req_id}] Unexpected error in {elapsed_ms:.1f}ms: {exc}")
            raise LLMProviderError(
                f"Unexpected error in agent {self._name}: {exc}",
                provider=self._provider.provider_name,
                model=self._provider.default_model,
                request_id=req_id,
                cause=exc
            ) from exc

    def generate_json(self, request: LLMRequest) -> LLMResponse:
        """Delegate JSON generation to the provider, with logging."""
        t_start = time.perf_counter()
        req_id = request.request_id
        self._logger.debug(f"[{req_id}] Generating JSON response.")
        
        try:
            response = self._provider.generate_json(request)
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            
            self._provider.track_call(LLMCallTrace(
                id=req_id,
                provider=self._provider.provider_name,
                model=self._provider.default_model,
                system_prompt=request.system_prompt or "",
                user_prompt=request.user_prompt or "",
                response=response.text,
                prompt_tokens=response.usage.prompt_tokens,
                completion_tokens=response.usage.completion_tokens,
                latency_ms=elapsed_ms,
                timestamp=time.time()
            ))

            self._logger.info(
                f"[{req_id}] JSON Generation complete in {elapsed_ms:.1f}ms "
                f"(tokens: {response.usage.total_tokens})."
            )
            return response
        except LLMError as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            self._logger.error(f"[{req_id}] JSON Generation failed in {elapsed_ms:.1f}ms: {exc}")
            raise
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            self._logger.error(f"[{req_id}] Unexpected JSON error in {elapsed_ms:.1f}ms: {exc}")
            raise LLMProviderError(
                f"Unexpected error in agent {self._name}: {exc}",
                provider=self._provider.provider_name,
                model=self._provider.default_model,
                request_id=req_id,
                cause=exc
            ) from exc

    # -- Capability Helpers --
    
    def health(self) -> bool:
        """Return True if the underlying provider is healthy."""
        return self._provider.health()

    def supports_json(self) -> bool:
        """Return True if the underlying provider supports JSON mode."""
        return self._provider.supports_json()

    def supports_streaming(self) -> bool:
        """Return True if the underlying provider supports streaming."""
        return self._provider.supports_streaming()

    def supports_tools(self) -> bool:
        """Return True if the underlying provider supports tool calls."""
        return self._provider.supports_tools()

    def supports_vision(self) -> bool:
        """Return True if the underlying provider supports vision."""
        return self._provider.supports_vision()

    def model_info(self) -> ModelInfo:
        """Return static metadata for the configured model."""
        return self._provider.model_info()

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} name={self._name!r} provider={self._provider.provider_name}>"
