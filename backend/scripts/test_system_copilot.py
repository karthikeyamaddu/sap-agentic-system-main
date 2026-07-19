"""
scripts/test_system_copilot.py
Dynamic execution router testing the system via the EnterpriseCopilot public API.
"""
import os
import pathlib
import sys
import uuid

# Load environment
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from demo import load_env_file, ensure_provider_registration
load_env_file(pathlib.Path(".env"))
ensure_provider_registration()

from runtime.copilot import EnterpriseCopilot

def main():
    print("Initializing System via EnterpriseCopilot...")
    provider_name = os.environ.get("LLM_PROVIDER", "gemini").strip()
    model_name = os.environ.get("LLM_MODEL", "").strip() or None
    print(f"Creating LLM Provider: {provider_name} (Model: {model_name or 'Default'})")
    
    copilot = EnterpriseCopilot.create(
        provider=provider_name, 
        model=model_name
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

        print("\n[EnterpriseCopilot] Running pipeline...")
        try:
            response = copilot.run(
                user_prompt=prompt,
                metadata={"recipient": "karthikeyamaddu@gmail.com"}
            )
            print("\n--- FINAL OUTPUT ---")
            print(response.text)
            print("--------------------\n")
        except Exception as e:
            print(f"\n[Error] Copilot execution failed: {e}")

if __name__ == "__main__":
    main()
