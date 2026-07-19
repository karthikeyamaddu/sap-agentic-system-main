"""
scripts/test_system.py
Dynamic execution router for testing agent routing based on Supervisor output.
"""
import os
import pathlib
import sys
import time
import uuid

# Load environment
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from demo import load_env_file, ensure_provider_registration
load_env_file(pathlib.Path(".env"))
ensure_provider_registration()

from llm.factory import LLMFactory
from llm.prompt_manager import PromptManager
from llm.models import LLMRequest

from agents.supervisor_agent import SupervisorAgent
from agents.planner_agent import PlannerAgent
from agents.sap_agent import SAPAgent
from agents.formatter_agent import FormatterAgent
from agents.email_agent import EmailAgent

def main():
    print("Initializing System...")
    pm = PromptManager()
    
    provider_name = os.environ.get("LLM_PROVIDER", "gemini").strip()
    model_name = os.environ.get("LLM_MODEL", "").strip() or None
    print(f"Creating LLM Provider: {provider_name} (Model: {model_name or 'Default'})")
    
    provider = LLMFactory.create(
        provider=provider_name, 
        model=model_name,
        prompt_manager=pm
    )

    planner = PlannerAgent(provider=provider, prompt_manager=pm)
    sap_agent = SAPAgent(provider=provider, prompt_manager=pm)
    formatter = FormatterAgent(provider=provider, prompt_manager=pm)
    email_agent = EmailAgent(provider=provider, prompt_manager=pm)

    from agents.memory_agent import MemoryAgent
    memory = MemoryAgent(provider=provider, prompt_manager=pm)

    downstream_agents = {
        "planner": planner,
        "sap": sap_agent,
        "formatter": formatter,
        "email": email_agent,
    }

    supervisor = SupervisorAgent(
        provider=provider, 
        prompt_manager=pm,
        downstream_agents=downstream_agents
    )

    print("\nSystem ready! Type your request below (or 'exit' to quit).")
    
    while True:
        try:
            prompt = input("\nUser> ")
        except (EOFError, KeyboardInterrupt):
            break
            
        if prompt.lower() in ("exit", "quit"):
            break
        if not prompt.strip():
            continue

        # Inject structured memory context if any prior turns exist
        context_block = memory.build_context_string()
        if context_block:
            print("\n[Memory] Injecting context into prompt:")
            print("-" * 40)
            print(context_block)
            print("-" * 40)
        user_prompt_with_context = (
            context_block + "\n\n" + prompt if context_block else prompt
        )

        # We pass a recipient in the metadata so EmailAgent knows who to send to if it triggers
        request = LLMRequest(
            user_prompt=user_prompt_with_context,
            request_id=str(uuid.uuid4()),
            metadata={"recipient": "karthikeyamaddu@gmail.com"}
        )

        turn_start = time.perf_counter()
        
        print("\n[Supervisor] Analyzing request...")
        try:
            plan = supervisor.plan(request)
        except Exception as e:
            print(f"[Error] Supervisor failed: {e}")
            continue
            
        print(f"  Task Type: {plan.task_type.name}")
        print(f"  Reasoning: {plan.reasoning}")
        print(f"  Routing to agents: {plan.ordered_agents}")
        
        # Simple dynamic router based on supervisor's returned sequence
        workflow = None
        sap_result = None
        final_response = None
        final_entities = []

        try:
            for agent_name in plan.ordered_agents:
                if agent_name == "planner":
                    print("\n[Planner] Generating workflow steps...")
                    workflow = planner.plan(request)
                    for step in workflow.steps:
                        print(f"    - {step.title} (Target: {step.target_agent})")
                
                elif agent_name == "sap":
                    print("\n[SAP Agent] Executing workflow against SAP...")
                    if workflow:
                        sap_result = sap_agent.execute(workflow)
                        print(f"    - Success: {sap_result.successful_steps}, Failed: {sap_result.failed_steps}")
                    else:
                        print("\n[SAP Agent] Error: No workflow provided by planner.")
                
                elif agent_name == "formatter":
                    print("\n[Formatter] Formatting results for user...")
                    if sap_result:
                        formatted = formatter.execute(sap_result, request)
                        final_response = formatted.content
                        print("\n--- FINAL OUTPUT ---")
                        print(final_response)
                        print("--------------------\n")
                    else:
                        print("\n[Formatter] Error: No SAP results to format.")
                
                elif agent_name == "email":
                    print("\n[Email Agent] Generating and sending email...")
                    # Pass the formatted results as the prompt for the Email Agent to summarize and send
                    email_req = LLMRequest(
                        user_prompt=final_response or request.user_prompt,
                        request_id=request.request_id,
                        metadata=request.metadata
                    )
                    email_resp = email_agent.run(email_req)
                    print("\n--- EMAIL RESULT ---")
                    print(email_resp.text)
                    print("--------------------\n")
                
                else:
                    print(f"\n[!] Warning: Unknown agent '{agent_name}' in plan.")
                    
        except Exception as e:
            print(f"\n[Error] Agent execution failed: {e}")
            continue

        # Remember this turn with rich metadata
        if final_response:
            turn_ms = round((time.perf_counter() - turn_start) * 1000, 1)
            memory.remember(
                user_prompt=prompt,
                assistant_response=(
                    final_response[:500] + "..."
                    if len(final_response) > 500
                    else final_response
                ),
                metadata={
                    "task_type": plan.task_type.name,
                    "agent_chain": list(plan.ordered_agents),
                    "provider": provider_name,
                    "model": model_name or "Default",
                    "execution_time_ms": turn_ms,
                },
            )

        print("\n" + provider.get_usage_summary())

if __name__ == "__main__":
    main()
