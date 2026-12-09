"""Render the SVGs in assets/ to PNG (GitHub's social preview must be PNG/JPG, 1280x640)."""
from pathlib import Path

import cairosvg

A = Path(__file__).resolve().parent.parent / "assets"
cairosvg.svg2png(url=str(A / "social-preview.svg"), write_to=str(A / "social-preview.png"), output_width=1280, output_height=640)
cairosvg.svg2png(url=str(A / "banner.svg"), write_to=str(A / "banner.png"), output_width=1280, output_height=320)
cairosvg.svg2png(url=str(A / "logo.svg"), write_to=str(A / "logo.png"), output_width=512, output_height=512)
print("rendered:", ", ".join(p.name for p in sorted(A.glob("*.png"))))
