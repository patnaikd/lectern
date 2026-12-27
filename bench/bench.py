"""Run every variant RUNS times in fresh processes and print a median table.

usage: python3 bench/bench.py   (needs the .venvs/ described in BENCHMARK.md)
"""
import json
import os
import statistics
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = 5
VENV = {"piper": "piper", "kokoro-onnx": "konnx", "kokoro-torch": "ktorch"}
VARIANTS = [
    "piper-lessac-medium", "piper-ljspeech-high",
    "kokoro-onnx-fp32", "kokoro-onnx-fp16", "kokoro-onnx-int8",
    "kokoro-torch-cpu", "kokoro-torch-mps",
]

results = []
(ROOT / "samples").mkdir(exist_ok=True)
for variant in VARIANTS:
    venv = next(v for k, v in VENV.items() if variant.startswith(k))
    runs = []
    for i in range(RUNS + 1):
        cmd = [str(ROOT / f".venvs/{venv}/bin/python"), str(ROOT / "bench/run.py"), variant]
        if i == 0:  # warm the disk cache; also writes the sample
            cmd += ["--sample", str(ROOT / f"samples/{variant}.wav")]
        p = subprocess.run(cmd, capture_output=True, text=True,
                           env={**os.environ, "PYTORCH_ENABLE_MPS_FALLBACK": "1"})
        if p.returncode:
            print(variant, "FAILED\n", p.stderr[-2000:])
            break
        if i:
            runs.append(json.loads(p.stdout.strip().splitlines()[-1]))
    if runs:
        row = {k: (statistics.median(r[k] for r in runs) if k != "variant" else variant) for k in runs[0]}
        results.append(row)
        print(json.dumps({k: round(v, 3) if isinstance(v, float) else v for k, v in row.items()}), flush=True)

(ROOT / "bench/results.json").write_text(json.dumps(results, indent=2) + "\n")
