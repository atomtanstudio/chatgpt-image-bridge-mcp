#!/usr/bin/env python3
"""Assemble a self-contained OpenAI/Codex plugin compatibility artifact."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "packaging" / "openai" / "account-image-mcp"
OUTPUT = ROOT / "dist" / "openai" / "account-image-mcp"


def main() -> None:
    if not TEMPLATE.is_dir():
        raise SystemExit(f"OpenAI plugin template is missing: {TEMPLATE}")
    output_parent = OUTPUT.parent
    output_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="account-image-openai-", dir=output_parent
    ) as temporary:
        staged = Path(temporary) / OUTPUT.name
        shutil.copytree(TEMPLATE, staged)
        for file_name in ("pyproject.toml", "uv.lock", "README.md", "SECURITY.md", "LICENSE"):
            shutil.copy2(ROOT / file_name, staged / file_name)
        shutil.copytree(ROOT / "src", staged / "src")
        shutil.copytree(ROOT / "skills", staged / "skills", dirs_exist_ok=True)
        if OUTPUT.exists():
            shutil.rmtree(OUTPUT)
        shutil.move(str(staged), OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    main()
