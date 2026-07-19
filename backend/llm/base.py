"""
llm/base.py
===========
Abstract base class for every LLM provider adapter.

This is the LLM Runtime Layer's equivalent of ``sap_tools/base.py``.
Every provider (Gemini, Groq, OpenRouter, HuggingFace, Anthropic,
Mistral, local models) must subclass :class:`BaseLLMProvider` and
implement the four abstract methods.  No provider-specific logic,
no SDK imports, and no network code belong here.

Design Principles
-----------------
- Pure Python, zero external dependencies, zero SDK imports.
- Mirrors the structure and quality of ``sap_tools/base.py``.
- ``BaseLLMProvider`` is an ABC — it cannot be instantiated directly.
- The constructor stores configuration; no network calls are made.
- All helper predicates delegate to :meth:`model_info` — capability
  knowledge lives in one place.
- No mutable default arguments anywhere.

Dependency position::

    llm/exceptions.py   (leaf)
    llm/models.py       (leaf)
    llm/prompt_manager.py
    llm/base.py         ← YOU ARE HERE
         ↑
    llm/providers/gemini.py
    llm/providers/groq.py
    llm/providers/openrouter.py
    llm/providers/huggingface.py
         ↑
    llm/runtime.py
         ↑
    agents/supervisor.py
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any, Generator, Iterator

from llm.models import (
    GenerationConfig,
    LLMRequest,
    LLMResponse,
    ModelInfo,
    TokenUsage,
)
from llm.prompt_manager import PromptManager

logger = logging.getLogger(__name__)


class BaseLLMProvider(ABC):
    """Abstract base class that every LLM provider adapter must implement.

    Subclasses inherit this class and implement:

    * :meth:`generate`       — synchronous text generation
    * :meth:`generate_json`  — structured JSON generation
    * :meth:`stream`         — streaming token generation
    * :meth:`health`         — provider availability check
    * :meth:`model_info`     — model metadata

    The base class supplies non-abstract helpers that delegate to
    :meth:`model_info` so all capability queries are consistent across
    every provider.

    Parameters
    ----------
    provider_name:
        Short identifier for the provider, e.g. ``"gemini"``,
        ``"groq"``, ``"openrouter"``.  Used in logging and in
        :meth:`__repr__`.
    default_model:
        The model identifier used when no model is specified in the
        :class:`~llm.models.LLMRequest`.  E.g. ``"gemini-1.5-flash"``.
    default_config:
        Default :class:`~llm.models.GenerationConfig` applied when the
        request does not supply its own.  Defaults to
        ``GenerationConfig()`` (all defaults).
    prompt_manager:
        Optional shared :class:`~llm.prompt_manager.PromptManager`
        instance.  Providers may use this to pre-render prompts before
        forwarding the request to the SDK.  ``None`` when not required.

    Examples
    --------
    Minimal concrete subclass (for testing or local models)::

        class EchoProvider(BaseLLMProvider):
            def generate(self, request):
                return LLMResponse(
                    text=request.user_prompt,
                    provider=self.provider_name,
                    model=self._default_model,
                    finish_reason=FinishReason.STOP,
                    usage=TokenUsage(),
                    latency_ms=0.0,
                    request_id=request.request_id,
                )
            def generate_json(self, request):
                return self.generate(request)
            def stream(self, request):
                yield self.generate(request)
            def health(self):
                return True
            def model_info(self):
                return ModelInfo(
                    provider=self.provider_name,
                    model=self._default_model,
                    display_name="Echo",
                    context_window=1_000_000,
                    max_output_tokens=8192,
                    supports_streaming=True,
                    supports_json=True,
                )
    """

    def __init__(
        self,
        provider_name: str,
        default_model: str,
        default_config: GenerationConfig | None = None,
        prompt_manager: PromptManager | None = None,
    ) -> None:
        if not provider_name or not provider_name.strip():
            raise ValueError("provider_name must be a non-empty string.")
        if not default_model or not default_model.strip():
            raise ValueError("default_model must be a non-empty string.")

        self._provider_name: str = provider_name.strip()
        self._default_model: str = default_model.strip()
        self._default_config: GenerationConfig = (
            default_config if default_config is not None else GenerationConfig()
        )
        self._prompt_manager: PromptManager | None = prompt_manager

        self._session_prompt_tokens: int = 0
        self._session_completion_tokens: int = 0
        self._session_total_tokens: int = 0
        self._session_latency_ms: float = 0.0
        self._session_llm_calls: list[Any] = []

        logger.debug(
            "BaseLLMProvider initialised: provider=%s model=%s",
            self._provider_name,
            self._default_model,
        )

    # ------------------------------------------------------------------
    # Abstract methods — every subclass must implement these
    # ------------------------------------------------------------------

    @abstractmethod
    def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate a text response for the given request.

        This is the primary synchronous generation method.  The
        implementation must:

        1. Convert *request* into the provider's SDK call format.
        2. Execute the SDK call.
        3. Normalise the SDK response into an :class:`~llm.models.LLMResponse`.
        4. Catch all SDK exceptions and re-raise as
           :class:`~llm.exceptions.LLMError` subclasses.

        Parameters
        ----------
        request:
            The immutable :class:`~llm.models.LLMRequest` to fulfil.

        Returns
        -------
        LLMResponse
            Normalised, provider-independent response.

        Raises
        ------
        LLMError
            Any LLM layer exception.  Never raises provider SDK exceptions.
        """

    @abstractmethod
    def generate_json(self, request: LLMRequest) -> LLMResponse:
        """Generate a structured JSON response.

        Implementations should activate the provider's native JSON mode
        (e.g. Gemini ``response_mime_type="application/json"``, Groq
        ``response_format={"type": "json_object"}``).

        This method must NOT parse the JSON — the returned
        :attr:`~llm.models.LLMResponse.text` is the raw JSON string.
        Callers are responsible for deserialisation.

        Parameters
        ----------
        request:
            The :class:`~llm.models.LLMRequest` to fulfil.  The
            implementation may internally override
            ``request.generation_config.response_format`` to
            ``ResponseFormat.JSON``.

        Returns
        -------
        LLMResponse
            Response whose ``text`` field contains raw JSON.

        Raises
        ------
        LLMError
        LLMUnsupportedFeatureError
            When the model does not support JSON mode.
        """

    @abstractmethod
    def stream(
        self,
        request: LLMRequest,
    ) -> Iterator[LLMResponse]:
        """Stream response chunks as they are generated.

        Each yielded :class:`~llm.models.LLMResponse` represents a
        partial token chunk.  The final chunk typically has
        :attr:`~llm.models.FinishReason.STOP` as its finish reason and
        carries the full :class:`~llm.models.TokenUsage`.

        Parameters
        ----------
        request:
            The :class:`~llm.models.LLMRequest` to fulfil.

        Yields
        ------
        LLMResponse
            Partial response chunks.

        Raises
        ------
        LLMError
        LLMUnsupportedFeatureError
            When the model does not support streaming.
        """

    @abstractmethod
    def health(self) -> bool:
        """Check whether the provider is reachable and responsive.

        Implementations may make a lightweight API call (e.g. listing
        available models) or simply return ``True`` if no check is
        possible without an expensive call.

        This method must NOT raise exceptions — it should return
        ``False`` on any error.

        Returns
        -------
        bool
            ``True`` when the provider is available.
        """

    @abstractmethod
    def model_info(self) -> ModelInfo:
        """Return metadata for the currently configured model.

        The returned :class:`~llm.models.ModelInfo` instance is used by
        all capability helper methods.  Implementations should return a
        cached instance — this method may be called frequently.

        Returns
        -------
        ModelInfo
            Immutable description of the provider's active model.
        """

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def provider_name(self) -> str:
        """Short provider identifier, e.g. ``"gemini"``."""
        return self._provider_name

    @property
    def default_model(self) -> str:
        """Default model identifier used when the request does not specify one."""
        return self._default_model

    @property
    def default_config(self) -> GenerationConfig:
        """Default :class:`~llm.models.GenerationConfig` for this provider."""
        return self._default_config

    @property
    def prompt_manager(self) -> PromptManager | None:
        """Shared :class:`~llm.prompt_manager.PromptManager`, or ``None``."""
        return self._prompt_manager

    # ------------------------------------------------------------------
    # Capability helpers — all delegate to model_info()
    # ------------------------------------------------------------------

    def supports_json(self) -> bool:
        """Check whether the active model natively supports JSON generation."""
        return self.model_info().supports_json

    # ------------------------------------------------------------------
    # Usage Tracking
    # ------------------------------------------------------------------

    def track_usage(self, usage: TokenUsage | None, latency_ms: float) -> None:
        """Accumulate usage statistics for the current session.
        
        Called automatically by provider adapters upon receiving an
        LLM response.
        """
        if usage is not None:
            self._session_prompt_tokens += usage.prompt_tokens or 0
            self._session_completion_tokens += usage.completion_tokens or 0
            self._session_total_tokens += usage.total_tokens or 0
        self._session_latency_ms += latency_ms

    def get_usage_summary(self) -> str:
        """Return a formatted markdown summary of cumulative token usage."""
        latency_str = f"{self._session_latency_ms:.1f}ms"
        if self._session_latency_ms > 1000:
            latency_str = f"{self._session_latency_ms / 1000:.2f}s"
            
        return (
            "**LLM Usage Summary**\n"
            f"- Provider: {self.provider_name}\n"
            f"- Model: {self.default_model}\n"
            f"- Prompt Tokens: {self._session_prompt_tokens}\n"
            f"- Completion Tokens: {self._session_completion_tokens}\n"
            f"- Total Tokens: {self._session_total_tokens}\n"
            f"- Latency: {latency_str}"
        )

    def track_call(self, trace: Any) -> None:
        """Store an LLMCallTrace for analytics."""
        self._session_llm_calls.append(trace)

    def get_llm_calls(self) -> list[Any]:
        """Return the collected LLM call traces."""
        return self._session_llm_calls

    def supports_streaming(self) -> bool:
        """Return ``True`` when the current model supports streaming.

        Delegates to :attr:`~llm.models.ModelInfo.supports_streaming`.
        """
        return self.model_info().supports_streaming

    def supports_tools(self) -> bool:
        """Return ``True`` when the current model supports tool/function calling.

        Delegates to :attr:`~llm.models.ModelInfo.supports_tools`.
        """
        return self.model_info().supports_tools

    def supports_vision(self) -> bool:
        """Return ``True`` when the current model supports vision (image) input.

        Delegates to :attr:`~llm.models.ModelInfo.supports_vision`.
        """
        return self.model_info().supports_vision

    def supports_embeddings(self) -> bool:
        """Return ``True`` when the current model produces embedding vectors.

        Delegates to :attr:`~llm.models.ModelInfo.supports_embeddings`.
        """
        return self.model_info().supports_embeddings

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}("
            f"provider={self._provider_name!r}, "
            f"model={self._default_model!r})"
        )


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "BaseLLMProvider",
]
