from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .config import Config
from .errors import BridgeError
from .media import MIME_SUFFIX, read_image
from .runtime import CodexRuntime


class ImageJobs:
    """Durable metadata and recoverable background execution for image jobs."""

    def __init__(self, config: Config, runtime: CodexRuntime):
        self.config = config
        self.runtime = runtime
        self._records: dict[str, dict[str, Any]] = {}
        self._events: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="account-image-job")

    def _record_path(self, job_id: str) -> Path:
        return self.config.jobs_dir / f"{job_id}.json"

    def _persist(self, record: dict[str, Any]) -> None:
        path = self._record_path(str(record["id"]))
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, path)

    def _set(self, job_id: str, **changes: Any) -> dict[str, Any]:
        with self._lock:
            record = self._records[job_id]
            record.update(changes)
            record["updated_at"] = int(time.time())
            self._persist(record)
            if record.get("status") in {"succeeded", "failed"}:
                self._events[job_id].set()
            return dict(record)

    @staticmethod
    def _validate_project_root(project_root: str | None) -> Path | None:
        if not project_root:
            return None
        raw = Path(project_root).expanduser()
        if not raw.is_absolute():
            raise BridgeError(
                "project_root must be an absolute path to an existing project directory."
            )
        try:
            root = raw.resolve(strict=True)
        except OSError as error:
            raise BridgeError(f"project_root does not exist: {raw}") from error
        if not root.is_dir():
            raise BridgeError(f"project_root is not a directory: {root}")
        return root

    @staticmethod
    def _save_to_project(root: Path, file_name: str, data: bytes) -> tuple[str, str]:
        relative = Path("assets") / "generated" / file_name
        destination_dir = (root / relative.parent).resolve()
        try:
            destination_dir.relative_to(root)
        except ValueError as error:
            raise BridgeError("The generated asset destination escapes project_root.") from error
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / file_name
        if destination.exists():
            existing = destination.read_bytes()
            if hashlib.sha256(existing).digest() != hashlib.sha256(data).digest():
                raise BridgeError(
                    f"Refusing to overwrite an existing different file: {destination}"
                )
        else:
            with destination.open("xb") as handle:
                handle.write(data)
        return relative.as_posix(), str(destination)

    def create(
        self,
        prompt: str,
        references: list[tuple[bytes, str]],
        project_root: str | None,
    ) -> dict[str, Any]:
        root = self._validate_project_root(project_root)
        job_id = uuid.uuid4().hex
        timestamp = int(time.time())
        record: dict[str, Any] = {
            "id": job_id,
            "status": "queued",
            "kind": "edit" if references else "generation",
            "created_at": timestamp,
            "updated_at": timestamp,
            "project_root": str(root) if root else None,
            "asset": None,
            "error": None,
            "retryable": False,
        }
        with self._lock:
            self._records[job_id] = record
            self._events[job_id] = threading.Event()
            self._persist(record)
        self._executor.submit(self._run, job_id, prompt, references, root)
        return dict(record)

    def _run(
        self,
        job_id: str,
        prompt: str,
        references: list[tuple[bytes, str]],
        project_root: Path | None,
    ) -> None:
        self._set(job_id, status="running")
        try:
            data, mime = self.runtime.generate(prompt, references)
            suffix = MIME_SUFFIX.get(mime, ".png")
            file_name = f"{job_id}{suffix}"
            canonical = self.config.assets_dir / file_name
            if canonical.exists():
                raise BridgeError(f"Internal asset already exists: {canonical}")
            with canonical.open("xb") as handle:
                handle.write(data)
            sha256 = hashlib.sha256(data).hexdigest()
            relative_path: str | None = None
            saved_path: str | None = None
            if project_root is not None:
                relative_path, saved_path = self._save_to_project(project_root, file_name, data)
            asset = {
                "file_name": file_name,
                "mime_type": mime,
                "bytes": len(data),
                "sha256": sha256,
                "broker_path": str(canonical),
                "saved_path": saved_path,
                "relative_saved_path": relative_path,
            }
            self._set(job_id, status="succeeded", asset=asset)
        except Exception as error:
            retryable = bool(getattr(error, "retryable", False))
            message = (
                str(error).strip().splitlines()[0]
                if str(error).strip()
                else error.__class__.__name__
            )
            self._set(job_id, status="failed", error=message[:500], retryable=retryable)

    def get(self, job_id: str) -> dict[str, Any]:
        if (
            not isinstance(job_id, str)
            or len(job_id) != 32
            or any(c not in "0123456789abcdef" for c in job_id)
        ):
            raise BridgeError("Invalid image job id.")
        with self._lock:
            record = self._records.get(job_id)
            if record is not None:
                return dict(record)
            path = self._record_path(job_id)
            if not path.is_file():
                raise BridgeError(f"Image job not found: {job_id}")
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                raise BridgeError(f"Image job metadata is unreadable: {job_id}") from error
            if not isinstance(loaded, dict):
                raise BridgeError(f"Image job metadata is invalid: {job_id}")
            if loaded.get("status") in {"queued", "running"}:
                loaded.update(
                    {
                        "status": "failed",
                        "error": "The MCP process stopped before this job completed.",
                        "retryable": True,
                        "updated_at": int(time.time()),
                    }
                )
                self._persist(loaded)
            self._records[job_id] = loaded
            event = threading.Event()
            if loaded.get("status") in {"succeeded", "failed"}:
                event.set()
            self._events[job_id] = event
            return dict(loaded)

    def wait(self, job_id: str, timeout: float) -> dict[str, Any]:
        self.get(job_id)
        with self._lock:
            event = self._events[job_id]
        event.wait(timeout=max(0.0, timeout))
        return self.get(job_id)

    def image_for_job(self, job_id: str) -> tuple[bytes, str, dict[str, Any]]:
        record = self.get(job_id)
        if record.get("status") != "succeeded":
            raise BridgeError(
                f"Image job {job_id} is {record.get('status')}; wait until it succeeds."
            )
        asset = record.get("asset")
        if not isinstance(asset, dict) or not isinstance(asset.get("broker_path"), str):
            raise BridgeError(f"Image job {job_id} has no readable asset.")
        data, mime = read_image(Path(asset["broker_path"]), self.config.max_image_bytes)
        return data, mime, record
