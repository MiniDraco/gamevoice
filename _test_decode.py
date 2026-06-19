"""Offline sanity check for the universal decode engine (no game, no TTS model)."""
import numpy as np
from PIL import Image, ImageDraw, ImageFont

import gamevoice as gv


def _font(sz):
    for fp in (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf"):
        try:
            return ImageFont.truetype(fp, sz)
        except Exception:
            pass
    return ImageFont.load_default()


def box(text, w=700, h=180, partial=None):
    img = Image.new("RGB", (w, h), (15, 12, 20))
    d = ImageDraw.Draw(img)
    d.text((20, 20), text if partial is None else text[:partial],
           fill=(235, 230, 220), font=_font(28))
    return np.asarray(img)


full = box("The beauty of Shadowglen never ceases to delight my senses.")
half = box("The beauty of Shadowglen never ceases to delight my senses.", partial=22)
hud = box("120/120   58/58   Level 7")

# 1) difference-hash: identical frames match; animating frames differ.
print("dhash identical hamming:", gv._hamming(gv._dhash(full), gv._dhash(full)), "(expect 0)")
print("dhash full-vs-half hamming:", gv._hamming(gv._dhash(full), gv._dhash(half)),
      "(expect > 3 -> still animating)")

# 2) junk filter: real dialogue passes, HUD digits rejected.
t_full = gv._read_text(full, set())
t_hud = gv._read_text(hud, set())
print("OCR full :", repr(t_full))
print("OCR hud  :", repr(t_hud))
print("looks_like_dialogue(full):", gv._looks_like_dialogue(t_full), "(expect True)")
print("looks_like_dialogue(hud) :", gv._looks_like_dialogue(t_hud), "(expect False)")

# 3) settle state machine: simulate animating -> still -> fires once -> dedup.
frames = [half, half, full, full, full, full]   # types, then settles
last_hash, still, last_spoken, fired = None, 0, "", []
for i, f in enumerate(frames):
    h = gv._dhash(f)
    if last_hash is None or gv._hamming(h, last_hash) > 3:
        last_hash, still = h, 0
        continue
    still += 1
    if still != 2:
        continue
    txt = gv._read_text(f, set())
    if not gv._looks_like_dialogue(txt):
        continue
    if gv.bridge._norm(txt) == last_spoken:
        continue
    last_spoken = gv.bridge._norm(txt)
    fired.append((i, txt[:40]))
print("settle fired on frames:", fired, "(expect exactly one, the settled full line)")
