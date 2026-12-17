"""Draws icon.ico: a page with a folded corner and a download arrow."""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024
img = Image.new("RGBA", (S, S))
d = ImageDraw.Draw(img)
d.rounded_rectangle((32, 32, S - 32, S - 32), 245, fill="#2864ED")
d.polygon([(290, 190), (600, 190), (750, 340), (750, 834), (290, 834)], fill="#FFFFFF")
d.polygon([(600, 190), (600, 340), (750, 340)], fill="#A5CEFF")
d.line([(520, 405), (520, 690)], fill="#2864ED", width=74)
d.line([(400, 570), (520, 690), (640, 570)], fill="#2864ED", width=74, joint="curve")
for x, y in [(520, 405), (400, 570), (640, 570), (520, 690)]:
    d.ellipse((x - 37, y - 37, x + 37, y + 37), fill="#2864ED")
img.save(Path(__file__).with_name("icon.ico"), sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
