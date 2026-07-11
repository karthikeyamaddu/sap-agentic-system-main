import os
import pathlib
import sys
import requests
from requests.auth import HTTPBasicAuth
import urllib3

# Disable insecure request warnings for sandbox testing
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Load environment
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
try:
    from demo import load_env_file
    load_env_file(pathlib.Path(".env"))
except ImportError:
    pass # fallback if demo.py isn't available

def main():
    sap_host = os.environ.get("SAP_HOST", "yawss4hsbx.sapyash.com")
    sap_port = os.environ.get("SAP_PORT", "44301")
    sap_client = os.environ.get("SAP_CLIENT", "100")
    sap_username = os.environ.get("SAP_USERNAME")
    sap_password = os.environ.get("SAP_PASSWORD")

    if not sap_username or not sap_password:
        print("Error: SAP_USERNAME or SAP_PASSWORD is missing in .env file.")
        return

    # Use the root metadata URL for the Sales Order API to test auth
    url = f"https://{sap_host}:{sap_port}/sap/opu/odata4/sap/api_salesorder/srvd_a2x/sap/salesorder/0001/?sap-client={sap_client}"
    
    print("=========================================")
    print("          SAP CONNECTION TEST            ")
    print("=========================================")
    print(f"Target URL: {url}")
    print(f"Username:   {sap_username}")
    print("Password:   [HIDDEN]")
    print("=========================================\n")
    
    print("Sending GET request to SAP server...")
    try:
        response = requests.get(
            url, 
            auth=HTTPBasicAuth(sap_username, sap_password),
            timeout=10,
            verify=False # Often required for internal sandbox servers
        )
        
        print(f"Status Code: {response.status_code}\n")
        
        if response.status_code == 200:
            print("[SUCCESS] The server is reachable and your credentials are correct.")
        elif response.status_code == 401:
            print("[FAILED] 401 Unauthorized: The server is reachable, but your SAP username or password is incorrect/expired.")
        elif response.status_code == 403:
            print("[FAILED] 403 Forbidden: Credentials correct, but you lack permission to access this OData API.")
        else:
            print(f"[FAILED] Unexpected status code.")
            print(f"Response: {response.text[:300]}")
            
    except requests.exceptions.ConnectionError as e:
        print("[FAILED] Connection Error: Could not connect to the SAP server.")
        print("   If you are on a corporate network, ensure your VPN is connected.")
        print(f"   Details: {e}")
    except requests.exceptions.Timeout:
        print("[FAILED] Timeout: The server took too long to respond. The sandbox might be down.")
    except Exception as e:
        print(f"[FAILED] Unknown Error: {e}")

if __name__ == "__main__":
    main()
