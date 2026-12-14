"""Draw the Actor's 512x512 Store icon (icon.png): a white briefcase with an amber clasp on a navy-to-teal gradient.

Pure Python (no image library): every shape is a rounded rectangle drawn from its signed distance, which also gives
smooth, anti-aliased edges. Run from the Actor folder:  python scripts/make_icon.py
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

SIZE = 512
NAVY = (12, 34, 74)
TEAL = (13, 148, 136)
WHITE = (255, 255, 255)
SEAM = (203, 213, 225)
AMBER = (245, 158, 11)


def rounded_rect_distance(px: float, py: float, cx: float, cy: float, half_w: float, half_h: float, radius: float) -> float:
    """Signed distance from a point to a rounded rectangle (negative inside)."""
    qx = abs(px - cx) - (half_w - radius)
    qy = abs(py - cy) - (half_h - radius)
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    inside = min(max(qx, qy), 0.0)
    return outside + inside - radius


def coverage(distance: float) -> float:
    return min(1.0, max(0.0, 0.5 - distance))


def blend(base: tuple[float, float, float], color: tuple[int, int, int], alpha: float) -> tuple[float, float, float]:
    return tuple(b + (c - b) * alpha for b, c in zip(base, color, strict=True))  # type: ignore[return-value]


def pixel(x: int, y: int) -> tuple[int, int, int]:
    px, py = x + 0.5, y + 0.5
    t = (px + py) / (2 * SIZE)  # diagonal gradient, top-left to bottom-right
    color: tuple[float, float, float] = tuple(n + (m - n) * t for n, m in zip(NAVY, TEAL, strict=True))  # type: ignore[assignment]
    # Handle: a rounded ring above the body.
    outer = rounded_rect_distance(px, py, 256, 168, 70, 50, 30)
    inner = rounded_rect_distance(px, py, 256, 176, 46, 34, 14)
    color = blend(color, WHITE, coverage(max(outer, -inner)))
    # Body.
    color = blend(color, WHITE, coverage(rounded_rect_distance(px, py, 256, 300, 150, 102, 30)))
    # Seam across the body, then the clasp on top of it.
    color = blend(color, SEAM, coverage(rounded_rect_distance(px, py, 256, 286, 150, 7, 3)) * coverage(rounded_rect_distance(px, py, 256, 300, 150, 102, 30)))
    color = blend(color, AMBER, coverage(rounded_rect_distance(px, py, 256, 286, 30, 24, 8)))
    return tuple(round(c) for c in color)  # type: ignore[return-value]


def png(width: int, height: int, rows: list[bytes]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    raw = b"".join(b"\x00" + row for row in rows)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main() -> None:
    rows = [bytes(channel for x in range(SIZE) for channel in pixel(x, y)) for y in range(SIZE)]
    target = Path(__file__).resolve().parent.parent / "icon.png"
    target.write_bytes(png(SIZE, SIZE, rows))
    print(f"wrote {target} ({target.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
