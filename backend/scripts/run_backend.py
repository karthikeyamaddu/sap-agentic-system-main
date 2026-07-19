"""
scripts/run_backend.py
======================
Start the Enterprise SAP AI Copilot FastAPI backend.

Usage
-----
    python scripts/run_backend.py
    python scripts/run_backend.py --host 0.0.0.0 --port 8000 --reload

The script must be run from the project root so Python can resolve
the `api`, `runtime`, `agents`, `llm`, and `sap_tools` packages.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import os
import pathlib


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Start the Enterprise SAP AI Copilot FastAPI backend."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reload on file changes (development only).",
    )
    parser.add_argument(
        "--log-level",
        default="info",
        choices=["debug", "info", "warning", "error"],
        help="Uvicorn log level.",
    )
    args = parser.parse_args()

    # Ensure we are running from the project root
    project_root = pathlib.Path(__file__).parent.parent
    os.chdir(project_root)
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

    import uvicorn

    print("=" * 60)
    print("  Enterprise SAP AI Copilot — Backend")
    print("=" * 60)
    print(f"  Backend:  http://{args.host}:{args.port}")
    print(f"  Docs:     http://{args.host}:{args.port}/docs")
    print(f"  Frontend: http://localhost:5173")
    print("=" * 60)

    uvicorn.run(
        "api.main:app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level,
    )


if __name__ == "__main__":
    main()
