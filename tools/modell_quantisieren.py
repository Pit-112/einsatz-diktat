"""Lädt ein Whisper-Modell (ONNX, fp32) von Hugging Face, quantisiert es auf 8 bit
und legt es unter models/<modell-id>/ ab, so wie Transformers.js es erwartet.

Aufruf: python tools/modell_quantisieren.py primeline/whisper-tiny-german-1224
"""
import os, shutil, sys
from huggingface_hub import snapshot_download
from onnxruntime.quantization import quantize_dynamic, QuantType

modell = sys.argv[1] if len(sys.argv) > 1 else "primeline/whisper-tiny-german-1224"
quelle = snapshot_download(modell, allow_patterns=[
    "*.json", "*.txt",
    "onnx/encoder_model.onnx", "onnx/decoder_model_merged.onnx",
])
ziel = os.path.join("models", modell)
os.makedirs(os.path.join(ziel, "onnx"), exist_ok=True)

# Konfiguration und Tokenizer (aus dem Hauptordner des Modells)
for name in os.listdir(quelle):
    pfad = os.path.join(quelle, name)
    if os.path.isfile(pfad) and (name.endswith(".json") or name.endswith(".txt")):
        shutil.copy(pfad, os.path.join(ziel, name))

# 8-bit-Quantisierung (entspricht dtype "q8" in Transformers.js)
for teil in ["encoder_model", "decoder_model_merged"]:
    ein = os.path.join(quelle, "onnx", teil + ".onnx")
    aus = os.path.join(ziel, "onnx", teil + "_quantized.onnx")
    quantize_dynamic(ein, aus, weight_type=QuantType.QUInt8,
                     extra_options={"EnableSubgraph": True})
    print(teil, round(os.path.getsize(ein) / 1e6, 1), "MB ->", round(os.path.getsize(aus) / 1e6, 1), "MB")

gesamt = sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(ziel) for f in fs)
print("Gesamt:", round(gesamt / 1e6, 1), "MB")
