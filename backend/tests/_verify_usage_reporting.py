"""
tests/_verify_usage_reporting.py
================================
Verifies that LLM Usage Reporting functions properly across BaseLLMProvider
and that EnterpriseCopilot automatically appends the token tracking.
"""

import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))

from llm.base import BaseLLMProvider
from llm.models import GenerationConfig, LLMRequest, LLMResponse, ModelInfo, TokenUsage, FinishReason
from runtime.copilot import EnterpriseCopilot

def check(label: str, condition: bool) -> None:
    if condition:
        print(f"  [OK] {label}")
    else:
        print(f"[FAIL] {label}")
        sys.exit(1)

def raises(exc_type, func, *args, **kwargs) -> bool:
    try:
        func(*args, **kwargs)
        return False
    except exc_type:
        return True
    except Exception:
        return False

# ---------------------------------------------------------------------------
# 1. Mock Provider that tracks usage
# ---------------------------------------------------------------------------
print("\n-- 1. BaseLLMProvider tracking logic --")

class MockProvider(BaseLLMProvider):
    def generate(self, request: LLMRequest) -> LLMResponse:
        # Simulate an LLM call that took 100ms and used tokens
        usage = TokenUsage(prompt_tokens=10, completion_tokens=20, total_tokens=30)
        self.track_usage(usage, latency_ms=100.0)
        return LLMResponse(
            text="Mock response",
            provider=self.provider_name,
            model=self._default_model,
            finish_reason=FinishReason.STOP.value,
            usage=usage,
            latency_ms=100.0,
            request_id=request.request_id
        )

    def generate_json(self, request: LLMRequest) -> LLMResponse:
        usage = TokenUsage(prompt_tokens=5, completion_tokens=5, total_tokens=10)
        self.track_usage(usage, latency_ms=50.0)
        return LLMResponse(
            text='{"mock": "response"}',
            provider=self.provider_name,
            model=self._default_model,
            finish_reason=FinishReason.STOP.value,
            usage=usage,
            latency_ms=50.0,
            request_id=request.request_id
        )

    def stream(self, request: LLMRequest):
        usage = TokenUsage(prompt_tokens=100, completion_tokens=200, total_tokens=300)
        self.track_usage(usage, latency_ms=500.0)
        yield LLMResponse(
            text="Mock response stream",
            provider=self.provider_name,
            model=self._default_model,
            finish_reason=FinishReason.STOP.value,
            usage=usage,
            latency_ms=500.0,
            request_id=request.request_id
        )

    def health(self) -> bool:
        return True

    def model_info(self) -> ModelInfo:
        return ModelInfo(
            provider=self.provider_name,
            model=self._default_model,
            display_name="Mock",
            context_window=1000,
            max_output_tokens=100,
            supports_streaming=True,
            supports_json=True
        )

provider = MockProvider("mock", "mock-model")

check("initial prompt_tokens is 0", provider._session_prompt_tokens == 0)
check("initial total_tokens is 0", provider._session_total_tokens == 0)

req = LLMRequest(user_prompt="test", request_id="123")
provider.generate(req)

check("accumulates after 1 generate", provider._session_total_tokens == 30)
check("latency accumulates", provider._session_latency_ms == 100.0)

provider.generate_json(req)
check("accumulates after 2 calls", provider._session_total_tokens == 40)
check("prompt_tokens accumulates", provider._session_prompt_tokens == 15)

# Test missing/empty TokenUsage handling
provider.track_usage(None, latency_ms=10.0)
check("gracefully handles missing TokenUsage", provider._session_total_tokens == 40)
check("missing TokenUsage still adds latency", provider._session_latency_ms == 160.0)

summary = provider.get_usage_summary()
check("summary is a string", isinstance(summary, str))
check("summary contains Provider", "Provider: mock" in summary)
check("summary contains Model", "Model: mock-model" in summary)
check("summary contains Total Tokens", "Total Tokens: 40" in summary)
check("summary contains Latency", "Latency: 160.0ms" in summary)

# ---------------------------------------------------------------------------
# 2. EnterpriseCopilot Public Interface & Output verification
# ---------------------------------------------------------------------------
print("\n-- 2. EnterpriseCopilot Appending --")

# The actual runtime/copilot.py needs the mocked provider injected
from agents.supervisor_agent import SupervisorAgent
from agents.planner_agent import PlannerAgent
from agents.sap_agent import SAPAgent
from agents.formatter_agent import FormatterAgent

supervisor = SupervisorAgent(provider=provider, prompt_manager=None)
planner = PlannerAgent(provider=provider, prompt_manager=None)
sap_agent = SAPAgent(provider=provider, prompt_manager=None)
formatter = FormatterAgent(provider=provider, prompt_manager=None)

copilot = EnterpriseCopilot(
    supervisor=supervisor,
    planner=planner,
    sap_agent=sap_agent,
    formatter=formatter
)

# Mock the graph runtime entirely since we don't want to actually run langgraph
from agents.formatter_agent import FormattedResponse, FormatType
from langgraph_runtime.state import GraphState

class MockGraphRuntime:
    def invoke(self, initial_state: GraphState) -> GraphState:
        # Simulate agents running and using tokens
        provider.track_usage(TokenUsage(prompt_tokens=100, completion_tokens=100, total_tokens=200), latency_ms=1000)
        
        from agents.sap_agent import ExecutionResult
        from agents.planner_agent import ExecutionWorkflow
        
        fr = FormattedResponse(
            request_id=initial_state.request_id,
            format=FormatType.PLAIN_TEXT,
            content="Final Formatted Output",
            sections=(),
        )
        
        return GraphState(
            request_id=initial_state.request_id,
            user_prompt=initial_state.user_prompt,
            metadata=initial_state.metadata,
            workflow=ExecutionWorkflow("req", (), 0, 0),
            execution_result=ExecutionResult("req", (), (), (), (), 0.0),
            formatted_response=fr
        )

copilot.graph_runtime = MockGraphRuntime()

response = copilot.run("Test copilot run")
check("response is CopilotResponse", type(response).__name__ == "CopilotResponse")

text = response.text
check("appends summary header", "LLM Usage Summary" in text)
check("preserves original content", "Final Formatted Output" in text)
check("includes updated total tokens", "Total Tokens: 240" in text)
check("includes updated latency formatted to s", "1.16s" in text)

print("\nAll checks passed successfully!")
