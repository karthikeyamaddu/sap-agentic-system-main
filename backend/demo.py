"""
Quick manual test runner for the Enterprise SAP AI Copilot.

Examples
--------
    python demo.py
    python demo.py --test suite
    python demo.py --test text --provider groq
    python demo.py --test json --provider openrouter --model meta-llama/llama-3.3-70b-instruct
    python demo.py --test copilot "Show my latest purchase orders."
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from collections.abc import Callable

from config.settings import settings


DEFAULT_PROMPT = "find the highest sales order"


def configure_certificates() -> None:
    """Point HTTP and gRPC clients at certifi's CA bundle when available."""
    try:
        import certifi
    except Exception:
        return

    ca_bundle = certifi.where()
    os.environ.setdefault("SSL_CERT_FILE", ca_bundle)
    os.environ.setdefault("REQUESTS_CA_BUNDLE", ca_bundle)
    os.environ.setdefault("GRPC_DEFAULT_SSL_ROOTS_FILE_PATH", ca_bundle)


configure_certificates()

from llm.factory import LLMFactory
from llm.models import GenerationConfig, LLMRequest, ResponseFormat
from runtime.copilot import EnterpriseCopilot


def load_env_file(path: pathlib.Path, *, override: bool = False) -> None:
    """Load simple KEY=VALUE pairs from .env without requiring python-dotenv."""
    if not path.is_file():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key:
            continue
        if override or key not in os.environ:
            os.environ[key] = value


def ensure_provider_registration() -> None:
    """Import optional providers so LLMFactory can create them by name."""
    try:
        import llm.providers.groq  # noqa: F401
    except Exception:
        pass

    try:
        import llm.providers.openrouter  # noqa: F401
    except Exception:
        pass


def make_provider(args: argparse.Namespace):
    ensure_provider_registration()
    provider_name = args.provider or settings.LLM_PROVIDER
    model_name = args.model or settings.DEFAULT_MODEL or None
    return LLMFactory.create(provider_name, model=model_name)


def print_provider(provider) -> None:
    info = provider.model_info()
    print(f"provider={provider.provider_name}")
    print(f"model={provider.default_model}")
    print(f"health={provider.health()}")
    print(
        "capabilities="
        f"json:{info.supports_json} "
        f"stream:{info.supports_streaming} "
        f"tools:{info.supports_tools} "
        f"vision:{info.supports_vision}"
    )
    print()


def test_text(args: argparse.Namespace) -> None:
    provider = make_provider(args)
    print_provider(provider)
    request = LLMRequest(
        user_prompt=args.prompt or "Reply in one short sentence: provider text test passed.",
        generation_config=GenerationConfig(max_output_tokens=256),
    )
    response = provider.generate(request)
    print(response.text)


def test_json(args: argparse.Namespace) -> None:
    provider = make_provider(args)
    print_provider(provider)
    request = LLMRequest(
        user_prompt=(
            args.prompt
            or "Return a JSON object with keys status, provider_test, and next_step."
        ),
        system_prompt="Return only valid JSON. Do not wrap it in markdown.",
        generation_config=GenerationConfig(
            temperature=0.1,
            max_output_tokens=512,
            response_format=ResponseFormat.JSON,
        ),
    )
    response = provider.generate_json(request)
    print(response.text)
    if response.text:
        parsed = json.loads(response.text)
        print(f"\nparsed_keys={sorted(parsed.keys())}")


def test_stream(args: argparse.Namespace) -> None:
    provider = make_provider(args)
    print_provider(provider)
    request = LLMRequest(
        user_prompt=args.prompt or "Stream a concise three-part checklist for provider testing.",
        generation_config=GenerationConfig(max_output_tokens=512, stream=True),
    )
    chunks = 0
    for chunk in provider.stream(request):
        if chunk.text:
            print(chunk.text, end="", flush=True)
            chunks += 1
    print(f"\n\nstream_chunks={chunks}")


def test_long(args: argparse.Namespace) -> None:
    provider = make_provider(args)
    print_provider(provider)
    body = " ".join(
        [
            "Enterprise SAP copilot long prompt validation.",
            "Summarize the intent, identify risks, and produce three next actions.",
        ]
        * 250
    )
    prompt = args.prompt or body
    request = LLMRequest(
        user_prompt=prompt,
        generation_config=GenerationConfig(max_output_tokens=768),
    )
    response = provider.generate(request)
    print(response.text)


def test_markdown(args: argparse.Namespace) -> None:
    provider = make_provider(args)
    print_provider(provider)
    request = LLMRequest(
        user_prompt=(
            args.prompt
            or "Create a compact markdown status report for SAP provider testing."
        ),
        system_prompt="Respond in clean GitHub-flavored markdown.",
        generation_config=GenerationConfig(
            max_output_tokens=768,
            response_format=ResponseFormat.MARKDOWN,
        ),
    )
    response = provider.generate(request)
    print(response.text)


def test_copilot(args: argparse.Namespace) -> None:
    ensure_provider_registration()
    copilot = EnterpriseCopilot.create(provider=args.provider, model=args.model)
    response = copilot.run(args.prompt or DEFAULT_PROMPT)
    print(response.text)


def test_suite(args: argparse.Namespace) -> None:
    ordered: list[tuple[str, Callable[[argparse.Namespace], None]]] = [
        ("text", test_text),
        ("json", test_json),
        ("stream", test_stream),
        ("long", test_long),
        ("markdown", test_markdown),
    ]
    for name, fn in ordered:
        print("=" * 72)
        print(f"TEST: {name}")
        print("=" * 72)
        fn(args)
        print()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Enterprise Copilot demo and provider tester.")
    parser.add_argument(
        "prompt",
        nargs="?",
        default=None,
        help="Prompt to send. Defaults to a purchase-order prompt for copilot mode.",
    )
    parser.add_argument(
        "--test",
        choices=("copilot", "suite", "text", "json", "stream", "long", "markdown"),
        default="copilot",
        help="Test mode to run.",
    )
    parser.add_argument("--provider", default=None, help="Override LLM_PROVIDER.")
    parser.add_argument("--model", default=None, help="Override LLM_MODEL.")
    parser.add_argument(
        "--env-file",
        default=".env",
        help="Path to a .env file with provider keys. Defaults to .env.",
    )
    parser.add_argument(
        "--override-env",
        action="store_true",
        help="Let .env values override existing process environment variables.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv or sys.argv[1:])
    load_env_file(pathlib.Path(args.env_file), override=args.override_env)

    handlers: dict[str, Callable[[argparse.Namespace], None]] = {
        "copilot": test_copilot,
        "suite": test_suite,
        "text": test_text,
        "json": test_json,
        "stream": test_stream,
        "long": test_long,
        "markdown": test_markdown,
    }

    try:
        handlers[args.test](args)
        return 0
    except Exception as exc:
        print(f"\nERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
