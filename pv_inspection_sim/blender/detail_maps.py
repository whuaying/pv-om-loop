"""Prepare tileable close-range colour maps for Blender and the offline viewer."""
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageOps

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "airground" / "detail"


def build():
    OUT.mkdir(exist_ok=True)
    # Use the luminance of two CC0 scans, retaining the station's regional tint.
    for name, size in [("aerial_sand", 1024), ("gravelly_sand", 1024)]:
        with Image.open(HERE / (name + "_diff_2k.jpg")) as src:
            gray = ImageOps.grayscale(src).resize((size, size), Image.Resampling.LANCZOS)
            gray = ImageOps.autocontrast(gray, cutoff=1)
            gray.save(OUT / (name + ".jpg"), quality=90)

    # One repeating 5 x 4.8 metre atlas. Match the original 4 x 2 module UV layout.
    img = Image.new("RGB", (2048, 2048), "#10151a")
    draw = ImageDraw.Draw(img)
    rng = np.random.default_rng(702)
    for x in range(0, 2048, 512):
        for y in range(0, 2048, 1024):
            draw.rectangle((x+3, y+3, x+508, y+1020), "#9ca5ac")
            draw.rectangle((x+9, y+9, x+502, y+1014), "#364451")
            base = rng.integers(-3, 4)
            for i in range(6):
                for j in range(24):
                    left = x + 10 + i*82
                    top = y + 14 + j*41 + (12 if j >= 12 else 0)
                    d = int(base + rng.integers(-2, 3))
                    draw.rounded_rectangle((left, top, left+80, top+39), 3,
                                           (14+d, 31+d, 51+d))
                    for k in range(5):
                        u = left+8+16*k
                        draw.line((u, top, u, top+39), "#303f50")
    img.save(OUT / "mono.png", optimize=True)


if __name__ == "__main__":
    build()
