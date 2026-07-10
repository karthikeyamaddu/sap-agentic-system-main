"""Configuration values for SAP OData exploration.

Replace these constants for each SAP landscape or externalize them in the
calling application before this package is used by agents.
"""

from pathlib import Path
from types import MappingProxyType
from typing import Mapping

HOST: str = "https://yawss4hsbx.sapyash.com:44301"
USERNAME: str = ""
PASSWORD: str = ""
SAP_CLIENT: str = "100"

# Set to False for SAP sandbox/dev systems that use self-signed certificates.
# Always True in production environments.
VERIFY_SSL: bool = False

SERVICES: Mapping[str, str] = MappingProxyType(
    {
        "sales": "https://yawss4hsbx.sapyash.com:44301/sap/opu/odata4/sap/api_salesorder/srvd_a2x/sap/salesorder/0001",
        "purchase": "https://yawss4hsbx.sapyash.com:44301/sap/opu/odata4/sap/api_purchaseorder_2/srvd_a2x/sap/purchaseorder/0001",
    }
)

OUTPUT_FOLDER: Path = Path(__file__).resolve().parent / "output"
