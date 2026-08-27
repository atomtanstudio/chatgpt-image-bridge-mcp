#!/usr/bin/env python3
"""Assemble a self-contained OpenAI/Codex plugin compatibility artifact."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "packaging" / "openai" / "chatgpt-image-bridge-mcp"
OUTPUT = ROOT / "dist" / "openai" / "chatgpt-image-bridge-mcp"
ROOT_FILES = (
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "SECURITY.md",
    "CHANGELOG.md",
    "LICENSE",
)


def release_files() -> list[Path]:
    paths = [ROOT / name for name in ROOT_FILES]
    paths.extend(path for path in TEMPLATE.rglob("*") if path.is_file())
    paths.extend(path for path in (ROOT / "src").rglob("*.py") if path.is_file())
    paths.extend(path for path in (ROOT / "skills").rglob("SKILL.md") if path.is_file())
    paths.extend(path for path in (ROOT / "docs").rglob("*.md") if path.is_file())
    for path in paths:
        if path.is_symlink():
            raise SystemExit(f"Release inputs may not be symbolic links: {path}")
    return sorted(set(paths))


def verify_staged(staged: Path) -> None:
    forbidden = [
        path
        for path in staged.rglob("*")
        if path.name == "__pycache__" or path.suffix in {".pyc", ".pyo"}
    ]
    if forbidden:
        raise SystemExit(f"Forbidden cache files entered the release: {forbidden[0]}")
    root_bytes = str(ROOT).encode()
    for path in staged.rglob("*"):
        if path.is_file() and root_bytes in path.read_bytes():
            raise SystemExit(f"Local checkout path entered the release: {path}")


def main() -> None:
    if not TEMPLATE.is_dir():
        raise SystemExit(f"OpenAI plugin template is missing: {TEMPLATE}")
    output_parent = OUTPUT.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="chatgpt-image-bridge-openai-", dir=output_parent
    ) as temporary:
        staged = Path(temporary) / OUTPUT.name
        staged.mkdir()
        template_prefix = TEMPLATE.relative_to(ROOT)
        for source in release_files():
            relative = source.relative_to(ROOT)
            destination_relative = (
                relative.relative_to(template_prefix)
                if relative.is_relative_to(template_prefix)
                else relative
            )
            destination = staged / destination_relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
        verify_staged(staged)
        if OUTPUT.exists():
            shutil.rmtree(OUTPUT)
        shutil.move(str(staged), OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    main()
