# Kokoro vs Piper

This is a record of the comparison. Lectern now ships only Kokoro ONNX float16 (default) and int8 (optional),
with the `af_heart` voice; the other engines measured here have been removed.

Measured 2026-12-27 on an Apple M5 Pro (24 GB, macOS 27.3.1). Same English text for every engine
([bench/passages.txt](bench/passages.txt): 3 paragraphs, 8 sentences, 129 words, about 47 s of speech),
synthesized one sentence at a time. Median of 5 fresh processes. Raw numbers: [bench/results.json](bench/results.json).

## Results

| Variant | Load (s) | First audio, cold / warm (s) | RTF | Peak memory (MB) | Model files (MB) | Word timestamps |
|---|---|---|---|---|---|---|
| Piper lessac medium | 0.23 | 0.04 / 0.03 | 0.012 | 392 | 63 | derived, 123/129 |
| Piper ljspeech high | 0.28 | 0.21 / 0.25 | 0.088 | 540 | 114 | derived, 123/129 |
| Kokoro ONNX fp32 | 0.49 | 0.46 / 0.33 | 0.117 | 980 | 354 | derived, 124/129 |
| Kokoro ONNX fp16 | 0.55 | 0.46 / 0.34 | 0.120 | 1092 | 192 | derived, 124/129 |
| Kokoro ONNX int8 | 0.52 | 0.33 / 0.19 | 0.065 | 789 | 142 | derived, 124/129 |
| Kokoro PyTorch CPU | 4.6 | 0.23 / 0.24 | 0.082 | 2431 | 328 | built in, 129/129 |
| Kokoro PyTorch GPU (MPS) | 4.8 | 0.44 / 0.29 | 0.053 | 1896 | 328 | built in, 129/129 |

- **Load**: library import plus model and voice load, with the files already in the disk cache.
- **First audio**: time to synthesize the first sentence (cold: the first call after load; warm: median over
  the three paragraph openings). Browser playback delay is not included.
- **RTF**: synthesis time / audio duration. Lower is faster; all are far faster than real time.
- **Memory**: peak resident size of the process. MPS may hold GPU memory that this does not count.
- **Python environment on disk**: Piper 175 MB, Kokoro ONNX 128 MB, Kokoro PyTorch 667 MB.

Every variant is fast enough for reading aloud. The real differences are voice quality (listen),
memory, startup time, timestamp reliability and licensing.

**Picked: Kokoro ONNX int8.** Its files are committed under `models/kokoro/`.

## Listen

`samples/<variant>.wav`, all reading the same text. Voices: Kokoro `af_heart`; Piper `lessac` and `ljspeech`.

```bash
afplay samples/kokoro-onnx-fp32.wav
```

```bash
afplay samples/piper-ljspeech-high.wav
```

Compare `kokoro-onnx-int8` with `fp32` by ear: int8 is smaller and faster, and I have not judged how it sounds.
The third paragraph (numbers, abbreviations, names) is the one most likely to show pronunciation errors.

## Word timestamps (needed for highlighting)

- **Kokoro PyTorch** returns start and end times per word token from its own text processing (`misaki`), so
  words map straight back to the page text.
- **Kokoro ONNX** (`kokoro-onnx` 0.7.0, model files `v1.1`) returns a time per phoneme.
- **Piper** (`piper-tts` 1.9.2) returns a sample count per phoneme once the voice file is patched
  (experimental upstream). Patching in memory at load time used about 200 MB more, so the benchmark
  patches the file once on disk.

For the two phoneme-level engines the speech front end (espeak-ng) merges and expands words ("of the",
"3.5", "$1,200"), so counting phoneme groups is not enough: a strict one-to-one count only worked for
42 of 129 words. The "derived" figures come from aligning each word's own phonemes against the sentence
([bench/run.py](bench/run.py), `aligned`). The 5 or 6 words left over would need their time interpolated
from their neighbours.

These figures show that a timestamp **exists** for a word, not that it is accurate. I have not measured
timing accuracy for any engine.

## Licenses

| Part | License |
|---|---|
| Kokoro-82M weights and voices | Apache-2.0 |
| `kokoro`, `misaki` (PyTorch route) | Apache-2.0; English fallback uses espeak-ng (GPL-3.0) |
| `kokoro-onnx` | MIT; depends on `phonemizer` and espeak-ng (GPL-3.0) |
| Piper engine `piper-tts` (OHF-Voice/piper1-gpl) | **GPL-3.0-or-later**. The older MIT `rhasspy/piper` is archived |
| Piper voice `en_US-ljspeech` | Public domain dataset |
| Piper voice `en_US-lessac` | Trained on Blizzard 2013 data under a **research licence**; [read it](https://www.cstr.ed.ac.uk/projects/blizzard/2013/lessac_blizzard2013/license.html) before committing it to a repo |

Piper voices are licensed one by one. Some (for example `ryan`, `hfc_female`) are CC BY-NC-SA.

## Git LFS

Committing the chosen model adds roughly: Kokoro fp32 354 MB, fp16 192 MB, int8 142 MB, PyTorch 328 MB,
Piper 63 to 114 MB per voice. Only the int8 model and voices file are committed; the rest of `models/` is in
`.gitignore`.

## Reproduce

```bash
for e in ktorch konnx piper; do uv venv -p 3.12 .venvs/$e; done
```

```bash
uv pip install -p .venvs/konnx kokoro-onnx==0.7.0
```

```bash
uv pip install -p .venvs/piper 'piper-tts[alignment]==1.9.2'
```

```bash
uv pip install -p .venvs/ktorch kokoro==0.9.4 torch==2.8.0 https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl
```

(`torch` is pinned because 2.16 removed `torch.jit.script`, which a `misaki` dependency still uses.)

Model sources:

- `models/kokoro/*.onnx`, `voices-v1.0.bin`: [kokoro-onnx release model-files-v1.1](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1)
- `models/kokoro/kokoro-v1_0.pth`, `config.json`, `voices/`: [hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) at `f3ff357`
- `models/piper/`: [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) at `6992629`

Then patch each Piper voice once and run:

```bash
.venvs/piper/bin/python -m piper_tts.patch_voice_with_alignment models/piper/VOICE.onnx --output models/piper/patched/VOICE.onnx
```

(copy `VOICE.onnx.json` next to the patched file)

```bash
python3 bench/bench.py
```
