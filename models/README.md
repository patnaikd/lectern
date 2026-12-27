# Model files

Stored with Git LFS. From the
[kokoro-onnx release `model-files-v1.1`](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1):

| File | Bytes | SHA-256 |
|---|---|---|
| `kokoro/kokoro-v1.0.int8.onnx` | 114119327 | `ae315a79b623f244700e4afb9246c46a26066782e049ba174bf3ba433970ee9c` |
| `kokoro/voices-v1.0.bin` | 28214398 | `bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d` |

The model and voices are [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) by hexgrad, licensed
under the Apache License 2.0 (copy in [`LICENSE`](../LICENSE)).

Both files are modified from the original: kokoro-onnx (thewh1teagle) converted the PyTorch model to
ONNX and quantized it to int8, and repackaged the voices into one file. Lectern redistributes them as
published in that release, without further changes.
