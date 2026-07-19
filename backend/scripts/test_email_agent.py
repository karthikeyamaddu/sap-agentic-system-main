import os
import sys

# 1. Load .env.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    print("Warning: python-dotenv not installed.")

# Ensure we can import from the root project directory
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from llm.prompt_manager import PromptManager
from llm.factory import LLMFactory
from agents.email_agent import EmailAgent, EmailRequest

def main():
    print("Starting EmailAgent real-world verification...\n")
    
    # 2. Create PromptManager
    print("Creating PromptManager...")
    prompt_manager = PromptManager()
    
    # 3. Create provider
    print("Creating LLM provider...")
    provider = LLMFactory.create_from_env()
    
    # 4. Create EmailAgent
    print("Creating EmailAgent...")
    email_agent = EmailAgent(provider=provider, prompt_manager=prompt_manager)
    
    # 5. Create an EmailRequest
    print("Creating EmailRequest...")
    recipient = "karthikeyamaddu@gmail.com"
    subject_hint = "Enterprise SAP AI Copilot"
    content = """

Purchase Order Report

Total Purchase Orders : 18

Open Orders : 4

Completed : 14

Everything is working correctly.

"""
    
    email_request = EmailRequest(
        recipient=recipient,
        subject_hint=subject_hint,
        content=content
    )
    
    # 6. Call email_agent.run
    print(f"Running EmailAgent (sending to {recipient})...")
    result = email_agent.run(email_request)
    
    # 7. Print results
    print("\n--- EmailAgent Result ---")
    print(f"Subject:    {result.subject}")
    print(f"Recipient:  {result.recipient}")
    print(f"Success:    {result.success}")
    print(f"Message ID: {result.message_id}")
    
    # Extract latency if available in metadata
    latency = result.metadata.get("latency_ms", "N/A") if hasattr(result, 'metadata') and result.metadata else "N/A"
    print(f"Latency:    {latency}")
    
    print(f"Error:      {result.error or 'None'}")
    print("-------------------------\n")
    
    # 8. Success / Failure output
    if result.success:
        print("EmailAgent verification PASSED.")
    else:
        print("EmailAgent verification FAILED.")

if __name__ == "__main__":
    main()
