from __future__ import annotations

import base64

import pytest

from chatgpt_image_bridge_mcp.errors import BridgeError
from chatgpt_image_bridge_mcp.media import decode_data_url, sniff_image_mime

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nGQAAAAASUVORK5CYII="
)


def test_png_data_url_round_trip() -> None:
    url = "data:image/png;base64," + base64.b64encode(PNG).decode("ascii")
    data, mime = decode_data_url(url, 1024 * 1024)
    assert data == PNG
    assert mime == "image/png"
    assert sniff_image_mime(data) == "image/png"


def test_rejects_non_image_data_url() -> None:
    with pytest.raises(BridgeError, match="base64 image data URL"):
        decode_data_url("data:text/plain;base64,SGVsbG8=", 1024)
