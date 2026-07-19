import os
import requests
from dotenv import load_dotenv

# Load the environment variables
load_dotenv()

def test_gemini_key(key: str) -> bool:
    """Test a Gemini API key by listing models."""
    if not key: return False
    url = f"https://generativelanguage.googleapis.com/v1beta/models?key={key}"
    try:
        response = requests.get(url, timeout=5)
        return response.status_code == 200
    except Exception:
        return False

def test_groq_key(key: str) -> bool:
    """Test a Groq API key by listing models."""
    if not key: return False
    url = "https://api.groq.com/openai/v1/models"
    headers = {"Authorization": f"Bearer {key}"}
    try:
        response = requests.get(url, headers=headers, timeout=5)
        return response.status_code == 200
    except Exception:
        return False

def test_openrouter_key(key: str) -> bool:
    """Test an OpenRouter API key using their auth/key endpoint."""
    if not key: return False
    url = "https://openrouter.ai/api/v1/auth/key"
    headers = {"Authorization": f"Bearer {key}"}
    try:
        response = requests.get(url, headers=headers, timeout=5)
        return response.status_code == 200
    except Exception:
        return False

def main():
    print("========================================")
    print("API Keys Validation Check")
    print("========================================\n")

    # Fetch variables, defaulting to empty string if not found
    gemini_keys_str = os.getenv("GEMINI_API_KEYS", "")
    groq_keys_str = os.getenv("GROQ_API_KEYS", "")
    openrouter_keys_str = os.getenv("OPENROUTER_API_KEYS", "")

    gemini_keys = [k.strip() for k in gemini_keys_str.split(",") if k.strip()]
    groq_keys = [k.strip() for k in groq_keys_str.split(",") if k.strip()]
    openrouter_keys = [k.strip() for k in openrouter_keys_str.split(",") if k.strip()]

    print(f"Found {len(gemini_keys)} Gemini keys to test.")
    print(f"Found {len(groq_keys)} Groq keys to test.")
    print(f"Found {len(openrouter_keys)} OpenRouter keys to test.\n")

    # 1. Test Gemini
    print("--- Testing Gemini API Keys ---")
    for i, key in enumerate(gemini_keys, 1):
        masked_key = f"{key[:6]}...{key[-4:]}" if len(key) > 10 else "***"
        status = "[ACTIVE]" if test_gemini_key(key) else "[INVALID/INACTIVE]"
        print(f"Key {i} ({masked_key}): {status}")
    print()

    # 2. Test Groq
    print("--- Testing Groq API Keys ---")
    for i, key in enumerate(groq_keys, 1):
        masked_key = f"{key[:8]}...{key[-4:]}" if len(key) > 12 else "***"
        status = "[ACTIVE]" if test_groq_key(key) else "[INVALID/INACTIVE]"
        print(f"Key {i} ({masked_key}): {status}")
    print()

    # 3. Test OpenRouter
    print("--- Testing OpenRouter API Keys ---")
    for i, key in enumerate(openrouter_keys, 1):
        masked_key = f"{key[:8]}...{key[-4:]}" if len(key) > 12 else "***"
        status = "[ACTIVE]" if test_openrouter_key(key) else "[INVALID/INACTIVE]"
        print(f"Key {i} ({masked_key}): {status}")
    print()

    print("========================================")
    print("Test Complete.")
    print("========================================")

if __name__ == "__main__":
    main()
