from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
from pathlib import Path

import pytest

from chatgpt_image_bridge_mcp.config import Config
from chatgpt_image_bridge_mcp.errors import BridgeError
from chatgpt_image_bridge_mcp.jobs import ImageJobs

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


def test_project_root_can_be_restricted_to_configured_roots(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    config = make_config(tmp_path)
    config = Config(**{**config.__dict__, "allowed_roots": (allowed.resolve(),)})
    jobs = ImageJobs(config, FakeRuntime())  # type: ignore[arg-type]

    with pytest.raises(BridgeError, match="outside CHATGPT_IMAGE_BRIDGE_MCP_ALLOWED_ROOTS"):
        jobs.create("draw", [], str(outside))


def test_forged_job_metadata_id_is_rejected(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    requested = "a" * 32
    forged = {
        "id": "b" * 32,
        "status": "failed",
        "created_at": 1,
        "updated_at": 1,
        "error": "forged",
    }
    (config.jobs_dir / f"{requested}.json").write_text(json.dumps(forged), encoding="utf-8")
    jobs = ImageJobs(config, FakeRuntime())  # type: ignore[arg-type]

    with pytest.raises(BridgeError, match="metadata is invalid"):
        jobs.get(requested)


def test_broker_asset_must_remain_inside_private_asset_directory(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    job_id = "c" * 32
    outside = tmp_path / f"{job_id}.png"
    outside.write_bytes(PNG)
    record = {
        "id": job_id,
        "status": "succeeded",
        "created_at": 1,
        "updated_at": 1,
        "asset": {
            "file_name": outside.name,
            "mime_type": "image/png",
            "bytes": len(PNG),
            "sha256": hashlib.sha256(PNG).hexdigest(),
            "broker_path": str(outside),
        },
    }
    (config.jobs_dir / f"{job_id}.json").write_text(json.dumps(record), encoding="utf-8")
    jobs = ImageJobs(config, FakeRuntime())  # type: ignore[arg-type]

    with pytest.raises(BridgeError, match="invalid broker asset path"):
        jobs.image_for_job(job_id)


def test_private_job_files_use_owner_only_permissions(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("POSIX permissions are not available on Windows")
    config = make_config(tmp_path)
    jobs = ImageJobs(config, FakeRuntime())  # type: ignore[arg-type]
    result = jobs.wait(str(jobs.create("draw", [], None)["id"]), 5)

    record_mode = (config.jobs_dir / f"{result['id']}.json").stat().st_mode & 0o777
    asset_mode = Path(result["asset"]["broker_path"]).stat().st_mode & 0o777
    assert record_mode == 0o600
    assert asset_mode == 0o600


def test_pending_job_queue_is_bounded(tmp_path: Path) -> None:
    gate = threading.Event()

    class SlowRuntime:
        def generate(
            self, prompt: str, references: list[tuple[bytes, str]]
        ) -> tuple[bytes, str]:
            gate.wait(5)
            return PNG, "image/png"

    config = make_config(tmp_path)
    config = Config(**{**config.__dict__, "max_pending_jobs": 1})
    jobs = ImageJobs(config, SlowRuntime())  # type: ignore[arg-type]
    first = jobs.create("first", [], None)
    try:
        with pytest.raises(BridgeError, match="Too many image jobs") as caught:
            jobs.create("second", [], None)
        assert caught.value.retryable is True
    finally:
        gate.set()
        jobs.wait(str(first["id"]), 5)
