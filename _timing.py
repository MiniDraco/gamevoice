"""Measure where latency actually goes: OCR vs Kokoro synth vs formant vs pitch.
Run: .venv\\Scripts\\python.exe _timing.py
"""
import time
import numpy as np

import bridge
import resolver
import voice_engine


def t(label, fn, n=1):
    fn()  # warm
    best = 1e9
    for _ in range(n):
        s = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - s)
    print(f"{label:38s} {best*1000:8.1f} ms")
    return best


SHORT = "Welcome, traveler. The road ahead is long."
LONG = ("The beauty of Shadowglen will never fade so long as we tend it. "
        "Go now, and prove yourself worthy of the night. Return when the deed is done.")

# --- OCR ---
img = np.full((120, 360, 3), 20, np.uint8)
from PIL import Image, ImageDraw
d = ImageDraw.Draw(Image.fromarray(img))  # noqa
pil = Image.fromarray(img)
ImageDraw.Draw(pil).text((10, 40), "Welcome traveler the road is long", fill=(230, 230, 230))
img = np.asarray(pil)

print("=== OCR ===")
t("ocr_lines  (raw 360px)", lambda: bridge.ocr_lines(img), n=3)
up = np.asarray(Image.fromarray(img).resize((360*3, 120*3), Image.LANCZOS))
t("ocr_lines  (3x upscaled ~1080px)", lambda: bridge.ocr_lines(up), n=3)
up2 = np.asarray(Image.fromarray(img).resize((360*2, 120*2), Image.LANCZOS))
t("ocr_lines  (2x upscaled ~720px)", lambda: bridge.ocr_lines(up2), n=3)

# --- Synth pipeline, broken down ---
print("\n=== Kokoro synth (a real voice) ===")
voice = resolver.assign("Conservator Ilthalaine", "male", "Night Elf", "Humanoid")
print(f"voice: {voice['base_voice']} pitch={voice['pitch']:+.1f} formant={voice['formant']:.2f}")

lang = "a" if voice.get("accent", "us") == "us" else "b"
pipe = voice_engine._pipeline(lang)
vt = voice_engine._voice_tensor(pipe, voice["base_voice"])

def synth_only(text):
    chunks = [a for _, _, a in pipe(text, voice=vt, speed=voice.get("speed", 1.0))]
    import torch
    return torch.cat(chunks).detach().cpu().numpy().astype(np.float32)

a_short = None
def _s():
    global a_short
    a_short = synth_only(SHORT)
t("kokoro synth only  (short line)", _s, n=2)
print(f"   -> {len(a_short)/24000:.2f}s of audio")

a_long = None
def _l():
    global a_long
    a_long = synth_only(LONG)
t("kokoro synth only  (long line)", _l, n=2)
print(f"   -> {len(a_long)/24000:.2f}s of audio")

# --- post-processing costs on the long line ---
print("\n=== post-processing (CPU) ===")
t("formant_shift (parselmouth)", lambda: voice_engine._formant_shift(a_long, voice["formant"]), n=2)

import librosa
t("pitch_shift (librosa) +2 st", lambda: librosa.effects.pitch_shift(a_long, sr=24000, n_steps=2.0), n=2)

print("\n=== full render() end-to-end ===")
t("render() short", lambda: voice_engine.render(voice, SHORT), n=2)
t("render() long", lambda: voice_engine.render(voice, LONG), n=2)
