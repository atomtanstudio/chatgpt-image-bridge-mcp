from __future__ import annotations

import json
import queue
import subprocess
import threading
from contextlib import suppress
from typing import Any

from .config import Config, codex_environment
from .errors import BridgeError, RpcError


class CodexRpc:
    """Small JSONL client for the local Codex app-server process."""

    def __init__(self, config: Config):
        self.config = config
        self.process: subprocess.Popen[str] | None = None
        self.notifications: queue.Queue[dict[str, Any]] = queue.Queue()
        self._responses: dict[int, queue.Queue[dict[str, Any]]] = {}
        self._response_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._next_id = 1
        self.stderr_tail = ""

    def start(self) -> None:
        if self.process is not None:
            return
        try:
            self.process = subprocess.Popen(
                [self.config.codex_bin, "app-server", "--listen", "stdio://"],
                cwd=self.config.work_dir,
                env=codex_environment(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except OSError as error:
            raise BridgeError(f"Could not start Codex: {error}") from error
        threading.Thread(
            target=self._read_stdout, name="chatgpt-image-bridge-codex-out", daemon=True
        ).start()
        threading.Thread(
            target=self._read_stderr, name="chatgpt-image-bridge-codex-err", daemon=True
        ).start()
        try:
            self.call(
                "initialize",
                {
                    "clientInfo": {
                        "name": "chatgpt-image-bridge-mcp",
                        "title": "ChatGPT Image Bridge",
                        "version": "0.1.0",
                    },
                    "capabilities": {
                        "experimentalApi": True,
                        "requestAttestation": False,
                    },
                },
                timeout=30,
            )
            self.notify("initialized", {})
        except Exception:
            self.close()
            raise

    def _read_stdout(self) -> None:
        process = self.process
        if process is None or process.stdout is None:
            return
        for line in process.stdout:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(message, dict):
                continue
            if "id" in message and "method" not in message:
                try:
                    response_id = int(message["id"])
                except (TypeError, ValueError):
                    continue
                with self._response_lock:
                    waiter = self._responses.get(response_id)
                if waiter is not None:
                    waiter.put(message)
            elif "id" in message and "method" in message:
                self._write(
                    {
                        "id": message["id"],
                        "error": {
                            "code": -32601,
                            "message": "The ChatGPT Image Bridge does not expose client callbacks.",
                        },
                    }
                )
            elif "method" in message:
                self.notifications.put(message)

    def _read_stderr(self) -> None:
        process = self.process
        if process is None or process.stderr is None:
            return
        for line in iter(process.stderr.readline, ""):
            self.stderr_tail = (self.stderr_tail + line)[-8000:]

    def _write(self, message: dict[str, Any]) -> None:
        process = self.process
        if process is None or process.stdin is None or process.poll() is not None:
            raise RpcError("Codex app-server is not running.")
        with self._write_lock:
            process.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
            process.stdin.flush()

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._write({"method": method, "params": params})

    def call(self, method: str, params: dict[str, Any], timeout: float = 30) -> Any:
        if self.process is None:
            self.start()
        request_id = self._next_id
        self._next_id += 1
        waiter: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1)
        with self._response_lock:
            self._responses[request_id] = waiter
        try:
            self._write({"id": request_id, "method": method, "params": params})
            try:
                response = waiter.get(timeout=timeout)
            except queue.Empty as error:
                raise RpcError(
                    f"Codex timed out while handling {method}.", retryable=True
                ) from error
            rpc_error = response.get("error")
            if isinstance(rpc_error, dict):
                message = str(rpc_error.get("message") or "Codex request failed.")
                raise RpcError(message[:500])
            return response.get("result")
        finally:
            with self._response_lock:
                self._responses.pop(request_id, None)

    def close(self) -> None:
        process = self.process
        self.process = None
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass
        try:
            process.terminate()
            process.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            with suppress(OSError):
                process.kill()

    def __enter__(self) -> CodexRpc:
        self.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


def safe_error(error: BaseException) -> str:
    text = str(error).strip().splitlines()[0] if str(error).strip() else error.__class__.__name__
    return text[:500]


def event_matches(params: dict[str, Any], thread_id: str, turn_id: str) -> bool:
    event_thread = params.get("threadId")
    event_turn = params.get("turnId")
    if event_thread is not None and event_thread != thread_id:
        return False
    return event_turn is None or event_turn == turn_id
