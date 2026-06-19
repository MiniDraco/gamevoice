"""Measure GPU VRAM the voice engine actually uses, to confirm it fits a ~1GB budget
(the GAME owns most of the GPU). Run: .venv\\Scripts\\python.exe _vram.py"""
import torch
import resolver
import voice_engine

torch.cuda.reset_peak_memory_stats()
voice = resolver.assign("Conservator Ilthalaine", "male", "Night Elf", "Humanoid")
# load + warm
list(voice_engine.render_stream(voice, "Warm up the engine now."))
after_load = torch.cuda.max_memory_allocated() / 1e6

torch.cuda.reset_peak_memory_stats()
LONG = ("The beauty of Shadowglen will never fade so long as we tend it. "
        "Go now, and prove yourself worthy of the night. Return when the deed is done.")
voice_engine.render(voice, LONG)
peak_synth = torch.cuda.max_memory_allocated() / 1e6
reserved = torch.cuda.memory_reserved() / 1e6

print(f"VRAM allocated after load+warm : {after_load:7.1f} MB")
print(f"VRAM peak during a long synth  : {peak_synth:7.1f} MB")
print(f"VRAM reserved by allocator     : {reserved:7.1f} MB")
print(f"device: {torch.cuda.get_device_name(0)}")
