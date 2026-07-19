
"""
llm/models.py
=============
Provider-independent, immutable value objects for the LLM Runtime Layer.

Every provider adapter converts its SDK-specific request/response types
into these models.  No provider SDK object ever escapes the adapter —
the rest of the system exclusively uses the types defined here.

Design Principles
-----------------
- Pure Python, zero external dependencies, zero provider SDK imports.
- All dataclasses are ``frozen=True`` — fully immutable and hashable.
- ``tuple`` is used instead of ``list`` for all multi-value fields to
  preserve immutability and hashability.
- Every model provides ``to_dict()`` that is JSON-serialisable.
- ``created_at`` timestamps are auto-generated in UTC.
- Mirrors the quality of ``SAPResponseResult``, ``Query``, and
  ``RegistryEntry`` from the SAP Tool Layer.

Dependency position::

    llm/exceptions.py   (leaf)
    llm/models.py       ← YOU ARE HERE  (leaf — no internal deps)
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

import datetime
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------


class ResponseFormat(str, Enum):
    """The format the LLM should use for its response.

    Attributes
    ----------
    TEXT:
        Plain text response (default for most use cases).
    JSON:
        Structured JSON response.  The model is instructed to output
        valid JSON.  Use ``GenerationConfig.json_schema`` to constrain
        the shape.
    MARKDOWN:
        Markdown-formatted text.  Useful for documentation generation
        or rich display in UIs.
    STRUCTURED:
        Provider-specific structured output (e.g. Gemini response
        schema, OpenAI structured outputs).  Requires
        ``GenerationConfig.json_schema`` to be set.
    """

    TEXT       = "text"
    JSON       = "json"
    MARKDOWN   = "markdown"
    STRUCTURED = "structured"


class FinishReason(str, Enum):
    """The reason the model stopped generating tokens.

    Attributes
    ----------
    STOP:
        The model reached a natural stopping point (end-of-response or
        a stop sequence was matched).
    MAX_TOKENS:
        The maximum number of output tokens was reached before the model
        finished naturally.
    SAFETY:
        The response was blocked by the provider's safety filters.
    TOOL_CALL:
        The model is requesting a tool / function call.
    ERROR:
        Generation ended due to an error.
    UNKNOWN:
        The finish reason was not provided or is not recognised.
    """

    STOP       = "stop"
    MAX_TOKENS = "max_tokens"
    SAFETY     = "safety"
    TOOL_CALL  = "tool_call"
    ERROR      = "error"
    UNKNOWN    = "unknown"


# ---------------------------------------------------------------------------
# LLMCallTrace
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LLMCallTrace:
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


# ---------------------------------------------------------------------------
# TokenUsage
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TokenUsage:
    """Immutable record of token consumption for a single LLM request.

    Provider adapters populate this from the provider's usage object.
    Fields that the provider does not return are set to ``0`` by default.

    Attributes
    ----------
    prompt_tokens:
        Number of tokens in the input prompt.
    completion_tokens:
        Number of tokens in the generated response.
    total_tokens:
        Sum of ``prompt_tokens`` and ``completion_tokens``.  Providers
        that do not return this value explicitly will have it computed
        automatically.
    cache_read_tokens:
        Tokens read from the provider's prompt cache (e.g. Gemini
        context caching, Anthropic prompt caching).  ``0`` when not
        applicable.
    cache_write_tokens:
        Tokens written to the provider's prompt cache.  ``0`` when not
        applicable.
    """

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __post_init__(self) -> None:
        """Auto-compute ``total_tokens`` when it is zero but the parts are not."""
        if self.total_tokens == 0 and (
            self.prompt_tokens > 0 or self.completion_tokens > 0
        ):
            # Use object.__setattr__ because the dataclass is frozen
            object.__setattr__(
                self,
                "total_tokens",
                self.prompt_tokens + self.completion_tokens,
            )

    def to_dict(self) -> dict[str, int]:
        """Return a JSON-serialisable dict of all token counts.

        Returns
        -------
        dict[str, int]
        """
        return {
            "prompt_tokens":      self.prompt_tokens,
            "completion_tokens":  self.completion_tokens,
            "total_tokens":       self.total_tokens,
            "cache_read_tokens":  self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
        }

    def __repr__(self) -> str:
        return (
            f"TokenUsage("
            f"prompt={self.prompt_tokens}, "
            f"completion={self.completion_tokens}, "
            f"total={self.total_tokens})"
        )


# ---------------------------------------------------------------------------
# GenerationConfig
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GenerationConfig:
    """Immutable generation parameters sent to the LLM provider.

    All fields have sensible defaults so callers only need to specify
    the parameters they wish to override.

    Attributes
    ----------
    temperature:
        Sampling temperature in the range ``[0.0, 2.0]``.  Lower values
        produce more deterministic output; higher values produce more
        creative output.  Defaults to ``0.7``.
    top_p:
        Nucleus sampling probability mass.  The model considers only
        the smallest set of tokens whose cumulative probability exceeds
        *top_p*.  ``None`` defers to provider default.
    top_k:
        Top-K sampling — the number of highest-probability tokens to
        sample from.  ``None`` defers to provider default.
    max_output_tokens:
        Maximum number of tokens to generate.  ``None`` defers to
        provider default (usually the model's context limit).
    candidate_count:
        Number of independent completion candidates to generate.
        Most agents only need ``1`` (the default).
    stop_sequences:
        Tuple of strings at which token generation stops.  Empty tuple
        means no additional stop sequences beyond the model's built-ins.
    response_format:
        Requested output format.  Defaults to :attr:`ResponseFormat.TEXT`.
    json_schema:
        JSON schema dict constraining the output when *response_format*
        is :attr:`ResponseFormat.JSON` or
        :attr:`ResponseFormat.STRUCTURED`.  ``None`` when unconstrained.
    stream:
        When ``True``, the provider should stream tokens incrementally.
        The runtime must handle streaming separately.  Defaults to
        ``False``.
    seed:
        Optional seed for reproducible sampling.  ``None`` defers to
        provider behaviour (usually non-deterministic).
    """

    temperature: float = 0.7
    top_p: float | None = None
    top_k: int | None = None
    max_output_tokens: int | None = None
    candidate_count: int = 1
    stop_sequences: tuple[str, ...] = ()
    response_format: ResponseFormat = ResponseFormat.TEXT
    json_schema: dict[str, Any] | None = None
    stream: bool = False
    seed: int | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of the generation config.

        Returns
        -------
        dict[str, Any]
        """
        return {
            "temperature":      self.temperature,
            "top_p":            self.top_p,
            "top_k":            self.top_k,
            "max_output_tokens": self.max_output_tokens,
            "candidate_count":  self.candidate_count,
            "stop_sequences":   list(self.stop_sequences),
            "response_format":  self.response_format.value,
            "json_schema":      self.json_schema,
            "stream":           self.stream,
            "seed":             self.seed,
        }

    def __repr__(self) -> str:
        return (
            f"GenerationConfig("
            f"temperature={self.temperature}, "
            f"max_output_tokens={self.max_output_tokens!r}, "
            f"response_format={self.response_format.value!r}, "
            f"stream={self.stream})"
        )


# ---------------------------------------------------------------------------
# ModelInfo
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelInfo:
    """Immutable metadata about a specific LLM model.

    Populated once when the provider adapter is initialised.  Agents
    can inspect ``ModelInfo`` to decide whether a model supports the
    features required for the current task.

    Attributes
    ----------
    provider:
        Provider identifier, e.g. ``"gemini"``, ``"groq"``.
    model:
        Model identifier as understood by the provider API, e.g.
        ``"gemini-1.5-pro"``, ``"llama3-8b-8192"``.
    display_name:
        Human-readable model name for logging and UI, e.g.
        ``"Gemini 1.5 Pro"``.
    context_window:
        Maximum number of tokens that fit in the model's context window
        (input + output combined).
    max_output_tokens:
        Maximum number of tokens the model can generate in a single
        request.
    supports_streaming:
        ``True`` when the model supports token-by-token streaming.
    supports_json:
        ``True`` when the model supports JSON-mode output natively.
    supports_tools:
        ``True`` when the model supports tool / function calling.
    supports_vision:
        ``True`` when the model can process image inputs.
    supports_embeddings:
        ``True`` when the model can produce embedding vectors (as
        opposed to text generation).
    version:
        Optional version string for the model, e.g. ``"001"``.
        ``None`` when not provided by the provider.
    """

    provider: str
    model: str
    display_name: str
    context_window: int
    max_output_tokens: int
    supports_streaming: bool = False
    supports_json: bool = False
    supports_tools: bool = False
    supports_vision: bool = False
    supports_embeddings: bool = False
    version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of the model info.

        Returns
        -------
        dict[str, Any]
        """
        return {
            "provider":           self.provider,
            "model":              self.model,
            "display_name":       self.display_name,
            "context_window":     self.context_window,
            "max_output_tokens":  self.max_output_tokens,
            "supports_streaming": self.supports_streaming,
            "supports_json":      self.supports_json,
            "supports_tools":     self.supports_tools,
            "supports_vision":    self.supports_vision,
            "supports_embeddings":self.supports_embeddings,
            "version":            self.version,
        }

    def __repr__(self) -> str:
        return (
            f"ModelInfo("
            f"provider={self.provider!r}, "
            f"model={self.model!r}, "
            f"context_window={self.context_window})"
        )


# ---------------------------------------------------------------------------
# LLMRequest
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LLMRequest:
    """Immutable request object passed to an LLM provider adapter.

    Provider adapters receive an ``LLMRequest`` and convert it to their
    SDK-specific format.  No agent or LangGraph node constructs
    provider-specific request objects directly.

    Attributes
    ----------
    system_prompt:
        System / instruction prompt placed before the conversation.
        ``None`` when no system prompt is needed.
    user_prompt:
        The user-facing prompt or the latest message in the conversation.
    generation_config:
        Generation parameters.  Defaults to :class:`GenerationConfig`
        with all defaults applied.
    metadata:
        Arbitrary JSON-serialisable dict of caller-defined metadata
        (e.g. agent name, task type, conversation ID).  Not sent to the
        provider — used for internal routing and logging.
    request_id:
        Unique identifier for this request.  Auto-generated as a UUID4
        when not provided.  Used to correlate request with response and
        with any exceptions raised.
    created_at:
        UTC timestamp at which this request was created.  Auto-generated
        when not provided.
    """

    user_prompt: str
    system_prompt: str | None = None
    generation_config: GenerationConfig = field(
        default_factory=GenerationConfig
    )
    metadata: dict[str, Any] | None = None
    request_id: str = field(
        default_factory=lambda: str(uuid.uuid4())
    )
    created_at: datetime.datetime = field(
        default_factory=datetime.datetime.utcnow
    )

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of this request.

        Returns
        -------
        dict[str, Any]
        """
        return {
            "user_prompt":       self.user_prompt,
            "system_prompt":     self.system_prompt,
            "generation_config": self.generation_config.to_dict(),
            "metadata":          self.metadata,
            "request_id":        self.request_id,
            "created_at":        self.created_at.isoformat(),
        }

    def __repr__(self) -> str:
        prompt_preview = (
            self.user_prompt[:60] + "…"
            if len(self.user_prompt) > 60
            else self.user_prompt
        )
        return (
            f"LLMRequest("
            f"request_id={self.request_id!r}, "
            f"user_prompt={prompt_preview!r})"
        )


# ---------------------------------------------------------------------------
# LLMResponse
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LLMResponse:
    """Immutable response object returned by an LLM provider adapter.

    Provider adapters return ``LLMResponse`` after normalising their
    SDK-specific response objects.  Agents and LangGraph nodes consume
    only ``LLMResponse`` — never provider SDK response objects.

    Attributes
    ----------
    text:
        The generated text from the model.  ``None`` when the model did
        not produce text (e.g. an error finish, or a tool call with no
        text component).
    provider:
        Provider identifier, e.g. ``"gemini"``.
    model:
        Model identifier used for this request.
    finish_reason:
        The reason the model stopped generating tokens.  See
        :class:`FinishReason`.
    usage:
        Token usage statistics.  Always present — adapters must
        construct a ``TokenUsage`` with zeros if the provider does not
        return usage information.
    latency_ms:
        Round-trip latency in milliseconds measured by the adapter
        (wall-clock time from request dispatch to response receipt).
    request_id:
        The request identifier echoed from the :class:`LLMRequest` that
        produced this response, or the provider's own request ID when
        available.
    raw:
        The raw provider response object (e.g. the SDK response dict or
        object).  Stored for debugging.  Never serialised in
        ``to_dict()`` — it may not be JSON-serialisable.  ``None`` when
        not preserved by the adapter.
    created_at:
        UTC timestamp at which this response was created.  Auto-generated
        when not provided.
    """

    text: str | None
    provider: str
    model: str
    finish_reason: FinishReason
    usage: TokenUsage
    latency_ms: float
    request_id: str | None = None
    raw: Any | None = None
    created_at: datetime.datetime = field(
        default_factory=datetime.datetime.utcnow
    )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def is_success(self) -> bool:
        """Return ``True`` when the response represents a successful generation.

        A response is successful when it has text content and the
        finish reason is not an error.

        Returns
        -------
        bool
        """
        return self.text is not None and self.finish_reason != FinishReason.ERROR

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of this response.

        The ``raw`` field is intentionally excluded — it may contain
        non-serialisable provider SDK objects.

        Returns
        -------
        dict[str, Any]
        """
        return {
            "text":          self.text,
            "provider":      self.provider,
            "model":         self.model,
            "finish_reason": self.finish_reason.value,
            "usage":         self.usage.to_dict(),
            "latency_ms":    self.latency_ms,
            "request_id":    self.request_id,
            "created_at":    self.created_at.isoformat(),
        }

    def __str__(self) -> str:
        text_preview = ""
        if self.text:
            text_preview = (
                self.text[:80] + "…" if len(self.text) > 80 else self.text
            )
        return (
            f"LLMResponse("
            f"provider={self.provider!r}, "
            f"model={self.model!r}, "
            f"finish={self.finish_reason.value!r}, "
            f"tokens={self.usage.total_tokens}, "
            f"latency={self.latency_ms:.1f}ms, "
            f"text={text_preview!r})"
        )

    def __repr__(self) -> str:
        return (
            f"LLMResponse("
            f"provider={self.provider!r}, "
            f"model={self.model!r}, "
            f"finish_reason={self.finish_reason.value!r}, "
            f"latency_ms={self.latency_ms!r}, "
            f"request_id={self.request_id!r})"
        )


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    # Enumerations
    "ResponseFormat",
    "FinishReason",
    # Value objects
    "TokenUsage",
    "GenerationConfig",
    "ModelInfo",
    "LLMRequest",
    "LLMResponse",
]
