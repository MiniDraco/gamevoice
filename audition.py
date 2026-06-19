"""Audition the voice vat without WoW.

Examples:
  py -3.11 audition.py "Well met, traveler." --name "Cairne Bloodhoof" --sex male --race Tauren --ctype Humanoid
  py -3.11 audition.py "A test line." --bucket young_female
  py -3.11 audition.py "A test line." --id v0042 --save out.wav
"""
import argparse
import json
from pathlib import Path

import soundfile as sf

import resolver
import voice_engine

ROOT = Path(__file__).parent
BANK = json.loads((ROOT / "voicebank.json").read_text())
BY_ID = {v["id"]: v for v in BANK["voices"]}
BY_BUCKET = {}
for v in BANK["voices"]:
    BY_BUCKET.setdefault(v["bucket"], []).append(v)


def pick(args):
    if args.id:
        return BY_ID[args.id]
    if args.bucket:
        return BY_BUCKET[args.bucket][0]
    if args.name:
        return resolver.assign(args.name, args.sex, args.race, args.ctype)
    return BY_BUCKET["adult_male"][0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("text", nargs="?", default="Well met. The roads have been dangerous of late.")
    ap.add_argument("--id")
    ap.add_argument("--bucket", choices=list(BY_BUCKET))
    ap.add_argument("--name")
    ap.add_argument("--sex", default="unknown")
    ap.add_argument("--race", default="unknown")
    ap.add_argument("--ctype", default="unknown")
    ap.add_argument("--save")
    ap.add_argument("--no-play", action="store_true")
    args = ap.parse_args()

    entry = pick(args)
    print(f"voice {entry['id']} | bucket {entry['bucket']} | base {entry['base_voice']}"
          f"{'+' + entry['blend_partner'] if entry['blend_partner'] else ''}"
          f" | pitch {entry['pitch']:+.0f} formant {entry['formant']} speed {entry['speed']}")
    print(f"text: {args.text!r}")

    audio = voice_engine.render(entry, args.text)
    if args.save:
        sf.write(args.save, audio, voice_engine.SR)
        print(f"saved -> {args.save}")
    if not args.no_play:
        import sounddevice as sd
        sd.play(audio, voice_engine.SR)
        sd.wait()


if __name__ == "__main__":
    main()
