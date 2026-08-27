from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from .errors import BridgeError


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    return default if value is None else value.strip()


def _int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(_env(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, min(maximum, value))


def _default_data_dir() -> Path:
    plugin_data = _env("PLUGIN_DATA")
    if plugin_data:
        return Path(plugin_data).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "account-image-mcp"
    if os.name == "nt":
        return Path(_env("LOCALAPPDATA", str(Path.home()))) / "account-image-mcp"
    return Path(_env("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "account-image-mcp"


def find_codex_binary(explicit: str = "") -> str:
    candidates = [
        explicit,
        _env("CODEX_BIN"),
        shutil.which("codex") or "",
    ]
    if sys.platform == "darwin":
        candidates.extend(
            [
                "/Applications/ChatGPT.app/Contents/Resources/codex",
                str(Path.home() / "Applications/ChatGPT.app/Contents/Resources/codex"),
            ]
        )
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        if path.is_file():
            return str(path.resolve())
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
    raise BridgeError(
        "Codex was not found. Install ChatGPT/Codex or set CODEX_BIN to the Codex executable."
    )


@dataclass(frozen=True)
class Config:
    data_dir: Path
    work_dir: Path
    jobs_dir: Path
    assets_dir: Path
    codex_bin: str
    codex_model: str
    vision_model: str
    image_timeout_seconds: int
    tool_wait_seconds: int
    vision_timeout_seconds: int
    max_prompt_chars: int
    max_vision_prompt_chars: int
    max_image_bytes: int
    max_images: int

    @classmethod
    def from_env(cls) -> Config:
        data_dir = Path(_env("ACCOUNT_IMAGE_MCP_DATA_DIR", str(_default_data_dir()))).expanduser()
        work_dir = Path(_env("ACCOUNT_IMAGE_MCP_WORK_DIR", str(data_dir / "work"))).expanduser()
        jobs_dir = data_dir / "jobs"
        assets_dir = data_dir / "assets"
        config = cls(
            data_dir=data_dir,
            work_dir=work_dir,
            jobs_dir=jobs_dir,
            assets_dir=assets_dir,
            codex_bin=find_codex_binary(),
            codex_model=_env("ACCOUNT_IMAGE_MCP_MODEL", "account default") or "account default",
            vision_model=_env("ACCOUNT_IMAGE_MCP_VISION_MODEL", "account default")
            or "account default",
            image_timeout_seconds=_int_env("ACCOUNT_IMAGE_MCP_IMAGE_TIMEOUT", 1800, 30, 3600),
            tool_wait_seconds=_int_env("ACCOUNT_IMAGE_MCP_TOOL_WAIT", 240, 15, 270),
            vision_timeout_seconds=_int_env("ACCOUNT_IMAGE_MCP_VISION_TIMEOUT", 240, 30, 270),
            max_prompt_chars=_int_env("ACCOUNT_IMAGE_MCP_MAX_PROMPT_CHARS", 80_000, 1000, 200_000),
            max_vision_prompt_chars=_int_env(
                "ACCOUNT_IMAGE_MCP_MAX_VISION_PROMPT_CHARS", 20_000, 1000, 50_000
            ),
            max_image_bytes=_int_env(
                "ACCOUNT_IMAGE_MCP_MAX_IMAGE_BYTES", 16 * 1024 * 1024, 1024, 64 * 1024 * 1024
            ),
            max_images=_int_env("ACCOUNT_IMAGE_MCP_MAX_IMAGES", 4, 1, 8),
        )
        for directory in (config.data_dir, config.work_dir, config.jobs_dir, config.assets_dir):
            directory.mkdir(parents=True, exist_ok=True)
        return config


def codex_environment() -> dict[str, str]:
    """Use the user's Codex login while preventing accidental API-key fallback."""

    blocked = {
        "OPENAI_API_KEY",
        "OPENAI_API_KEY_PATH",
        "AZURE_OPENAI_API_KEY",
        "CODEX_API_KEY",
        "CODEX_ACCESS_TOKEN",
    }
    result = {key: value for key, value in os.environ.items() if key.upper() not in blocked}
    result["NO_COLOR"] = "1"
    return result
