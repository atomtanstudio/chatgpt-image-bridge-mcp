from __future__ import annotations

import argparse
import asyncio
import base64
from pathlib import Path
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations
from pydantic import Field

from . import __version__
from .config import Config
from .errors import BridgeError
from .jobs import ImageJobs
from .media import decode_data_url, read_image
from .runtime import CodexRuntime

SERVER_INSTRUCTIONS = " ".join(
    [
        "Use imagegen_status before the first image operation.",
        "Use generate_image for new work and generate_image_edit for edits.",
        "Pass an absolute project_root to save successful output directly under assets/generated in the active project.",
        "If a generation outlives the normal tool window, recover it with get_image_job.",
        "Whenever visual judgment is required, call analyze_image and use its written OpenAI vision findings as evidence, even when the primary model has no image input.",
        "For generated images, pass job_id to analyze_image.",
    ]
)


def _error_result(error: BaseException) -> CallToolResult:
    message = str(error).strip().splitlines()[0] if str(error).strip() else error.__class__.__name__
    retryable = bool(getattr(error, "retryable", False))
    return CallToolResult(
        content=[TextContent(type="text", text=message[:500])],
        structured_content={"status": "failed", "error": message[:500], "retryable": retryable},
        is_error=True,
    )


def _job_result(jobs: ImageJobs, record: dict[str, Any], inline_image: bool) -> CallToolResult:
    job_id = str(record.get("id") or "")
    status = str(record.get("status") or "unknown")
    structured = {
        **record,
        "job_id": job_id,
        "poll_after_seconds": 5 if status in {"queued", "running"} else 0,
    }
    structured.pop("id", None)
    if status == "succeeded":
        data, mime, current = jobs.image_for_job(job_id)
        asset = current.get("asset") if isinstance(current.get("asset"), dict) else {}
        saved = str(asset.get("relative_saved_path") or asset.get("broker_path") or "")
        text = (
            f"Image job {job_id} succeeded and is saved at {saved}. "
            f"Use that raster in the project. If visual inspection or critique is needed, call analyze_image with job_id {job_id}."
        )
        content: list[Any] = []
        if inline_image:
            content.append(
                ImageContent(
                    type="image", data=base64.b64encode(data).decode("ascii"), mime_type=mime
                )
            )
        content.append(TextContent(type="text", text=text))
        return CallToolResult(content=content, structured_content=structured)
    if status == "failed":
        return CallToolResult(
            content=[
                TextContent(
                    type="text", text=str(record.get("error") or "Image generation failed.")
                )
            ],
            structured_content=structured,
            is_error=True,
        )
    return CallToolResult(
        content=[
            TextContent(
                type="text",
                text=f"Image job {job_id} is {status}. Call get_image_job with this job_id in five seconds.",
            )
        ],
        structured_content=structured,
    )


def _validate_http_host(host: str) -> None:
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise BridgeError(
            "Refusing a non-loopback HTTP bind; this server has no portable HTTP authentication."
        )


def _resolve_source_path(path_value: str, config: Config) -> Path:
    raw = Path(path_value).expanduser()
    if not raw.is_absolute():
        raise BridgeError("Local image paths must be absolute.")
    try:
        resolved = raw.resolve(strict=True)
    except OSError as error:
        raise BridgeError(f"Local image path does not exist: {raw}") from error
    if config.allowed_roots and not any(
        resolved == root or resolved.is_relative_to(root) for root in config.allowed_roots
    ):
        raise BridgeError("Local image path is outside CHATGPT_IMAGE_BRIDGE_MCP_ALLOWED_ROOTS.")
    return resolved


def build_server(
    config: Config | None = None,
    runtime: CodexRuntime | None = None,
    jobs: ImageJobs | None = None,
) -> MCPServer:
    config = config or Config.from_env()
    runtime = runtime or CodexRuntime(config)
    jobs = jobs or ImageJobs(config, runtime)
    mcp = MCPServer(
        "ChatGPT Image Bridge",
        version=__version__,
        instructions=SERVER_INSTRUCTIONS,
    )

    def load_sources(
        paths: list[str] | None, data_urls: list[str] | None
    ) -> list[tuple[bytes, str]]:
        path_values = paths or []
        url_values = data_urls or []
        if len(path_values) + len(url_values) > config.max_images:
            raise BridgeError(f"At most {config.max_images} images may be supplied.")
        images = [
            read_image(_resolve_source_path(value, config), config.max_image_bytes)
            for value in path_values
        ]
        images.extend(decode_data_url(value, config.max_image_bytes) for value in url_values)
        return images

    @mcp.tool(
        title="Check image and vision availability",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    async def imagegen_status() -> CallToolResult:
        """Check the user's signed-in Codex account for image generation and vision support."""

        try:
            status = await asyncio.to_thread(runtime.status)
            ready = bool(status.get("authenticated") and status.get("image_generation"))
            vision = bool(status.get("vision_analysis"))
            if ready and vision:
                message = (
                    f"Image generation and OpenAI vision are ready ({status.get('vision_model')})."
                )
            elif ready:
                message = "Image generation is ready, but no available Codex model advertises image input."
            else:
                message = str(
                    status.get("error")
                    or "Codex is not signed in with an eligible ChatGPT account."
                )
            return CallToolResult(
                content=[TextContent(type="text", text=message)],
                structured_content={**status, "ready": ready, "vision_ready": vision},
                is_error=not ready,
            )
        except Exception as error:
            return _error_result(error)

    @mcp.tool(
        title="Generate and save an image",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def generate_image(
        prompt: Annotated[
            str,
            Field(
                description="Complete visual request including composition, aspect ratio, text, and constraints."
            ),
        ],
        project_root: Annotated[
            str | None,
            Field(
                description="Absolute active-project directory. When supplied, output is saved to assets/generated."
            ),
        ] = None,
    ) -> CallToolResult:
        """Generate a new image with the user's account and wait for completion or a recoverable job id."""

        try:
            record = await asyncio.to_thread(jobs.create, prompt, [], project_root)
            completed = await asyncio.to_thread(
                jobs.wait, str(record["id"]), config.tool_wait_seconds
            )
            return _job_result(jobs, completed, True)
        except Exception as error:
            return _error_result(error)

    @mcp.tool(
        title="Edit and save an image",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def generate_image_edit(
        prompt: Annotated[
            str, Field(description="Requested image edit or reference-guided creation.")
        ],
        reference_paths: Annotated[
            list[str] | None,
            Field(
                description="Absolute local PNG, JPEG, WebP, or GIF paths used as edit references."
            ),
        ] = None,
        reference_data_urls: Annotated[
            list[str] | None,
            Field(description="Base64 image data URLs used when local paths are unavailable."),
        ] = None,
        project_root: Annotated[
            str | None,
            Field(
                description="Absolute active-project directory. When supplied, output is saved to assets/generated."
            ),
        ] = None,
    ) -> CallToolResult:
        """Edit one or more reference images, preserving a job id for visual follow-up."""

        try:
            references = await asyncio.to_thread(load_sources, reference_paths, reference_data_urls)
            if not references:
                raise BridgeError(
                    "At least one reference image is required for generate_image_edit."
                )
            record = await asyncio.to_thread(jobs.create, prompt, references, project_root)
            completed = await asyncio.to_thread(
                jobs.wait, str(record["id"]), config.tool_wait_seconds
            )
            return _job_result(jobs, completed, True)
        except Exception as error:
            return _error_result(error)

    @mcp.tool(
        title="Recover an image job",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    async def get_image_job(
        job_id: Annotated[
            str,
            Field(pattern=r"^[a-f0-9]{32}$", description="Job id returned by a generation tool."),
        ],
        inline_image: Annotated[
            bool, Field(description="Return the completed raster as MCP image content.")
        ] = True,
    ) -> CallToolResult:
        """Get a generation that exceeded the normal wait window."""

        try:
            record = await asyncio.to_thread(jobs.get, job_id)
            return _job_result(jobs, record, inline_image)
        except Exception as error:
            return _error_result(error)

    @mcp.tool(
        title="Analyze images with OpenAI vision",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
    )
    async def analyze_image(
        prompt: Annotated[
            str,
            Field(
                description="What to inspect, compare, transcribe, critique, or verify for the primary model."
            ),
        ],
        job_id: Annotated[
            str | None,
            Field(
                pattern=r"^[a-f0-9]{32}$",
                description="Preferred source for an image made by this MCP.",
            ),
        ] = None,
        image_paths: Annotated[
            list[str] | None,
            Field(description="Absolute paths for one or more local images not made by this MCP."),
        ] = None,
        image_data_urls: Annotated[
            list[str] | None,
            Field(description="Base64 image data URLs when local paths are unavailable."),
        ] = None,
    ) -> CallToolResult:
        """Return written visual evidence to a primary model that may be text-only."""

        try:
            source_count = sum((bool(job_id), bool(image_paths), bool(image_data_urls)))
            if source_count != 1:
                raise BridgeError(
                    "Provide exactly one source: job_id, image_paths, or image_data_urls."
                )
            source = "job" if job_id else "paths" if image_paths else "data_urls"
            if job_id:
                data, mime, _ = await asyncio.to_thread(jobs.image_for_job, job_id)
                images = [(data, mime)]
            else:
                images = await asyncio.to_thread(load_sources, image_paths, image_data_urls)
            analysis, model = await asyncio.to_thread(runtime.analyze, prompt, images)
            structured = {
                "status": "completed",
                "analysis": analysis,
                "image_count": len(images),
                "source": source,
                "job_id": job_id,
                "provider": "codex-chatgpt",
                "model": model,
            }
            return CallToolResult(
                content=[TextContent(type="text", text=analysis)],
                structured_content=structured,
            )
        except Exception as error:
            return _error_result(error)

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Account-backed image generation and vision MCP server"
    )
    transport = parser.add_mutually_exclusive_group()
    transport.add_argument(
        "--stdio", action="store_true", help="Serve MCP over stdin/stdout (default)"
    )
    transport.add_argument(
        "--http", action="store_true", help="Serve MCP over local Streamable HTTP"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8788)
    args = parser.parse_args()
    if args.http:
        try:
            _validate_http_host(args.host)
        except BridgeError as error:
            parser.error(str(error))
    mcp = build_server()
    if args.http:
        mcp.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            streamable_http_path="/mcp",
            json_response=True,
            stateless_http=True,
        )
    else:
        mcp.run()


if __name__ == "__main__":
    main()
