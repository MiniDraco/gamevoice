import torch
print("torch", torch.__version__, "cuda?", torch.cuda.is_available())
if torch.cuda.is_available():
    for i in range(torch.cuda.device_count()):
        print(" gpu", i, torch.cuda.get_device_name(i))

import kokoro, inspect
print("kokoro", getattr(kokoro, "__version__", "?"))
from kokoro import KPipeline
print("KPipeline.__init__", inspect.signature(KPipeline.__init__))
print("has load_voice:", hasattr(KPipeline, "load_voice"),
      "has load_single_voice:", hasattr(KPipeline, "load_single_voice"))

p = KPipeline(lang_code="a")
v = p.load_voice("af_heart")
print("voice tensor type/shape:", type(v), getattr(v, "shape", None))
gen = p("Hello there, traveler.", voice="af_heart", speed=1)
first = next(iter(gen))
print("result fields:", len(first), type(first[-1]), getattr(first[-1], "shape", None))
