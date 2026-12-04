"""Path helpers supporting editable repository and wheel/container installs."""

import os
from pathlib import Path


def resolve_project_root(module_file: str | Path) -> Path:
    """Return project root from package tree or working directory."""
    override = os.environ.get("VOICEGUARD_HOME")
    if override:
        return Path(override).resolve()
    source_root = Path(module_file).resolve().parents[3]
    if (source_root / "data" / "policies").is_dir():
        return source_root
    cwd = Path.cwd().resolve()
    if (cwd / "data" / "policies").is_dir() or (cwd / "frontend" / "dist").is_dir():
        return cwd
    return source_root
