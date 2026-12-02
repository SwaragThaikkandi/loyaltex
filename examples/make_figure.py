"""Generate ``recurrence.png`` for the example paper (pure standard library).

The figure is the recurrence plot of a logistic-map time series - the kind of
picture the example paper talks about.  Run:  python examples/make_figure.py
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path


def logistic(n: int, r: float = 3.83, x0: float = 0.4) -> list[float]:
    xs = [x0]
    for _ in range(n - 1):
        xs.append(r * xs[-1] * (1 - xs[-1]))
    return xs


def png(width: int, height: int, rows: list[bytes], dpi: int = 150) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + r for r in rows)
    ppm = round(dpi / 0.0254)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0))
        + chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def main() -> None:
    n = 300
    xs = logistic(n + 2)
    pts = [(xs[i], xs[i + 1]) for i in range(n)]  # 2-D delay embedding
    eps = 0.06
    rows = []
    for i in range(n - 1, -1, -1):
        xi, yi = pts[i]
        row = bytearray()
        for j in range(n):
            xj, yj = pts[j]
            close = (xi - xj) ** 2 + (yi - yj) ** 2 <= eps * eps
            row.append(25 if close else 250)
        rows.append(bytes(row))
    out = Path(__file__).with_name("recurrence.png")
    out.write_bytes(png(n, n, rows))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
