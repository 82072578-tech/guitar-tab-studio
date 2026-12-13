"""Generate Android launcher icons for GuitarTab Studio."""
from pathlib import Path

from PIL import Image

SOURCE = Path(r"C:\Users\82072\AppData\Local\Programs\GuitarTabStudio\guitar.ico")
RES = Path(__file__).resolve().parent.parent / "res"

src = Image.open(SOURCE)
sizes = sorted(src.info.get("sizes", []), reverse=True)
largest = None
for size in sizes or [src.size]:
    src.size = size
    frame = src.copy().convert("RGBA")
    if largest is None or frame.width > largest.width:
        largest = frame
if largest is None:
    largest = src.convert("RGBA")
print("source:", largest.size)

for density, px in {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}.items():
    out_dir = RES / f"mipmap-{density}"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "ic_launcher.png"
    largest.resize((px, px), Image.LANCZOS).save(out, "PNG", optimize=True)
    print(f"{out.relative_to(RES)} {px}x{px} {out.stat().st_size}B")
