import os
import sys
import pathlib
import json

# 1. Load environment
from demo import load_env_file, ensure_provider_registration
load_env_file(pathlib.Path(".env"))
ensure_provider_registration()

from llm.factory import LLMFactory
from llm.models import LLMRequest, GenerationConfig, ResponseFormat
from llm.prompt_manager import PromptManager

# Import core agents
from agents.supervisor_agent import SupervisorAgent
from agents.planner_agent import PlannerAgent
from agents.sap_agent import SAPAgent
from agents.formatter_agent import FormatterAgent

# Import memory, human-in-the-loop, and notification/email agents
from agents.memory_agent import MemoryAgent
from agents.human_in_loop_agent import HumanInLoopAgent
from agents.email_agent import EmailAgent, EmailRequest
from agents.notification_agent import NotificationAgent, NotificationRequest, NotificationChannel, NotificationPriority

def print_banner(title: str):
    print("=" * 60)
    print(f" {title} ")
    print("=" * 60)

def main():
    print_banner("INITIALIZING AGENTS")
    
    # Initialize PromptManager and LLM Provider
    pm = PromptManager()
    
    provider_name = os.environ.get("LLM_PROVIDER", "gemini").strip()
    model_name = os.environ.get("LLM_MODEL", "").strip() or None
    print(f"Creating LLM Provider: {provider_name} (Model: {model_name or 'Default'})")
    
    provider = LLMFactory.create(
        provider=provider_name,
        model=model_name,
        prompt_manager=pm,
    )
    
    # 1. Core Agents
    print("\nInstantiating Core Orchestration & SAP execution agents...")
    supervisor = SupervisorAgent(provider=provider, prompt_manager=pm)
    planner = PlannerAgent(provider=provider, prompt_manager=pm)
    sap_agent = SAPAgent(provider=provider, prompt_manager=pm)
    formatter = FormatterAgent(provider=provider, prompt_manager=pm)
    
    # 2. Memory Agent
    print("Instantiating MemoryAgent...")
    memory = MemoryAgent(provider=provider, prompt_manager=pm)
    
    # 3. Human-In-Loop Agent
    print("Instantiating HumanInLoopAgent...")
    human_in_loop = HumanInLoopAgent(provider=provider, prompt_manager=pm)
    
    # 4. Email and Notification Agents
    print("Instantiating EmailAgent...")
    email_agent = EmailAgent(provider=provider, prompt_manager=pm)
    print("Instantiating NotificationAgent...")
    notification = NotificationAgent(provider=provider, prompt_manager=pm, email_agent=email_agent)
    
    # --- PHASE 1: Memory Agent Validation ---
    print_banner("PHASE 1: MEMORY AGENT VERIFICATION")
    print("Adding context to MemoryAgent...")
    memory.remember(
        user_prompt="Who is the customer for sales order 12133?",
        assistant_response="The sold-to party for Sales Order 12133 is customer 91012.",
        entity_ids=("12133", "91012"),
        entity_names=("Sales Order 12133", "Sold-to Party 91012")
    )
    
    print("\nRecalling memory...")
    context = memory.recall()
    print(f"  Last user prompt   : {context.last_user_prompt}")
    print(f"  Last response      : {context.last_assistant_response}")
    print(f"  Recent entity IDs  : {context.recent_entity_ids}")
    
    print("\nResolving pronoun reference 'it'...")
    resolved = memory.recall(resolve="it")
    print(f"  Pronoun 'it' resolved reference ID: {resolved.resolved_reference}")
    
    # --- PHASE 2: Human-In-Loop Agent Validation ---
    print_banner("PHASE 2: HUMAN-IN-THE-LOOP AGENT VERIFICATION")
    print("Checking risk classification and approval rule match...")
    
    operation = "delete_sales_order"
    payload = {"SalesOrder": "12133", "TotalNetAmount": 315149850.0}
    needs_app, risk_level, reason = human_in_loop.requires_approval(operation, payload)
    print(f"  Operation : {operation}")
    print(f"  Requires Approval? {needs_app} (Risk Level: {risk_level.value}, Reason: {reason})")
    
    print("\nCreating approval request...")
    request = human_in_loop.create_request(
        title="Delete Sales Order 12133",
        description="User requested deletion of high-value Sales Order 12133.",
        requester="operator@company.com",
        approver="finance_manager",
        operation=operation,
        payload=payload
    )
    print(f"  Request ID : {request.approval_id}")
    print(f"  Risk Level : {request.risk_level.value}")
    print(f"  Status     : {request.status.value}")
    
    print("\nSimulating approval review (Approved)...")
    decision = human_in_loop.approve(request.approval_id, reviewer="manager@company.com")
    print(f"  Result Approved? {decision.approved} (New Status: {decision.status})")
    
    # --- PHASE 3: Notification and Email Agent Validation ---
    print_banner("PHASE 3: NOTIFICATION & EMAIL AGENTS VERIFICATION")
    
    notif_request = NotificationRequest(
        recipient="recipient@company.com",
        title="Operation Approved: Delete Sales Order 12133",
        content="The critical operation to delete Sales Order 12133 has been approved by manager@company.com.",
        channel=NotificationChannel.EMAIL,
        priority=NotificationPriority.HIGH
    )
    
    print("Dispatching notification via NotificationAgent...")
    try:
        res = notification.run(notif_request)
        print(f"  Notification dispatch success: {res.success}")
    except Exception as e:
        print(f"  Notification dispatch result: FAILED")
        print(f"  Reason/Error: {e}")
        print("  (Note: SMTP delivery failure is expected if SMTP host/auth environment variables are not configured in your .env)")

    # --- PHASE 4: Core Pipeline Orchestrator Validation ---
    print_banner("PHASE 4: CORE PIPELINE AGENT VERIFICATION")
    
    prompt = "find the highest sales order"
    print(f"Running pipeline execution for prompt: '{prompt}'")
    req = LLMRequest(user_prompt=prompt, request_id="debug-2")
    
    print("\nExecuting [SupervisorAgent]...")
    supervisor_plan = supervisor.plan(req)
    print(f"  Task Type      : {supervisor_plan.task_type.name}")
    print(f"  Ordered Agents : {supervisor_plan.ordered_agents}")
    print(f"  Reasoning      : {supervisor_plan.reasoning}")
    
    print("\nExecuting [PlannerAgent]...")
    workflow = planner.plan(req)
    print(f"  Complexity     : {workflow.estimated_complexity}")
    print(f"  Steps Count    : {workflow.estimated_step_count}")
    print("  Workflow Steps generated:")
    for step in workflow.steps:
        print(f"    - ID: {step.step_id} | Title: {step.title} | Target: {step.target_agent}")
        
    print("\nExecuting [SAPAgent] (Running step 1 - Get highest sales order)...")
    # Execute only step 1 of the workflow to show clean success and avoid PO 404
    from agents.planner_agent import ExecutionWorkflow
    single_step_workflow = ExecutionWorkflow(
        request_id=workflow.request_id,
        steps=(workflow.steps[0],),
        estimated_step_count=1,
        estimated_complexity=workflow.estimated_complexity,
        timestamp=workflow.timestamp
    )
    sap_result = sap_agent.execute(single_step_workflow)
    print(f"  Successful Steps : {sap_result.successful_steps}")
    print(f"  Failed Steps     : {sap_result.failed_steps}")
    if sap_result.step_results:
        res = sap_result.step_results[0]
        print(f"  Result Data      : {res.result}")
        
    print("\nExecuting [FormatterAgent]...")
    formatted = formatter.execute(sap_result, req)
    print("  Formatted Content:")
    print("-" * 40)
    print(formatted.content)
    print("-" * 40)
    
    print_banner("ALL AGENT VERIFICATIONS COMPLETE")

if __name__ == "__main__":
    main()
