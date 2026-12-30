"""Prepare Python dependencies and optionally seed the local demo database."""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path



ROOT = Path(__file__).resolve().parents[1]


def run(args: list[str], *, cwd: Path = ROOT) -> None:
    print("+", " ".join(args), flush=True)
    subprocess.run(args, cwd=cwd, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", help="install backend requirements")
    parser.add_argument("--seed-demo", action="store_true", help="run the existing SaaS demo seed script")
    options = parser.parse_args()
    try:
        if options.install:
            run([sys.executable, "-m", "pip", "install", "-r", "backend/requirements.txt"])
        if options.seed_demo:
            run([
                sys.executable, "-c",
                "import asyncio; from backend.db.migrations import run_migrations; asyncio.run(run_migrations())",
            ])
            run([sys.executable, "-m", "scripts.seed_saas_demo"])
        if not options.install and not options.seed_demo:
            parser.print_help()
        return 0
    except subprocess.CalledProcessError as exc:
        print(f"Bootstrap step failed with exit code {exc.returncode}: {exc.cmd}", file=sys.stderr)
        return exc.returncode or 1
    except OSError as exc:
        print(f"Could not start bootstrap command: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
