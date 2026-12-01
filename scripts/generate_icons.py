"""Generate the OpenGate app icons (PNG) — pure python via pypng, no imaging deps.

Design: brand-blue square with a white barrier-arm gate (two posts, raised arm).
Platforms apply their own corner rounding/masking, so the canvas stays square.

Run: .venv/bin/python scripts/generate_icons.py
"""

import png

BLUE = (30, 136, 229)   # matches --blue in app.css
WHITE = (255, 255, 255)


def render(size: int) -> list[list[tuple[int, int, int, int]]]:
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            row.append((*BLUE, 255))
        rows.append(row)

    def fill_rect(x0, y0, x1, y1, color=WHITE):
        for yy in range(max(0, int(y0)), min(size, int(y1))):
            for xx in range(max(0, int(x0)), min(size, int(x1))):
                rows[yy][xx] = (*color, 255)

    px = size / 100.0  # percent-to-pixel

    # two gate posts
    fill_rect(24 * px, 52 * px, 31 * px, 86 * px)
    fill_rect(69 * px, 52 * px, 76 * px, 86 * px)
    # barrier arm, rising left-to-right (linear shear for the tilt)
    thick = 7 * px
    for xx in range(int(20 * px), int(81 * px)):
        y_center = (58 - (xx / px - 20) * 0.42) * px
        fill_rect(xx, y_center - thick / 2, xx + 1, y_center + thick / 2)
    # pivot hub on the left post
    fill_rect(21 * px, 52 * px, 34 * px, 62 * px)
    return rows


def write(size: int, path: str) -> None:
    rows = render(size)
    # pypng wants flat rows of channel values
    flat = [[channel for pixel in row for channel in pixel] for row in rows]
    png.Writer(size, size, greyscale=False, alpha=True).write(open(path, "wb"), flat)
    print(f"wrote {path} ({size}x{size})")


if __name__ == "__main__":
    write(192, "opengate/static/icons/icon-192.png")
    write(512, "opengate/static/icons/icon-512.png")
    write(180, "opengate/static/icons/apple-touch-icon.png")
