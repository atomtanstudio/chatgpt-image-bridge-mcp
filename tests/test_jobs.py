from __future__ import annotations

import base64
from pathlib import Path

import pytest

from account_image_mcp.config import Config
from account_image_mcp.errors import BridgeError
from account_image_mcp.jobs import ImageJobs

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nGQAAAAASUVORK5CYII="
)


class FakeRuntime:
    def generate(self, prompt: str, references: list[tuple[bytes, str]]) -> tuple[bytes, str]:
        assert prompt
        return PNG, "image/png"


def make_config(tmp_path: Path) -> Config:
    data = tmp_path / "data"
    work = data / "work"
    jobs = data / "jobs"
    assets = data / "assets"
    for directory in (data, work, jobs, assets):
        directory.mkdir(parents=True, exist_ok=True)
    return Config(
        data_dir=data,
        work_dir=work,
        jobs_dir=jobs,
        assets_dir=assets,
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


def test_job_saves_unique_project_asset(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    jobs = ImageJobs(config, FakeRuntime())  # type: ignore[arg-type]
    queued = jobs.create("draw a dot", [], str(project))
    result = jobs.wait(str(queued["id"]), 5)
    assert result["status"] == "succeeded"
    asset = result["asset"]
    assert asset["relative_saved_path"].startswith("assets/generated/")
    assert (project / asset["relative_saved_path"]).read_bytes() == PNG
    assert Path(asset["broker_path"]).read_bytes() == PNG


def test_project_root_must_be_absolute(tmp_path: Path) -> None:
    jobs = ImageJobs(make_config(tmp_path), FakeRuntime())  # type: ignore[arg-type]
    with pytest.raises(BridgeError, match="absolute path"):
        jobs.create("draw", [], "relative/project")
