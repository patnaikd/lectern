"""Benchmark one TTS variant in a fresh process; print one JSON line.

usage: python run.py <variant> [--sample out.wav]
"""
import difflib
import json
import os
import re
import resource
import statistics
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # everything must come from models/

PASSAGES = [p.strip() for p in (ROOT / "bench/passages.txt").read_text().split("\n\n") if p.strip()]
ABBREV = re.compile(r"\b(Dr|Mr|Mrs|Ms|St|e\.g|i\.e)\.$")


def sentences(paragraph):
    out = []
    for piece in re.split(r'(?<=[.!?])\s+|(?<=[.!?]")\s+', paragraph):
        if out and ABBREV.search(out[-1]):
            out[-1] += " " + piece
        else:
            out.append(piece)
    return out


def words(text):
    return [w for w in text.split() if re.search(r"\w", w)]


def aligned(sentence, spoken, phonemize):
    """How many written words can be located in the sentence's timed phonemes.

    Each word is phonemized alone and matched against what was actually spoken.
    A word counts when at least half of its own phonemes are found, in order.
    """
    def letters(p):
        return [c for c in p if c.isalpha() and c not in "\u02c8\u02cc\u02d0"]

    ws = words(sentence)
    expect, owner = [], []
    for i, w in enumerate(ws):
        ph = letters(phonemize(w))
        expect += ph
        owner += [i] * len(ph)
    hits = [0] * len(ws)
    for a, _, n in difflib.SequenceMatcher(None, expect, letters(spoken), autojunk=False).get_matching_blocks():
        for j in range(a, a + n):
            hits[owner[j]] += 1
    return sum(h > 0 and h * 2 >= owner.count(i) for i, h in enumerate(hits)), len(ws)


# Each loader returns (synth, coverage, files, sample_rate).
# synth(sentence) -> (float32 audio, timing info); only this part is timed.
# coverage(sentence, info) -> (words with a timestamp, words)

def load_piper(voice):
    from piper import PiperVoice

    # Patched once on disk (see BENCHMARK.md) so the onnx package is not loaded here.
    onnx = MODELS / f"piper/patched/{voice}.onnx"
    v = PiperVoice.load(str(onnx))

    def synth(s):
        import numpy as np

        audio, spoken = [], []
        for c in v.synthesize(s, include_alignments=True):
            audio.append(c.audio_float_array)
            if c.phoneme_alignments is None:
                raise RuntimeError("no alignments")
            spoken += [a.phoneme for a in c.phoneme_alignments if a.phoneme not in "^$"] + [" "]
        return np.concatenate(audio), "".join(spoken)

    def coverage(s, spoken):
        return aligned(s, spoken, lambda w: "".join("".join(x) for x in v.phonemize(w)))

    return synth, coverage, [onnx, Path(f"{onnx}.json")], v.config.sample_rate


def load_konnx(model):
    from kokoro_onnx import Kokoro

    files = [MODELS / f"kokoro/{model}", MODELS / "kokoro/voices-v1.0.bin"]
    k = Kokoro(str(files[0]), str(files[1]))

    def synth(s):
        audio, _, timings = k.create_timed(s, voice="af_heart", lang="en-us")
        if not timings:
            raise RuntimeError("no timings")
        return audio, "".join(t.phoneme for t in timings)

    def coverage(s, spoken):
        return aligned(s, spoken, lambda w: k.tokenizer.phonemize(w, "en-us"))

    return synth, coverage, files, 24000


def load_ktorch(device):
    import torch
    from kokoro import KModel, KPipeline

    base = MODELS / "kokoro"
    files = [base / "kokoro-v1_0.pth", base / "config.json", base / "voices/af_heart.pt"]
    model = KModel(repo_id="hexgrad/Kokoro-82M", config=str(files[1]), model=str(files[0])).to(device).eval()
    pipe = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M", model=model)

    def synth(s):
        import numpy as np

        audio, tokens = [], []
        for r in pipe(s, voice=str(files[2])):
            audio.append(r.audio.cpu().numpy())
            tokens += r.tokens
        return np.concatenate(audio), tokens

    def coverage(s, tokens):
        # regroup tokens into whitespace-delimited words
        total = timed = 0
        word, has_time = "", False
        for t in tokens:
            word += t.text
            has_time = has_time or t.start_ts is not None
            if t.whitespace or t is tokens[-1]:
                if re.search(r"\w", word):
                    total += 1
                    timed += has_time
                word, has_time = "", False
        return timed, total

    return synth, coverage, files, 24000


VARIANTS = {
    "piper-lessac-medium": (load_piper, "en_US-lessac-medium"),
    "piper-ljspeech-high": (load_piper, "en_US-ljspeech-high"),
    "kokoro-onnx-fp32": (load_konnx, "kokoro-v1.0.onnx"),
    "kokoro-onnx-fp16": (load_konnx, "kokoro-v1.0.fp16.onnx"),
    "kokoro-onnx-int8": (load_konnx, "kokoro-v1.0.int8.onnx"),
    "kokoro-torch-cpu": (load_ktorch, "cpu"),
    "kokoro-torch-mps": (load_ktorch, "mps"),
}


def write_wav(path, audio, rate):
    import numpy as np

    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())


def main():
    name = sys.argv[1]
    loader, arg = VARIANTS[name]
    t0 = time.perf_counter()
    synth, coverage, files, rate = loader(arg)  # includes library imports
    load = time.perf_counter() - t0

    paragraphs = [sentences(p) for p in PASSAGES]
    t = time.perf_counter()
    synth(paragraphs[0][0])
    first_cold = time.perf_counter() - t

    first_warm = []
    for p in paragraphs:
        t = time.perf_counter()
        synth(p[0])
        first_warm.append(time.perf_counter() - t)

    import numpy as np

    spent = 0.0
    timed = total = 0
    out = []
    for p in paragraphs:
        for s in p:
            t = time.perf_counter()
            audio, info = synth(s)
            spent += time.perf_counter() - t
            a, b = coverage(s, info)
            timed, total = timed + a, total + b
            out += [audio, np.zeros(int(rate * 0.25), dtype=np.float32)]
        out.append(np.zeros(int(rate * 0.4), dtype=np.float32))
    seconds = sum(len(a) for i, a in enumerate(out) if a.any()) / rate
    if "--sample" in sys.argv:
        write_wav(sys.argv[sys.argv.index("--sample") + 1], np.concatenate(out), rate)

    print(json.dumps({
        "variant": name,
        "load_s": load,
        "first_audio_cold_s": first_cold,
        "first_audio_warm_s": statistics.median(first_warm),
        "rtf": spent / seconds,
        "audio_s": seconds,
        "peak_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6,
        "model_mb": sum(f.stat().st_size for f in files) / 1e6,
        "timed_words": timed,
        "total_words": total,
    }))


if __name__ == "__main__":
    main()
