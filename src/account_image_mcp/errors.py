from __future__ import annotations


class BridgeError(RuntimeError):
    """A safe error that may be returned to an MCP client."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class RpcError(BridgeError):
    """An error returned by the Codex app-server process."""
