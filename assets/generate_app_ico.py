"""Generate assets/app.ico: modern blue-indigo rounded-square hard-disk icon."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

HERE = Path(__file__).resolve().parent
OUT_ICO = HERE / "app.ico"
PREVIEW = HERE.parent / "build" / "_icon_preview_256.png"

S = 1024
INDIGO = (76, 61, 235)  # #4C3DEB
BLUE = (37, 99, 235)  # #2563EB
ICO_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def diagonal_gradient(size: int) -> Image.Image:
    small = 256
    img = Image.new("RGBA", (small, small))
    px = img.load()
    for y in range(small):
        for x in range(small):
            t = (x + y) / (2 * (small - 1))
            px[x, y] = (
                round(INDIGO[0] + (BLUE[0] - INDIGO[0]) * t),
                round(INDIGO[1] + (BLUE[1] - INDIGO[1]) * t),
                round(INDIGO[2] + (BLUE[2] - INDIGO[2]) * t),
                255,
            )
    return img.resize((size, size), Image.Resampling.BICUBIC)


def body_gradient(w: int, h: int) -> Image.Image:
    grad = ImageOps.colorize(
        Image.linear_gradient("L").resize((w, h), Image.Resampling.BILINEAR),
        black=(255, 255, 255),
        white=(225, 232, 255),
    )
    return grad.convert("RGBA")


def build_master() -> Image.Image:
    bg = diagonal_gradient(S)

    round_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(round_mask).rounded_rectangle(
        (0, 0, S - 1, S - 1), radius=224, fill=255
    )
    icon = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    icon.paste(bg, (0, 0), round_mask)

    bw, bh, br = 640, 440, 72
    bx0, by0 = (S - bw) // 2, (S - bh) // 2

    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (bx0, by0 + 14, bx0 + bw, by0 + bh + 14), radius=br, fill=(15, 23, 42, 95)
    )
    icon.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(26)))

    body = body_gradient(bw, bh)
    body_mask = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(body_mask).rounded_rectangle(
        (0, 0, bw - 1, bh - 1), radius=br, fill=255
    )
    icon.paste(body, (bx0, by0), body_mask)

    cut = Image.new("L", (S, S), 0)
    draw = ImageDraw.Draw(cut)
    cx, cy = bx0 + 256, S // 2
    r_outer, ring_w, r_spindle = 150, 60, 40
    draw.ellipse(
        (cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer),
        outline=255,
        width=ring_w,
    )
    draw.ellipse(
        (cx - r_spindle, cy - r_spindle, cx + r_spindle, cy + r_spindle), fill=255
    )
    draw.rounded_rectangle((bx0 + 468, 500, bx0 + 532, 524), radius=12, fill=255)

    icon.paste(bg, (0, 0), cut)
    return icon


def main() -> None:
    master = build_master()
    final = master.resize((256, 256), Image.Resampling.LANCZOS)
    final.save(OUT_ICO, format="ICO", sizes=ICO_SIZES)

    PREVIEW.parent.mkdir(parents=True, exist_ok=True)
    final.save(PREVIEW)

    with Image.open(OUT_ICO) as im:
        print(f"wrote {OUT_ICO}")
        print("layers:", sorted(im.info.get("sizes", [])))


if __name__ == "__main__":
    main()
