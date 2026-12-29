"""TTS engines behind one interface. Add an engine by adding a class to ENGINES.

An engine has `name`, `sample_rate`, `voices()`, `default_voice` and
`synthesize(sentence, voice, speed) -> (float32 mono audio, words)`, where words
is [{"s", "e", "t0", "t1"}]: character offsets in the sentence and seconds.
"""
import os
import re
from pathlib import Path

import numpy as np

from . import align


def models_dir():
    return Path(os.environ.get("LECTERN_MODELS") or Path(__file__).resolve().parent.parent / "models")


def _need(path):
    if not path.exists():
        raise FileNotFoundError(f"model file not found: {path} (see BENCHMARK.md for sources)")
    if path.stat().st_size < 1024 and path.read_bytes().startswith(b"version https://git-lfs"):
        raise FileNotFoundError(f"{path} is a Git LFS pointer; run: git lfs install && git lfs pull")
    return path


class KokoroOnnx:
    name = "kokoro"
    sample_rate = 24000
    default_voice = "af_heart"

    def __init__(self, model_file="kokoro-v1.0.onnx"):
        from kokoro_onnx import Kokoro

        if "int8" in model_file:
            self.name = "kokoro-int8"
        base = models_dir() / "kokoro"
        self._k = Kokoro(str(_need(base / model_file)), str(_need(base / "voices-v1.0.bin")))

    def voices(self):
        return [v for v in self._k.get_voices() if v[0] in "ab"]  # American and British English

    def synthesize(self, sentence, voice, speed):
        lang = "en-gb" if voice.startswith("b") else "en-us"
        while True:
            try:
                audio, rate, timings = self._k.create_timed(sentence, voice=voice, speed=speed, lang=lang)
                break
            except ValueError:   # the int8 model fails on some short sentences when sped up
                if speed <= 1.0:
                    raise
                speed = max(1.0, round(speed - 0.1, 2))
        words = align.from_phonemes(
            sentence,
            [(t.phoneme, t.start, t.end) for t in timings],
            lambda w: self._k.tokenizer.phonemize(w, lang),
            len(audio) / rate,
        )
        return audio, words


class Piper:
    name = "piper"
    default_voice = "en_US-ljspeech-high"

    def __init__(self):
        self._dir = models_dir() / "piper"
        self._loaded = {}
        if self.default_voice not in self.voices():
            if not self.voices():
                raise FileNotFoundError(f"no Piper voices in {self._dir}")
            self.default_voice = self.voices()[0]
        self.sample_rate = self._voice(self.default_voice).config.sample_rate

    def voices(self):
        return sorted(p.stem for p in self._dir.glob("*.onnx"))

    def _voice(self, name):
        if name not in self._loaded:
            from piper_tts import PiperVoice

            patched = self._dir / "patched" / f"{name}.onnx"
            if patched.exists():
                self._loaded[name] = PiperVoice.load(str(_need(patched)))
            else:
                self._loaded[name] = PiperVoice.load(str(_need(self._dir / f"{name}.onnx")), include_alignments=True)
        return self._loaded[name]

    def synthesize(self, sentence, voice, speed):
        from piper_tts import SynthesisConfig

        v = self._voice(voice)
        config = SynthesisConfig(length_scale=v.config.length_scale / speed)
        rate = v.config.sample_rate
        audio, timed, samples = [], [], 0
        for chunk in v.synthesize(sentence, syn_config=config, include_alignments=True):
            at = samples
            for a in chunk.phoneme_alignments or []:
                timed.append((a.phoneme, at / rate, (at + a.num_samples) / rate))
                at += a.num_samples
            timed.append((" ", at / rate, at / rate))
            audio.append(chunk.audio_float_array)
            samples += len(chunk.audio_float_array)
        joined = np.concatenate(audio) if audio else np.zeros(0, dtype=np.float32)
        words = align.from_phonemes(
            sentence, timed, lambda w: "".join("".join(x) for x in v.phonemize(w)), samples / rate
        )
        self.sample_rate = rate
        return joined, words


class KokoroTorch:
    name = "kokoro-torch"
    sample_rate = 24000
    default_voice = "af_heart"

    def __init__(self, device="cpu"):
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from kokoro import KModel, KPipeline

        self._base = models_dir() / "kokoro"
        repo = "hexgrad/Kokoro-82M"
        model = KModel(
            repo_id=repo,
            config=str(_need(self._base / "config.json")),
            model=str(_need(self._base / "kokoro-v1_0.pth")),
        ).to(device).eval()
        self._pipes = {c: KPipeline(lang_code=c, repo_id=repo, model=model) for c in "ab"}

    def voices(self):
        return sorted(p.stem for p in (self._base / "voices").glob("[ab]*.pt"))

    def synthesize(self, sentence, voice, speed):
        pipe = self._pipes[voice[0]]
        # "[word](/phonemes/)" is markup to Kokoro; brackets in page text are not.
        clean = re.sub(r"[\[\]]", " ", sentence)
        audio, tokens, offset = [], [], 0.0
        for r in pipe(clean, voice=str(_need(self._base / "voices" / f"{voice}.pt")), speed=speed):
            chunk = r.audio.cpu().numpy()
            for t in r.tokens or []:
                shift = lambda x: None if x is None else x + offset
                tokens.append((t.text, shift(t.start_ts), shift(t.end_ts)))
            audio.append(chunk)
            offset += len(chunk) / self.sample_rate
        joined = np.concatenate(audio) if audio else np.zeros(0, dtype=np.float32)
        return joined, align.from_tokens(clean, tokens, offset)


# Only kokoro-int8's model files are in the repository (Git LFS). The others need
# their files downloaded first; see BENCHMARK.md.
DEFAULT_ENGINE = "kokoro-int8"
ENGINES = {
    "kokoro-int8": lambda: KokoroOnnx("kokoro-v1.0.int8.onnx"),
    "kokoro": KokoroOnnx,
    "piper": Piper,
    "kokoro-torch": KokoroTorch,
}
