# Account Image MCP

Account Image MCP gives text-only agents a portable image workflow:

1. Generate or edit a raster with the user's signed-in Codex and ChatGPT account.
2. Save it directly to `<project>/assets/generated/` when the caller supplies `project_root`.
3. Inspect, compare, transcribe, or critique it through a separate OpenAI vision turn.
4. Return the vision findings as plain text that any primary model can use.

The repository is an [Agent Plugins 1.0](https://agent-plugins.org/) package. Its actual tool boundary is standard MCP, so it is not tied to Factory, DeepSeek Harness, Codex, Cursor, VS Code, or another individual host.

> [!IMPORTANT]
> This is an independent, experimental bridge. It uses the locally installed Codex `app-server` interface and built-in `imagegen` skill, which are not a stable public provider API. A Codex update can require an adapter update. This project is not affiliated with or endorsed by OpenAI.

## What it exposes

- `imagegen_status`: verify the local Codex login, image entitlement, and vision model.
- `generate_image`: generate an image and optionally save it in an active project.
- `generate_image_edit`: edit one to four local or data-URL references.
- `get_image_job`: recover a generation that outlives the host's normal MCP timeout.
- `analyze_image`: turn a generated job, local image path, or data URL into model-readable visual evidence.

Successful jobs always retain a canonical copy in the plugin data directory. Supplying an absolute `project_root` additionally writes a uniquely named, non-overwriting copy to `assets/generated/`.

## Requirements

- macOS, Linux, or Windows with Python 3.11 or newer.
- [`uv`](https://docs.astral.sh/uv/) on `PATH` for the portable plugin launcher.
- A locally installed Codex executable. The macOS ChatGPT bundle is detected automatically; elsewhere, put `codex` on `PATH` or set `CODEX_BIN`.
- A ChatGPT account signed into Codex with image generation and a model that advertises image input.

The bridge deliberately removes API-key environment variables from the Codex child process. It is designed to use the user's local ChatGPT/Codex login, not silently spend an API key.

## Run locally

```bash
uv sync
uv run account-image-mcp --stdio
```

For the MCP Inspector:

```bash
uv run mcp dev src/account_image_mcp/server.py
```

For a localhost-only Streamable HTTP endpoint:

```bash
uv run account-image-mcp --http --port 8788
```

The endpoint is `http://127.0.0.1:8788/mcp`. HTTP mode has no portable authentication in this alpha release and refuses non-loopback binding unless explicitly overridden. Do not expose it to a LAN or the internet without adding real authentication and TLS.

## Install as an Agent Plugin

The portable package entry points are:

- `plugin.json`
- `mcp.json`
- `skills/image-workflow/SKILL.md`

Load the repository directory in any Agent Plugins 1.0 client. The client supplies `PLUGIN_ROOT` and a writable `PLUGIN_DATA`; `mcp.json` launches the server with `uv` over stdio.

Agent Plugins standardizes the package, not a universal install command. Until clients converge on distribution UX, Git remains the most reliable source of truth.

## Build the OpenAI/Codex compatibility package

OpenAI's current plugin directory uses a separate `.codex-plugin/plugin.json` package shape. Generate a self-contained compatibility artifact from the same source rather than maintaining a second server implementation:

```bash
python3 scripts/build_openai_plugin.py
```

The result is `dist/openai/account-image-mcp/`. It contains the same server and workflow skill, plus OpenAI's `.codex-plugin/plugin.json` and `.mcp.json` manifests. Keeping this as generated output avoids behavioral drift between the cross-vendor package and the OpenAI-specific install artifact.

## Configure as plain MCP

Clients that support MCP but not Agent Plugins can launch the same server directly. Adapt the outer configuration shape to the host:

```json
{
  "command": "uv",
  "args": [
    "run",
    "--project",
    "/absolute/path/to/account-image-mcp",
    "--locked",
    "--no-dev",
    "account-image-mcp",
    "--stdio"
  ],
  "env": {
    "ACCOUNT_IMAGE_MCP_DATA_DIR": "/absolute/writable/path/account-image-mcp",
    "UV_PROJECT_ENVIRONMENT": "/absolute/writable/path/account-image-mcp/venv"
  }
}
```

## Intended model workflow

For generation:

1. Call `imagegen_status` once.
2. Call `generate_image` with the visual prompt and the active project's absolute root.
3. Use the returned `relative_saved_path` in the website or application.
4. If the task requires visual judgment, call `analyze_image` with the returned `job_id`.
5. Continue using the written analysis as visual evidence. Do not replace the raster with SVG or CSS merely because the primary model is text-only.

For an existing image, call `analyze_image` with exactly one source: `job_id`, `image_paths`, or `image_data_urls`.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `CODEX_BIN` | auto-detected | Codex executable path |
| `ACCOUNT_IMAGE_MCP_DATA_DIR` | `PLUGIN_DATA` or user data directory | Durable jobs and canonical assets |
| `ACCOUNT_IMAGE_MCP_WORK_DIR` | `<data>/work` | Scratch directory for Codex turns |
| `ACCOUNT_IMAGE_MCP_MODEL` | `account default` | Reserved text/image model choice |
| `ACCOUNT_IMAGE_MCP_VISION_MODEL` | `account default` | Vision-capable Codex model |
| `ACCOUNT_IMAGE_MCP_IMAGE_TIMEOUT` | `1800` | Maximum provider generation seconds |
| `ACCOUNT_IMAGE_MCP_TOOL_WAIT` | `240` | Seconds before returning a recoverable running job |
| `ACCOUNT_IMAGE_MCP_VISION_TIMEOUT` | `240` | Maximum visual-analysis seconds |
| `ACCOUNT_IMAGE_MCP_MAX_IMAGE_BYTES` | `16777216` | Per-image input/output limit |

## Development

```bash
uv sync
uv run pytest
```

The tests use a fake account runtime and make no provider calls or paid image requests. A separate live smoke test is required to prove a particular Codex build and account entitlement.

## License

MIT. See [LICENSE](LICENSE).
