"""Configuration values for SAP OData exploration.

All sensitive values are read from environment variables so that credentials
are never hardcoded. Set these in your .env file and load it before importing
this module (e.g. via demo.load_env_file).
"""

import os
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

HOST: str = os.environ.get("SAP_HOST", "https://yawss4hsbx.sapyash.com:44301")
USERNAME: str = os.environ.get("SAP_USERNAME", "")
PASSWORD: str = os.environ.get("SAP_PASSWORD", "")
SAP_CLIENT: str = os.environ.get("SAP_CLIENT", "100")

# Set to False for SAP sandbox/dev systems that use self-signed certificates.
# Always True in production environments.
VERIFY_SSL: bool = os.environ.get("SAP_VERIFY_SSL", "false").lower() not in ("false", "0", "no")

SERVICES: Mapping[str, str] = MappingProxyType(
    {
        "sales": f"{HOST}/sap/opu/odata4/sap/api_salesorder/srvd_a2x/sap/salesorder/0001",
        "purchase": f"{HOST}/sap/opu/odata4/sap/api_purchaseorder_2/srvd_a2x/sap/purchaseorder/0001",
    }
)

OUTPUT_FOLDER: Path = Path(__file__).resolve().parent / "output"
