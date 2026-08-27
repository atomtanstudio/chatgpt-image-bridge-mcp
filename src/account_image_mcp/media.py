from __future__ import annotations

import base64
import binascii
import mimetypes
import re
from pathlib import Path

from .errors import BridgeError

MIME_SUFFIX = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def sniff_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return None


def decode_data_url(value: str, max_bytes: int) -> tuple[bytes, str]:
    match = re.fullmatch(
        r"data:(image/[a-z0-9.+-]+);base64,(.*)", value.strip(), re.IGNORECASE | re.DOTALL
    )
    if not match:
        raise BridgeError("Image input must be a base64 image data URL.")
    try:
        data = base64.b64decode(re.sub(r"\s+", "", match.group(2)), validate=True)
    except (binascii.Error, ValueError) as error:
        raise BridgeError("Image input contains invalid base64 data.") from error
    if not data or len(data) > max_bytes:
        raise BridgeError(f"Each image must be between 1 byte and {max_bytes} bytes.")
    mime = sniff_image_mime(data)
    if mime is None:
        raise BridgeError("Only PNG, JPEG, WebP, and GIF images are supported.")
    return data, mime


def read_image(path: Path, max_bytes: int) -> tuple[bytes, str]:
    resolved = path.expanduser().resolve(strict=True)
    if not resolved.is_file():
        raise BridgeError(f"Image path is not a file: {resolved}")
    size = resolved.stat().st_size
    if size <= 0 or size > max_bytes:
        raise BridgeError(f"Each image must be between 1 byte and {max_bytes} bytes.")
    data = resolved.read_bytes()
    mime = sniff_image_mime(data)
    if mime is None:
        declared = mimetypes.guess_type(resolved.name)[0]
        raise BridgeError(
            f"Unsupported or invalid image file: {resolved} ({declared or 'unknown'})"
        )
    return data, mime


def decode_generation_result(
    value: str, saved_path: str | None, max_bytes: int
) -> tuple[bytes, str]:
    raw = value.strip() if value else ""
    if raw.startswith("data:"):
        match = re.fullmatch(
            r"data:(image/[a-z0-9.+-]+);base64,(.*)", raw, re.IGNORECASE | re.DOTALL
        )
        if match:
            raw = match.group(2)
    data: bytes | None = None
    if raw:
        try:
            data = base64.b64decode(re.sub(r"\s+", "", raw), validate=False)
        except (binascii.Error, ValueError):
            data = None
    if not data and saved_path:
        path = Path(saved_path)
        if path.is_file():
            data = path.read_bytes()
    if not data:
        raise BridgeError("Codex completed without readable image bytes.", retryable=True)
    if len(data) > max_bytes:
        raise BridgeError(f"Generated image exceeds the {max_bytes}-byte safety limit.")
    mime = sniff_image_mime(data)
    if mime is None:
        raise BridgeError("Codex returned an unrecognized image format.", retryable=True)
    return data, mime


def as_data_url(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
