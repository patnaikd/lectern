"""lectern serve | service | open | history | say"""
import argparse
import os
import sys
import tempfile
import time
import wave
import webbrowser

from . import store
from .engines import DEFAULT_ENGINE

DEFAULT_PORT = 7788


def engine_from(name):
    from .engines import ENGINES

    try:
        return ENGINES[name]()
    except ModuleNotFoundError as e:
        hint = f"uv run --extra {name} lectern ..." if name in ("piper", "kokoro-torch") else "uv sync"
        sys.exit(f"missing dependency {e.name}. Run: {hint}")
    except FileNotFoundError as e:
        sys.exit(str(e))


def serve(args):
    from .server import App, make_server

    engine = engine_from(args.engine)
    if args.voice:
        if args.voice not in engine.voices():
            sys.exit(f"unknown voice. Available: {', '.join(engine.voices())}")
        engine.default_voice = args.voice
    server = make_server(App(engine, store.History(), store.token()), args.port)
    engine.synthesize("Ready.", engine.default_voice, 1.0)  # warm up
    print(f"lectern is serving on http://127.0.0.1:{args.port} with {engine.name} ({engine.default_voice})", flush=True)
    print(f"Install the userscript: http://127.0.0.1:{args.port}/lectern.user.js")
    print("Open your reading history (also pairs the userscript): lectern open")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


def manage_service(args):
    if sys.platform != "darwin":
        sys.exit("lectern service needs macOS. Use: lectern serve")
    from . import service

    if args.action == "install":
        engine_from(args.engine)  # fail here, not in the log, if the engine cannot load
        service.install(args.port, args.engine)
    else:
        getattr(service, args.action)()


def open_history(args):
    # The token travels in the fragment, which is never sent over HTTP.
    url = f"http://127.0.0.1:{args.port}/#token={store.token()}"
    if args.print_url or not webbrowser.open(url):
        print(url)


def history(args):
    rows = store.History().list()
    if not rows:
        print("Nothing read yet.")
    for r in rows:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["updated"]))
        done = round(100 * r["position"] / r["total"]) if r["total"] else 0
        # titles and URLs come from web pages: strip terminal control characters
        clean = lambda s: "".join(c for c in s if c.isprintable())
        print(f"{r['id']:>4}  {when}  {done:>3}%  {clean(r['title'])}\n      {clean(r['url'])}")


def say(args):
    engine = engine_from(args.engine)
    audio, _ = engine.synthesize(args.text, args.voice or engine.default_voice, args.speed)
    path = args.out or os.path.join(tempfile.mkdtemp(), "say.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(engine.sample_rate)
        w.writeframes((audio.clip(-1, 1) * 32767).astype("<i2").tobytes())
    if args.out:
        print(path)
    else:
        os.execvp("afplay", ["afplay", path])


def main(argv=None):
    parser = argparse.ArgumentParser(prog="lectern", description="Read web pages aloud with local TTS models.")
    sub = parser.add_subparsers(dest="command", required=True)
    engines = ["kokoro-int8", "kokoro", "piper", "kokoro-torch"]
    default_engine = os.environ.get("LECTERN_ENGINE", DEFAULT_ENGINE)

    p = sub.add_parser("serve", help="run the localhost server")
    p.add_argument("--engine", choices=engines, default=default_engine)
    p.add_argument("--voice")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.set_defaults(run=serve)

    p = sub.add_parser("service", help="run the server as a macOS service that starts at login")
    p.set_defaults(run=manage_service)
    actions = p.add_subparsers(dest="action", required=True)
    a = actions.add_parser("install", help="install the service and start it")
    a.add_argument("--port", type=int, default=DEFAULT_PORT)
    a.add_argument("--engine", choices=engines, default=default_engine)
    actions.add_parser("restart", help="restart the service")
    actions.add_parser("uninstall", help="stop and remove the service; history is kept")
    actions.add_parser("status", help="say whether the service is running")

    p = sub.add_parser("open", help="open the reading history page")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--print-url", action="store_true", help="print the URL (contains the token)")
    p.set_defaults(run=open_history)

    p = sub.add_parser("history", help="list what you have read")
    p.set_defaults(run=history)

    p = sub.add_parser("say", help="speak some text")
    p.add_argument("text")
    p.add_argument("--engine", choices=engines, default=default_engine)
    p.add_argument("--voice")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--out", help="write a WAV file instead of playing")
    p.set_defaults(run=say)

    args = parser.parse_args(argv)
    args.run(args)


if __name__ == "__main__":
    main()
