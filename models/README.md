# Model files

Stored with Git LFS. From the
[kokoro-onnx release `model-files-v1.1`](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1):

| File | Bytes | SHA-256 | |
|---|---|---|---|
| `kokoro/kokoro-v1.0.fp16.onnx` | 163527961 | `f3a290d384fbb27966d462905c71a46cef9e5fd00516b40df32a0b4afe77ac96` | Default (float16) |
| `kokoro/kokoro-v1.0.int8.onnx` | 114119327 | `ae315a79b623f244700e4afb9246c46a26066782e049ba174bf3ba433970ee9c` | Optional (int8) |
| `kokoro/voices-v1.0.bin` | 522510 | `cae81474b3951af24103bcad252a870fbaf20b4942cee5c57e2f28793d3df1b1` | The `af_heart` voice only |

`.lfsconfig` leaves the int8 model out of clones and pulls. To download it:

```bash
git lfs pull --include="models/kokoro/kokoro-v1.0.int8.onnx" --exclude=""
```

The model and voices are [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) by hexgrad, licensed
under the Apache License 2.0 (copy in [`LICENSE`](../LICENSE)).

All three files are modified from the original. kokoro-onnx (thewh1teagle) converted the PyTorch model to
ONNX, made the float16 and int8 versions, and repackaged the voices into one file. Lectern redistributes the
two model files as published in that release. It changed `voices-v1.0.bin`: the release file (28214398 bytes,
SHA-256 `bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d`) holds 54 voices, and Lectern's
copy is that file with every voice but `af_heart` removed, with `af_heart`'s values unchanged.
