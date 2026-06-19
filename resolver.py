"""Resolve a WoW NPC -> a concrete voice from the vat, deterministically.

Pipeline: (sex, race) pick a gender x age bucket -> sha1(name) picks a stable base
voice in it -> creatureType/race apply a REGISTER OVERLAY (deep/undead/demon/fae) on
top, which adjusts pitch/formant WITHOUT changing gender. Same NPC always resolves the
same; assignments persist to npc_voices.json so they survive sessions and can be shared.
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).parent
BANK = json.loads((ROOT / "voicebank.json").read_text())
BY_BUCKET = {}
for v in BANK["voices"]:
    BY_BUCKET.setdefault(v["bucket"], []).append(v)
for vs in BY_BUCKET.values():
    vs.sort(key=lambda v: v["id"])

# register overlay = (pitch_delta_semitones, formant_multiplier). Keeps gender.
REGISTER = {
    "natural": (0.0, 1.00),
    "deep":    (-1.0, 0.95),   # giants, dragonkin, big races
    "undead":  (-1.0, 0.92),   # hollow / deathly
    "demon":   (-2.0, 0.88),
    "fae":     (1.5, 1.10),    # elementals, spirits
}
CTYPE_REGISTER = {
    "Undead": "undead", "Demon": "demon", "Dragonkin": "deep", "Giant": "deep",
    "Mechanical": "deep", "Elemental": "fae", "Aberration": "fae",
}
SMALL_RACES = {"Gnome", "Goblin", "Vulpera", "Mechagnome"}
BIG_RACES = {"Tauren", "Orc", "Draenei", "Highmountain Tauren", "Zandalari Troll", "Kul Tiran"}


def _hash(*parts):
    return int(hashlib.sha1(("|".join(map(str, parts))).encode()).hexdigest(), 16)


def resolve_descriptor(name, sex, race, ctype):
    gender = sex if sex in ("male", "female") else ("male", "female")[_hash("g", name) % 2]
    age = "young" if race in SMALL_RACES else "adult"
    register = CTYPE_REGISTER.get(ctype) or ("deep" if race in BIG_RACES else "natural")
    return gender, age, register


def assign(name, sex="unknown", race="unknown", ctype="unknown", store=None):
    """Return a render-ready voice dict (base params + register overlay applied)."""
    store = store or (ROOT / "npc_voices.json")
    db = json.loads(store.read_text()) if store.exists() else {}

    gender, age, register = resolve_descriptor(name, sex, race, ctype)
    bucket = f"{age}_{gender}"
    pool = BY_BUCKET.get(bucket) or BY_BUCKET["adult_male"]
    base = pool[_hash("voice", name) % len(pool)]

    dp, mf = REGISTER[register]
    voice = dict(base)
    voice["pitch"] = max(-6.0, min(6.0, base["pitch"] + dp))
    voice["formant"] = max(0.80, min(1.25, base["formant"] * mf))
    voice["register"] = register

    db[name] = {"voice_id": base["id"], "bucket": bucket, "register": register,
                "sex": sex, "race": race, "ctype": ctype,
                "pitch": voice["pitch"], "formant": voice["formant"]}
    store.write_text(json.dumps(db, indent=2))
    return voice


if __name__ == "__main__":
    samples = [
        ("Cairne Bloodhoof", "male", "Tauren", "Humanoid"),
        ("Sylvanas Windrunner", "female", "Undead", "Undead"),
        ("Gelbin Mekkatorque", "male", "Gnome", "Humanoid"),
        ("Jaina Proudmoore", "female", "Human", "Humanoid"),
        ("Ragnaros", "male", "unknown", "Elemental"),
        ("Some Murloc", "unknown", "unknown", "Beast"),
    ]
    for name, sex, race, ctype in samples:
        v = assign(name, sex, race, ctype)
        print(f"{name:22s} {sex:7s} {race:9s} {ctype:9s} -> {v['bucket']:13s} "
              f"reg={v['register']:7s} {v['id']} {v['base_voice']} "
              f"p{v['pitch']:+.1f} f{v['formant']:.2f}")
