# Lectern

Lectern reads web pages aloud with a voice model that runs on your own computer
([Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M)). It highlights the sentence and the word being
spoken, and remembers where you stopped. No page text leaves your computer.

![A page being read aloud: the current sentence and word are highlighted and the control bar is at the bottom right](docs/images/reading.png)

- **Local.** The voice runs on your computer, with no account or API key.
- **Follows along.** The sentence or paragraph is shaded, and the current word is marked.
- **Picks up where you left off.** A history page lists what you have read, with a Resume button.

It has two parts: a small server you start from a terminal, and a Tampermonkey userscript that adds the
control bar to web pages.

## Set up (macOS)

You need [uv](https://docs.astral.sh/uv/), [Git LFS](https://git-lfs.com/) (the voice model is stored with
it), [Tampermonkey](https://www.tampermonkey.net/) and a current Chrome.

### 1. Get the code and the model

To use Lectern without changing its code, take the [latest files only](#install-the-latest-files-only).
To work on the code, clone with the history:

```bash
git lfs install
```

```bash
git clone https://github.com/patnaikd/lectern.git
```

```bash
cd lectern
```

If you cloned before installing Git LFS, run `git lfs pull` to download the model files.

#### Install the latest files only

A shallow clone downloads the newest version without the git history. Run these instead of the commands above:

```bash
git lfs install
```

```bash
git clone --depth 1 https://github.com/patnaikd/lectern.git
```

```bash
cd lectern
```

To update it later, run these in the `lectern` folder. **They are for people who don't edit the code:
`git reset --hard` throws away your changes to Lectern's files.** Your reading history is not in this folder
and is kept.

```bash
git fetch --depth 1 origin main
```

```bash
git reset --hard origin/main
```

```bash
uv sync
```

If you run Lectern as a service, then run `uv run lectern service restart`.

### 2. Start the server

```bash
uv sync
```

```bash
uv run lectern serve
```

Leave it running, or [run it as a service](#run-it-as-a-service-macos) so that it starts by itself.

### 3. Install the userscript

1. In Chrome, open `chrome://extensions`, open Tampermonkey's details and turn on **Allow User Scripts**
   (older Chrome: turn on Developer mode).
2. Open <http://127.0.0.1:7788/lectern.user.js> and accept Tampermonkey's install screen.
3. To read files on your computer (`file://` pages), open Tampermonkey's details in `chrome://extensions`
   and turn on **Allow access to file URLs**.
4. In another terminal, in the `lectern` folder, run the command below. It opens your reading history and
   pairs the userscript with the server. Do this once after installing.

```bash
uv run lectern open
```

## Run it as a service (macOS)

Instead of keeping a terminal open, you can let macOS run the server. It starts when you log in and starts
again if it stops. Stop `lectern serve` first, then in the `lectern` folder:

```bash
uv run lectern service install
```

Add `--port N` or `--engine kokoro-int8` to change the defaults. To restart it, for example after updating the code:

```bash
uv run lectern service restart
```

```bash
uv run lectern service status
```

To remove it (your reading history and pairing token stay):

```bash
uv run lectern service uninstall
```

The service runs from this folder, so run `install` again if you move it. It writes to
`~/.lectern/service.log`, which holds no page text and no token.

## Use

On any article, local HTML file or plain text file, a Lectern button sits at the bottom right:

<img src="docs/images/button.png" alt="The collapsed Lectern button" width="127">

Click it to open the control bar. While it reads, the number on the left shows which sentence you are on:

<img src="docs/images/bar-playing.png" alt="The control bar while reading: sentence 3 of 7, previous, pause, next, stop, speed, highlight mode, Pick, History and close" width="511">

| Control | What it does |
|---|---|
| ▶ / ⏸ (or Alt+R) | Play from the selected text, or from the top; pause and continue |
| ⏮ ⏭ | Previous sentence, next sentence |
| ⏹ | Stop |
| 1× | Speed, from 0.75× to 2× |
| Sentence / Paragraph | What the lighter highlight covers |
| Pick | Click a sentence on the page to start reading there |
| History | Open the reading history page |
| ✕ | Stop and collapse the bar |

**Google Docs.** The editor draws text in a way scripts cannot read, so on a document the button says
**Read in Lectern** (or press Alt+R). It opens Google's plain reading view of the document in a new tab;
press ▶ there if it does not start by itself. If the editor's address points at a heading, reading starts
there. All document tabs are on the one page. Footnotes and comments are not read.

The history page lists what you have read. **Resume** opens the page in a new window and jumps to the
sentence you were on. Browsers usually block sound in a new window until you click, so press ▶.

## Troubleshooting

| What you see | What to do |
|---|---|
| No Lectern button | Run `uv run lectern open`; the history page says whether the userscript is running. Check **Allow User Scripts** and reload the page. The history page itself has no button. |
| No button on a local file, or Resume does not open it | Turn on **Allow access to file URLs** for Tampermonkey and reload. |
| ``No server: run `lectern serve` `` | Start the server. |
| ``Not paired: run `lectern open` `` | Run `uv run lectern open`. |
| `Press ▶ to continue` | The browser blocked sound until you click. Press ▶. |

## Commands

| Command | |
|---|---|
| `lectern serve [--engine E] [--port N]` | Run the server (port 7788) |
| `lectern service install [--port N] [--engine E]` | Run the server as a macOS service |
| `lectern service restart \| status \| uninstall` | Manage the service |
| `lectern open [--print-url]` | Open the history page and pair the userscript |
| `lectern history` | List what you have read |
| `lectern say "text" [--speed S] [--out file.wav]` | Speak some text |

Run them with `uv run`. If you change `--port`, reinstall the userscript from the new address.

## Privacy and security

- History and an access token are kept in `~/.lectern/`, readable only by you.
- The server listens on `127.0.0.1` only, checks the `Host` and `Origin` headers, sends no CORS headers and
  requires the token on every API call, so other websites cannot read your history or use the server.
- The URL that `lectern open` uses contains the token. Do not share it. To change the token, delete
  `~/.lectern/token`, restart the server and run `lectern open` again.
- Other programs running as your user can read `~/.lectern/`.

## Voice and models

Lectern has one voice, `af_heart` (American English), and two versions of the Kokoro model:

| `--engine` | Download | |
|---|---|---|
| `kokoro-fp16` (default) | 164 MB | float16, closer to the full model |
| `kokoro-int8` | 114 MB | smaller and faster; not downloaded unless you ask |

To use int8, download it, then pass `--engine kokoro-int8` to `serve`, `say` or `service install`:

```bash
git lfs pull --include="models/kokoro/kokoro-v1.0.int8.onnx" --exclude=""
```

[BENCHMARK.md](BENCHMARK.md) records how these compared with other engines that Lectern used to offer.

## Known limits

- Word times come from the model's phoneme timings mapped back to words. A few words get an estimated time.
- English only.
- Text in iframes, PDFs, `pre` blocks (except in plain text files) and page shadow roots is not read.
- Highlighting needs a browser with the CSS Custom Highlight API (current Chrome has it).

## Tests

```bash
uv run pytest
```

```bash
uv run --with playwright python tests/e2e_browser.py
```

The second drives the installed Google Chrome with stand-ins for Tampermonkey's functions.
