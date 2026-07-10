"""
llm/prompt_manager.py
=====================
Provider-independent Prompt Management subsystem for the LLM Runtime Layer.

Every prompt used by every agent must be loaded through :class:`PromptManager`.
No agent, provider, or tool reads prompt files directly — this module is the
single source of truth for prompt discovery, loading, rendering, validation,
and in-memory caching.

Design Principles
-----------------
- Pure Python, zero external dependencies (no Jinja2, no template libraries).
- All file I/O is confined to :meth:`PromptManager._load_from_disk`.
- Simple ``{{variable}}`` placeholder substitution only — no loops, no
  conditionals, no filters.
- Loaded prompts are cached in memory; :meth:`PromptManager.reload` clears
  the cache.
- No mutable global state — every :class:`PromptManager` instance owns its
  own cache and prompt directory.
- ``list_prompts()`` and all outputs that could be mutated by callers return
  immutable types (``tuple``).
- UTF-8 is the only supported encoding.

Placeholder syntax::

    Hello {{user}}, you are working on {{task}}.

Dependency position::

    llm/prompt_manager.py   ← YOU ARE HERE  (leaf — no internal deps)
         ↑
    llm/providers/gemini.py
    llm/runtime.py
    agents/supervisor.py
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Placeholder regex — matches {{identifier}} syntax
# ---------------------------------------------------------------------------

# Matches {{ followed by a valid Python-ish identifier, followed by }}
# Identifiers: start with letter or _, followed by letters, digits, or _
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")

# Detects any {{ or }} to catch malformed/unbalanced brace syntax
_OPEN_BRACE_RE  = re.compile(r"\{\{")
_CLOSE_BRACE_RE = re.compile(r"\}\}")

# Default prompt directory relative to this file
_DEFAULT_PROMPT_DIR: Path = Path(__file__).resolve().parent / "prompts"


# ---------------------------------------------------------------------------
# PromptManager
# ---------------------------------------------------------------------------


class PromptManager:
    """Loads, caches, renders, and validates prompt files.

    All prompt files are plain ``.md`` files stored in *prompt_dir*.
    Prompts are referenced by their stem name (filename without extension):
    ``"planner"`` loads ``planner.md``.

    Parameters
    ----------
    prompt_dir:
        Path to the directory that contains ``.md`` prompt files.
        Defaults to ``llm/prompts/`` relative to this module.

    Examples
    --------
    Basic usage::

        pm = PromptManager()
        text = pm.load("system_prompt")
        rendered = pm.render("system_prompt", agent_role="SAP expert",
                             company="Acme Corp")

    Validation before use::

        pm.validate("planner")  # raises if file is missing or malformed
        pm.load("planner")      # guaranteed to succeed after validate
    """

    def __init__(self, prompt_dir: Path | str | None = None) -> None:
        self._prompt_dir: Path = (
            Path(prompt_dir).resolve()
            if prompt_dir is not None
            else _DEFAULT_PROMPT_DIR
        )
        # Cache: name → raw text
        self._cache: dict[str, str] = {}
        # Lock for thread-safe cache access
        self._lock: threading.Lock = threading.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def load(self, name: str) -> str:
        """Load a prompt by name, using the in-memory cache when available.

        Parameters
        ----------
        name:
            Prompt name (file stem without ``.md`` extension).

        Returns
        -------
        str
            The raw prompt text (UTF-8, original whitespace preserved).

        Raises
        ------
        FileNotFoundError
            When no ``{name}.md`` file exists in the prompt directory.
        ValueError
            When the prompt file is empty.
        UnicodeDecodeError
            When the file cannot be decoded as UTF-8.
        """
        with self._lock:
            if name in self._cache:
                return self._cache[name]

        # Load outside the lock to avoid holding it during I/O
        text = self._load_from_disk(name)

        with self._lock:
            # Double-checked: another thread may have loaded it concurrently
            if name not in self._cache:
                self._cache[name] = text
            return self._cache[name]

    def exists(self, name: str) -> bool:
        """Return ``True`` when a prompt file for *name* exists on disk.

        Parameters
        ----------
        name:
            Prompt name (file stem without ``.md`` extension).

        Returns
        -------
        bool
        """
        return self._prompt_path(name).is_file()

    def list_prompts(self) -> tuple[str, ...]:
        """Return a sorted tuple of all available prompt names.

        Scans the prompt directory for ``.md`` files and returns their
        stems.  Does not load or cache any content.

        Returns
        -------
        tuple[str, ...]
            Sorted tuple of prompt names, e.g.
            ``("formatter", "planner", "system_prompt")``.
            Empty tuple when the directory contains no ``.md`` files or
            does not exist.
        """
        if not self._prompt_dir.is_dir():
            return ()
        names = sorted(p.stem for p in self._prompt_dir.glob("*.md"))
        return tuple(names)

    def render(self, prompt_name: str, /, **variables: Any) -> str:
        """Load and render a prompt, substituting ``{{variable}}`` placeholders.

        Parameters
        ----------
        prompt_name:
            Prompt name (file stem).
        **variables:
            Keyword arguments whose names match the ``{{placeholder}}``
            tokens in the prompt.  Values are converted to ``str``.

        Returns
        -------
        str
            The prompt text with all placeholders replaced.

        Raises
        ------
        FileNotFoundError
            When the prompt file does not exist.
        ValueError
            When the prompt references a placeholder for which no
            variable was supplied.

        Examples
        --------
        Prompt file ``greeting.md``::

            Hello {{user}}, today is {{date}}.

        Usage::

            pm.render("greeting", user="Karthikeya", date="2025-06-01")
            # → "Hello Karthikeya, today is 2025-06-01."
        """
        text = self.load(prompt_name)
        return self._substitute(text, variables)

    def reload(self) -> None:
        """Clear the in-memory cache.

        Subsequent calls to :meth:`load` and :meth:`render` will re-read
        files from disk.  Useful when prompt files have been updated
        during a long-running process.
        """
        with self._lock:
            self._cache.clear()

    def validate(self, name: str) -> bool:
        """Validate a prompt file without caching its content.

        Checks performed:

        1. The file ``{name}.md`` exists in the prompt directory.
        2. The file is non-empty.
        3. The file is valid UTF-8.
        4. Every ``{{`` has a matching ``}}`` (balanced braces).
        5. Every ``{{…}}`` block contains a valid identifier.

        Parameters
        ----------
        name:
            Prompt name (file stem).

        Returns
        -------
        bool
            Always ``True`` when all checks pass.

        Raises
        ------
        FileNotFoundError
            When the file does not exist.
        ValueError
            When the file is empty, not UTF-8, or has malformed
            placeholder syntax.
        """
        path = self._prompt_path(name)
        if not path.is_file():
            raise FileNotFoundError(
                f"Prompt '{name}' not found: {path}"
            )

        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(
                f"Prompt '{name}' is not valid UTF-8: {exc}"
            ) from exc

        if not text.strip():
            raise ValueError(
                f"Prompt '{name}' is empty (file: {path})."
            )

        self._check_balanced_braces(text, name)
        return True

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _prompt_path(self, name: str) -> Path:
        """Return the ``Path`` to ``{name}.md`` in the prompt directory."""
        return self._prompt_dir / f"{name}.md"

    def _load_from_disk(self, name: str) -> str:
        """Read and return the raw text of ``{name}.md``.

        Raises
        ------
        FileNotFoundError
        ValueError
            When the file is empty.
        UnicodeDecodeError
        """
        path = self._prompt_path(name)
        if not path.is_file():
            raise FileNotFoundError(
                f"Prompt '{name}' not found: {path}"
            )
        text = path.read_text(encoding="utf-8")
        if not text.strip():
            raise ValueError(
                f"Prompt '{name}' is empty (file: {path})."
            )
        return text

    def _substitute(self, text: str, variables: dict[str, Any]) -> str:
        """Replace ``{{key}}`` placeholders with values from *variables*.

        Raises
        ------
        ValueError
            When a placeholder in *text* has no corresponding key in
            *variables*.
        """
        required = set(_PLACEHOLDER_RE.findall(text))
        provided = set(variables.keys())
        missing  = required - provided

        if missing:
            raise ValueError(
                f"Missing placeholder variable(s): {sorted(missing)}. "
                f"Required by prompt: {sorted(required)}, "
                f"Provided: {sorted(provided)}"
            )

        def _replacer(match: re.Match) -> str:  # type: ignore[type-arg]
            key = match.group(1).strip()
            return str(variables[key])

        return _PLACEHOLDER_RE.sub(_replacer, text)

    @staticmethod
    def _check_balanced_braces(text: str, name: str) -> None:
        """Raise ``ValueError`` when ``{{`` / ``}}`` braces are unbalanced.

        Parameters
        ----------
        text:
            Prompt source text.
        name:
            Prompt name (used in the error message).
        """
        opens  = len(_OPEN_BRACE_RE.findall(text))
        closes = len(_CLOSE_BRACE_RE.findall(text))
        if opens != closes:
            raise ValueError(
                f"Prompt '{name}' has unbalanced placeholder braces: "
                f"{opens} '{{{{' vs {closes} '}}}}'."
            )

        # Also check: every {{...}} block must be a valid identifier
        # Find all {{ ... }} spans and verify their content
        for match in re.finditer(r"\{\{(.*?)\}\}", text):
            inner = match.group(1).strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", inner):
                raise ValueError(
                    f"Prompt '{name}' contains an invalid placeholder: "
                    f"{{{{ {inner} }}}}. "
                    f"Placeholders must be valid identifiers."
                )

    # ------------------------------------------------------------------
    # Dunder
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        with self._lock:
            cached = len(self._cache)
        return (
            f"PromptManager("
            f"prompt_dir={self._prompt_dir!s}, "
            f"cached={cached})"
        )

    def __len__(self) -> int:
        """Return the number of currently cached prompts."""
        with self._lock:
            return len(self._cache)


# ---------------------------------------------------------------------------
# Public surface
# ---------------------------------------------------------------------------

__all__: list[str] = [
    "PromptManager",
]
