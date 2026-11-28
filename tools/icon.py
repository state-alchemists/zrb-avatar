"""Draw the two icons the manifest points at: `python3 tools/icon.py`.

Run by hand, and only when the mark changes -- nothing at run time reads this file, and nothing in
the package imports it. Pillow is the one build dependency that shows up for it.

The mark is her silhouette in the page's own glow (`--glow: #3cf`) on the page's own background
(`#0a0a10`), kept inside the middle eighty percent: that is the circle a launcher is free to crop
when it draws a maskable icon as a squircle, so a head drawn to the edge would lose its crown.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

GLOW = (51, 204, 255)
BACKGROUND = (10, 10, 16)
CANVAS = 512  # drawn big and scaled down: a 192 shrunken from 512 keeps its edges

# The output files, beside the page that names them.
OUT = Path(__file__).resolve().parent.parent / "zrb_avatar"


def silhouette(draw: "ImageDraw.ImageDraw", colour, inset: float = 0.0) -> None:
    """Her, head and shoulders, centred: *inset* shrinks it towards the middle.

    The whole bust is inside the middle eighty percent, because a launcher is free to crop a
    maskable icon to a circle or a squircle: a shoulder drawn to the edge loses the shoulder.
    """
    grow = 1 + inset
    head = (CANVAS / 2, 196 - 6 * inset)
    radius = 64 / grow
    draw.ellipse(
        [head[0] - radius, head[1] - radius, head[0] + radius, head[1] + radius],
        fill=colour,
    )
    # The neck, so the head is part of the bust rather than a circle resting above it.
    neck = 26 / grow
    draw.rounded_rectangle(
        [CANVAS / 2 - neck, head[1] + radius - 8, CANVAS / 2 + neck, 302],
        radius=neck / 2,
        fill=colour,
    )
    # Shoulders: a wide band with rounded corners, which is the shape a bust is seen as from the
    # front -- wider than it is tall, and ending well inside the icon.
    half, top, bottom = 106 / grow, 292, 396
    draw.rounded_rectangle(
        [CANVAS / 2 - half, top, CANVAS / 2 + half, bottom],
        radius=58 / grow,
        fill=colour,
    )


def icon() -> "Image.Image":
    tile = Image.new("RGB", (CANVAS, CANVAS), BACKGROUND)
    # The glow first, blurred: the same light the page puts round her outline.
    halo = Image.new("RGB", (CANVAS, CANVAS), BACKGROUND)
    silhouette(ImageDraw.Draw(halo), GLOW, inset=-0.06)
    tile = Image.blend(tile, halo.filter(ImageFilter.GaussianBlur(28)), 0.55)
    silhouette(ImageDraw.Draw(tile), GLOW)
    return tile


def main() -> None:
    drawn = icon()
    for size in (192, 512):
        drawn.resize((size, size), Image.LANCZOS).save(OUT / f"icon-{size}.png")
        print(f"wrote {OUT / f'icon-{size}.png'}")


if __name__ == "__main__":
    main()
