"""GameVoice -- universal dialogue voice-over for ANY game.

The job, in priority order (user's words): (1) NEVER read the wrong thing, (2) be amazing
at text-box decode, (3) be fast enough to run on a potato. Quality of the voice comes later.

How it stays correct + cheap without any game cooperation:
  * You point it at the dialogue box ONCE per game (drag-select -> per-game profile). We
    only ever OCR inside that rectangle, so HUD / quest trackers / nameplates are never read.
  * A cheap difference-hash watches that rectangle. OCR fires ONLY when the box has held
    STILL for a few ticks -- i.e. the typewriter/animation has finished. So we never read
    half-rendered text, we never re-read a static frame (huge CPU saving), and each new line
    is read exactly once as it settles.
  * Junk + dedup gates drop HUD digits, tiny fragments, and anything already spoken.

WoW's magenta data-plate (bridge.py) is just ONE specialised emitter; this is the general path.

Setup:  py -3.11 gamevoice.py --game skyrim --setup
Run:    py -3.11 gamevoice.py --game skyrim
Learn persistent UI to ignore (optional):  py -3.11 gamevoice.py --game skyrim --learn-ui
"""
import argparse
import queue
import re
import threading
import time

import numpy as np
from PIL import Image

import bridge          # reuse ocr_lines, _norm, profile IO, Player
import resolver
import voice_engine


# --- per-game profile ---------------------------------------------------------------------
def _games(prof):
    return prof.setdefault("games", {})


def get_game(name):
    return _games(bridge.load_profile()).get(name, {})


def set_game(name, **fields):
    prof = bridge.load_profile()
    g = _games(prof).setdefault(name, {})
    g.update(fields)
    bridge.save_profile(prof)
    return g


# --- still-frame gating (the "amazing text-box decode") -----------------------------------
def _dhash(rgb):
    """64-bit difference hash of a region -- robust to tiny animation, cheap to compute."""
    img = Image.fromarray(rgb).convert("L").resize((9, 8))
    a = np.asarray(img, dtype=np.int16)
    diff = a[:, 1:] > a[:, :-1]
    bits = 0
    for b in diff.ravel():
        bits = (bits << 1) | int(b)
    return bits


def _hamming(a, b):
    return bin(a ^ b).count("1")


def _dialogue_verdict(text):
    """Return (is_dialogue, reason). Rejects HUD numbers / tiny fragments so we only ever
    speak real prose. The reason string is what makes --check and --verbose explainable."""
    if len(text) < 8:
        return False, f"too short ({len(text)} chars < 8)"
    letters = sum(c.isalpha() for c in text)
    if letters < 0.5 * len(text):
        return False, f"mostly non-letters ({letters}/{len(text)} alpha) -- looks like HUD/numbers"
    words = [w for w in text.split() if len(w) >= 2]
    if len(words) < 2:
        return False, f"only {len(words)} real word(s)"
    return True, "looks like dialogue"


def _looks_like_dialogue(text):
    return _dialogue_verdict(text)[0]


def _ocr_lines(rgb, target_w=1100, max_scale=3):
    """OCR with small-text upscaling. Tiny in-game fonts are the #1 cause of OCR merging
    words ('thebeauty') and misreading letters; enlarging the box first restores the spaces
    and accuracy. Scale is adaptive (no-op for already-large regions) and capped for speed."""
    h, w = rgb.shape[:2]
    scale = max(1, min(max_scale, round(target_w / max(1, w))))
    if scale > 1:
        rgb = np.asarray(Image.fromarray(rgb).resize((w * scale, h * scale), Image.LANCZOS))
    return bridge.ocr_lines(rgb)


# --- word-merge repair (issue #11) --------------------------------------------------------
# RapidOCR drops spaces on small game fonts ('thebeautyofshadowglen', 'ConservatorIlthalaine',
# 'THEBALANCEOFNATURE'). We repair in two cheap, safe passes: (1) split case transitions
# (lower->Upper) which are nearly always a real word boundary in a merge; (2) for any token
# that is STILL an abnormally long glued alphabetic run, dictionary-split it with wordninja
# (preserves case). Gated to long tokens so normal words are never touched; over-splitting a
# proper noun ('Shadowglen'->'Shadow glen') is harmless for TTS. wordninja is optional.
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
_PUNCT = ".,!?;:\"'()[]{}-"
_MEAN_COST_MAX = 9.5                # reject a split whose pieces are, on average, this rare
_wn = None
_wcost = None
_wmax = None


def _wn_model():
    """Lazy-load wordninja + its word-cost table (lower cost = more common word)."""
    global _wn, _wcost, _wmax
    if _wn is None:
        try:
            import wordninja
            _wn = wordninja
            _wcost = wordninja.DEFAULT_LANGUAGE_MODEL._wordcost
            _wmax = max(_wcost.values())
        except Exception:
            _wn = False
            print("  (word-split off: 'pip install wordninja' to repair glued OCR words)")
    return _wn


def _good_split(seg):
    """True only if this looks like a REAL word-merge, not a shattered proper noun.

    A glued sentence ('onceyou'->once you) splits into common words; an out-of-vocab name
    ('Shanook'->sha nook ... r, 'Ilthalaine'->il th a laine) splits into rare fragments and/or
    stray single letters. We reject the latter so names stay intact rather than getting babbled.
    """
    if any(len(p) == 1 and p.lower() not in ("a", "i") for p in seg):
        return False
    costs = [_wcost.get(p.lower(), _wmax) for p in seg]
    return sum(costs) / len(costs) <= _MEAN_COST_MAX


def _resplit(text, names_safe=False):
    """Restore spaces that OCR merged out, without disturbing already-correct text.

    Pass 1 (always): split case transitions (lower->Upper), which are almost always a real
    boundary in a merge ('toPremier'->to Premier, 'ConservatorIlthalaine'->Conservator Ilthalaine).
    Pass 2 (dictionary, skipped when names_safe): for any token that is STILL a clean glued run
    of >=5 letters, dictionary-split it -- but only accept the split if it decomposes into common
    words (_good_split), so proper nouns survive. names_safe=True (speaker-name field) does pass 1
    only, since names are proper nouns we must never dictionary-split.
    Contractions/hyphenates/punctuation are never fed to the splitter, so they're never mangled.
    """
    if not text:
        return text
    text = _CAMEL.sub(" ", text)
    if names_safe or _wn_model() is False:
        return text
    out = []
    for tok in text.split():
        core = tok.strip(_PUNCT)
        if core.isalpha() and len(core) >= 5:
            seg = _wn.split(core)
            if len(seg) > 1 and _good_split(seg):
                lead = tok[:len(tok) - len(tok.lstrip(_PUNCT))]
                trail = tok[len(tok.rstrip(_PUNCT)):]
                out.append(lead + " ".join(seg) + trail)
                continue
        out.append(tok)
    return " ".join(out)


def _read_text(rgb, ignore, names_safe=False):
    lines = _ocr_lines(rgb)
    if ignore:
        lines = [ln for ln in lines if bridge._norm(ln) not in ignore]
    return _resplit(" ".join(lines).strip(), names_safe=names_safe)


# --- capture ------------------------------------------------------------------------------
def _grab(sct, region):
    x, y, w, h = region
    mon = {"left": x, "top": y, "width": w, "height": h}
    return np.array(sct.grab(mon))[:, :, :3][:, :, ::-1]   # BGRA -> RGB


# --- window targeting (stdlib ctypes; lock capture to ONE app so we never read e.g. a browser)
def _user32():
    import ctypes
    return ctypes.windll.user32


def _win_title(hwnd):
    import ctypes
    u = _user32()
    n = u.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _window_at(x, y):
    """Title of the top-level window under screen point (x, y) -- used to auto-detect the
    game from the box the user just drew, so we never read whatever else is at those pixels."""
    import ctypes
    from ctypes import wintypes
    u = _user32()
    u.WindowFromPoint.restype = wintypes.HWND
    hwnd = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
    if not hwnd:
        return ""
    root = u.GetAncestor(hwnd, 2)        # GA_ROOT -> the top-level window
    return _win_title(root) if root else ""


def _find_window(substr):
    """HWND of the first VISIBLE top-level window whose title contains substr (ci), else None."""
    import ctypes
    from ctypes import wintypes
    u = _user32()
    needle, found = substr.lower(), []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd):
            t = _win_title(hwnd)
            if t and needle in t.lower():
                found.append(hwnd)
                return False
        return True

    u.EnumWindows(cb, 0)
    return found[0] if found else None


def _is_focused(substr):
    """True iff the foreground window matches substr -- the gate that stops cross-app reads."""
    hwnd = _find_window(substr)
    return bool(hwnd) and _user32().GetForegroundWindow() == hwnd


def list_windows():
    import ctypes
    from ctypes import wintypes
    u = _user32()
    seen = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd):
            t = _win_title(hwnd)
            if t:
                seen.append(t)
        return True

    u.EnumWindows(cb, 0)
    print("Visible windows:")
    for t in seen:
        print("  ", t)


# --- speaking (warm + non-blocking, so capture stays responsive) --------------------------
class SpeechWorker:
    """Synthesize + play on a background thread so the capture loop NEVER blocks on synth.

    Newest line wins: queuing a new line drops any still-pending one and interrupts whatever
    is currently speaking (drop-and-skip). The TTS model is pre-warmed on this same thread so
    the very first real line doesn't pay a cold-start penalty -- that is what makes it feel
    responsive, the "always-on stream that only speaks when there's text" idea.
    """
    def __init__(self, state, save_first=None):
        self.state = state
        self.player = bridge.Player()
        self.save_first = save_first
        self._q = queue.Queue(maxsize=1)
        threading.Thread(target=self._run, daemon=True).start()

    def warm(self):
        self._q.put((None, "warming up the voice engine...", True))

    def say(self, name, text):
        try:
            self._q.get_nowait()          # discard a not-yet-started line; only the latest matters
        except queue.Empty:
            pass
        self._q.put((name, text, False))

    def _run(self):
        import sounddevice as sd
        while True:
            name, text, warm = self._q.get()
            try:
                voice = resolver.assign(name or "Narrator", "unknown", "unknown", "unknown")
            except Exception as e:
                print(f"  (voice resolve failed: {e})")
                continue
            if warm:
                try:
                    voice_engine.render(voice, text)         # forces model load on this thread
                except Exception as e:
                    print(f"  (warm-up failed: {e})")
                print("  (voice engine warm -- first line will be fast)")
                continue
            print(f"  -> {name or 'Narrator'} [{voice['bucket']}/{voice['register']}]: {text[:80]}")
            # Stream playback: start speaking sentence 1 instead of waiting for the whole line.
            # One-ahead prefetch -> the NEXT sentence synthesizes while the current one plays, so
            # there's no audible gap. A newer line preempts at the next sentence boundary (we don't
            # cut mid-sentence -- cleaner than a hard chop, still feels instant on the next line).
            sd.stop()
            parts, interrupted = [], False
            try:
                gen = voice_engine.render_stream(voice, text)
                nxt = next(gen, None)
                while nxt is not None:
                    if not self._q.empty():                  # a newer line is waiting -> hand over
                        interrupted = True
                        break
                    cur = nxt
                    sd.play(cur, voice_engine.SR)            # play current (non-blocking)
                    nxt = next(gen, None)                     # synth next WHILE current plays
                    sd.wait()                                 # then wait out the current sentence
                    parts.append(cur)
            except Exception as e:
                print(f"  (synth failed: {e})")
                continue
            if interrupted:
                continue
            audio = np.concatenate(parts) if parts else np.zeros(0, np.float32)
            hist = self.state.setdefault("history", [])
            hist.append({"audio": audio, "name": name, "text": text})
            del hist[:-10]
            if self.save_first:
                import soundfile as sf
                sf.write(self.save_first, audio, voice_engine.SR)
                print(f"     saved -> {self.save_first}")
                self.save_first = None


def watch(game, settle_ticks=2, poll=0.18, save_first=None, verbose=False, repeat=True):
    import mss
    g = get_game(game)
    region = g.get("region")
    if not region:
        raise SystemExit(f"No region for '{game}'. Run:  py -3.11 gamevoice.py --game {game} --setup")
    name_region = g.get("name_region")
    ignore = set(g.get("ignore_text", []))
    window = g.get("window")                     # lock capture to this app; None = whole screen
    if not window:
        # FAIL-SAFE: a region with no saved window-lock reads whatever app sits at those pixels
        # (this is exactly how it ended up reading a browser). Lock THIS session to whatever is
        # under the box right now, and tell the user to re-run Setup to make it stick.
        cx, cy = region[0] + region[2] // 2, region[1] + region[3] // 2
        window = _window_at(cx, cy)
        if window:
            print(f"!! No saved window-lock for '{game}'. Locking THIS session to the app under "
                  f"the box: {window!r}")
            print("   If that is NOT the game, close this, bring the GAME under the box, and "
                  "re-run Setup (option 1) to save the lock.")
        else:
            print("!! No window-lock and none detected under the box -- it may read OTHER apps at "
                  "those pixels. Re-run Setup (option 1) over the game to lock it.")

    state = {}
    speech = SpeechWorker(state, save_first=save_first)
    speech.warm()                                # load + warm TTS before any real line
    threading.Thread(target=lambda: bridge.ocr_lines(np.zeros((40, 200, 3), np.uint8)),
                     daemon=True).start()        # pre-warm OCR too, so the first read isn't slow
    bridge._start_replay_hotkeys(state, speech.player)
    last_hash, stable, fired, last_spoken, heard = None, 0, False, "", set()
    print(f"GameVoice watching '{game}' region={region}  ignoring {len(ignore)} UI line(s).")
    if window:
        print(f"locked to window containing: {window!r}  (only reads while it's focused)")
    print("Loading voice+OCR engines in the background (first start ~10-20s). Ctrl+C to stop.")
    with mss.mss() as sct:
        while True:
            time.sleep(poll)
            if window and not _is_focused(window):   # game not in front -> read NOTHING (no browser!)
                last_hash, fired = None, False       # re-arm so we cleanly catch the next line
                continue
            rgb = _grab(sct, region)
            h = _dhash(rgb)
            if last_hash is None or _hamming(h, last_hash) > 3:
                last_hash, stable, fired = h, 0, False   # box changed -> re-arm for a new read
                continue
            stable += 1
            if fired or stable < settle_ticks:   # read once per settled view (>=, latched)
                continue
            fired = True
            text = _read_text(rgb, ignore)
            ok, reason = _dialogue_verdict(text)
            if not ok:
                last_spoken = ""                 # box cleared/closed -> let the next line repeat
                if verbose:
                    print(f"  (settled, skip: {reason}) {text[:60]!r}")
                continue
            nm = bridge._norm(text)
            if nm == last_spoken:                # same line still on screen -> don't loop it
                if verbose:
                    print(f"  (settled, skip: same line still shown) {text[:50]!r}")
                continue
            if not repeat and nm in heard:       # --no-repeat: never re-speak a heard line
                last_spoken = nm
                if verbose:
                    print(f"  (settled, skip: already heard, --no-repeat) {text[:40]!r}")
                continue
            last_spoken = nm
            heard.add(nm)
            name = None
            if name_region:
                name = _read_text(_grab(sct, name_region), ignore, names_safe=True) or None
            speech.say(name, text)               # non-blocking: synth+play on the worker


def setup(game, with_name=False):
    import region_select
    print(f"Setup '{game}': select the DIALOGUE TEXT box...")
    region = region_select.select_region(
        f"[{game}] Drag a box over the DIALOGUE TEXT, release. Esc to cancel.")
    if not region:
        raise SystemExit("cancelled.")
    fields = {"region": list(region)}
    if with_name:
        print("Now select the SPEAKER NAME box (optional)...")
        nr = region_select.select_region(
            f"[{game}] Drag a box over the SPEAKER NAME (or Esc to skip).")
        if nr:
            fields["name_region"] = list(nr)
    # Auto-lock to the app under the box -> capture only reads while THAT window is focused,
    # so alt-tabbing to a browser can never trigger a read. (The box is over the game, so the
    # window beneath its center IS the game.)
    cx, cy = region[0] + region[2] // 2, region[1] + region[3] // 2
    title = _window_at(cx, cy)
    if title:
        fields["window"] = title
        print(f"locked to window: {title!r}")
    else:
        print("(could not detect a window under the box -- will read the screen region directly)")
    set_game(game, **fields)
    print(f"saved '{game}': {fields}")
    print(f"run it:  py -3.11 gamevoice.py --game {game}")


def check(game, shot=False):
    """Self-verify: grab the configured box ONCE and show EXACTLY what it would read + decide.
    Run this WITH a dialogue open to confirm the region is right before relying on it."""
    import mss
    g = get_game(game)
    region = g.get("region")
    if not region:
        raise SystemExit(f"set up '{game}' first:  py -3.11 gamevoice.py --game {game} --setup")
    ignore = set(g.get("ignore_text", []))
    with mss.mss() as sct:
        rgb = _grab(sct, region)
        name_raw = _read_text(_grab(sct, g["name_region"]), ignore) if g.get("name_region") else None
    raw = _ocr_lines(rgb)
    kept = [ln for ln in raw if bridge._norm(ln) not in ignore]
    text = _resplit(" ".join(kept).strip())
    ok, reason = _dialogue_verdict(text)
    print(f"--- check '{game}' region={region} ---")
    print(f"OCR saw {len(raw)} line(s):")
    for ln in raw:
        tag = "  IGNORED(UI)" if bridge._norm(ln) in ignore else ""
        print(f"   | {ln}{tag}")
    if g.get("name_region"):
        print(f"speaker-name box reads: {name_raw!r}")
    print(f"decoded text: {text!r}")
    print(f"VERDICT: {'WOULD SPEAK' if ok else 'would SKIP'} -- {reason}")
    if shot:
        out = bridge._data_dir() / f"check_{game}.png"
        Image.fromarray(rgb).save(out)
        print(f"saved region image -> {out}")


def learn_ui(game, seconds=6.0):
    """Record text that persists in the dialogue region with NO dialogue open, and ignore it."""
    import mss
    from collections import Counter
    g = get_game(game)
    region = g.get("region")
    if not region:
        raise SystemExit(f"set up '{game}' first (--setup).")
    counts, samples = Counter(), 0
    print(f"learning static UI in '{game}' for {seconds:.0f}s -- leave dialogue CLOSED...")
    with mss.mss() as sct:
        t_end = time.time() + seconds
        while time.time() < t_end:
            for ln in _ocr_lines(_grab(sct, region)):
                counts[bridge._norm(ln)] += 1
            samples += 1
            time.sleep(0.5)
    keep = sorted(t for t, c in counts.items() if t and c >= max(2, samples // 2))
    set_game(game, ignore_text=keep)
    print(f"learned {len(keep)} static line(s) to ignore in '{game}'.")
    for t in keep:
        print("  ignore:", t)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", help="profile name for this game (e.g. skyrim)")
    ap.add_argument("--setup", action="store_true", help="drag-select the dialogue box, then exit")
    ap.add_argument("--name-region", action="store_true",
                    help="during --setup, also select a speaker-name box")
    ap.add_argument("--learn-ui", type=float, nargs="?", const=6.0, default=None,
                    metavar="SECONDS", help="record persistent UI text in the box to ignore")
    ap.add_argument("--check", action="store_true",
                    help="grab the box once and show exactly what it reads + would do, then exit")
    ap.add_argument("--shot", action="store_true", help="with --check, also save the region image")
    ap.add_argument("--verbose", action="store_true", help="log why settled frames are skipped")
    ap.add_argument("--no-repeat", action="store_true",
                    help="never re-speak a line already heard this session (default: repeat on re-see)")
    ap.add_argument("--list-windows", action="store_true",
                    help="print visible window titles (to see what to lock onto), then exit")
    ap.add_argument("--settle-ticks", type=int, default=2,
                    help="how many still polls before reading (typewriter wait)")
    ap.add_argument("--poll", type=float, default=0.18, help="seconds between captures")
    ap.add_argument("--save")
    a = ap.parse_args()
    if a.list_windows:
        list_windows()
    elif not a.game:
        ap.error("--game is required (except with --list-windows)")
    elif a.setup:
        setup(a.game, with_name=a.name_region)
    elif a.check:
        check(a.game, shot=a.shot)
    elif a.learn_ui is not None:
        learn_ui(a.game, a.learn_ui)
    else:
        watch(a.game, settle_ticks=a.settle_ticks, poll=a.poll,
              save_first=a.save, verbose=a.verbose, repeat=not a.no_repeat)
