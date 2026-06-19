"""Runtime bridge: read the WoWVoice data-plate -> resolve NPC voice -> speak.

Offline test:  py -3.11 bridge.py --image mock_plate.png --save out.wav
Live (needs WoW + mss): py -3.11 bridge.py --live --region 0,840,1200,240

Speaker text/identity come from the addon's plate, so OCR only ever reads our own
clean rendered text -- no game-font / typewriter / UI-element problems.
"""
import argparse
import json
import os
import pathlib
import re

import numpy as np

import resolver
import voice_engine

_ocr = None


# --- per-game profile / runtime state -------------------------------------------------
# Lives in a user-writable dir (NOT the install dir) so it survives reinstalls and works
# under non-admin Program Files installs. Holds the manual region + learned UI to ignore.
def _data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = pathlib.Path(base) / "GameVoice"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _profile_path():
    return _data_dir() / "profile.json"


def load_profile():
    p = _profile_path()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_profile(prof):
    # Atomic write: dump to a temp file then os.replace, so an interrupted/concurrent write
    # can never leave a half-written (or empty) profile.json behind.
    p = _profile_path()
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(prof, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def _norm(s):
    """Normalize an OCR line for stable comparison against the ignore list."""
    return re.sub(r"\s+", " ", s).strip().lower()


def ocr_lines(img):
    """Return OCR text as reading-ordered lines, robust to text alignment.

    Don't assume left-alignment: order by GEOMETRY, not by x. RapidOCR returns a box+text
    per detected span; we group spans whose vertical bands overlap into one line, sort each
    line left-to-right, then stack lines top-to-bottom. This reconstructs correct reading
    order whether the source text is left-, center-, or right-aligned (and avoids
    interleaving spans from adjacent lines), so one parser works across layouts/games.
    """
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    result, _ = _ocr(img)
    if not result:
        return []
    spans = []  # (top, bottom, left, text)
    for box, text, *_ in result:
        t = text.strip()
        if not t:
            continue
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        spans.append((min(ys), max(ys), min(xs), t))
    spans.sort(key=lambda s: s[0])           # top-to-bottom
    lines, cur, cur_bottom = [], [], None
    for top, bottom, left, t in spans:
        center = (top + bottom) / 2
        if cur and center <= cur_bottom:     # vertically overlaps the current line
            cur.append((left, t))
            cur_bottom = max(cur_bottom, bottom)
        else:
            if cur:
                lines.append(cur)
            cur, cur_bottom = [(left, t)], bottom
    if cur:
        lines.append(cur)
    out = []
    for ln in lines:
        ln.sort(key=lambda z: z[0])          # left-to-right within the line
        out.append(" ".join(t for _, t in ln).strip())
    return out


def crop_plate(frame):
    """Isolate the addon's data-plate so OCR only ever sees our own clean text.

    The addon frames the plate in a pure-magenta border (255,0,255) -- a color that never
    appears in the WoW world or UI. We find the largest magenta blob (the frame), take its
    bounding box, and step inside the border to the black text box. This locks onto the
    plate at ANY resolution / UI-scale / position, and is immune to the left-aligned text
    that defeats darkness-based cropping. Returns the crop, or None when no plate is shown.
    """
    from scipy import ndimage
    # magenta == red & blue both high, green low (channel order R/B vs B/R is irrelevant).
    g = frame[:, :, 1]
    rb = np.minimum(frame[:, :, 0], frame[:, :, 2])
    magenta = (rb > 150) & (g < 100)
    if magenta.sum() < 500:                  # no plate on screen (or addon not reloaded)
        return None
    lbl, n = ndimage.label(magenta)
    if n == 0:
        return None
    counts = np.bincount(lbl.ravel())
    counts[0] = 0
    best = int(counts.argmax())              # largest magenta blob == the plate frame
    ys, xs = np.where(lbl == best)
    top, bottom = int(ys.min()), int(ys.max()) + 1
    left, right = int(xs.min()), int(xs.max()) + 1
    if (bottom - top) < 20 or (right - left) < 100:
        return None
    pad = 8                                   # step inside the magenta border to the black
    return frame[top + pad:bottom - pad, left + pad:right - pad]


def parse_plate(lines):
    """Parse the field-per-line plate into a dict, or None if no WVOICE marker."""
    fields, body, in_body = {}, [], False
    seen = False
    # OCR may drop the space after a short label (e.g. "SEXfemale"), so allow \s*.
    for ln in lines:
        if not seen:
            m = re.match(r"WVOICE\s*(\d+)", ln, re.I)
            if m:
                fields["seq"] = int(m.group(1))
                seen = True
            continue
        if in_body:
            if re.match(r"WVEND\b", ln, re.I):
                break  # sentinel: stop before any game-UI text below the plate
            body.append(ln)
            continue
        if re.match(r"TEXT\b", ln, re.I):
            in_body = True
            continue
        m = re.match(r"(SEX|RACE|CTYPE|NAME)\s*(.+)", ln, re.I)
        if m:
            fields[m.group(1).lower()] = m.group(2).strip()
    if not seen:
        return None
    fields["text"] = " ".join(body).strip()
    return fields


def handle(plate, state, player=None, save=None):
    """Resolve + synth a parsed plate if it's a new line (dedup by seq)."""
    if not plate or not plate.get("text"):
        return
    if plate.get("seq") == state.get("last_seq"):
        return
    state["last_seq"] = plate.get("seq")

    voice = resolver.assign(plate.get("name", "Unknown"),
                            plate.get("sex", "unknown"),
                            plate.get("race", "unknown"),
                            plate.get("ctype", "unknown"))
    print(f"[{plate.get('seq')}] {plate.get('name')} -> {voice['bucket']}/{voice['register']} "
          f"({voice['base_voice']} p{voice['pitch']:+.1f} f{voice['formant']:.2f})")
    print(f"    {plate['text'][:90]}")

    audio = voice_engine.render(voice, plate["text"])
    # Keep a short rolling history so the replay hotkey can repeat a missed line instantly
    # (cached audio -> no re-synth). Newest is last.
    hist = state.setdefault("history", [])
    hist.append({"audio": audio, "name": plate.get("name"), "text": plate["text"]})
    del hist[:-10]
    if save:
        import soundfile as sf
        sf.write(save, audio, voice_engine.SR)
        print(f"    saved -> {save}")
    if player:
        player.play(audio)


class Player:
    """Drop-and-skip: a new line interrupts whatever is currently speaking."""
    def play(self, audio):
        import sounddevice as sd
        sd.stop()
        sd.play(audio, voice_engine.SR)


def run_image(path, save=None):
    from PIL import Image
    frame = np.array(Image.open(path).convert("RGB"))
    crop = crop_plate(frame)
    plate = parse_plate(ocr_lines(crop if crop is not None else frame))
    print("parsed:", {k: v for k, v in (plate or {}).items() if k != "text"})
    handle(plate, {}, save=save)


def _region_to_mon(sct, region):
    """Resolve a region (None = auto top strip, or (x,y,w,h)) to an mss monitor dict."""
    if region is None:  # auto: top strip of the primary monitor (plate is top-center)
        m = sct.monitors[1]
        return {"left": m["left"], "top": m["top"], "width": m["width"], "height": 700}
    x, y, w, h = region
    return {"left": x, "top": y, "width": w, "height": h}


def learn_static_ui(region, seconds=6.0):
    """Calibrate: with NO dialogue open, record on-screen text that persists (HUD, quest
    tracker, nameplates) so the runtime can ignore it. A failsafe for the no-plate path
    and for general games. Saves the ignore list into the profile.
    """
    import time
    import mss
    from collections import Counter
    counts, samples = Counter(), 0
    print(f"learning static UI for {seconds:.0f}s -- leave dialogue CLOSED...")
    with mss.mss() as sct:
        mon = _region_to_mon(sct, region)
        t_end = time.time() + seconds
        while time.time() < t_end:
            frame = np.array(sct.grab(mon))[:, :, :3]
            for ln in ocr_lines(frame):
                counts[_norm(ln)] += 1
            samples += 1
            time.sleep(0.5)
    # Keep lines seen in at least half the samples == genuinely persistent UI.
    keep = sorted(t for t, c in counts.items() if t and c >= max(2, samples // 2))
    prof = load_profile()
    prof["ignore_text"] = keep
    save_profile(prof)
    print(f"learned {len(keep)} static line(s) from {samples} samples -> {_profile_path()}")
    for t in keep:
        print("  ignore:", t)


def _start_replay_hotkeys(state, player, key="ctrl+alt+r", back_key="ctrl+alt+down"):
    """Global hotkeys to repeat a missed line from the rolling history (newest first).
    `key` replays the most recent line (and resets the cursor); `back_key` steps one line
    further back each press. Works system-wide while the game has focus. No-op without 'keyboard'.

    ANTI-CHEAT NOTE: we LISTEN only (suppress=False) -- the hotkey never swallows/injects
    keystrokes, so it stays a passive observer like the rest of the app. The whole app is
    screenshot-in / audio-out: NO game-memory reads, NO injection, NO input automation, NO
    renderer hooks -- nothing anti-cheats (EAC/BattlEye/Warden) flag. Paranoid users can skip
    'keyboard' entirely (the hotkey just won't arm; capture + speech are unaffected).
    """
    try:
        import keyboard
    except Exception:
        print("(replay hotkey off: 'pip install keyboard' to enable)")
        return

    def _play_at(idx):
        hist = state.get("history", [])
        if not hist:
            print("    [replay] nothing captured yet")
            return
        idx = max(0, min(idx, len(hist) - 1))
        state["replay_idx"] = idx
        item = hist[idx]
        back = len(hist) - 1 - idx
        print(f"    [replay{'' if back == 0 else f' -{back}'}] {item['name']}: {item['text'][:60]}")
        player.play(item["audio"])

    def replay_last():
        _play_at(len(state.get("history", [])) - 1)   # newest, reset cursor

    def step_back():
        _play_at(state.get("replay_idx", len(state.get("history", [])) - 1) - 1)

    try:
        keyboard.add_hotkey(key, replay_last, suppress=False)      # listen-only, never intercept
        keyboard.add_hotkey(back_key, step_back, suppress=False)
        print(f"replay: {key} = repeat last line, {back_key} = step further back")
    except Exception as e:
        print(f"(replay hotkey failed: {e})")


def run_live(region, use_crop=True, replay_key="ctrl+alt+r"):
    import time
    import mss
    state, player = {}, Player()
    ignore = set(load_profile().get("ignore_text", []))
    _start_replay_hotkeys(state, player, replay_key)
    with mss.mss() as sct:
        mon = _region_to_mon(sct, region)
        print(f"watching {mon}  crop={'on' if use_crop else 'off'}  "
              f"ignoring {len(ignore)} UI line(s) -- talk to an NPC or /wv. Ctrl+C to stop.")
        while True:
            frame = np.array(sct.grab(mon))[:, :, :3]
            img = crop_plate(frame) if use_crop else frame  # canvas-detect, or raw region
            if img is not None:
                lines = ocr_lines(img)
                if ignore:  # drop any learned persistent-UI lines before parsing
                    lines = [ln for ln in lines if _norm(ln) not in ignore]
                handle(parse_plate(lines), state, player=player)
            time.sleep(0.4)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--image")
    ap.add_argument("--save")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--region", default="auto", help='"auto" or "x,y,w,h" (manual failsafe)')
    ap.add_argument("--no-crop", action="store_true",
                    help="disable black-plate canvas detection; OCR the raw region")
    ap.add_argument("--learn-ui", type=float, nargs="?", const=6.0, default=None,
                    metavar="SECONDS",
                    help="calibrate: record persistent on-screen UI text to ignore, then exit")
    ap.add_argument("--replay-key", default="ctrl+alt+r",
                    help="global hotkey to repeat the last spoken line (default ctrl+alt+r)")
    a = ap.parse_args()
    region = None if a.region == "auto" else tuple(int(v) for v in a.region.split(","))
    if a.learn_ui is not None:
        learn_static_ui(region, a.learn_ui)
    elif a.live:
        run_live(region, use_crop=not a.no_crop, replay_key=a.replay_key)
    elif a.image:
        run_image(a.image, a.save)
    else:
        ap.error("use --image <png>, --live, or --learn-ui")
