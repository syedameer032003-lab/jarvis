"""Generates the native multi-resolution Windows icon (assets/jarvis.ico) using Python stdlib."""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _render_orb_png(size: int) -> bytes:
    cx = (size - 1) / 2.0
    cy = (size - 1) / 2.0
    max_r = size * 0.46
    rows = bytearray()

    for y in range(size):
        rows.append(0)  # Filter type 0
        for x in range(size):
            dx = x - cx
            dy = y - cy
            dist = math.hypot(dx, dy)
            angle = math.atan2(dy, dx)

            if dist > max_r:
                rows.extend((0, 0, 0, 0))
                continue

            # Base midnight navy circular badge
            r, g, b, a = 8, 16, 34, 255
            norm = dist / max_r

            # Outer ring highlight
            if 0.80 <= norm <= 0.90:
                arc_mod = 0.65 + 0.35 * math.cos(angle * 3.0)
                r = int(0 + 56 * arc_mod)
                g = int(165 + 65 * arc_mod)
                b = 255
            # Inner orbital ring
            elif 0.54 <= norm <= 0.61 and (math.sin(angle * 2.0 + 0.4) > -0.35):
                r, g, b = 0, 216, 255
            # Luminous cyan core
            elif norm <= 0.38:
                core_falloff = 1.0 - (norm / 0.38) ** 1.6
                r = int(14 + 195 * core_falloff)
                g = int(165 + 88 * core_falloff)
                b = 255
            else:
                # Subtle radial glow inside dark navy
                glow = max(0.0, 1.0 - norm) * 0.35
                r = int(8 + 20 * glow)
                g = int(16 + 90 * glow)
                b = int(34 + 130 * glow)

            # Anti-aliased edge
            if norm > 0.95:
                edge_alpha = max(0.0, min(1.0, (1.0 - norm) / 0.05))
                a = int(255 * edge_alpha)

            rows.extend((r, g, b, a))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def generate_jarvis_ico(output_path: Path) -> Path:
    sizes = [256, 64, 48, 32, 16]
    png_frames = [_render_orb_png(sz) for sz in sizes]

    header = struct.pack("<HHH", 0, 1, len(sizes))
    offset = 6 + (16 * len(sizes))
    entries = bytearray()

    for sz, data in zip(sizes, png_frames):
        dim = 0 if sz >= 256 else sz
        entries.extend(
            struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        )
        offset += len(data)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(header + bytes(entries) + b"".join(png_frames))
    return output_path


if __name__ == "__main__":
    dest = Path(__file__).resolve().parent.parent / "assets" / "jarvis.ico"
    out = generate_jarvis_ico(dest)
    print(f"Generated {out} ({out.stat().st_size} bytes)")
