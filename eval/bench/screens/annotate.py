"""Red boxes + numbered badges on app screenshots. Coordinates are full-res px."""
from PIL import Image, ImageDraw, ImageFont

RED = (229, 57, 53)
FONT = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 64)

JOBS = {
    "home": [((40, 165, 540, 375), 1), ((50, 405, 1294, 990), 2)],
    "home2b": [((50, 1825, 1294, 2670), 3)],
    "cal3": [((50, 312, 1294, 1320), 1), ((54, 1515, 1290, 1825), 2), ((54, 1838, 1290, 2085), 2),
             ((54, 2098, 1290, 2350), 2)],
    "ex1": [((80, 980, 270, 1170), 1), ((80, 1238, 270, 1428), None), ((80, 1496, 270, 1686), None),
            ((80, 1754, 270, 1944), None), ((80, 2012, 270, 2202), None), ((80, 2270, 270, 2460), None)],
    "meal3": [((120, 2600, 215, 2710), (1, "l")), ((50, 745, 1294, 1365), 2), ((725, 2175, 1015, 2265), 3)],
}


def badge(d, x, y, n):
    r = 46
    d.ellipse((x - r, y - r, x + r, y + r), fill=RED)
    d.text((x, y - 4), str(n), font=FONT, fill="white", anchor="mm")


for name, boxes in JOBS.items():
    im = Image.open(f"{name}.png").convert("RGB")
    d = ImageDraw.Draw(im)
    for (x1, y1, x2, y2), n in boxes:
        d.rounded_rectangle((x1, y1, x2, y2), radius=24, outline=RED, width=12)
    for (x1, y1, x2, y2), n in boxes:
        if n is None:
            continue
        n, side = n if isinstance(n, tuple) else (n, "r")
        bx = x1 if side == "l" else min(x2, im.width - 52)
        badge(d, max(bx, 52), max(y1, 52), n)
    im.save(f"ann_{name}.png")
    im.resize((im.width // 3, im.height // 3)).save(f"vann_{name}.png")
print("ok")
