from __future__ import annotations

import base64
from pathlib import Path

import pytest
from mcp import Client

from chatgpt_image_bridge_mcp.config import Config
from chatgpt_image_bridge_mcp.errors import BridgeError
from chatgpt_image_bridge_mcp.jobs import ImageJobs
from chatgpt_image_bridge_mcp.server import _resolve_source_path, _validate_http_host, build_server

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nGQAAAAASUVORK5CYII="
)


class FakeRuntime:
    def status(self) -> dict[str, object]:
        return {
            "authenticated": True,
            "image_generation": True,
            "vision_analysis": True,
            "vision_model": "fake-vision",
        }

    def generate(self, prompt: str, references: list[tuple[bytes, str]]) -> tuple[bytes, str]:
        return PNG, "image/png"

    def analyze(self, prompt: str, images: list[tuple[bytes, str]]) -> tuple[str, str]:
        assert images[0][0] == PNG
        return "A single visible black pixel on a transparent one-pixel canvas.", "fake-vision"


def make_config(tmp_path: Path) -> Config:
    data = tmp_path / "data"
    directories = [data, data / "work", data / "jobs", data / "assets"]
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)
    return Config(
        data_dir=data,
        work_dir=data / "work",
        jobs_dir=data / "jobs",
        assets_dir=data / "assets",
        codex_bin="/bin/false",
        codex_model="account default",
        vision_model="account default",
        image_timeout_seconds=30,
        tool_wait_seconds=5,
        vision_timeout_seconds=30,
        max_prompt_chars=80_000,
        max_vision_prompt_chars=20_000,
        max_image_bytes=1024 * 1024,
        max_images=4,
    )


@pytest.mark.anyio
async def test_generate_then_analyze_for_text_only_primary_model(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    runtime = FakeRuntime()
    jobs = ImageJobs(config, runtime)  # type: ignore[arg-type]
    server = build_server(config, runtime, jobs)  # type: ignore[arg-type]
    project = tmp_path / "project"
    project.mkdir()

    async with Client(server) as client:
        listed = await client.list_tools()
        names = {tool.name for tool in listed.tools}
        assert {"imagegen_status", "generate_image", "get_image_job", "analyze_image"} <= names

        generated = await client.call_tool(
            "generate_image",
            {"prompt": "A one pixel test image", "project_root": str(project)},
        )
        assert generated.is_error is False
        assert generated.structured_content is not None
        job_id = str(generated.structured_content["job_id"])
        saved = generated.structured_content["asset"]["relative_saved_path"]
        assert (project / saved).is_file()

        analyzed = await client.call_tool(
            "analyze_image",
            {"prompt": "Describe what is visible.", "job_id": job_id},
        )
        assert analyzed.is_error is False
        assert analyzed.structured_content is not None
        assert analyzed.structured_content["model"] == "fake-vision"
        assert "single visible black pixel" in analyzed.structured_content["analysis"]


def test_http_transport_is_loopback_only() -> None:
    _validate_http_host("127.0.0.1")
    _validate_http_host("::1")
    with pytest.raises(BridgeError, match="non-loopback"):
        _validate_http_host("0.0.0.0")


def test_local_image_paths_can_be_restricted(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    inside_image = allowed / "inside.png"
    outside_image = outside / "outside.png"
    inside_image.write_bytes(PNG)
    outside_image.write_bytes(PNG)
    config = make_config(tmp_path)
    config = Config(**{**config.__dict__, "allowed_roots": (allowed.resolve(),)})

    assert _resolve_source_path(str(inside_image), config) == inside_image.resolve()
    with pytest.raises(BridgeError, match="outside CHATGPT_IMAGE_BRIDGE_MCP_ALLOWED_ROOTS"):
        _resolve_source_path(str(outside_image), config)
