from __future__ import annotations

import hashlib
import json
import os
import re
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

JOB_ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")
TERMINAL_STATUSES = {"succeeded", "failed"}


class ImageJobs:
    """Durable metadata and recoverable background execution for image jobs."""

    def __init__(self, config: Config, runtime: CodexRuntime):
        self.config = config
        self.runtime = runtime
        self._records: dict[str, dict[str, Any]] = {}
        self._events: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="chatgpt-image-bridge-job")
        self._capacity = threading.BoundedSemaphore(config.max_pending_jobs)
        self._cleanup_expired()

    @staticmethod
    def _validate_job_id(job_id: str) -> str:
        if not isinstance(job_id, str) or JOB_ID_PATTERN.fullmatch(job_id) is None:
            raise BridgeError("Invalid image job id.")
        return job_id

    def _record_path(self, job_id: str) -> Path:
        return self.config.jobs_dir / f"{self._validate_job_id(job_id)}.json"

    @staticmethod
    def _validate_record(record: Any, requested_id: str) -> dict[str, Any]:
        if not isinstance(record, dict) or record.get("id") != requested_id:
            raise BridgeError(f"Image job metadata is invalid: {requested_id}")
        if record.get("status") not in {"queued", "running", *TERMINAL_STATUSES}:
            raise BridgeError(f"Image job metadata has an invalid status: {requested_id}")
        for field in ("created_at", "updated_at"):
            if not isinstance(record.get(field), int):
                raise BridgeError(f"Image job metadata is missing {field}: {requested_id}")
        return record

    def _persist(self, record: dict[str, Any]) -> None:
        job_id = self._validate_job_id(str(record.get("id") or ""))
        path = self._record_path(job_id)
        temporary = self.config.jobs_dir / f".{job_id}.{uuid.uuid4().hex}.tmp"
        payload = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode()
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
            os.replace(temporary, path)
            if os.name != "nt":
                path.chmod(0o600)
        finally:
            if temporary.exists():
                temporary.unlink()

    def _set(self, job_id: str, **changes: Any) -> dict[str, Any]:
        with self._lock:
            record = self._records[job_id]
            record.update(changes)
            record["updated_at"] = int(time.time())
            self._persist(record)
            if record.get("status") in TERMINAL_STATUSES:
                self._events[job_id].set()
            return dict(record)

    def _path_is_allowed(self, path: Path) -> bool:
        if not self.config.allowed_roots:
            return True
        return any(path == root or path.is_relative_to(root) for root in self.config.allowed_roots)

    def _validate_project_root(self, project_root: str | None) -> Path | None:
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
        if not self._path_is_allowed(root):
            raise BridgeError("project_root is outside CHATGPT_IMAGE_BRIDGE_MCP_ALLOWED_ROOTS.")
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
            descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
        return relative.as_posix(), str(destination)

    def _cleanup_expired(self) -> None:
        cutoff = time.time() - self.config.job_retention_seconds
        for record_path in self.config.jobs_dir.glob("*.json"):
            job_id = record_path.stem
            if JOB_ID_PATTERN.fullmatch(job_id) is None:
                continue
            try:
                if record_path.stat().st_mtime >= cutoff:
                    continue
                for asset_path in self.config.assets_dir.glob(f"{job_id}.*"):
                    if asset_path.is_file():
                        asset_path.unlink()
                record_path.unlink()
            except OSError:
                continue

    def create(
        self,
        prompt: str,
        references: list[tuple[bytes, str]],
        project_root: str | None,
    ) -> dict[str, Any]:
        root = self._validate_project_root(project_root)
        if not self._capacity.acquire(blocking=False):
            raise BridgeError(
                f"Too many image jobs are pending; retry after one of the {self.config.max_pending_jobs} active jobs completes.",
                retryable=True,
            )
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
        try:
            with self._lock:
                self._records[job_id] = record
                self._events[job_id] = threading.Event()
                self._persist(record)
            self._executor.submit(self._run, job_id, prompt, references, root)
        except Exception:
            self._capacity.release()
            raise
        return dict(record)

    def _run(
        self,
        job_id: str,
        prompt: str,
        references: list[tuple[bytes, str]],
        project_root: Path | None,
    ) -> None:
        try:
            self._set(job_id, status="running")
            data, mime = self.runtime.generate(prompt, references)
            suffix = MIME_SUFFIX.get(mime, ".png")
            file_name = f"{job_id}{suffix}"
            canonical = self.config.assets_dir / file_name
            if canonical.exists():
                raise BridgeError(f"Internal asset already exists: {canonical}")
            descriptor = os.open(canonical, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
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
        finally:
            self._capacity.release()

    def get(self, job_id: str) -> dict[str, Any]:
        job_id = self._validate_job_id(job_id)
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
            loaded = self._validate_record(loaded, job_id)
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
            if loaded.get("status") in TERMINAL_STATUSES:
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
        if (
            not isinstance(asset, dict)
            or not isinstance(asset.get("broker_path"), str)
            or not isinstance(asset.get("file_name"), str)
            or not isinstance(asset.get("mime_type"), str)
            or not isinstance(asset.get("bytes"), int)
            or not isinstance(asset.get("sha256"), str)
        ):
            raise BridgeError(f"Image job {job_id} has no readable asset.")
        try:
            broker_path = Path(asset["broker_path"]).resolve(strict=True)
            broker_path.relative_to(self.config.assets_dir.resolve(strict=True))
        except (OSError, ValueError) as error:
            raise BridgeError(f"Image job {job_id} has an invalid broker asset path.") from error
        if broker_path.name != asset["file_name"] or not broker_path.name.startswith(job_id + "."):
            raise BridgeError(f"Image job {job_id} has inconsistent asset metadata.")
        data, mime = read_image(broker_path, self.config.max_image_bytes)
        if (
            mime != asset["mime_type"]
            or len(data) != asset["bytes"]
            or hashlib.sha256(data).hexdigest() != asset["sha256"]
        ):
            raise BridgeError(f"Image job {job_id} asset integrity verification failed.")
        return data, mime, record
