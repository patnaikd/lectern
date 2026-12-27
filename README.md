# lectern

Reads web pages aloud with a local voice model (Kokoro-82M), highlighting the sentence or paragraph and
the word being spoken. A CLI runs a server on your own machine; a Tampermonkey userscript puts a floating
control bar on the page. No page text leaves your computer.

## Set up (macOS)

You need [uv](https://docs.astral.sh/uv/), Git LFS and [Tampermonkey](https://www.tampermonkey.net/).

```bash
git lfs install
```

```bash
git lfs pull
```

```bash
uv sync
```

```bash
uv run lectern serve
```

Then, with the server running:

1. In Chrome, open `chrome://extensions`, open Tampermonkey's details and turn on **Allow User Scripts**
   (older Chrome: turn on Developer mode).
2. Open <http://127.0.0.1:7788/lectern.user.js> and accept Tampermonkey's install screen.
3. In another terminal, run the command below. It opens your reading history and pairs the userscript with
   the server. Do this once after installing.

```bash
uv run lectern open
```

## Use

The history page says whether the userscript is running. On other pages, a 🔊 Lectern button sits at the bottom right of each page. It opens the bar:

| Control | What it does |
|---|---|
| ▶ / ⏸ (or Alt+R) | Play from the selected text, or the top; pause |
| ⏮ ⏭ ⏹ | Previous sentence, next sentence, stop |
| speed, voice | Change at any time |
| Sentence / Paragraph | What the lighter highlight covers |
| Pick | Click a sentence to start reading there |
| History | Open the reading history page |

The history page lists what you have read. **Resume** opens the page in a new window and jumps to the
sentence you were on. Browsers usually block sound in a new window until you click, so press ▶.

## Commands

| Command | |
|---|---|
| `lectern serve [--engine E] [--voice V] [--port N]` | Run the server (port 7788) |
| `lectern open [--print-url]` | Open the history page and pair the userscript |
| `lectern history` | List what you have read |
| `lectern say "text" [--voice V] [--out file.wav]` | Speak some text |

Run them with `uv run`. If you change `--port`, reinstall the userscript from the new address.

## Privacy and security

- History and an access token are kept in `~/.lectern/`, readable only by you.
- The server listens on `127.0.0.1` only, checks the `Host` and `Origin` headers, sends no CORS headers and
  requires the token on every API call, so other websites cannot read your history or use the server.
- The URL that `lectern open` uses contains the token. Do not share it. To change the token, delete
  `~/.lectern/token`, restart the server and run `lectern open` again.
- Other programs running as your user can read `~/.lectern/`.

## Engines

The default is `kokoro-int8` (model files in `models/kokoro/`, through Git LFS). `kokoro` (full precision),
`piper` and `kokoro-torch` also work once you download their files; see [BENCHMARK.md](BENCHMARK.md). For the
last two add the extra, for example `uv run --extra piper lectern serve --engine piper`. To add an engine,
add a class in [lectern/engines.py](lectern/engines.py).

`kokoro-torch` shares a module folder with a package the default engine uses. If `uv sync` afterwards leaves
`missing dependency phonemizer`, run `uv sync --reinstall-package phonemizer`.

## Known limits

- Word times come from the model's phoneme timings mapped back to words. A few words get an estimated time.
- English only.
- Text in iframes, PDFs, `pre` blocks and page shadow roots is not read.
- Highlighting needs a browser with the CSS Custom Highlight API (current Chrome has it).

## Tests

```bash
uv run pytest
```

```bash
uv run --with playwright python tests/e2e_browser.py
```

The second drives the installed Google Chrome with stand-ins for Tampermonkey's functions.
