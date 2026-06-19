"""Render a fake WoWVoice data-plate to a PNG, mirroring the addon's on-screen format.
Lets us test the bridge's OCR->parse->resolve->synth loop without WoW installed.
"""
import argparse
from PIL import Image, ImageDraw, ImageFont


def render(seq, sex, race, ctype, name, text, out):
    lines = [f"WVOICE {seq}", f"SEX {sex}", f"RACE {race}",
             f"CTYPE {ctype}", f"NAME {name}", "TEXT", text]
    W, H = 1400, 360
    img = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(img)
    font = None
    for fp in (r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\arial.ttf",
               r"C:\Windows\Fonts\consola.ttf"):
        try:
            font = ImageFont.truetype(fp, 34)
            break
        except Exception:
            pass
    if font is None:
        font = ImageFont.load_default()
    y = 8
    for ln in lines:
        d.text((10, y), ln, fill=(255, 255, 255), font=font)
        y += 46
    img.save(out)
    print(f"wrote plate -> {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seq", type=int, default=1)
    ap.add_argument("--sex", default="female")
    ap.add_argument("--race", default="Undead")
    ap.add_argument("--ctype", default="Undead")
    ap.add_argument("--name", default="Sylvanas Windrunner")
    ap.add_argument("--text", default="You no longer command me. I am free.")
    ap.add_argument("--out", default="mock_plate.png")
    a = ap.parse_args()
    render(a.seq, a.sex, a.race, a.ctype, a.name, a.text, a.out)
