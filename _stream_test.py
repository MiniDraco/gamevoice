"""Verify render_stream yields per-sentence chunks and how fast the FIRST one arrives."""
import time
import numpy as np
import resolver
import voice_engine

LONG = ("The beauty of Shadowglen will never fade so long as we tend it. "
        "Go now, and prove yourself worthy of the night. Return when the deed is done.")

voice = resolver.assign("Conservator Ilthalaine", "male", "Night Elf", "Humanoid")
# warm
list(voice_engine.render_stream(voice, "warm up"))

print("streaming a 3-sentence line:")
t0 = time.perf_counter()
n, total = 0, 0
for chunk in voice_engine.render_stream(voice, LONG):
    dt = time.perf_counter() - t0
    n += 1
    total += len(chunk)
    print(f"  sentence {n}: ready at {dt*1000:7.1f} ms  ({len(chunk)/24000:.2f}s audio)")
print(f"first sentence playable after the synth above; whole render() for comparison:")
t0 = time.perf_counter()
a = voice_engine.render(voice, LONG)
print(f"  render() whole line: {(time.perf_counter()-t0)*1000:.1f} ms before ANY audio ({len(a)/24000:.2f}s)")
