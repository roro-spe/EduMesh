"""Pull the configured Ollama chat model using the installed Ollama CLI."""
from __future__ import annotations

import shutil
import subprocess
import sys

from backend.config import get_settings


def main() -> int:
    executable = shutil.which("ollama")
    if not executable:
        print("Ollama CLI was not found. Install Ollama and ensure it is on PATH.", file=sys.stderr)
        return 2
    model = get_settings().ollama_model
    try:
        result = subprocess.run([executable, "pull", model], check=False)
        if result.returncode:
            print(f"Ollama failed to pull {model!r} (exit {result.returncode}).", file=sys.stderr)
        return result.returncode
    except OSError as exc:
        print(f"Could not run Ollama: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
