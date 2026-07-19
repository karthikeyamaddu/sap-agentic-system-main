"""Configuration values for SAP OData exploration.

All sensitive values are read from environment variables so that credentials
are never hardcoded. Set these in your .env file and load it before importing
this module (e.g. via demo.load_env_file).
"""

import os
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from config.settings import settings

HOST: str = settings.SAP_HOST or "https://yawss4hsbx.sapyash.com:44301"
USERNAME: str = settings.SAP_USERNAME
PASSWORD: str = settings.SAP_PASSWORD
SAP_CLIENT: str = settings.SAP_CLIENT or "100"
VERIFY_SSL: bool = settings.SAP_VERIFY_SSL

SERVICES: Mapping[str, str] = MappingProxyType(
    {
        "sales": f"{HOST}/sap/opu/odata4/sap/api_salesorder/srvd_a2x/sap/salesorder/0001",
        "purchase": f"{HOST}/sap/opu/odata4/sap/api_purchaseorder_2/srvd_a2x/sap/purchaseorder/0001",
    }
)

OUTPUT_FOLDER: Path = Path(__file__).resolve().parent / "output"
