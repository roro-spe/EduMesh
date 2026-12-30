"""Check static imports without starting the application or connecting to a database."""

import ast
from importlib.util import resolve_name
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[2] / "backend"
FORBIDDEN = {
    "core": ("backend.api",),
    "schemas": ("backend.api", "backend.services", "backend.repositories"),
    "repositories": ("backend.api", "backend.services"),
    "services": ("backend.api",),
    "agents": ("backend.api",),
    "api/v1/student": ("backend.api.v1.teacher",),
    "api/v1/teacher": ("backend.api.v1.student",),
    "api/v1/shared": ("backend.api.v1.student", "backend.api.v1.teacher"),
}


def imports(path):
    package = ".".join(path.parent.relative_to(BACKEND.parent).parts)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                yield node.lineno, f"{module}.{alias.name}"


def run():
    errors = []
    for directory, forbidden in FORBIDDEN.items():
        paths = sorted((BACKEND / directory).rglob("*.py"))
        if not paths:
            errors.append(f"Missing backend/{directory}")
        for path in paths:
            for line, name in imports(path):
                if any(name == prefix or name.startswith(prefix + ".") for prefix in forbidden):
                    errors.append(f"{path.relative_to(BACKEND)}:{line} imports {name}")
    if errors:
        raise AssertionError("\n".join(errors))
    print("PASS backend layer and role import boundaries")


if __name__ == "__main__":
    run()
