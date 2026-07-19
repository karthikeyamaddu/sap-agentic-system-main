# CURRENT STATE

---

## Project Name

**Enterprise Multi-Agent SAP AI Copilot**
Full-stack AI agent platform — SAP Tool Layer complete, LLM Runtime Layer complete, Agent Layer complete, LangGraph Orchestration complete, Phase 6 Conversational / Delivery / Approval / Notification agents in progress.

---

## Phase 1 — Explorer Layer (`sap_explorer/`) — FROZEN ✅

All 7 modules frozen.

---

## Phase 2 — SAP Tool Layer (`sap_tools/`) — COMPLETE ✅

| Module | Assertions | Status |
|---|---|---|
| `sap_tools/exceptions.py` | 163 ✅ | ✅ Frozen |
| `sap_tools/registry.py` | 91 ✅ | ✅ Frozen |
| `sap_tools/query_builder.py` | 177 ✅ | ✅ Frozen |
| `sap_tools/base.py` | 161 ✅ | ✅ Frozen |
| `sap_tools/sales_tools.py` | 183 ✅ | ✅ Frozen |
| `sap_tools/purchase_tools.py` | 169 ✅ | ✅ Frozen |
| `sap_tools/__init__.py` | 198 ✅ | ✅ Frozen |

**Phase 2 total: 1,142 assertions**

---

## Phase 3 — LLM Runtime Layer (`llm/`) — COMPLETE ✅

| Module | Responsibility | Assertions | Status |
|---|---|---|---|
| `llm/exceptions.py` | LLM exception hierarchy | 265 ✅ | ✅ Frozen |
| `llm/models.py` | LLMRequest/Response, TokenUsage, GenerationConfig, ModelInfo, enums | 266 ✅ | ✅ Frozen |
| `llm/prompt_manager.py` | Prompt loading, caching, rendering, validation | 194 ✅ | ✅ Frozen |
| `llm/base.py` | `BaseLLMProvider` ABC | 194 ✅ | ✅ Frozen |
| `llm/providers/gemini.py` | Production Gemini adapter | 218 ✅ | ✅ Frozen |
| `llm/factory.py` | `LLMFactory` — thread-safe provider registry and factory | 118 ✅ | ✅ Frozen |
| `llm/providers/groq.py` | Groq Chat Completions adapter | 315 ✅ | ✅ Frozen |
| `llm/providers/openrouter.py` | OpenRouter unified API adapter | 207 ✅ | ✅ Frozen |

**Phase 3 total: 1,777 assertions**

---

## Phase 4 — Agent Layer (`agents/`) — COMPLETE ✅

| Module | Responsibility | Assertions | Status |
|---|---|---|---|
| `agents/base_agent.py` | `BaseAgent` ABC for all agents | 224 ✅ | ✅ Frozen |
| `agents/supervisor_agent.py` | `SupervisorAgent` orchestration brain | 264 ✅ | ✅ Frozen |
| `agents/planner_agent.py` | `PlannerAgent` reasoning and decomposition | 278 ✅ | ✅ Frozen |
| `agents/sap_agent.py` | `SAPAgent` OData tool execution engine | 317 ✅ | ✅ Frozen |
| `agents/formatter_agent.py` | `FormatterAgent` enterprise response synthesis | 317 ✅ | ✅ Frozen |
| `runtime/copilot.py` | `EnterpriseCopilot` public API & orchestration | 342 ✅ | ✅ Frozen |

**Phase 4 total: 1,742 assertions**

---

## Phase 5 — LangGraph Orchestration (`langgraph_runtime/`) — COMPLETE ✅

| Module | Responsibility | Assertions | Status |
|---|---|---|---|
| `langgraph_runtime/state.py` | `GraphState` immutable state models | 257 ✅ | ✅ Frozen |
| `langgraph_runtime/graph.py` | `GraphRuntime` LangGraph nodes and edges | 304 ✅ | ✅ Frozen |
| `runtime/copilot.py` | `EnterpriseCopilot` migrated to LangGraph | 150 ✅ | ✅ Frozen |

**Phase 5 total: 711 assertions**

---

## Phase 6 — Conversational & Delivery Agents — IN PROGRESS 🔄

| Step | Module | Responsibility | Assertions | Status |
|---|---|---|---|---|
| Step 1 | `agents/memory_agent.py` | `MemoryAgent` — conversational context, entity resolution | 346 ✅ | ✅ **DONE** |
| Step 2 | `agents/email_agent.py` | `EmailAgent` — professional email generation & SMTP delivery | 431 ✅ | ✅ **DONE** |
| Step 3 | `agents/human_in_loop_agent.py` | `HumanInLoopAgent` — approval gateway, risk classification, lifecycle | 531 ✅ | ✅ **DONE** |
| Step 4 | `agents/notification_agent.py` | `NotificationAgent` — dispatching & routing notifications | 505 ✅ | ✅ **DONE** |
| Step 5 | `agents/scheduler_agent.py` | `SchedulerAgent` — recurring report scheduling | — | 🔲 Pending |

**Phase 6 total so far: 1,813 assertions**

### Phase 6 — New Prompts Added

| Prompt File | Purpose |
|---|---|
| `llm/prompts/email_system.md` | EmailAgent system instructions — professional tone, no hallucination |
| `llm/prompts/email.md` | EmailAgent generation template — parameterised with recipient, content, hints |
| `llm/prompts/human_system.md` | HumanInLoopAgent system instructions — conservative, risk-classification only |
| `llm/prompts/human_review.md` | HumanInLoopAgent review template — approval summary generation |
| `llm/prompts/notification_system.md` | NotificationAgent system instructions — channel routing guidelines |
| `llm/prompts/notification.md` | NotificationAgent summary prompt — concise event summaries |

---

## Verification Scripts

| Script | Target | Assertions | Status |
|---|---|---|---|
| `_verify_exceptions.py` | `sap_tools/exceptions.py`|
| `_verify_query_builder.py` | `sap_tools/query_builder.py` | 177 | ✅ |
| `_verify_base_tool.py` | `sap_tools/base.py` | 161 | ✅ |
| `_verify_sales_tool.py` | `sap_tools/sales_tools.py` | 183 | ✅ |
| `_verify_purchase_tool.py` | `sap_tools/purchase_tools.py` | 169 | ✅ |
| `_verify_public_api.py` | `sap_tools/__init__.py` | 198 | ✅ |
| `_verify_llm_exceptions.py` | `llm/exceptions.py` | 265 | ✅ |
| `_verify_llm_models.py` | `llm/models.py` | 266 | ✅ |
| `_verify_prompt_manager.py` | `llm/prompt_manager.py` | 194 | ✅ |
| `_verify_llm_base.py` | `llm/base.py` | 194 | ✅ |
| `_verify_gemini_provider.py` | `llm/providers/gemini.py` | 218 | ✅ |
| `_verify_llm_factory.py` | `llm/factory.py` | 118 | ✅ |
| `_verify_groq_provider.py` | `llm/providers/groq.py` | 315 | ✅ |
| `_verify_openrouter_provider.py` | `llm/providers/openrouter.py` | 207 | ✅ |
| `_verify_base_agent.py` | `agents/base_agent.py` | 224 | ✅ |
| `_verify_supervisor_agent.py` | `agents/supervisor_agent.py` | 264 | ✅ |
| `_verify_planner_agent.py` | `agents/planner_agent.py` | 278 | ✅ |
| `_verify_sap_agent.py` | `agents/sap_agent.py` | 317 | ✅ |
| `_verify_formatter_agent.py` | `agents/formatter_agent.py` | 317 | ✅ |
| `_verify_copilot.py` | `runtime/copilot.py` | 150 | ✅ |
| `_verify_langgraph_state.py` | `langgraph_runtime/state.py` | 257 | ✅ |
| `_verify_langgraph_graph.py` | `langgraph_runtime/graph.py` | 304 | ✅ |
| `_verify_memory_agent.py` | `agents/memory_agent.py` | 346 | ✅ |
| `_verify_email_agent.py` | `agents/email_agent.py` | 431 | ✅ |
| `_verify_human_in_loop_agent.py` | `agents/human_in_loop_agent.py` | 531 | ✅ |
| `_verify_notification_agent.py` | `agents/notification_agent.py` | 505 | ✅ |
| `_verify_execution_context.py` | `runtime/execution_context.py` | — | ✅ |
| `_smoke_test.py` | Explorer registry/alias | — | ✅ |
| `_verify_cleanup.py` | Explorer `_Type` key cleanup | — | ✅ |

### 🏁 Grand Total: 6,843 assertions — all passing

---

## Current Folder Structure

```
/
├── sap_explorer/                 # Phase 1 — FROZEN ✅
├── sap_tools/                    # Phase 2 — COMPLETE ✅  v1.0.0
│   └── ARCHITECTURE.md           # Full architecture documentation
├── llm/                          # Phase 3 — COMPLETE ✅
│   ├── __init__.py
│   ├── exceptions.py             # ✅ 265
│   ├── models.py                 # ✅ 266
│   ├── prompt_manager.py         # ✅ 194
│   ├── base.py                   # ✅ 194
│   ├── factory.py                # ✅ 118  ← LLMFactory
│   ├── prompts/
│   │   ├── planner_plan.md       # ✅ Frozen
│   │   ├── supervisor_plan.md    # ✅ Frozen
│   │   ├── formatter_prompt.md   # ✅ Frozen
│   │   ├── sap_agent.md          # ✅ Frozen
│   │   ├── email_system.md       # ✅ NEW — Phase 6 Step 2
│   │   ├── email.md              # ✅ NEW — Phase 6 Step 2
│   │   ├── notification_system.md # ✅ NEW — Phase 6 Step 4
│   │   └── notification.md       # ✅ NEW — Phase 6 Step 4
│   └── providers/
│       ├── __init__.py
│       ├── gemini.py             # ✅ 218
│       ├── groq.py               # ✅ 315
│       └── openrouter.py         # ✅ 207
├── agents/                       # Phase 4 + Phase 6 — IN PROGRESS
│   ├── __init__.py
│   ├── base_agent.py             # ✅ 224  ← Phase 4 Step 1
│   ├── supervisor_agent.py       # ✅ 264  ← Phase 4 Step 2
│   ├── planner_agent.py          # ✅ 278  ← Phase 4 Step 3
│   ├── sap_agent.py              # ✅ 317  ← Phase 4 Step 4
│   ├── formatter_agent.py        # ✅ 317  ← Phase 4 Step 5
│   ├── memory_agent.py           # ✅ 346  ← Phase 6 Step 1
│   ├── email_agent.py            # ✅ 431  ← Phase 6 Step 2
│   ├── human_in_loop_agent.py    # ✅ 531  ← Phase 6 Step 3
│   └── notification_agent.py     # ✅ 505  ← Phase 6 Step 4 NEW
├── runtime/                      # Copilot Orchestration
│   ├── __init__.py
│   ├── copilot.py                # ✅ 342  ← Phase 4 Step 6
│   └── execution_context.py      # ✅ NEW
├── langgraph_runtime/            # Phase 5 — COMPLETE ✅
│   ├── __init__.py
│   ├── state.py                  # ✅ 257  ← Phase 5 Step 1
│   └── graph.py                  # ✅ 304  ← Phase 5 Step 2
├── tests/
│   ├── run_all_tests.py          # Universal test runner
│   ├── _verify_exceptions.py     # ✅
│   ├── _verify_registry.py       # ✅
│   ├── _verify_query_builder.py  # ✅
│   ├── _verify_base_tool.py      # ✅
│   ├── _verify_sales_tool.py     # ✅
│   ├── _verify_purchase_tool.py  # ✅
│   ├── _verify_public_api.py     # ✅
│   ├── _verify_llm_exceptions.py # ✅
│   ├── _verify_llm_models.py     # ✅
│   ├── _verify_prompt_manager.py # ✅
│   ├── _verify_llm_base.py       # ✅
│   ├── _verify_gemini_provider.py# ✅
│   ├── _verify_llm_factory.py    # ✅
│   ├── _verify_groq_provider.py  # ✅
│   ├── _verify_openrouter_provider.py # ✅
│   ├── _verify_base_agent.py     # ✅
│   ├── _verify_supervisor_agent.py # ✅
│   ├── _verify_planner_agent.py  # ✅
│   ├── _verify_sap_agent.py      # ✅
│   ├── _verify_formatter_agent.py# ✅
│   ├── _verify_copilot.py        # ✅
│   ├── _verify_langgraph_state.py# ✅
│   ├── _verify_langgraph_graph.py# ✅
│   ├── _verify_memory_agent.py   # ✅ 346 assertions
│   ├── _verify_email_agent.py    # ✅ 431 assertions
│   ├── _verify_human_in_loop_agent.py # ✅ 531 assertions
│   ├── _verify_notification_agent.py # ✅ NEW — 505 assertions
│   └── _verify_execution_context.py # ✅
└── docs/
    └── CURRENT_STATE.MD          # ← THIS FILE
```

---

## Provider Design Pattern (all three adapters follow this)

```python
class XxxProvider(BaseLLMProvider):
    # API key resolution (priority):
    # 1. explicit api_key arg
    # 2. XXX_API_KEYS env var (comma-separated, first used)
    # 3. XXX_API_KEY env var
    # Keys stored as immutable tuple — never logged

    def __init__(self, model=DEFAULT, generation_config=None,
                 prompt_manager=None, api_key=None): ...
    def generate(self, request: LLMRequest) -> LLMResponse: ...
    def generate_json(self, request: LLMRequest) -> LLMResponse: ...
    def stream(self, request: LLMRequest) -> Iterator[LLMResponse]: ...
    def health(self) -> bool: ...          # cached init state, no network
    def model_info(self) -> ModelInfo: ... # static lookup, no network

# Self-registers at module import:
LLMFactory.register_provider("xxx", XxxProvider)
```

### Provider-specific notes

| Provider | SDK / Transport | JSON mode | Streaming | Default model |
|---|---|---|---|---|
| `GeminiProvider` | `google-generativeai` SDK | `response_mime_type=application/json` | SDK `stream=True` | `gemini-2.5-flash` |
| `GroqProvider` | `groq` SDK (OpenAI-compat) | `response_format={"type":"json_object"}` | SDK `stream=True` + `stream_options` | `llama-3.3-70b-versatile` |
| `OpenRouterProvider` | `requests` REST (OpenAI-compat) | `response_format={"type":"json_object"}` | SSE `iter_lines()` | `meta-llama/llama-3.3-70b-instruct` |

---

## Phase 6 Agent Design Pattern

```python
class XxxAgent(BaseAgent):
    """Single-responsibility agent — does ONE thing only."""

    # Frozen dataclasses for all I/O
    # EmailRequest / EmailResult / MemoryEntry / MemoryContext etc.

    def __init__(self, provider, prompt_manager, **config): ...

    def plan(self, *args) -> ImmutableResult: ...    # prepare/generate
    def execute(self, *args) -> ImmutableResult: ... # deliver/store
    def run(self, request) -> ImmutableResult | LLMResponse: ...
```

### Phase 6 Agent Responsibilities

| Agent | Does | Does NOT |
|---|---|---|
| `MemoryAgent` | Store conversation turns, resolve pronouns ("it", "that one") | Plan, execute SAP, format, orchestrate |
| `EmailAgent` | Generate professional email via LLM, deliver via SMTP | Query SAP, plan workflows, route requests |
| `HumanInLoopAgent` | Evaluate risk, create approval requests, manage PENDING→APPROVED/REJECTED/EXPIRED lifecycle | Execute SAP, send emails, plan, orchestrate |
| `NotificationAgent` | Format and route notifications to appropriate delivery channel | Query SAP, send SMTP directly, plan, orchestrate |
| `SchedulerAgent` *(pending)* | Manage recurring task schedules | Execute tasks directly |
| `ReportAgent` *(pending)* | Assemble multi-section reports | Query SAP directly |

---

## SMTP Configuration (EmailAgent)

```bash
# Environment variables — no credentials ever hardcoded
SMTP_HOST=smtp.gmail.com          # or smtp.office365.com, email-smtp.us-east-1.amazonaws.com
SMTP_PORT=587
SMTP_USERNAME=user@company.com
SMTP_PASSWORD=app_password_here
SMTP_USE_TLS=true                 # false for port 465 / plain SMTP
```

---

## `llm/factory.py` — LLMFactory

```python
# All three providers auto-register on import
from llm.factory import LLMFactory
from llm.providers.groq import GroqProvider        # triggers groq registration
from llm.providers.openrouter import OpenRouterProvider  # triggers openrouter registration

# Create by name
provider = LLMFactory.create("gemini",     model="gemini-2.5-flash",                api_key="...")
provider = LLMFactory.create("groq",       model="llama-3.3-70b-versatile",         api_key="...")
provider = LLMFactory.create("openrouter", model="meta-llama/llama-3.3-70b-instruct", api_key="...")

# Create from environment (LLM_PROVIDER=gemini|groq|openrouter)
provider = LLMFactory.create_from_env()

# Registry
LLMFactory.available_providers()  # → ("gemini", "groq", "openrouter")
LLMFactory.is_registered("groq")  # → True
```

---

## Git Commits

| Commit | Description |
|---|---|
| `1c3ca2f` | `feat: initial commit - SAP OData Explorer` |
| `b3b9284` | `feat(sap-tool-layer): exceptions + registry (steps 1 & 2)` |
| `6910a29` | `feat(sap-tool-layer): OData V4 QueryBuilder (step 3)` |
| `a1095d8` | `feat(sap-tool-layer): BaseTool transport abstraction (step 4)` |
| `5ef9c00` | `feat(sap-tool-layer): SalesOrderTool + SalesOrderItemTool (step 5)` |
| `f413b36` | `feat(sap-tool-layer): PurchaseOrderTool + PurchaseOrderItemTool (step 6)` |
| `34cabf6` | `feat(sap-tool-layer): wire __init__.py public SDK surface v1.0.0 (step 7)` |
| `0733dd0` | `feat(llm-layer): LLM exception hierarchy (phase 3 step 1)` |
| `0845e08` | `feat(llm-layer): LLM value objects — phase 3 step 2` |
| `0fd086b` | `feat(llm-layer): PromptManager — phase 3 step 3` |
| `0f87f17` | `feat(llm-layer): BaseLLMProvider ABC — phase 3 step 4` |
| `8eea653` | `feat(llm-layer): GeminiProvider production adapter — phase 3 step 5` |
| `f92f9c1` | `feat(llm-layer): LLMFactory provider registry — phase 3 step 6` |
| `a4c9d5e` | `feat(llm-layer): GroqProvider + OpenRouterProvider adapters — phase 3 steps 7 & 8` |
| `848279d` | `feat(agent-layer): BaseAgent abstract foundation — phase 4 step 1` |
| `b1f22cb` | `feat(agent-layer): SupervisorAgent orchestration — phase 4 step 2` |
| `04b29d7` | `feat(agent-layer): PlannerAgent execution workflows — phase 4 step 3` |
| `59c3ff2` | `feat(agent-layer): SAPAgent execution engine — phase 4 step 4` |
| `259263d` | `feat(agent-layer): FormatterAgent response synthesis — phase 4 step 5` |
| `9a98bbc` | `feat(agent-layer): EnterpriseCopilot public API & orchestration — phase 4 step 6` |
| `7ff0164` | `feat(langgraph): GraphState immutable state models — phase 5 step 1` |
| `366f819` | `feat(langgraph): GraphRuntime orchestration wiring — phase 5 step 2` |
| `dda5683` | `feat(langgraph): EnterpriseCopilot migration to GraphRuntime — phase 5 step 3` |
| `6111011` | `feat: initial commit before adding conversational system` |
| `4bcac7c` | `feat(phase6): MemoryAgent + EmailAgent — phase 6 steps 1 & 2` |
| `8a5be71` | `feat(phase6): HumanInLoopAgent — phase 6 step 3` |
| *(this commit)* | `feat(phase6): NotificationAgent — phase 6 step 4` |

---

## Next Up — Phase 6 Step 5

```python
# agents/scheduler_agent.py
class SchedulerAgent(BaseAgent):
    """Manages recurring report schedules.
    Delegates report generation to ReportAgent.
    Delegates delivery to EmailAgent.
    Pauses for HumanInLoopAgent approval when required.
    Does NOT query SAP directly.
    """
    def schedule(self, cron: str, task: ScheduledTask) -> ScheduleEntry: ...
    def cancel(self, schedule_id: str) -> bool: ...
    def list_schedules(self) -> tuple[ScheduleEntry, ...]: ...
    def plan(self, *args) -> ...: ...
    def execute(self, *args) -> ...: ...
    def run(self, request) -> ...: ...
```

---

## How to Run All Checks

```bash
# From project root — run_all_tests.py sets PYTHONPATH automatically
python tests/run_all_tests.py

# Or run individually
python tests/_verify_memory_agent.py          # 346
python tests/_verify_email_agent.py           # 431
python tests/_verify_human_in_loop_agent.py   # 531
python tests/_verify_notification_agent.py    # 505
```

Grand total: **6,843 assertions**

---

## Future Addons

| # | Feature | Context |
|---|---|---|
| 1 | **Multi-provider usage aggregation** | When implementing a multi-provider agentic system (where e.g. Planner uses Groq and Formatter uses Gemini), update `runtime/copilot.py` to collect provider instances from all agents, deduplicate by object identity, and sum `_session_*` fields across all unique providers before building the usage summary. Currently, all agents share one provider instance so this is not needed. |
