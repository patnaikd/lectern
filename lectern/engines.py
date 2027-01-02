"""The speech engine: Kokoro-82M on ONNX Runtime, with the one voice, af_heart.

An engine has `name`, `sample_rate` and
`synthesize(sentence, speed) -> (float32 mono audio, words)`, where words is
[{"s", "e", "t0", "t1"}]: character offsets in the sentence and seconds.
"""
import os
from pathlib import Path

from . import align

VOICE = "af_heart"
# float16 is in every clone. int8 is an optional download (see .lfsconfig).
MODELS = {"kokoro-fp16": "kokoro-v1.0.fp16.onnx", "kokoro-int8": "kokoro-v1.0.int8.onnx"}
DEFAULT_ENGINE = "kokoro-fp16"


def models_dir():
    return Path(os.environ.get("LECTERN_MODELS") or Path(__file__).resolve().parent.parent / "models")


def _need(path):
    pull = f'git lfs pull --include="models/kokoro/{path.name}" --exclude=""'
    if not path.exists():
        raise FileNotFoundError(f"model file not found: {path}. Run: {pull}")
    if path.stat().st_size < 1024 and path.read_bytes().startswith(b"version https://git-lfs"):
        raise FileNotFoundError(f"{path} is not downloaded yet. Run: git lfs install && {pull}")
    return path


class KokoroOnnx:
    sample_rate = 24000

    def __init__(self, name=DEFAULT_ENGINE):
        import onnxruntime
        from kokoro_onnx import Kokoro

        # Errors only. Loading float16 on a CPU warns dozens of times that a node cannot be
        # constant folded. That is a skipped optimization, and it filled the service log.
        onnxruntime.set_default_logger_severity(3)

        self.name = name
        base = models_dir() / "kokoro"
        self._k = Kokoro(str(_need(base / MODELS[name])), str(_need(base / "voices-v1.0.bin")))

    def synthesize(self, sentence, speed):
        while True:
            try:
                audio, rate, timings = self._k.create_timed(sentence, voice=VOICE, speed=speed, lang="en-us")
                break
            except ValueError:   # the model can fail on some short sentences when sped up
                if speed <= 1.0:
                    raise
                speed = max(1.0, round(speed - 0.1, 2))
        words = align.from_phonemes(
            sentence,
            [(t.phoneme, t.start, t.end) for t in timings],
            lambda w: self._k.tokenizer.phonemize(w, "en-us"),
            len(audio) / rate,
        )
        return audio, words


ENGINES = {name: lambda name=name: KokoroOnnx(name) for name in MODELS}
