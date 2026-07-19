"""
llm/factory.py
==============
Provider-independent LLM provider factory for the LLM Runtime Layer.

This is the ONLY place in the codebase where LLM provider classes are
instantiated.  Agents, tools, and the runtime never import
``GeminiProvider`` directly — they call :func:`LLMFactory.create` and
receive a :class:`~llm.base.BaseLLMProvider` interface.

Design
------
- Internal registry: ``provider_name (str) → provider_class (type)``.
- ``GeminiProvider`` is registered automatically when this module is
  imported.
- Future providers (Groq, OpenRouter, Anthropic, HuggingFace) register
  themselves with :meth:`LLMFactory.register_provider` — zero changes
  to existing code.
- Thread-safe registration via ``threading.Lock``.
- No provider SDK imports except the import of ``GeminiProvider`` from
  ``llm.providers.gemini``.  All other SDKs remain isolated inside
  their own adapter files.

Extensibility hooks
-------------------
The ``create()`` and ``create_from_env()`` methods delegate to
:meth:`LLMFactory._build`, which is the single chokepoint for
provider instantiation.  A future ``ProviderManager``,
``LoadBalancer``, or ``QuotaManager`` can wrap or override ``_build``
without changing the public API.

Dependency position::

    llm/exceptions.py
    llm/models.py
    llm/base.py
    llm/providers/gemini.py
    llm/factory.py          ← YOU ARE HERE
         ↑
    llm/runtime.py
         ↑
    agents/supervisor.py
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Any, Type

from llm.base import BaseLLMProvider
from llm.exceptions import LLMConfigurationError
from llm.models import GenerationConfig
from llm.prompt_manager import PromptManager
from llm.providers.gemini import GeminiProvider
from llm.providers.groq import GroqProvider

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# LLMFactory
# ---------------------------------------------------------------------------


class LLMFactory:
    """Thread-safe registry and factory for LLM provider adapters.

    Agents obtain provider instances exclusively through this class.
    No agent or runtime component ever imports a concrete provider class
    directly.

    The factory maintains a ``provider_name → provider_class`` registry.
    :class:`~llm.providers.gemini.GeminiProvider` is registered
    automatically at module load time.

    Examples
    --------
    Typical usage::

        provider = LLMFactory.create("gemini", model="gemini-2.5-flash")
        response = provider.generate(request)

    From environment::

        # LLM_PROVIDER=gemini  GEMINI_API_KEY=...
        provider = LLMFactory.create_from_env()
    """

    # Class-level registry shared across all uses
    _registry: dict[str, Type[BaseLLMProvider]] = {}
    _lock: threading.Lock = threading.Lock()

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    @classmethod
    def register_provider(
        cls,
        name: str,
        provider_class: Type[BaseLLMProvider],
        *,
        overwrite: bool = False,
    ) -> None:
        """Register a provider class under *name*.

        Parameters
        ----------
        name:
            Short identifier, e.g. ``"gemini"``, ``"groq"``.  Always
            stored lower-cased and stripped.
        provider_class:
            A concrete subclass of :class:`~llm.base.BaseLLMProvider`.
        overwrite:
            When ``False`` (default), raise if a provider is already
            registered under *name*.  Set ``True`` to replace an
            existing registration.

        Raises
        ------
        LLMConfigurationError
            When *name* is empty, *provider_class* is not a
            ``BaseLLMProvider`` subclass, or the name is already taken
            and ``overwrite=False``.
        """
        name = name.strip().lower()
        if not name:
            raise LLMConfigurationError("Provider name must be a non-empty string.")
        if not (isinstance(provider_class, type) and
                issubclass(provider_class, BaseLLMProvider)):
            raise LLMConfigurationError(
                f"'{provider_class}' is not a BaseLLMProvider subclass."
            )

        with cls._lock:
            if name in cls._registry and not overwrite:
                raise LLMConfigurationError(
                    f"Provider '{name}' is already registered. "
                    f"Use overwrite=True to replace it."
                )
            cls._registry[name] = provider_class
            logger.debug("LLMFactory: registered provider '%s' → %s",
                         name, provider_class.__name__)

    @classmethod
    def unregister_provider(cls, name: str) -> None:
        """Remove a provider from the registry.

        Parameters
        ----------
        name:
            Provider name to remove (case-insensitive).

        Raises
        ------
        LLMConfigurationError
            When *name* is not registered.
        """
        name = name.strip().lower()
        with cls._lock:
            if name not in cls._registry:
                raise LLMConfigurationError(
                    f"Provider '{name}' is not registered."
                )
            del cls._registry[name]
            logger.debug("LLMFactory: unregistered provider '%s'", name)

    @classmethod
    def is_registered(cls, name: str) -> bool:
        """Return ``True`` when *name* has a registered provider class.

        Parameters
        ----------
        name:
            Provider name (case-insensitive).
        """
        with cls._lock:
            return name.strip().lower() in cls._registry

    @classmethod
    def available_providers(cls) -> tuple[str, ...]:
        """Return a sorted tuple of all registered provider names.

        Returns
        -------
        tuple[str, ...]
            E.g. ``("gemini", "groq", "openrouter")``.
        """
        with cls._lock:
            return tuple(sorted(cls._registry.keys()))

    # ------------------------------------------------------------------
    # Factory methods
    # ------------------------------------------------------------------

    @classmethod
    def create(
        cls,
        provider: str,
        *,
        model: str | None = None,
        api_key: str | None = None,
        generation_config: GenerationConfig | None = None,
        prompt_manager: PromptManager | None = None,
        **kwargs: Any,
    ) -> BaseLLMProvider:
        """Create and return a configured provider instance.

        Parameters
        ----------
        provider:
            Provider name, e.g. ``"gemini"``.  Case-insensitive.
        model:
            Model identifier.  ``None`` defers to the provider's
            built-in default.
        api_key:
            Explicit API key.  When ``None``, the provider resolves the
            key from its environment variable.
        generation_config:
            Default :class:`~llm.models.GenerationConfig`.
        prompt_manager:
            Shared :class:`~llm.prompt_manager.PromptManager`.
        **kwargs:
            Additional keyword arguments forwarded to the provider
            constructor (for future extensibility).

        Returns
        -------
        BaseLLMProvider

        Raises
        ------
        LLMConfigurationError
            When the provider name is unknown or construction fails.
        """
        return cls._build(
            provider=provider,
            model=model,
            api_key=api_key,
            generation_config=generation_config,
            prompt_manager=prompt_manager,
            **kwargs,
        )

    @classmethod
    def create_from_env(
        cls,
        *,
        generation_config: GenerationConfig | None = None,
        prompt_manager: PromptManager | None = None,
    ) -> BaseLLMProvider:
        """Create a provider by reading configuration from environment variables.

        Reads the ``LLM_PROVIDER`` environment variable (default:
        ``"gemini"``).  The provider-specific API key is resolved by
        the concrete provider adapter from its own env var
        (e.g. ``GEMINI_API_KEY`` for Gemini, ``GROQ_API_KEY`` for
        Groq).

        Parameters
        ----------
        generation_config:
            Optional default generation parameters.
        prompt_manager:
            Optional shared prompt manager.

        Returns
        -------
        BaseLLMProvider

        Raises
        ------
        LLMConfigurationError
            When the requested provider is unknown or misconfigured.
        """
        provider_name = os.environ.get("LLM_PROVIDER", "gemini").strip().lower()
        model_name = os.environ.get("LLM_MODEL", "").strip() or None
        logger.debug(
            "LLMFactory.create_from_env: LLM_PROVIDER=%s LLM_MODEL=%s",
            provider_name,
            model_name or "<provider default>",
        )
        return cls._build(
            provider=provider_name,
            model=model_name,
            api_key=None,  # let the adapter read its own env var
            generation_config=generation_config,
            prompt_manager=prompt_manager,
        )

    # ------------------------------------------------------------------
    # Internal build — single instantiation chokepoint
    # ------------------------------------------------------------------

    @classmethod
    def _build(
        cls,
        provider: str,
        model: str | None,
        api_key: str | None,
        generation_config: GenerationConfig | None,
        prompt_manager: PromptManager | None,
        **kwargs: Any,
    ) -> BaseLLMProvider:
        """Instantiate the provider — the single chokepoint for creation.

        A future ``ProviderManager`` or ``LoadBalancer`` can override or
        wrap this method without changing :meth:`create` or
        :meth:`create_from_env`.

        Raises
        ------
        LLMConfigurationError
        """
        name = provider.strip().lower()
        with cls._lock:
            provider_class = cls._registry.get(name)

        if provider_class is None:
            available = cls.available_providers()
            raise LLMConfigurationError(
                f"Unknown LLM provider '{name}'. "
                f"Registered providers: {available}",
                provider=name,
            )

        # Build constructor kwargs — only pass non-None values so
        # each provider's own defaults are respected
        ctor_kwargs: dict[str, Any] = {}
        if model is not None:
            ctor_kwargs["model"] = model
        if api_key is not None:
            ctor_kwargs["api_key"] = api_key
        if generation_config is not None:
            ctor_kwargs["generation_config"] = generation_config
        if prompt_manager is not None:
            ctor_kwargs["prompt_manager"] = prompt_manager
        ctor_kwargs.update(kwargs)

        try:
            instance = provider_class(**ctor_kwargs)
        except LLMConfigurationError:
            raise
        except Exception as exc:
            raise LLMConfigurationError(
                f"Failed to create provider '{name}': {exc}",
                provider=name,
                cause=exc,
            ) from exc

        logger.info(
            "LLMFactory: created provider=%s model=%s",
            name,
            getattr(instance, "_default_model", "unknown"),
        )
        return instance

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        providers = self.available_providers()
        return f"LLMFactory(providers={list(providers)!r})"


# ---------------------------------------------------------------------------
# Auto-register Providers at module load
# ---------------------------------------------------------------------------

LLMFactory.register_provider("gemini", GeminiProvider)
LLMFactory.register_provider("groq", GroqProvider)


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = ["LLMFactory"]
