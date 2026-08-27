from __future__ import annotations

import os

from chatgpt_image_bridge_mcp.config import codex_environment


def test_codex_environment_excludes_parent_secrets(monkeypatch) -> None:
    monkeypatch.setenv("HOME", "/tmp/example-home")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-real-key")
    monkeypatch.setenv("GH_TOKEN", "not-a-real-token")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "not-a-real-secret")
    monkeypatch.setenv("LC_PRIVATE_TOKEN", "not-a-real-locale")
    monkeypatch.delenv("CHATGPT_IMAGE_BRIDGE_MCP_CODEX_ENV_ALLOWLIST", raising=False)

    child = codex_environment()

    assert child["HOME"] == "/tmp/example-home"
    assert child["PATH"] == "/usr/bin:/bin"
    assert child["NO_COLOR"] == "1"
    assert "OPENAI_API_KEY" not in child
    assert "GH_TOKEN" not in child
    assert "AWS_SECRET_ACCESS_KEY" not in child
    assert "LC_PRIVATE_TOKEN" not in child


def test_codex_environment_supports_explicit_exact_passthrough(monkeypatch) -> None:
    monkeypatch.setenv("CUSTOM_CERT_HELPER", "enabled")
    monkeypatch.setenv("CHATGPT_IMAGE_BRIDGE_MCP_CODEX_ENV_ALLOWLIST", "CUSTOM_CERT_HELPER")

    child = codex_environment()

    assert child["CUSTOM_CERT_HELPER"] == "enabled"
    assert "CHATGPT_IMAGE_BRIDGE_MCP_CODEX_ENV_ALLOWLIST" not in child
    assert os.environ["CUSTOM_CERT_HELPER"] == "enabled"
