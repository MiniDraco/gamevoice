"""How slow is Kokoro on CPU? If tolerable, TTS can stay OFF the GPU entirely so the game
keeps all its VRAM. Run with the env var to force CPU."""
import time, re
import numpy as np
import torch
from kokoro import KPipeline

pipe = KPipeline(lang_code="a", device="cpu")
vt = pipe.load_voice("am_puck")

def synth(text):
    chunks = [a for _, _, a in pipe(text, voice=vt, split_pattern=r"(?<=[.!?])\s+")]
    return torch.cat(chunks).detach().cpu().numpy().astype(np.float32)

SHORT = "Welcome, traveler. The road ahead is long."
LONG = ("The beauty of Shadowglen will never fade so long as we tend it. "
        "Go now, and prove yourself worthy of the night. Return when the deed is done.")
synth("warm up")  # warm
for label, txt in [("short", SHORT), ("long", LONG)]:
    t0 = time.perf_counter()
    a = synth(txt)
    print(f"CPU synth {label:5s}: {(time.perf_counter()-t0)*1000:7.1f} ms  -> {len(a)/24000:.2f}s audio")

# first-sentence latency on CPU (the streaming case)
t0 = time.perf_counter()
first = next(iter([a for _, _, a in pipe(LONG, voice=vt, split_pattern=r"(?<=[.!?])\s+")]))
print(f"CPU first sentence ready: {(time.perf_counter()-t0)*1000:7.1f} ms")
