"""Draws desktop/tradotx.ico: dark rounded tile with a rising green line."""
from pathlib import Path

from PIL import Image, ImageDraw

S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=56, fill=(26, 26, 25, 255), outline=(52, 52, 49, 255), width=4)
pts = [(44, 178), (84, 150), (112, 164), (150, 112), (178, 124), (212, 74)]
d.line(pts, fill=(12, 163, 12, 255), width=16, joint="curve")
for x, y in (pts[0], pts[-1]):
    d.ellipse((x - 9, y - 9, x + 9, y + 9), fill=(12, 163, 12, 255))
d.line((44, 204, 212, 204), fill=(74, 74, 70, 255), width=4)
out = Path(__file__).with_name("tradotx.ico")
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(out)
