"""Image helpers: read pixel size/DPI from headers, rasterise PDF/EPS locally.

No imaging library is needed: PNG, JPEG, GIF and BMP headers are parsed
directly.  Vector figures (PDF/EPS) are rasterised only with tools already on
the user's machine (poppler's ``pdftoppm`` or Ghostscript) - nothing is ever
uploaded anywhere.
"""

from __future__ import annotations

import shutil
import struct

# Bandit B404 reviewed: only fixed local tools, argv lists, never a shell
import subprocess  # nosec B404
import tempfile
from pathlib import Path

RASTER_EXT = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".bmp": "bmp"}
VECTOR_EXT = {".pdf", ".eps", ".ps"}
CONTENT_TYPES = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
}


def sniff(data: bytes) -> str | None:
    """Return the image format of *data* from its magic bytes."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:2] == b"BM":
        return "bmp"
    return None


def image_size(data: bytes) -> tuple[int, int, float, float]:
    """Return ``(width_px, height_px, dpi_x, dpi_y)``; DPI defaults to 96."""
    fmt = sniff(data)
    w = h = 0
    dx = dy = 96.0
    if fmt == "png" and len(data) >= 24:
        w, h = struct.unpack(">II", data[16:24])
        pos = data.find(b"pHYs")
        if 0 < pos < 4096 and len(data) >= pos + 13:
            px, py, unit = struct.unpack(">IIB", data[pos + 4 : pos + 13])
            if unit == 1 and px and py:
                dx, dy = px * 0.0254, py * 0.0254
    elif fmt == "jpeg":
        w, h, dx, dy = _jpeg_size(data)
    elif fmt == "gif" and len(data) >= 10:
        w, h = struct.unpack("<HH", data[6:10])
    elif fmt == "bmp" and len(data) >= 26:
        w, h = struct.unpack("<ii", data[18:26])
        h = abs(h)
        if len(data) >= 46:
            ppmx, ppmy = struct.unpack("<ii", data[38:46])
            if ppmx > 0 and ppmy > 0:
                dx, dy = ppmx * 0.0254, ppmy * 0.0254
    if dx < 10 or dy < 10:  # nonsense metadata
        dx = dy = 96.0
    return w, h, dx, dy


def _jpeg_size(data: bytes) -> tuple[int, int, float, float]:
    i = 2
    n = len(data)
    dx = dy = 96.0
    while i + 9 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if marker == 0xE0 and data[i + 4 : i + 9] == b"JFIF\x00" and i + 18 <= n:
            unit = data[i + 11]
            xd, yd = struct.unpack(">HH", data[i + 12 : i + 16])
            if unit == 1 and xd and yd:
                dx, dy = float(xd), float(yd)
            elif unit == 2 and xd and yd:
                dx, dy = xd * 2.54, yd * 2.54
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack(">HH", data[i + 5 : i + 9])
            return w, h, dx, dy
        i += 2 + seg_len
    return 0, 0, dx, dy


def _ghostscript() -> str | None:
    for name in ("gswin64c", "gswin32c", "gs"):
        path = shutil.which(name)
        if path:
            return path
    return None


def rasterize(path: Path, dpi: int = 300, timeout: float = 60.0) -> bytes | None:
    """Rasterise the first page of a PDF/EPS figure to PNG using local tools only."""
    suffix = path.suffix.lower()
    with tempfile.TemporaryDirectory(prefix="loyaltex-") as tmp:
        out = Path(tmp) / "figure"
        pdftoppm = shutil.which("pdftoppm")
        if suffix == ".pdf" and pdftoppm:
            cmd = [
                pdftoppm,
                "-png",
                "-r",
                str(dpi),
                "-singlefile",
                "-f",
                "1",
                "-l",
                "1",
                str(path),
                str(out),
            ]
            if _run(cmd, timeout) and (png := out.with_suffix(".png")).is_file():
                return png.read_bytes()
        gs = _ghostscript()
        if gs:
            target = out.with_suffix(".png")
            cmd = [
                gs,
                "-dSAFER",
                "-dBATCH",
                "-dNOPAUSE",
                "-dQUIET",
                "-sDEVICE=png16m",
                f"-r{dpi}",
                "-dFirstPage=1",
                "-dLastPage=1",
                "-dTextAlphaBits=4",
                "-dGraphicsAlphaBits=4",
                f"-sOutputFile={target}",
            ]
            if suffix in (".eps", ".ps"):
                cmd.append("-dEPSCrop")
            cmd.append(str(path))
            if _run(cmd, timeout) and target.is_file():
                return target.read_bytes()
    return None


def _run(cmd: list[str], timeout: float) -> bool:
    try:
        # Bandit B603 reviewed: argv list, no shell, local binaries
        proc = subprocess.run(  # noqa: S603  # nosec B603
            cmd, capture_output=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0
