"""Server security, history and word alignment, with a fake engine (no models needed)."""
import http.client
import json
import threading

import numpy as np
import pytest

from lectern import align, store
from lectern.server import App, make_server


class FakeEngine:
    name, sample_rate = "fake", 8000

    def synthesize(self, sentence, speed):
        audio = np.zeros(800, dtype=np.float32)
        return audio, align.fill(align.word_spans(sentence), [None] * len(align.word_spans(sentence)), 0.1)


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("LECTERN_HOME", str(tmp_path))
    s = make_server(App(FakeEngine(), store.History(), store.token()), 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s
    s.shutdown()
    s.server_close()


def call(server, method, path, body=None, token=True, host=None, origin=None, content_type="application/json"):
    port = server.server_address[1]
    headers = {"Host": host or f"127.0.0.1:{port}"}
    if token:
        headers["X-Lectern-Token"] = store.token() if token is True else token
    if origin:
        headers["Origin"] = origin
    if body is not None:
        headers["Content-Type"] = content_type
        body = json.dumps(body)
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    c.request(method, path, body=body, headers=headers)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, dict(r.getheaders()), data


def test_binds_loopback_only(server):
    assert server.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("path", ["/api/history", "/api/config", "/api/history/1"])
def test_api_needs_token(server, path):
    assert call(server, "GET", path, token=False)[0] == 401
    assert call(server, "GET", path, token="wrong")[0] == 401


def test_rejects_other_hosts_and_origins(server):
    assert call(server, "GET", "/api/history", host="evil.example")[0] == 403
    assert call(server, "GET", "/", host="evil.example:7788", token=False)[0] == 403
    assert call(server, "GET", "/api/history", origin="https://evil.example")[0] == 403
    assert call(server, "GET", "/api/history", origin="null")[0] == 403
    assert call(server, "GET", "/api/history", origin="chrome-extension://abc")[0] == 200


def test_no_cors_and_locked_down_page(server):
    status, headers, _ = call(server, "OPTIONS", "/api/history", token=False)
    assert status == 501 and "Access-Control-Allow-Origin" not in headers
    status, headers, body = call(server, "GET", "/", token=False)
    assert status == 200 and "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert store.token().encode() not in body
    _, _, script = call(server, "GET", "/lectern.user.js", token=False)
    assert b"__PORT__" not in script and store.token().encode() not in script


def test_static_paths_cannot_escape(server):
    assert call(server, "GET", "/../cli.py")[0] == 404
    assert call(server, "GET", "/%2e%2e/cli.py")[0] == 404


def test_favicon_is_served_and_allowed(server):
    status, headers, body = call(server, "GET", "/favicon.svg", token=False)
    assert status == 200 and headers["Content-Type"] == "image/svg+xml" and body.startswith(b"<svg")
    _, headers, page = call(server, "GET", "/", token=False)
    assert b'href="/favicon.svg"' in page and "img-src 'self'" in headers["Content-Security-Policy"]


def test_one_voice_and_an_old_userscript_still_works(server):
    assert json.loads(call(server, "GET", "/api/config")[2])["voices"] == ["af_heart"]
    assert call(server, "POST", "/api/tts", {"text": "Hi.", "voice": "bf_emma"})[0] == 200


def test_secrets_are_owner_only(server, tmp_path):
    assert (tmp_path / "token").stat().st_mode & 0o077 == 0
    assert (tmp_path / "history.db").stat().st_mode & 0o077 == 0


def test_history_round_trip(server):
    entry = {"url": "https://example.com/a", "title": "A", "block": 1, "sentence": 2,
             "anchor": "Hi.", "position": 3, "total": 9}
    status, _, data = call(server, "POST", "/api/history", entry)
    first = json.loads(data)["id"]
    _, _, data = call(server, "POST", "/api/history", {**entry, "position": 4})
    assert status == 200 and json.loads(data)["id"] == first
    _, _, data = call(server, "GET", "/api/history")
    assert [r["position"] for r in json.loads(data)] == [4]
    assert call(server, "DELETE", f"/api/history/{first}")[0] == 200
    assert call(server, "GET", f"/api/history/{first}")[0] == 404


@pytest.mark.parametrize("bad", [{"url": "javascript:alert(1)"}, {"url": "file://otherhost/share/a.txt"},
                                 {"url": "https://a.test", "position": -1}, {"url": 5}])
def test_history_rejects_bad_input(server, bad):
    assert call(server, "POST", "/api/history", bad)[0] == 400


def test_history_accepts_local_files(server):
    assert call(server, "POST", "/api/history", {"url": "file:///Users/me/notes.txt"})[0] == 200


def test_tts_and_limits(server):
    status, _, data = call(server, "POST", "/api/tts", {"text": "Hello there."})
    out = json.loads(data)
    assert status == 200 and out["rate"] == 8000 and len(out["words"]) == 2 and out["pcm"]
    assert call(server, "POST", "/api/tts", {"text": "x" * 2001})[0] == 400
    assert call(server, "POST", "/api/tts", {"text": "hi", "speed": 9})[0] == 400
    assert call(server, "POST", "/api/tts", {"text": "hi"}, content_type="text/plain")[0] == 400
    assert json.loads(call(server, "POST", "/api/tts", {"text": "..."})[2])["pcm"] == ""


def test_phoneme_alignment_interpolates_unmatched_words():
    sentence = "aa zz bb"
    timed = [("a", 0.0, 0.1), ("a", 0.1, 0.2), (" ", 0.2, 0.3), ("q", 0.3, 0.6), (" ", 0.6, 0.7), ("b", 0.7, 0.8), ("b", 0.8, 0.9)]
    words = align.from_phonemes(sentence, timed, lambda w: w, 1.0)
    assert [(w["s"], w["e"]) for w in words] == [(0, 2), (3, 5), (6, 8)]
    assert words[1]["t0"] == pytest.approx(0.2) and words[1]["t1"] == pytest.approx(0.7)
