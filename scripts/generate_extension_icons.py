#!/usr/bin/env python3
"""Write the JobPilot Quick-Finish PNG icons used by the Chrome extension."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "extension" / "icons"
SIZES = (16, 32, 48, 128)
CORAL = (229, 57, 53, 255)
INDIGO = (35, 56, 160, 255)
WHITE = (255, 255, 255, 255)
WING = (255, 236, 236, 255)


def draw_small(size: int) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=max(3, size // 5), fill=CORAL)
    if size == 16:
        plane = [(3, 12), (13, 8), (6, 8), (5, 13)]
        wing = [(6, 8), (13, 8), (8, 10)]
    else:
        plane = [(6, 24), (26, 15), (12, 16), (10, 26)]
        wing = [(12, 16), (26, 15), (16, 20)]
    draw.polygon(plane, fill=WHITE)
    draw.polygon(wing, fill=WING)
    return image


def draw_large(size: int) -> Image.Image:
    scale = 8
    canvas = size * scale
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    pad = canvas // 32
    draw.rounded_rectangle((pad, pad, canvas - pad - 1, canvas - pad - 1), radius=canvas // 5, fill=CORAL)
    left, right, mid_y, bottom = canvas * 0.20, canvas * 0.82, canvas * 0.50, canvas * 0.74
    plane = [
        (left, bottom),
        (right, mid_y),
        (left + canvas * 0.18, mid_y + canvas * 0.02),
        (left + canvas * 0.10, canvas * 0.62),
    ]
    draw.polygon(plane, fill=WHITE)
    wing = [
        (left + canvas * 0.18, mid_y + canvas * 0.02),
        (right, mid_y),
        (left + canvas * 0.34, mid_y + canvas * 0.16),
    ]
    draw.polygon(wing, fill=WING)
    radius = canvas * 0.07
    cx, cy = canvas * 0.72, canvas * 0.26
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=INDIGO)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def draw_icon(size: int) -> Image.Image:
    if size <= 32:
        return draw_small(size)
    return draw_large(size)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for size in SIZES:
        path = OUT / f"icon{size}.png"
        draw_icon(size).save(path, format="PNG")
        print(path.relative_to(ROOT))


if __name__ == "__main__":
    main()
