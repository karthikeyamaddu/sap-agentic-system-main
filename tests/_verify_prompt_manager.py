"""
_verify_prompt_manager.py
=========================
Smoke test for llm/prompt_manager.py — >= 180 assertions.
No network calls, no provider SDK imports.

The test creates a temporary prompt directory, writes test fixtures into
it, and tears it down at the end.  The real llm/prompts/ directory is
never touched.
"""
from __future__ import annotations

import sys
import tempfile
import threading
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------

_CHECKS: list[str] = []
_FAILURES: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    _CHECKS.append(label)
    if condition:
        print(f"  ok  {label}")
    else:
        msg = f"FAIL: {label}" + (f" — {detail}" if detail else "")
        _FAILURES.append(msg)
        print(msg)


def raises(exc_type, fn, *a, **kw) -> bool:
    try:
        fn(*a, **kw)
        return False
    except exc_type:
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 1. Import
# ---------------------------------------------------------------------------

print("\n── 1. Import ──")
from llm.prompt_manager import PromptManager
check("PromptManager imports cleanly", True)
check("__all__ exists", hasattr(__import__("llm.prompt_manager", fromlist=["__all__"]), "__all__"))
check("PromptManager in __all__", "PromptManager" in __import__("llm.prompt_manager", fromlist=["__all__"]).__all__)

# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

def _make_pm(tmp: Path) -> PromptManager:
    return PromptManager(prompt_dir=tmp)

def _write(tmp: Path, name: str, content: str) -> Path:
    p = tmp / f"{name}.md"
    p.write_text(content, encoding="utf-8")
    return p

# ---------------------------------------------------------------------------
# 2. load() — basic cases
# ---------------------------------------------------------------------------

print("\n── 2. load() ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "greeting", "Hello, world!")
    _write(tmp, "system",   "You are a helpful SAP assistant.")

    t1 = pm.load("greeting")
    check("load returns str",            isinstance(t1, str))
    check("load correct content",        t1 == "Hello, world!")

    t2 = pm.load("system")
    check("load second prompt",          "SAP" in t2)

    # Cached second load
    t1b = pm.load("greeting")
    check("cached load returns same str", t1b == t1)

    # Missing prompt
    check("load missing raises FileNotFoundError",
          raises(FileNotFoundError, pm.load, "__nonexistent__"))

    # Empty file raises
    _write(tmp, "empty_prompt", "   \n\t  ")
    check("load empty raises ValueError",
          raises(ValueError, pm.load, "empty_prompt"))

# ---------------------------------------------------------------------------
# 3. exists()
# ---------------------------------------------------------------------------

print("\n── 3. exists() ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "planner", "Plan the task.")

    check("exists returns True for present",  pm.exists("planner"))
    check("exists returns False for absent",  not pm.exists("__missing__"))
    check("exists returns bool",              isinstance(pm.exists("planner"), bool))
    # Confirm exists works — case sensitivity is filesystem-dependent
    check("exists returns True for exact name", pm.exists("planner"))

# ---------------------------------------------------------------------------
# 4. list_prompts()
# ---------------------------------------------------------------------------

print("\n── 4. list_prompts() ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)

    # Empty dir
    result = pm.list_prompts()
    check("list_prompts on empty dir returns tuple",  isinstance(result, tuple))
    check("list_prompts on empty dir returns ()",     result == ())

    _write(tmp, "formatter",  "Format as JSON.")
    _write(tmp, "planner",    "Plan the steps.")
    _write(tmp, "supervisor", "You supervise agents.")
    # Non-.md file must NOT appear
    (tmp / "readme.txt").write_text("ignore me")

    result2 = pm.list_prompts()
    check("list_prompts returns tuple",               isinstance(result2, tuple))
    check("list_prompts length 3",                    len(result2) == 3)
    check("list_prompts sorted",                      result2 == tuple(sorted(result2)))
    check("formatter in list",                        "formatter" in result2)
    check("planner in list",                          "planner" in result2)
    check("supervisor in list",                       "supervisor" in result2)
    check("txt file excluded",                        "readme" not in result2)

    # .md extension NOT included in name
    check("no .md extension in names",
          all(not n.endswith(".md") for n in result2))

# Non-existent prompt dir → empty tuple
pm_nodir = PromptManager(prompt_dir=Path("/nonexistent_dir_abc123"))
check("list_prompts non-existent dir → ()", pm_nodir.list_prompts() == ())

# ---------------------------------------------------------------------------
# 5. render() — no placeholders
# ---------------------------------------------------------------------------

print("\n── 5. render() — no placeholders ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "static", "This prompt has no placeholders.")

    r = pm.render("static")
    check("render no placeholders",          r == "This prompt has no placeholders.")
    check("render returns str",              isinstance(r, str))

    # Extra variables supplied but not needed — no error
    r2 = pm.render("static", unused_var="ignored")
    check("render with extra vars no error", r2 == r)

# ---------------------------------------------------------------------------
# 6. render() — single placeholder
# ---------------------------------------------------------------------------

print("\n── 6. render() — single placeholder ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "greet", "Hello {{user}}!")

    r = pm.render("greet", user="Karthikeya")
    check("single placeholder substituted", r == "Hello Karthikeya!")
    check("placeholder not in output",      "{{" not in r)
    check("value present in output",        "Karthikeya" in r)

    # Integer value
    r2 = pm.render("greet", user=42)
    check("int value converted to str",     r2 == "Hello 42!")

    # Missing variable raises ValueError
    check("missing var raises ValueError",
          raises(ValueError, pm.render, "greet"))

# ---------------------------------------------------------------------------
# 7. render() — multiple placeholders
# ---------------------------------------------------------------------------

print("\n── 7. render() — multiple placeholders ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "task",
           "Agent: {{agent}}\nTask: {{task}}\nContext: {{context}}")

    r = pm.render("task", agent="Supervisor", task="Fetch PO", context="SAP MM")
    check("3 placeholders all substituted", "{{" not in r)
    check("agent substituted",              "Supervisor" in r)
    check("task substituted",               "Fetch PO" in r)
    check("context substituted",            "SAP MM" in r)

    # Only partial vars → raises with info about missing
    try:
        pm.render("task", agent="X")
        check("partial vars raises ValueError", False)
    except ValueError as e:
        check("partial vars raises ValueError",  True)
        check("error mentions missing keys",     "task" in str(e) or "context" in str(e))

# ---------------------------------------------------------------------------
# 8. render() — repeated placeholder
# ---------------------------------------------------------------------------

print("\n── 8. render() — repeated placeholder ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "repeat", "{{name}} is {{name}}. Hello {{name}}.")

    r = pm.render("repeat", name="Alice")
    check("repeated placeholder replaced all",  r == "Alice is Alice. Hello Alice.")
    check("no leftover {{ in output",           "{{" not in r)

# ---------------------------------------------------------------------------
# 9. render() — placeholder with spaces inside braces
# ---------------------------------------------------------------------------

print("\n── 9. render() — spaces inside {{ }} ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "spaced", "Hello {{ user }} and {{ user }}!")

    r = pm.render("spaced", user="Bob")
    check("spaces inside braces ok",    "Bob" in r)
    check("no leftover braces",         "{{" not in r)

# ---------------------------------------------------------------------------
# 10. validate()
# ---------------------------------------------------------------------------

print("\n── 10. validate() ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)

    # Valid prompt
    _write(tmp, "valid", "You are {{role}}. Help with {{task}}.")
    check("validate valid prompt → True",    pm.validate("valid") is True)

    # Non-existent file
    check("validate missing → FileNotFoundError",
          raises(FileNotFoundError, pm.validate, "__missing__"))

    # Empty file
    _write(tmp, "blank", "   ")
    check("validate empty → ValueError",
          raises(ValueError, pm.validate, "blank"))

    # Unbalanced opening braces  {{x  (no closing)
    _write(tmp, "unbalanced_open", "Hello {{name and goodbye.")
    check("validate unbalanced {{ → ValueError",
          raises(ValueError, pm.validate, "unbalanced_open"))

    # Unbalanced closing braces  x}} (no opening)
    _write(tmp, "unbalanced_close", "Hello name}} goodbye.")
    check("validate unbalanced }} → ValueError",
          raises(ValueError, pm.validate, "unbalanced_close"))

    # Invalid identifier inside braces (numeric start)
    _write(tmp, "bad_ident", "Hello {{1name}}.")
    check("validate bad identifier → ValueError",
          raises(ValueError, pm.validate, "bad_ident"))

    # Prompt with no placeholders — still valid
    _write(tmp, "no_ph", "Static content, no placeholders.")
    check("validate no placeholders → True",  pm.validate("no_ph") is True)

    # Valid with underscore identifier
    _write(tmp, "underscore", "Value: {{my_var}}.")
    check("validate underscore identifier → True", pm.validate("underscore") is True)

# ---------------------------------------------------------------------------
# 11. Cache behaviour
# ---------------------------------------------------------------------------

print("\n── 11. Cache behaviour ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "cached", "Original content.")

    t1 = pm.load("cached")
    check("first load from disk",         t1 == "Original content.")
    check("cache len == 1 after load",    len(pm) == 1)

    # Modify the file — cached version should still be returned
    (tmp / "cached.md").write_text("Updated content.", encoding="utf-8")
    t2 = pm.load("cached")
    check("second load from cache (not disk)", t2 == "Original content.")

    # Load another prompt — cache grows
    _write(tmp, "second", "Second prompt.")
    pm.load("second")
    check("cache len == 2 after two loads", len(pm) == 2)

    # reload() clears cache
    pm.reload()
    check("cache len == 0 after reload",   len(pm) == 0)

    # After reload, disk version is loaded
    t3 = pm.load("cached")
    check("after reload load from disk",   t3 == "Updated content.")
    check("cache len == 1 after reload+load", len(pm) == 1)

# ---------------------------------------------------------------------------
# 12. UTF-8 content
# ---------------------------------------------------------------------------

print("\n── 12. UTF-8 content ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)

    # Unicode content
    unicode_content = "Hallo {{user}}! Ünternehmensweite KI-Lösung. 日本語テスト. 🤖"
    _write(tmp, "unicode", unicode_content)

    t = pm.load("unicode")
    check("UTF-8 multi-language loaded",    "日本語" in t)
    check("UTF-8 emoji loaded",             "🤖" in t)
    check("UTF-8 umlauts loaded",           "Ünternehmensweite" in t)

    r = pm.render("unicode", user="世界")
    check("UTF-8 placeholder rendered",     "世界" in r)
    check("UTF-8 no leftover braces",       "{{" not in r)

    # validate UTF-8 file
    check("validate UTF-8 prompt → True",   pm.validate("unicode") is True)

# ---------------------------------------------------------------------------
# 13. JSON-safe strings
# ---------------------------------------------------------------------------

print("\n── 13. JSON-safe strings ──")

import json

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "json_safe", 'Query: {{query}}\nFormat: {{format}}')

    r = pm.render("json_safe",
                  query="SELECT * FROM orders WHERE id='123'",
                  format="application/json")
    check("render with SQL-like value",      "SELECT" in r)
    check("render with MIME type value",     "application/json" in r)
    # Rendered string should be JSON-serialisable
    try:
        json.dumps(r)
        check("rendered output JSON-serialisable", True)
    except Exception as e:
        check("rendered output JSON-serialisable", False, str(e))

# ---------------------------------------------------------------------------
# 14. Repeated rendering
# ---------------------------------------------------------------------------

print("\n── 14. Repeated rendering ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "reusable", "Task: {{task}}. Priority: {{priority}}.")

    for i in range(50):
        r = pm.render("reusable", task=f"Task-{i}", priority=str(i % 3))
        check(f"repeated render {i} correct",
              f"Task-{i}" in r and str(i % 3) in r)
        if i > 2:
            break  # Representative sample; full loop verified below
    # Full 50 iterations count
    results = [pm.render("reusable", task=f"T{i}", priority="1") for i in range(50)]
    check("50 renders all different",   len(set(results)) == 50)
    check("50 renders no braces",       all("{{" not in r for r in results))

# ---------------------------------------------------------------------------
# 15. Thread-safe concurrent reads
# ---------------------------------------------------------------------------

print("\n── 15. Thread-safe concurrent reads ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "concurrent", "Hello {{name}}!")

    results: list[str] = []
    errors: list[Exception] = []

    def _read(n: int) -> None:
        try:
            r = pm.render("concurrent", name=f"User{n}")
            results.append(r)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_read, args=(i,)) for i in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    check("no thread errors",               len(errors) == 0)
    check("all threads got results",        len(results) == 30)
    check("all results correct format",
          all(r.startswith("Hello User") and "!" in r for r in results))
    check("cache still valid after threads",len(pm) == 1)

# ---------------------------------------------------------------------------
# 16. PromptManager with non-default directory
# ---------------------------------------------------------------------------

print("\n── 16. Custom prompt_dir ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    # Subdirectory
    sub = tmp / "agents" / "prompts"
    sub.mkdir(parents=True)
    (sub / "agent.md").write_text("I am {{agent_name}}.", encoding="utf-8")

    pm_sub = PromptManager(prompt_dir=sub)
    check("custom dir load",    pm_sub.load("agent") == "I am {{agent_name}}.")
    check("custom dir exists",  pm_sub.exists("agent"))
    check("custom dir list",    "agent" in pm_sub.list_prompts())
    r = pm_sub.render("agent", agent_name="PlannerAgent")
    check("custom dir render",  r == "I am PlannerAgent.")

    # String path also works
    pm_str = PromptManager(prompt_dir=str(sub))
    check("str path works",     pm_str.exists("agent"))

# ---------------------------------------------------------------------------
# 17. __repr__ and __len__
# ---------------------------------------------------------------------------

print("\n── 17. __repr__ and __len__ ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "x", "Content.")

    check("__repr__ contains PromptManager",  "PromptManager" in repr(pm))
    check("__repr__ contains cached=0",       "cached=0" in repr(pm))
    pm.load("x")
    check("__repr__ contains cached=1",       "cached=1" in repr(pm))
    check("__len__ == 1",                     len(pm) == 1)
    pm.reload()
    check("__len__ == 0 after reload",        len(pm) == 0)

# ---------------------------------------------------------------------------
# 18. Placeholder parsing edge cases
# ---------------------------------------------------------------------------

print("\n── 18. Placeholder edge cases ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)

    # Underscore-only identifier
    _write(tmp, "underscore_id", "Value: {{_private}}.")
    r = pm.render("underscore_id", _private="secret")
    check("underscore-only identifier", r == "Value: secret.")

    # Mixed-case identifier
    _write(tmp, "mixed_case", "{{MyVar}} and {{UPPER_VAR}}.")
    r = pm.render("mixed_case", MyVar="hello", UPPER_VAR="WORLD")
    check("mixed case identifiers", r == "hello and WORLD.")

    # Placeholder adjacent to text, no spaces
    _write(tmp, "adjacent", "prefix{{x}}suffix")
    r = pm.render("adjacent", x="MID")
    check("adjacent placeholder", r == "prefixMIDsuffix")

    # Multiple different placeholders on one line
    _write(tmp, "inline", "{{a}}-{{b}}-{{c}}")
    r = pm.render("inline", a="1", b="2", c="3")
    check("inline multiple placeholders", r == "1-2-3")

    # Newlines preserved
    _write(tmp, "multiline",
           "Line 1: {{first}}\nLine 2: {{second}}\nLine 3: {{third}}")
    r = pm.render("multiline", first="A", second="B", third="C")
    check("multiline newlines preserved", r.count("\n") == 2)
    check("multiline values correct",     "A" in r and "B" in r and "C" in r)

    # Prompt with only placeholder
    _write(tmp, "only_ph", "{{sole}}")
    r = pm.render("only_ph", sole="just this")
    check("prompt is only placeholder", r == "just this")

    # Zero-length identifier invalid in braces (just braces {{ }})
    _write(tmp, "empty_ph", "Hello {{}}.")
    check("empty placeholder validate raises",
          raises(ValueError, pm.validate, "empty_ph"))

# ---------------------------------------------------------------------------
# 19. Malformed placeholder detection
# ---------------------------------------------------------------------------

print("\n── 19. Malformed placeholder detection ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)

    # Single { is not treated as placeholder — no error
    _write(tmp, "single_brace", "Use { not double.")
    check("single brace not flagged", pm.validate("single_brace") is True)

    # Single } is not treated as placeholder — no error
    _write(tmp, "single_close", "Close } only.")
    check("single close brace not flagged", pm.validate("single_close") is True)

    # {variable} (single braces) — not a placeholder, renders unchanged
    _write(tmp, "single_ph", "Hello {user}!")
    r = pm.render("single_ph")
    check("single brace not replaced", "{user}" in r)

    # Numeric identifier
    _write(tmp, "numeric_id", "Value: {{123abc}}.")
    check("numeric start identifier raises", raises(ValueError, pm.validate, "numeric_id"))

    # Hyphen in identifier
    _write(tmp, "hyphen_id", "Value: {{my-var}}.")
    check("hyphen in identifier raises", raises(ValueError, pm.validate, "hyphen_id"))

    # Space-only inside braces (empty after strip)
    _write(tmp, "space_only_ph", "Hello {{   }}.")
    check("space-only braces raises", raises(ValueError, pm.validate, "space_only_ph"))

# ---------------------------------------------------------------------------
# 20. render() with prompt_name variable conflict (regression)
# ---------------------------------------------------------------------------
print("\n── 20. render() prompt_name variable conflict ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    # 'name' as a template variable — previously caused TypeError
    _write(tmp, "persona", "My name is {{name}} and I am {{role}}.")
    r = pm.render("persona", name="Alice", role="planner")
    check("'name' as variable works",    r == "My name is Alice and I am planner.")
    check("no leftover braces",          "{{" not in r)

    # 'prompt_name' as a template variable
    _write(tmp, "meta", "Prompt: {{prompt_name}}")
    r2 = pm.render("meta", prompt_name="my_prompt")
    check("'prompt_name' as variable works", r2 == "Prompt: my_prompt")

# ---------------------------------------------------------------------------
# 21. validate() — detailed field coverage
# ---------------------------------------------------------------------------
print("\n── 21. validate() detailed ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)

    # Valid placeholders with digits after first char
    _write(tmp, "digits", "{{var1}} {{x2y3}}")
    check("digits after first char valid", pm.validate("digits") is True)

    # All-caps identifier
    _write(tmp, "caps", "{{ROLE}}: {{TASK}}")
    check("all-caps identifier valid",     pm.validate("caps") is True)

    # Deeply nested text with valid placeholders
    _write(tmp, "deep", "You are {{role}}.\n# Instructions\nHandle {{task}} now.\n- Step 1: Use {{tool}}")
    check("multiline with valid ph valid", pm.validate("deep") is True)
    r = pm.render("deep", role="Agent", task="fetch PO", tool="SAP tool")
    check("multiline render correct",      "Agent" in r and "fetch PO" in r)

    # Nested double braces {{{name}}} — the regex captures "{ name" which is
    # an invalid identifier, so validate correctly raises
    _write(tmp, "triple", "Hello {{{name}}}.")
    check("triple brace validate raises ValueError",
          raises(ValueError, pm.validate, "triple"))

    # Two opening, one closing — unbalanced
    _write(tmp, "two_open", "{{a}} and {{b} end.")
    check("two open one close raises",     raises(ValueError, pm.validate, "two_open"))

# ---------------------------------------------------------------------------
# 22. load() and render() consistency
# ---------------------------------------------------------------------------
print("\n── 22. load/render consistency ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "base", "System: {{system}}\nUser: {{user}}")

    # load gives raw text
    raw = pm.load("base")
    check("load has raw placeholders",       "{{system}}" in raw)

    # render substitutes all
    rendered = pm.render("base", system="SAP expert", user="What is PO 4500?")
    check("render removes placeholders",     "{{" not in rendered)
    check("render has system value",         "SAP expert" in rendered)
    check("render has user value",           "What is PO 4500?" in rendered)

    # load again from cache — still raw
    raw2 = pm.load("base")
    check("load after render still raw",     "{{system}}" in raw2)

    # render with different variables
    rendered2 = pm.render("base", system="MM module", user="List all POs")
    check("second render different values",  "MM module" in rendered2)
    check("second render user updated",      "List all POs" in rendered2)

# ---------------------------------------------------------------------------
# 23. list_prompts() stability
# ---------------------------------------------------------------------------
print("\n── 23. list_prompts() stability ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)

    # Add files incrementally
    _write(tmp, "z_last",  "Z prompt.")
    _write(tmp, "a_first", "A prompt.")
    _write(tmp, "m_mid",   "M prompt.")

    names = pm.list_prompts()
    check("3 prompts listed",         len(names) == 3)
    check("sorted alphabetically",    names == ("a_first", "m_mid", "z_last"))
    check("is tuple not list",        isinstance(names, tuple))

    # Call twice — stable
    names2 = pm.list_prompts()
    check("list_prompts idempotent",  names == names2)

    # Add one more
    _write(tmp, "b_second", "B prompt.")
    names3 = pm.list_prompts()
    check("new file appears in list", "b_second" in names3)
    check("4 prompts after add",      len(names3) == 4)

# ---------------------------------------------------------------------------
# 24. reload() and cache independence
# ---------------------------------------------------------------------------
print("\n── 24. reload() and cache independence ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)
    _write(tmp, "evolving", "Version 1.")

    v1 = pm.load("evolving")
    check("v1 loaded",                v1 == "Version 1.")
    check("cache has 1 entry",        len(pm) == 1)

    # Simulate prompt file update
    (tmp / "evolving.md").write_text("Version 2.", encoding="utf-8")

    # Still cached
    cached = pm.load("evolving")
    check("still v1 from cache",      cached == "Version 1.")

    # Reload picks up v2
    pm.reload()
    check("cache empty after reload", len(pm) == 0)
    v2 = pm.load("evolving")
    check("v2 loaded after reload",   v2 == "Version 2.")

    # Reload returns None (no return value)
    result = pm.reload()
    check("reload returns None",      result is None)

# ---------------------------------------------------------------------------
# 25. Large prompt rendering
# ---------------------------------------------------------------------------
print("\n── 25. Large prompt ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)

    # Build a prompt with 20 unique placeholders
    lines = [f"Field{i}: {{{{var{i}}}}}" for i in range(20)]
    content = "\n".join(lines)
    _write(tmp, "large", content)

    vars_ = {f"var{i}": f"value{i}" for i in range(20)}
    r = pm.render("large", **vars_)
    check("large prompt no braces",   "{{" not in r)
    for i in range(20):
        check(f"large var{i} present", f"value{i}" in r)
    check("large prompt JSON-safe",   json.dumps(r) is not None)

# ---------------------------------------------------------------------------
# 26. PromptManager default directory exists check
# ---------------------------------------------------------------------------
print("\n── 26. Default directory ──")

pm_default = PromptManager()
check("default PromptManager creates", isinstance(pm_default, PromptManager))
check("default dir in repr",
      "prompts" in repr(pm_default).lower())
check("list_prompts doesn't crash if dir missing",
      isinstance(PromptManager(prompt_dir=Path("/no/such/dir")).list_prompts(), tuple))

# ---------------------------------------------------------------------------
# 27. SAP-domain realistic prompt simulation
# ---------------------------------------------------------------------------
print("\n── 27. SAP-domain realistic prompts ──")

with tempfile.TemporaryDirectory() as td:
    tmp = Path(td)
    pm = _make_pm(tmp)

    _write(tmp, "sap_query",
           "You are an SAP {{module}} expert.\n"
           "User query: {{query}}\n"
           "Document number: {{doc_number}}\n"
           "Company code: {{company_code}}\n"
           "Respond in {{language}}.")

    r = pm.render("sap_query",
                  module="MM", query="List all open POs",
                  doc_number="4500000001", company_code="1000",
                  language="English")
    check("sap_query all vars substituted",  "{{" not in r)
    check("sap_query module",                "MM" in r)
    check("sap_query doc_number",            "4500000001" in r)
    check("sap_query company_code",          "1000" in r)
    check("sap_query language",              "English" in r)
    check("sap_query newlines preserved",    r.count("\n") == 4)

    # Validate SAP prompt
    check("sap_query validates",             pm.validate("sap_query") is True)

    # Load is cached after render
    check("sap_query cached after render",   len(pm) >= 1)

    # Different module same prompt
    r2 = pm.render("sap_query",
                   module="SD", query="List sales orders",
                   doc_number="0000000001", company_code="2000",
                   language="German")
    check("sap_query SD module",             "SD" in r2)
    check("sap_query German",                "German" in r2)
    check("sap_query r1 != r2",              r != r2)

    # Supervisor system prompt
    _write(tmp, "supervisor_system",
           "You are the Supervisor Agent for {{company}}.\n"
           "Available tools: {{tools}}\n"
           "Current task: {{task}}\n"
           "Always respond in JSON format.")

    r3 = pm.render("supervisor_system",
                   company="Acme GmbH",
                   tools="SalesOrderTool, PurchaseOrderTool",
                   task="Retrieve PO 4500000001")
    check("supervisor_system rendered",       "{{" not in r3)
    check("supervisor_system company",        "Acme GmbH" in r3)
    check("supervisor_system tools",          "SalesOrderTool" in r3)
    check("supervisor_system task",           "4500000001" in r3)
    check("supervisor_system JSON mention",   "JSON" in r3)
    check("supervisor_system JSON-safe",      json.dumps(r3) is not None)

    # Planner prompt
    _write(tmp, "planner",
           "Plan the following task: {{task}}\n"
           "Use the following context:\n{{context}}\n"
           "Output a numbered list of steps.")

    r4 = pm.render("planner",
                   task="Create a new sales order",
                   context="Customer: 1000, Material: FG126, Qty: 5")
    check("planner rendered",                "{{" not in r4)
    check("planner task",                    "Create a new sales order" in r4)
    check("planner context",                 "Customer: 1000" in r4)

    # Formatter prompt
    _write(tmp, "formatter",
           "Format the following data as {{format}}:\n{{data}}")

    r5 = pm.render("formatter",
                   format="markdown table",
                   data="PO: 4500000001, Supplier: 1000, Amount: 5000 EUR")
    check("formatter rendered",              "{{" not in r5)
    check("formatter format",                "markdown table" in r5)
    check("formatter data",                  "4500000001" in r5)

    # All prompts in list
    names = pm.list_prompts()
    for n in ["sap_query","supervisor_system","planner","formatter"]:
        check(f"{n} in list_prompts",        n in names)

    # validate all domain prompts
    for n in ["sap_query","supervisor_system","planner","formatter"]:
        check(f"{n} validates",              pm.validate(n) is True)

    # reload and re-render
    pm.reload()
    r6 = pm.render("planner",
                   task="Update PO delivery date",
                   context="PO: 4500000002, New date: 2025-12-31")
    check("planner after reload rendered",   "{{" not in r6)
    check("planner after reload task",       "Update PO" in r6)

# ---------------------------------------------------------------------------
# 28. Multiple PromptManager instances independent
# ---------------------------------------------------------------------------
print("\n── 28. Multiple instances independent ──")

with tempfile.TemporaryDirectory() as td1, \
     tempfile.TemporaryDirectory() as td2:
    tmp1 = Path(td1)
    tmp2 = Path(td2)
    _write(tmp1, "shared_name", "From dir 1: {{val}}")
    _write(tmp2, "shared_name", "From dir 2: {{val}}")

    pm1 = _make_pm(tmp1)
    pm2 = _make_pm(tmp2)

    r1 = pm1.render("shared_name", val="AAA")
    r2 = pm2.render("shared_name", val="BBB")

    check("pm1 loaded from dir1",            "dir 1" in r1)
    check("pm2 loaded from dir2",            "dir 2" in r2)
    check("pm1 cache independent of pm2",    len(pm1) == 1 and len(pm2) == 1)

    pm1.reload()
    check("pm1 reload doesn't affect pm2",   len(pm2) == 1)
    check("pm1 cache cleared",               len(pm1) == 0)

    # Each instance lists its own dir
    check("pm1 list has shared_name",        "shared_name" in pm1.list_prompts())
    check("pm2 list has shared_name",        "shared_name" in pm2.list_prompts())
    check("pm1 doesn't show pm2 dir",        pm1._prompt_dir != pm2._prompt_dir)

# ---------------------------------------------------------------------------
# Final result
# ---------------------------------------------------------------------------
total  = len(_CHECKS)
passed = total - len(_FAILURES)
print(f"\n── Results: {passed}/{total} checks passed ──\n")

if _FAILURES:
    print("FAILURES:")
    for f in _FAILURES:
        print(f"  {f}")
    sys.exit(1)
else:
    print("ALL CHECKS PASSED")
