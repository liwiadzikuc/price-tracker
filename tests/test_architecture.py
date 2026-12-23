import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"


def _imports(path: Path) -> set[str]:
    modules = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def _files(layer: str) -> list[Path]:
    return sorted((APP / layer).rglob("*.py"))


FORBIDDEN = {
    # warstwa: zakazane importy (prefiksy)
    "services": ["fastapi", "app.api", "app.jobs", "sqlalchemy"],
    "repositories": ["fastapi", "app.api", "app.services", "app.jobs"],
    "integrations": ["fastapi", "app.api", "app.services", "app.repositories", "sqlalchemy"],
    "api": ["sqlalchemy.orm.query", "app.models"],
}


@pytest.mark.parametrize(
    "path, forbidden",
    [(p, forbidden) for layer, forbidden in FORBIDDEN.items() for p in _files(layer)],
    ids=lambda v: str(v.relative_to(APP)) if isinstance(v, Path) else "",
)
def test_layer_does_not_import_forbidden_modules(path, forbidden):
    bad = sorted(m for m in _imports(path) if any(m == f or m.startswith(f + ".") for f in forbidden))
    assert bad == [], f"{path.relative_to(APP)} importuje {bad}"


def test_routers_do_not_query_database():
    for path in _files("api"):
        source = path.read_text(encoding="utf-8")
        assert ".query(" not in source, f"{path.name}: zapytania do bazy naleza do repositories/"


def test_main_only_assembles_app():
    allowed_prefixes = ("app.api", "app.core.config", "app.jobs", "fastapi", "contextlib", "logging")
    bad = sorted(m for m in _imports(APP / "main.py") if not m.startswith(allowed_prefixes))
    assert bad == [], f"main.py powinien tylko skladac aplikacje, a importuje {bad}"
