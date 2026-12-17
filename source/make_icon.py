"""Draws icon.ico: a page with a folded corner and a download arrow."""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024
img = Image.new("RGBA", (S, S))
d = ImageDraw.Draw(img)
d.rounded_rectangle((32, 32, S - 32, S - 32), 210, fill="#0A6B4B")
d.polygon([(290, 190), (600, 190), (750, 340), (750, 834), (290, 834)], fill="#FFFFFF")
d.polygon([(600, 190), (600, 340), (750, 340)], fill="#86CBAE")
d.rectangle((483, 400, 557, 610), fill="#0A6B4B")
d.polygon([(390, 580), (650, 580), (520, 730)], fill="#0A6B4B")
img.save(Path(__file__).with_name("icon.ico"), sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
