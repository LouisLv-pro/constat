"""Configuration pytest commune à toutes les apps."""

from pathlib import Path

import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Tout test rangé dans un dossier `evals/` est une eval : exclu par défaut (voir pyproject.toml)."""
    for item in items:
        if "evals" in Path(item.path).parts:
            item.add_marker(pytest.mark.eval)
