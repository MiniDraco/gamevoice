# -*- coding: utf-8 -*-
import gamevoice as g

print("=== dialogue body (full repair) ===")
body = [
    "Thereisstillworktobedone Return to me onceyou have done",
    "THEBALANCEOFNATURE",
    "Shanookbrerr Return to me",
    "asyou wish ofthe night.",
    "you're going, don't stop, well-armed",
    "Hello there, the road ahead is long.",
    "the beauty of Shadowglen will never fade",
]
for s in body:
    print(repr(s), "->", repr(g._resplit(s)))

print("\n=== speaker-name field (names_safe, camelCase only) ===")
for s in ["ConservatorIlthalaine", "Shanook", "Cairne Bloodhoof"]:
    print(repr(s), "->", repr(g._resplit(s, names_safe=True)))
