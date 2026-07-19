import os
import pathlib
import json
import urllib.request
import urllib.error
import sys

def configure_certificates() -> None:
    """Point HTTP clients at certifi's CA bundle when available."""
    try:
        import certifi
        ca_bundle = certifi.where()
        os.environ.setdefault("SSL_CERT_FILE", ca_bundle)
        os.environ.setdefault("REQUESTS_CA_BUNDLE", ca_bundle)
    except Exception:
        pass

def load_env_file(path: pathlib.Path) -> dict[str, str]:
    """Load key-value pairs from .env file."""
    env_vars = {}
    if not path.is_file():
        return env_vars

    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                env_vars[key] = value
    except Exception as e:
        print(f"Warning: Failed to read .env file: {e}")
    return env_vars

def main():
    configure_certificates()
    
    # 1. Resolve GEMINI_API_KEY
    # Check OS environment first
    api_key = os.environ.get("GEMINI_API_KEY")
    source = "OS environment"
    
    # If not in OS env, try loading from .env
    env_path = pathlib.Path(__file__).parent / ".env"
    if not api_key and env_path.is_file():
        env_vars = load_env_file(env_path)
        api_key = env_vars.get("GEMINI_API_KEY")
        source = ".env file"
        if api_key:
            # Also set it in os.environ for other libraries/subprocesses
            os.environ["GEMINI_API_KEY"] = api_key
            
    if not api_key:
        print("Error: GEMINI_API_KEY was not found in the OS environment or the .env file.")
        print(f"Please define GEMINI_API_KEY in your {env_path.name} file.")
        sys.exit(1)
        
    # Mask the key for display
    if len(api_key) <= 8:
        masked_key = "***"
    else:
        masked_key = f"{api_key[:6]}...{api_key[-2:]}"
        
    print(f"Found GEMINI_API_KEY from {source}: {masked_key}")
    print("Testing connection to Gemini API by listing available models...")
    
    # 2. List available models
    list_url = f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}"
    req_list = urllib.request.Request(list_url, method="GET")
    
    models = []
    try:
        with urllib.request.urlopen(req_list, timeout=15) as response:
            resp_body = response.read().decode("utf-8")
            resp_json = json.loads(resp_body)
            models = resp_json.get("models", [])
            print(f"Successfully connected to the API! Found {len(models)} available models.")
    except urllib.error.HTTPError as e:
        print("\n" + "=" * 50)
        print("  FAILURE: API key authentication failed.  ")
        print("=" * 50)
        print(f"HTTP Status Code: {e.code} ({e.reason})")
        try:
            err_body = e.read().decode("utf-8")
            err_json = json.loads(err_body)
            error_details = err_json.get("error", {})
            message = error_details.get("message", "No message provided")
            status = error_details.get("status", "Unknown status")
            print(f"API Error Status: {status}")
            print(f"API Error Message: {message}")
        except Exception:
            print("Could not parse API error response.")
        sys.exit(1)
    except Exception as e:
        print(f"Error during authentication test: {e}")
        sys.exit(1)
        
    if not models:
        print("\n" + "=" * 50)
        print("  WARNING: Connected successfully but no models were returned.  ")
        print("=" * 50)
        sys.exit(0)
        
    # 3. Print first 5 models to verify the list
    print("\nFirst 5 available models:")
    for m in models[:5]:
        name = m.get("name", "")
        display_name = m.get("displayName", "")
        print(f" - {name} ({display_name})")
        
    # 4. Find a model that supports generateContent
    test_model = None
    for m in models:
        methods = m.get("supportedGenerationMethods", [])
        name = m.get("name", "")
        if "generateContent" in methods and "gemini" in name.lower():
            test_model = name
            break
            
    if not test_model:
        # Fallback to first model if none matched gemini/generateContent
        test_model = models[0].get("name")
        
    print(f"\nTesting generateContent on model: {test_model}...")
    
    # 5. Test content generation
    gen_url = f"https://generativelanguage.googleapis.com/v1beta/{test_model}:generateContent?key={api_key}"
    body = {
        "contents": [
            {
                "parts": [
                    {"text": "Hello, please confirm you received this text by replying with the single word 'SUCCESS'."}
                ]
            }
        ]
    }
    
    data = json.dumps(body).encode("utf-8")
    req_gen = urllib.request.Request(
        gen_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    
    try:
        with urllib.request.urlopen(req_gen, timeout=15) as response:
            resp_body = response.read().decode("utf-8")
            resp_json = json.loads(resp_body)
            
            # Extract response text if available
            try:
                reply = resp_json['candidates'][0]['content']['parts'][0]['text'].strip()
            except (KeyError, IndexError):
                reply = f"(Could not parse response text. Full response: {resp_body})"
                
            print("\n" + "=" * 50)
            print("  SUCCESS: GEMINI_API_KEY is fully functional!  ")
            print("=" * 50)
            print(f"Model response: {reply}")
            
    except urllib.error.HTTPError as e:
        print("\n" + "=" * 50)
        print("  FAILURE: GenerateContent call failed.  ")
        print("=" * 50)
        print(f"HTTP Status Code: {e.code} ({e.reason})")
        try:
            err_body = e.read().decode("utf-8")
            err_json = json.loads(err_body)
            error_details = err_json.get("error", {})
            message = error_details.get("message", "No message provided")
            print(f"API Error Message: {message}")
        except Exception:
            print("Could not parse API error response.")
        sys.exit(1)
    except Exception as e:
        print(f"Unexpected error during generateContent test: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
