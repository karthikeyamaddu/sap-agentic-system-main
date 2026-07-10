"""
run_all_tests.py
================
Universal test runner for the Enterprise Multi-Agent SAP AI Copilot.
Discovers and executes all _verify_*.py scripts in separate subprocesses.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys
import time


def find_test_scripts(root_dir: pathlib.Path) -> list[pathlib.Path]:
    """
    Find all python files starting with _verify_ recursively.
    Excludes files inside hidden directories like .git or .gemini.
    """
    scripts = []
    for p in root_dir.rglob("_verify_*.py"):
        if ".git" not in p.parts and ".gemini" not in p.parts:
            scripts.append(p)
    return sorted(scripts)


def run_tests() -> int:
    """
    Discovers test suites, executes them in isolated subprocesses,
    captures their output, and summarizes the final results.
    """
    # Ensure Windows console can print unicode checkmarks if needed
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except AttributeError:
            pass

    root_dir = pathlib.Path(__file__).parent.parent.resolve()
    test_scripts = find_test_scripts(root_dir)

    if not test_scripts:
        print("No verification scripts found.")
        return 1

    print("=" * 41)
    print("Running verification suites...")
    print()

    passed = 0
    failed = []

    t_start_total = time.perf_counter()

    for script in test_scripts:
        rel_path = script.relative_to(root_dir)
        exe = sys.executable

        try:
            import os
            env = os.environ.copy()
            env["PYTHONPATH"] = str(root_dir) + (os.pathsep + env["PYTHONPATH"] if "PYTHONPATH" in env else "")
            env["PYTHONIOENCODING"] = "utf-8"
            result = subprocess.run(
                [exe, str(script)],
                cwd=str(root_dir),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8"
            )

            if result.returncode == 0:
                print(f"✓ {rel_path.name}")
                passed += 1
            else:
                print(f"✗ {rel_path.name}")
                failed.append((rel_path.name, result.stdout, result.stderr))

        except Exception as e:
            print(f"✗ {rel_path.name} (Subprocess Error)")
            failed.append((rel_path.name, str(e), ""))

    t_end_total = time.perf_counter()
    runtime = t_end_total - t_start_total

    print()
    print("-" * 41)
    print(f"Suites Run : {len(test_scripts)}")
    print(f"Passed     : {passed}")
    print(f"Failed     : {len(failed)}")
    print(f"Runtime    : {runtime:.2f} sec")

    if failed:
        print("\nFailed Suites:")
        for name, stdout, stderr in failed:
            print(f"  - {name}")
            print(f"    STDOUT:\n{stdout}")
            print(f"    STDERR:\n{stderr}")

        print("\nSOME CHECKS FAILED")
        print("=" * 41)
        return 1
    else:
        print("\nALL CHECKS PASSED")
        print("=" * 41)
        return 0


if __name__ == "__main__":
    sys.exit(run_tests())
