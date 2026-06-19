"""Generate the ~500-voice preset 'vat' as voicebank.json.

Each entry = a Kokoro base voice + post-processing params (pitch/formant/speed/blend).
Gender is taken from the Kokoro voice-id prefix; age/register come from where the
modulation lands. Voices are sampled deterministically into demographic buckets so the
same seed always yields the same vat (important: profiles share voice IDs).

Pure stdlib -- runs without Kokoro installed. Rendering previews is a separate step.
"""
import hashlib
import itertools
import json
from pathlib import Path

SEED = "gamevoice-vat-v1"  # changing this reshuffles every assignment -- treat as frozen

# Kokoro English base voices. prefix: a=US b=GB, f=female m=male.
BASE_VOICES = {
    "us": {
        "f": ["af_heart", "af_alloy", "af_aoede", "af_bella", "af_jessica",
              "af_kore", "af_nicole", "af_nova", "af_river", "af_sarah", "af_sky"],
        "m": ["am_adam", "am_echo", "am_eric", "am_fenrir", "am_liam",
              "am_michael", "am_onyx", "am_puck", "am_santa"],
    },
    "gb": {
        "f": ["bf_alice", "bf_emma", "bf_isabella", "bf_lily"],
        "m": ["bm_daniel", "bm_fable", "bm_george", "bm_lewis"],
    },
}

PITCH = [-4, -3, -2, -1, 0, 1, 2, 3, 4]        # semitones
FORMANT = [0.85, 0.92, 1.0, 1.08, 1.15]        # Praat formant ratio (>1 = smaller/brighter)
SPEED = [0.92, 1.0, 1.08]

# target sizes -> 500 total. Buckets are gender x age ONLY; register (deep/undead/
# demon/fae) is applied later by the resolver as an overlay, so gender is never lost.
BUCKET_TARGETS = {
    "adult_male": 100, "adult_female": 100,
    "young_male": 70,  "young_female": 70,
    "elder_male": 50,  "elder_female": 50,
    "child_male": 30,  "child_female": 30,
}


def classify(gender, pitch, formant):
    """Map a (gender, pitch, formant) point to a gender x age bucket + tags."""
    gender = {"f": "female", "m": "male"}.get(gender, gender)
    if pitch >= 3 and formant >= 1.08:          # both high -> child (gendered)
        age = "child"
    else:
        young = pitch >= 2 or formant >= 1.08
        old = pitch <= -2 or formant <= 0.92
        age = "young" if (young and not old) else "elder" if (old and not young) else "adult"
    return f"{age}_{gender}", {"gender": gender, "age": age}


def stable_key(*parts):
    h = hashlib.sha1((SEED + "|" + "|".join(map(str, parts))).encode()).hexdigest()
    return int(h, 16)


def build_candidates():
    """All base + blend candidates, grouped by bucket."""
    buckets = {b: [] for b in BUCKET_TARGETS}
    for accent, by_gender in BASE_VOICES.items():
        for gender, voices in by_gender.items():
            # solo voices across the param grid
            for v, p, f, s in itertools.product(voices, PITCH, FORMANT, SPEED):
                bucket, tags = classify(gender, p, f)
                buckets[bucket].append({
                    "base_voice": v, "accent": accent, "blend_partner": None,
                    "blend_ratio": 0.0, "pitch": float(p), "formant": f,
                    "speed": s, "tags": tags,
                })
            # same-gender blends widen timbre space (Kokoro voice-tensor lerp at synth time)
            for a, b in itertools.combinations(voices, 2):
                for p, f, ratio in itertools.product([-2, 0, 2], [0.92, 1.0, 1.08], [0.35, 0.5]):
                    bucket, tags = classify(gender, p, f)
                    buckets[bucket].append({
                        "base_voice": a, "accent": accent, "blend_partner": b,
                        "blend_ratio": ratio, "pitch": float(p), "formant": f,
                        "speed": 1.0, "tags": tags,
                    })
    return buckets


def main():
    candidates = build_candidates()
    out = []
    vid = 1
    for bucket, target in BUCKET_TARGETS.items():
        pool = candidates[bucket]
        # deterministic distinct sample: sort by stable hash of the param tuple
        pool.sort(key=lambda c: stable_key(
            c["base_voice"], c["blend_partner"], c["pitch"], c["formant"], c["speed"], c["blend_ratio"]))
        if len(pool) < target:
            print(f"  ! {bucket}: only {len(pool)} candidates for target {target}")
        for c in pool[:target]:
            out.append({"id": f"v{vid:04d}", "engine": "kokoro", "bucket": bucket, **c})
            vid += 1

    manifest = {"seed": SEED, "engine": "kokoro", "count": len(out),
                "buckets": {b: BUCKET_TARGETS[b] for b in BUCKET_TARGETS}, "voices": out}
    path = Path(__file__).parent / "voicebank.json"
    path.write_text(json.dumps(manifest, indent=2))

    print(f"Wrote {len(out)} voices -> {path}")
    counts = {}
    for v in out:
        counts[v["bucket"]] = counts.get(v["bucket"], 0) + 1
    for b in BUCKET_TARGETS:
        print(f"  {b:14s} {counts.get(b, 0):4d}")


if __name__ == "__main__":
    main()
