"""Synthesize a vat voice: Kokoro render (+ optional blend) -> formant -> pitch.

Kokoro takes a voice id/tensor only; pitch & formant are post-processing.
Blending is a weighted sum of two Kokoro voice style tensors.
"""
import numpy as np
import torch

SR = 24000
_pipelines = {}
_voices = {}
# Split a line into sentences so render_stream can emit (and start playing) one at a time.
# Kokoro's KPipeline default splits on newlines only -> a single dialogue line = one big chunk
# and streaming buys nothing; splitting on sentence-enders makes the first sentence play ~3x
# sooner. We keep punctuation so prosody is preserved.
_SENT_SPLIT = r"(?<=[.!?])\s+"


# VRAM budget: the GAME owns the GPU, so assume we only get ~1GB. Kokoro-82M measured at
# ~0.66GB peak / ~0.73GB reserved, which fits. We (a) only take the GPU when that much is
# actually FREE -- otherwise the game is using it and we fall back to CPU instead of fighting
# it for VRAM / OOM-ing it -- and (b) cap our own process so we can never exceed the budget.
_VRAM_BUDGET_MB = 1024          # hard cap on our process
_VRAM_NEED_MB = 1100            # require this much FREE before we choose the GPU
_device = None


def _choose_device():
    """auto (default) | cpu | cuda via env GAMEVOICE_TTS_DEVICE. 'auto' picks the GPU only when
    ~1GB is free, else CPU. Caps our VRAM so a chosen GPU stays inside the budget."""
    global _device
    if _device is not None:
        return _device
    import os
    want = os.environ.get("GAMEVOICE_TTS_DEVICE", "auto").lower()
    dev = "cpu"
    if want != "cpu" and torch.cuda.is_available():
        try:
            free, total = torch.cuda.mem_get_info()        # bytes, of the current device
            free_mb = free / 1e6
            if want == "cuda" or free_mb >= _VRAM_NEED_MB:
                frac = min(0.95, _VRAM_BUDGET_MB / (total / 1e6))
                torch.cuda.set_per_process_memory_fraction(frac)   # hard cap our footprint
                dev = "cuda"
                print(f"[voice] GPU ({free_mb:.0f}MB free) -- capped to ~{_VRAM_BUDGET_MB}MB")
            else:
                print(f"[voice] only {free_mb:.0f}MB free (<{_VRAM_NEED_MB}); using CPU so the "
                      f"game keeps its VRAM (synth will be slower)")
        except Exception as e:
            print(f"[voice] GPU check failed ({e}); using CPU")
    _device = dev
    return _device


def _pipeline(lang_code):
    if lang_code not in _pipelines:
        from kokoro import KPipeline
        _pipelines[lang_code] = KPipeline(lang_code=lang_code, device=_choose_device())
    return _pipelines[lang_code]


def _voice_tensor(pipe, name):
    if name not in _voices:
        _voices[name] = pipe.load_voice(name)
    return _voices[name]


def _prep_voice(entry):
    """Resolve (and blend) the Kokoro voice tensor + return the language pipeline."""
    lang = "a" if entry.get("accent", "us") == "us" else "b"
    pipe = _pipeline(lang)
    voice = _voice_tensor(pipe, entry["base_voice"])
    if entry.get("blend_partner"):
        partner = _voice_tensor(pipe, entry["blend_partner"])
        r = float(entry.get("blend_ratio", 0.0))
        voice = (1.0 - r) * voice + r * partner
    return pipe, voice


def _post(audio, entry):
    """Per-chunk formant + pitch + peak-normalize. Cheap (~80ms each) so it's fine per sentence."""
    formant = float(entry.get("formant", 1.0))
    if abs(formant - 1.0) > 1e-3:
        audio = _formant_shift(audio, formant)
    pitch = float(entry.get("pitch", 0.0))
    if abs(pitch) > 1e-3:
        import librosa
        audio = librosa.effects.pitch_shift(audio, sr=SR, n_steps=pitch).astype(np.float32)
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak > 1.0:
        audio = audio / peak
    return audio


def render_stream(entry, text):
    """Yield post-processed float32 chunks, ONE per Kokoro sentence, as they synthesize.

    This is the responsiveness lever: playback can begin on the first sentence (~0.2s) instead
    of waiting for the whole line to render (measured ~0.45s for a long line). Post-processing
    (formant/pitch) is applied per sentence so each chunk is ready to play immediately.
    """
    pipe, voice = _prep_voice(entry)
    for _, _, audio in pipe(text, voice=voice, speed=entry.get("speed", 1.0),
                            split_pattern=_SENT_SPLIT):
        audio = audio.detach().cpu().numpy().astype(np.float32)
        yield _post(audio, entry)


def render(entry, text):
    """entry = a voicebank.json voice dict. Returns float32 mono @ 24kHz (whole line)."""
    pipe, voice = _prep_voice(entry)
    chunks = [audio for _, _, audio in pipe(text, voice=voice, speed=entry.get("speed", 1.0),
                                            split_pattern=_SENT_SPLIT)]
    audio = torch.cat(chunks).detach().cpu().numpy().astype(np.float32)
    return _post(audio, entry)


def _formant_shift(audio, ratio):
    try:
        import parselmouth
        from parselmouth.praat import call
        snd = parselmouth.Sound(audio.astype(np.float64), sampling_frequency=SR)
        # Change gender: pitch_floor, pitch_ceiling, formant_ratio, new_median(0=keep), range(1), dur(1)
        out = call(snd, "Change gender", 75, 600, ratio, 0, 1.0, 1.0)
        return out.values[0].astype(np.float32)
    except Exception as e:
        print(f"  (formant shift skipped: {e})")
        return audio
