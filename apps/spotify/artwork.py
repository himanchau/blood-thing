"""Fetch only the current public Spotify Desktop JPEG. Never follow redirects."""

import http.client
import re
import struct
import subprocess
import tempfile
from pathlib import Path

SIZE = 144
LIMIT = 2 * 1024 * 1024


def pixels(bmp):
    if len(bmp) < 54 or bmp[:2] != b"BM":
        raise ValueError("Invalid cover bitmap")
    offset = struct.unpack_from("<I", bmp, 10)[0]
    width, height, planes, bits, compression = struct.unpack_from("<iiHHI", bmp, 18)
    stride = bits // 8
    if (
        width != SIZE
        or abs(height) != SIZE
        or planes != 1
        or bits not in (24, 32)
        or compression
        or offset < 54
        or offset + SIZE * SIZE * stride > len(bmp)
    ):
        raise ValueError("Invalid cover bitmap")
    result = bytearray(SIZE * SIZE * 2)
    for y in range(SIZE):
        row = SIZE - 1 - y if height > 0 else y
        pos = offset + row * SIZE * stride
        for x in range(SIZE):
            b, g, r = bmp[pos : pos + 3]
            value = (r & 248) << 8 | (g & 252) << 3 | b >> 3
            struct.pack_into("<H", result, (y * SIZE + x) * 2, value)
            pos += stride
    return result


def cover(url):
    if not isinstance(url, str) or not re.fullmatch(
        r"https://i\.scdn\.co/image/[0-9a-f]{40}", url
    ):
        raise ValueError("Invalid cover URL")
    connection = http.client.HTTPSConnection("i.scdn.co", timeout=5)
    try:
        connection.request("GET", url.removeprefix("https://i.scdn.co"))
        response = connection.getresponse()
        if (
            response.status != 200
            or response.headers.get_content_type() != "image/jpeg"
        ):
            raise ValueError("Cover unavailable")
        jpg = response.read(LIMIT + 1)
        if len(jpg) > LIMIT or not jpg.startswith(b"\xff\xd8"):
            raise ValueError("Invalid cover")
    finally:
        connection.close()
    with tempfile.TemporaryDirectory(prefix="dash-cover-") as tmp:
        source = Path(tmp) / "art.jpg"
        dest = source.with_suffix(".bmp")
        source.write_bytes(jpg)
        subprocess.run(
            [
                "/usr/bin/sips",
                "-s",
                "format",
                "bmp",
                "-z",
                str(SIZE),
                str(SIZE),
                source,
                "--out",
                dest,
            ],
            timeout=2.5,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        return pixels(dest.read_bytes())
