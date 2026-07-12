"""
agents/memory_agent.py
======================
The MemoryAgent maintains conversational context across a user session.

It has exactly ONE responsibility: remembering and retrieving conversational
context.  It performs NO planning, NO SAP execution, NO formatting, and NO
orchestration.  It is a pure in-memory context store with thread-safe access.

Design Decisions
----------------
- Subclasses BaseAgent so it participates in the same lifecycle contract.
- All public memory state is protected by a single threading.Lock.
- MemoryEntry dataclasses are frozen (immutable) — values are never mutated
  after creation; new entries are appended instead.
- History length is bounded by a configurable ``max_history`` parameter.
- Future vector memory back-ends can be plugged in by replacing or
  subclassing ``_storage`` without changing the public interface.
- No external storage, no file I/O, no database connections.
- plan() / execute() / run() honour the BaseAgent contract while remaining
  semantically minimal — this agent is a store, not a planner.

SAP-specific tracking
---------------------
The agent extracts and stores SAP document IDs, entity names, and filters
from ``remember()`` metadata so that downstream agents can resolve
conversational pronouns like "it", "that one", "the first one" via
``recall(resolve=True)``.

Examples
--------
>>> mem.remember(user_prompt="Show Sales Order 500001",
...              assistant_response="Here is Sales Order 500001 …",
...              entity_ids=["500001"], entity_names=["Sales Order 500001"])
>>> context = mem.recall()
>>> context.last_user_prompt
'Show Sales Order 500001'
>>> resolved = mem.recall(resolve="it")
>>> resolved.resolved_reference
'500001'
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque, Mapping, Sequence

from agents.base_agent import BaseAgent
from llm.base import BaseLLMProvider
from llm.models import (
    FinishReason,
    LLMRequest,
    LLMResponse,
    TokenUsage,
)
from llm.prompt_manager import PromptManager


# ---------------------------------------------------------------------------
# Immutable Value Objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MemoryEntry:
    """An immutable snapshot of a single conversational turn.

    Attributes
    ----------
    turn_index:
        Zero-based turn counter within the current session.
    user_prompt:
        The raw user message for this turn.
    assistant_response:
        The assistant's reply for this turn.  ``None`` when not yet answered.
    entity_ids:
        SAP document IDs referenced in this turn, e.g. ``("500001", "SO-42")``.
    entity_names:
        Human-readable SAP entity names, e.g. ``("Sales Order 500001",)``.
    filters:
        Key-value pairs describing active query filters, e.g.
        ``{"status": "open", "vendor": "Acme"}``.
    metadata:
        Arbitrary caller-defined metadata.
    timestamp:
        Wall-clock seconds (``time.time()``) at which this entry was created.
    """

    turn_index: int
    user_prompt: str
    assistant_response: str | None
    entity_ids: tuple[str, ...]
    entity_names: tuple[str, ...]
    filters: Mapping[str, Any]
    metadata: Mapping[str, Any]
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of this entry."""
        return {
            "turn_index": self.turn_index,
            "user_prompt": self.user_prompt,
            "assistant_response": self.assistant_response,
            "entity_ids": list(self.entity_ids),
            "entity_names": list(self.entity_names),
            "filters": dict(self.filters),
            "metadata": dict(self.metadata),
            "timestamp": self.timestamp,
        }


@dataclass(frozen=True)
class MemoryContext:
    """An immutable snapshot of the current memory state returned by recall().

    Attributes
    ----------
    last_user_prompt:
        The most-recent user message, or ``None`` if history is empty.
    last_assistant_response:
        The most-recent assistant reply, or ``None`` if history is empty.
    recent_entity_ids:
        Ordered tuple of unique SAP document IDs seen in the most-recent
        turns, newest-last.
    recent_entity_names:
        Ordered tuple of unique SAP entity names seen in the most-recent turns.
    recent_filters:
        The filters from the most-recent turn that had any, or empty dict.
    history:
        Tuple of :class:`MemoryEntry` objects (oldest first) representing
        the bounded conversation history.
    resolved_reference:
        When ``recall(resolve=…)`` is called with a pronoun/alias, this
        field holds the resolved SAP entity ID or name.  ``None`` otherwise.
    session_turn_count:
        Total number of turns remembered so far (may exceed ``len(history)``
        when history is bounded).
    metadata:
        Arbitrary metadata attached to this context snapshot.
    """

    last_user_prompt: str | None
    last_assistant_response: str | None
    recent_entity_ids: tuple[str, ...]
    recent_entity_names: tuple[str, ...]
    recent_filters: Mapping[str, Any]
    history: tuple[MemoryEntry, ...]
    resolved_reference: str | None
    session_turn_count: int
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation of this context."""
        return {
            "last_user_prompt": self.last_user_prompt,
            "last_assistant_response": self.last_assistant_response,
            "recent_entity_ids": list(self.recent_entity_ids),
            "recent_entity_names": list(self.recent_entity_names),
            "recent_filters": dict(self.recent_filters),
            "history": [e.to_dict() for e in self.history],
            "resolved_reference": self.resolved_reference,
            "session_turn_count": self.session_turn_count,
            "metadata": dict(self.metadata),
        }


# ---------------------------------------------------------------------------
# Reference resolution helpers
# ---------------------------------------------------------------------------

# Pronouns and aliases that indicate the user is referring to a previously
# mentioned SAP entity.  Case-insensitive matching is applied at call time.
_PRONOUN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bit\b", re.IGNORECASE),
    re.compile(r"\bits\b", re.IGNORECASE),
    re.compile(r"\bthat\b", re.IGNORECASE),
    re.compile(r"\bthis\b", re.IGNORECASE),
    re.compile(r"\bwhich one\b", re.IGNORECASE),
    re.compile(r"\bthe one\b", re.IGNORECASE),
    re.compile(r"\bthat one\b", re.IGNORECASE),
    re.compile(r"\bthe first one\b", re.IGNORECASE),
    re.compile(r"\bthe last one\b", re.IGNORECASE),
    re.compile(r"\bsame\b", re.IGNORECASE),
    re.compile(r"\bprevious\b", re.IGNORECASE),
    re.compile(r"\bforementioned\b", re.IGNORECASE),
    re.compile(r"\baforementioned\b", re.IGNORECASE),
    re.compile(r"\bthem\b", re.IGNORECASE),
)


def _contains_pronoun(text: str) -> bool:
    """Return True when *text* contains at least one resolvable pronoun."""
    return any(p.search(text) for p in _PRONOUN_PATTERNS)


# ---------------------------------------------------------------------------
# MemoryAgent
# ---------------------------------------------------------------------------


class MemoryAgent(BaseAgent):
    """Thread-safe, in-memory conversational context manager.

    Responsibilities
    ----------------
    - Store user prompts and assistant responses per conversational turn.
    - Track referenced SAP entity IDs, entity names, and query filters.
    - Resolve pronoun references ("it", "that one", "which one") to the
      most-recently mentioned SAP entity ID or name.
    - Maintain a bounded, configurable history deque.
    - Expose a clean, three-method public API: ``remember``, ``recall``,
      ``clear``.

    Non-Responsibilities
    --------------------
    This agent MUST NOT:
    - Plan or decompose tasks.
    - Call SAP APIs directly.
    - Format responses.
    - Perform orchestration.

    Thread Safety
    -------------
    All reads and writes to internal state are guarded by ``self._lock``
    (``threading.Lock``).  The immutable :class:`MemoryEntry` and
    :class:`MemoryContext` value objects are safe to share across threads
    without additional locking.

    Parameters
    ----------
    provider:
        The LLM provider (inherited from :class:`BaseAgent`).  The
        MemoryAgent does not call the LLM for core memory operations; the
        provider is available for optional LLM-assisted reference resolution
        if a subclass chooses to use it.
    prompt_manager:
        Prompt template loader (inherited from :class:`BaseAgent`).
    max_history:
        Maximum number of :class:`MemoryEntry` objects to retain.  Older
        entries are evicted automatically when the limit is reached.
        Defaults to ``20``.

    Examples
    --------
    Basic usage::

        mem = MemoryAgent(provider=p, prompt_manager=pm)
        mem.remember(user_prompt="Show Sales Order 500001",
                     assistant_response="Here it is …",
                     entity_ids=["500001"],
                     entity_names=["Sales Order 500001"])
        ctx = mem.recall()
        print(ctx.last_user_prompt)       # 'Show Sales Order 500001'
        print(ctx.recent_entity_ids)      # ('500001',)

    Reference resolution::

        mem.remember(user_prompt="Who approved it?", assistant_response="…")
        ctx = mem.recall(resolve="Who approved it?")
        print(ctx.resolved_reference)     # '500001'
    """

    DEFAULT_MAX_HISTORY: int = 20
    DEFAULT_CONTEXT_WINDOW: int = 3

    def __init__(
        self,
        provider: BaseLLMProvider,
        prompt_manager: PromptManager,
        max_history: int = DEFAULT_MAX_HISTORY,
        context_window: int = DEFAULT_CONTEXT_WINDOW,
    ) -> None:
        super().__init__(
            name="memory",
            description=(
                "Maintains conversational context: remembers user prompts, "
                "assistant responses, SAP entity references, and filters."
            ),
            provider=provider,
            prompt_manager=prompt_manager,
        )

        if max_history < 1:
            raise ValueError(
                f"max_history must be >= 1, got {max_history!r}."
            )
        if context_window < 1:
            raise ValueError(
                f"context_window must be >= 1, got {context_window!r}."
            )

        self._max_history: int = max_history
        self._context_window: int = context_window
        self._lock: threading.Lock = threading.Lock()

        # Bounded history deque — evicts oldest entry when full
        self._history: Deque[MemoryEntry] = deque(maxlen=max_history)

        # Session-level counters and running state (protected by _lock)
        self._turn_count: int = 0        # total turns remembered this session
        self._all_entity_ids: list[str] = []    # ordered, may contain duplicates
        self._all_entity_names: list[str] = []  # ordered, may contain duplicates

        self._logger.debug(
            f"MemoryAgent initialised with max_history={max_history}."
        )

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def max_history(self) -> int:
        """Return the configured maximum history length."""
        return self._max_history

    @property
    def context_window(self) -> int:
        """Return the configured sliding context window size."""
        return self._context_window

    @property
    def turn_count(self) -> int:
        """Return the total number of turns stored this session (thread-safe)."""
        with self._lock:
            return self._turn_count

    # ------------------------------------------------------------------
    # Core Public API
    # ------------------------------------------------------------------

    def remember(
        self,
        user_prompt: str,
        assistant_response: str | None = None,
        entity_ids: Sequence[str] | None = None,
        entity_names: Sequence[str] | None = None,
        filters: Mapping[str, Any] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> MemoryEntry:
        """Store one conversational turn in memory.

        Parameters
        ----------
        user_prompt:
            The raw user message for this turn.
        assistant_response:
            The assistant's reply.  Pass ``None`` when the reply is not yet
            available (e.g. for pre-recording the query before execution).
        entity_ids:
            SAP document IDs referenced, e.g. ``["500001", "PO-77"]``.
        entity_names:
            Human-readable SAP entity names, e.g. ``["Sales Order 500001"]``.
        filters:
            Active query filters for this turn, e.g. ``{"status": "open"}``.
        metadata:
            Arbitrary caller-defined metadata dictionary.

        Returns
        -------
        MemoryEntry
            The immutable entry that was just stored.
        """
        _entity_ids: tuple[str, ...] = tuple(entity_ids or [])
        _entity_names: tuple[str, ...] = tuple(entity_names or [])
        _filters: Mapping[str, Any] = dict(filters or {})
        _metadata: Mapping[str, Any] = dict(metadata or {})

        with self._lock:
            turn_idx = self._turn_count
            entry = MemoryEntry(
                turn_index=turn_idx,
                user_prompt=user_prompt,
                assistant_response=assistant_response,
                entity_ids=_entity_ids,
                entity_names=_entity_names,
                filters=_filters,
                metadata=_metadata,
            )
            self._history.append(entry)
            self._turn_count += 1

            # Accumulate running entity lists for fast pronoun resolution
            self._all_entity_ids.extend(_entity_ids)
            self._all_entity_names.extend(_entity_names)

        self._logger.debug(
            f"[turn={turn_idx}] Remembered: prompt={user_prompt[:40]!r}, "
            f"entity_ids={_entity_ids}, entity_names={_entity_names}."
        )
        return entry

    def recall(
        self,
        resolve: str | None = None,
        last_n: int | None = None,
    ) -> MemoryContext:
        """Retrieve the current memory context, optionally resolving a reference.

        Parameters
        ----------
        resolve:
            A string to attempt pronoun/alias resolution against.  When the
            string contains a resolvable pronoun (e.g. "Who approved it?"),
            the ``resolved_reference`` field in the returned
            :class:`MemoryContext` will be set to the most-recently
            referenced SAP entity ID (or entity name if no IDs are tracked).
            Pass ``None`` (default) to skip resolution.
        last_n:
            When provided, restrict the ``history`` field of the returned
            context to the *last_n* most-recent entries.  Useful for
            building windowed context strings for LLM prompts.

        Returns
        -------
        MemoryContext
            An immutable snapshot of the current memory state.
        """
        with self._lock:
            history_snapshot: tuple[MemoryEntry, ...] = tuple(self._history)
            turn_count = self._turn_count
            all_ids = list(self._all_entity_ids)
            all_names = list(self._all_entity_names)

        # Apply last_n window if requested
        if last_n is not None and last_n > 0:
            history_snapshot = history_snapshot[-last_n:]

        # Derive per-context fields from the bounded history snapshot
        last_entry = history_snapshot[-1] if history_snapshot else None

        last_user_prompt = last_entry.user_prompt if last_entry else None
        last_assistant_response = (
            last_entry.assistant_response if last_entry else None
        )

        # Build deduplicated recent entity lists (preserve insertion order)
        seen_ids: set[str] = set()
        recent_entity_ids: list[str] = []
        for entry in history_snapshot:
            for eid in entry.entity_ids:
                if eid not in seen_ids:
                    seen_ids.add(eid)
                    recent_entity_ids.append(eid)

        seen_names: set[str] = set()
        recent_entity_names: list[str] = []
        for entry in history_snapshot:
            for ename in entry.entity_names:
                if ename not in seen_names:
                    seen_names.add(ename)
                    recent_entity_names.append(ename)

        # Most-recent filters (walk back to find the last entry that had filters)
        recent_filters: Mapping[str, Any] = {}
        for entry in reversed(history_snapshot):
            if entry.filters:
                recent_filters = entry.filters
                break

        # Reference resolution
        resolved: str | None = None
        if resolve is not None:
            resolved = self._resolve_reference(resolve, all_ids, all_names)

        self._logger.debug(
            f"recall() → turns={turn_count}, entities={recent_entity_ids}, "
            f"resolved={resolved!r}."
        )

        return MemoryContext(
            last_user_prompt=last_user_prompt,
            last_assistant_response=last_assistant_response,
            recent_entity_ids=tuple(recent_entity_ids),
            recent_entity_names=tuple(recent_entity_names),
            recent_filters=recent_filters,
            history=history_snapshot,
            resolved_reference=resolved,
            session_turn_count=turn_count,
        )

    def clear(self) -> None:
        """Reset all in-memory state, starting a fresh session.

        This method is thread-safe.  All history, entity tracking, and
        turn counters are zeroed atomically within the lock.
        """
        with self._lock:
            self._history.clear()
            self._turn_count = 0
            self._all_entity_ids.clear()
            self._all_entity_names.clear()
        self._logger.info("MemoryAgent session cleared.")

    def build_context_string(self, last_n: int | None = None) -> str:
        """Build a deterministic structured context block for LLM injection.

        Produces a plain-text, no-LLM, no-embedding representation of the
        most-recent conversation turns.  Suitable for prepending to any LLM
        prompt so the model understands prior conversational context.

        Parameters
        ----------
        last_n:
            Number of most-recent turns to include.  Defaults to
            ``self._context_window`` (set at construction time, default 3).

        Returns
        -------
        str
            A structured context block, or an empty string when history is
            empty.  The output is fully deterministic — no LLM is involved.

        Example output
        --------------
        ::

            [Conversation Context]
            Turn 1 | Task: SAP_QUERY | Agents: planner, sap, formatter
            User Intent: find the highest sales order
            Resolved Entities: SalesOrder=12133
            Assistant Summary: The highest sales order is 12133...
            [Provider: llm-provider | Model: model-name | Latency: 1234ms]

            Turn 2 | Task: SAP_QUERY
            User Intent: who is the customer for that one?
            ...
        """
        n = last_n if last_n is not None else self._context_window
        ctx = self.recall(last_n=n)
        if not ctx.history:
            return ""

        lines: list[str] = ["[Conversation Context]"]

        for i, entry in enumerate(ctx.history, start=1):
            md: dict[str, Any] = dict(entry.metadata)

            task_type: str = md.get("task_type", "")
            agent_chain = md.get("agent_chain", [])
            provider: str = md.get("provider", "")
            model: str = md.get("model", "")
            exec_ms = md.get("execution_time_ms", "")
            # Structured entity map: e.g. {"SalesOrder": "12133"}
            entities: dict[str, str] = md.get("entities", {})

            # --- Turn header ---
            header_parts: list[str] = [f"Turn {i}"]
            if task_type:
                header_parts.append(f"Task: {task_type}")
            if agent_chain:
                chain_str = (
                    ", ".join(str(a) for a in agent_chain)
                    if isinstance(agent_chain, (list, tuple))
                    else str(agent_chain)
                )
                header_parts.append(f"Agents: {chain_str}")
            lines.append(" | ".join(header_parts))

            # --- User intent ---
            lines.append(f"User Intent: {entry.user_prompt}")

            # --- Resolved entities ---
            # Prefer structured key=value map from metadata; fall back to names.
            if entities:
                lines.append(
                    "Resolved Entities: "
                    + ", ".join(f"{k}={v}" for k, v in entities.items())
                )
            elif entry.entity_names:
                lines.append("Resolved Entities: " + ", ".join(entry.entity_names))
            elif entry.entity_ids:
                lines.append("Resolved Entities: " + ", ".join(entry.entity_ids))

            # --- Assistant summary (truncated to 300 chars) ---
            if entry.assistant_response:
                summary = entry.assistant_response
                if len(summary) > 300:
                    summary = summary[:300] + "..."
                lines.append(f"Assistant Summary: {summary}")

            # --- Provider/model/latency footer ---
            info_parts: list[str] = []
            if provider:
                info_parts.append(f"Provider: {provider}")
            if model:
                info_parts.append(f"Model: {model}")
            if exec_ms != "":
                info_parts.append(f"Latency: {exec_ms}ms")
            if info_parts:
                lines.append("[" + " | ".join(info_parts) + "]")

            lines.append("")  # blank line between turns

        return "\n".join(lines).rstrip()

    # ------------------------------------------------------------------
    # BaseAgent lifecycle — minimal, semantically correct implementations
    # ------------------------------------------------------------------

    def plan(self, *args: Any, **kwargs: Any) -> MemoryContext:
        """Return the current memory context as the 'plan'.

        MemoryAgent does not perform task planning in the orchestration
        sense.  This method fulfils the :class:`BaseAgent` contract by
        returning the current :class:`MemoryContext`, which is the
        closest analogue to a 'plan' for a pure context store.
        """
        self._logger.debug("MemoryAgent.plan() called — returning current context.")
        return self.recall()

    def execute(self, *args: Any, **kwargs: Any) -> MemoryContext:
        """Return the current memory context as the 'execution result'.

        MemoryAgent does not execute SAP calls or LLM generations.
        This method fulfils the :class:`BaseAgent` contract.
        """
        self._logger.debug("MemoryAgent.execute() called — returning current context.")
        return self.recall()

    def run(self, request: LLMRequest, *args: Any, **kwargs: Any) -> LLMResponse:
        """Main entry point — store the user prompt and return a context summary.

        When called from an orchestrator, this method:
        1. Stores the ``user_prompt`` from the :class:`LLMRequest`.
        2. Returns an :class:`LLMResponse` whose ``text`` is a JSON
           serialisation of the resulting :class:`MemoryContext`.

        Parameters
        ----------
        request:
            The incoming :class:`LLMRequest`.  ``user_prompt`` is stored;
            ``metadata`` is forwarded as the entry's metadata.
        """
        import json

        t_start = time.perf_counter()
        req_id = request.request_id
        self._logger.info(
            f"[{req_id}] MemoryAgent.run() — storing prompt: "
            f"{request.user_prompt[:40]!r}"
        )

        entry = self.remember(
            user_prompt=request.user_prompt,
            metadata=dict(request.metadata or {}),
        )

        context = self.recall()
        elapsed_ms = (time.perf_counter() - t_start) * 1000

        self._logger.info(
            f"[{req_id}] MemoryAgent.run() complete in {elapsed_ms:.1f}ms. "
            f"Turn #{entry.turn_index}."
        )

        return LLMResponse(
            text=json.dumps(context.to_dict(), indent=2),
            model=self._provider.default_model,
            provider=self._provider.provider_name,
            request_id=req_id,
            finish_reason=FinishReason.STOP,
            usage=TokenUsage(),
            latency_ms=elapsed_ms,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _resolve_reference(
        self,
        text: str,
        all_ids: list[str],
        all_names: list[str],
    ) -> str | None:
        """Attempt to resolve a pronoun or alias in *text* to a SAP entity.

        Resolution strategy (in priority order):
        1. If *text* contains a resolvable pronoun, return the most-recently
           seen SAP entity ID (last item in *all_ids*).
        2. If no entity IDs exist but entity names do, return the most-recently
           seen entity name.
        3. Return ``None`` if neither ids nor names are available.

        This is a heuristic, rule-based resolver.  Future implementations
        may plug in an LLM-powered or embedding-based resolver without
        changing the public interface.

        Parameters
        ----------
        text:
            The candidate text that may contain a pronoun.
        all_ids:
            Ordered list of all SAP document IDs seen so far (session scope).
        all_names:
            Ordered list of all SAP entity names seen so far (session scope).

        Returns
        -------
        str | None
            The resolved entity ID or name, or ``None``.
        """
        if not _contains_pronoun(text):
            return None

        if all_ids:
            return all_ids[-1]   # most-recently mentioned ID

        if all_names:
            return all_names[-1]  # fall back to name

        return None

    # ------------------------------------------------------------------
    # Convenience: expose raw history snapshot for testing / LangGraph
    # ------------------------------------------------------------------

    def snapshot(self) -> tuple[MemoryEntry, ...]:
        """Return an immutable tuple of current history entries (thread-safe).

        This is a convenience method for LangGraph nodes and tests that
        need direct access to the entry list without constructing a full
        :class:`MemoryContext`.
        """
        with self._lock:
            return tuple(self._history)


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "MemoryAgent",
    "MemoryEntry",
    "MemoryContext",
]
