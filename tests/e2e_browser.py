"""End-to-end check in a real browser (installed Google Chrome, headless, throwaway profile).

The userscript runs with stand-ins for the GM_* functions: requests are made by this
script, outside the page, as an extension would. It does not test Tampermonkey itself.

usage: uv run --with playwright python tests/e2e_browser.py [screenshot-dir]
"""
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

os.environ["LECTERN_HOME"] = tempfile.mkdtemp()
from lectern import store  # noqa: E402
from lectern.engines import DEFAULT_ENGINE, ENGINES  # noqa: E402
from lectern.server import App, make_server  # noqa: E402

ARTICLE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>A test article</title></head><body>
<nav>Home | About</nav><article>
<h1>The reading room<span class="mw-editsection">[edit]</span></h1>
<figure><figcaption>A photo caption that must not be read.</figcaption></figure>
<table class="infobox"><tr><th>Opened</th><td>1905 and not to be read.</td></tr></table>
<p>The library closes at nine tonight. Please bring your <em>books</em> to the front desk before then.</p>
<p>Reading aloud changes how a text feels. Dr. Ali's team counted 42 pages 😀 in an hour. That is <a href="#x">quite a lot</a>
of pages for one afternoon, and nobody had expected it.</p>
<p>A third paragraph gives the reader somewhere to resume. It ends the article.</p>
<ol class="references"><li>A citation that must not be read.</li></ol>
</article><footer>Footer text that must not be read.</footer></body></html>"""
# the parts of Google's mobile view that matter: title bar, footnote mark, footnote text
DOC_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>A test document</title></head><body>
<div>Title bar that must not be read.</div><div class="doc-container"><div class="doc">
<p><span>The first paragraph of the document.</span><sup><a id="ftnt_ref1" href="#ftnt1">[1]</a></sup></p>
<h2 id="h.abc123"><span>A second heading</span></h2><p><span>Words under the second heading.</span></p>
<hr><div><p><a id="ftnt1" href="#ftnt_ref1">[1]</a><span> A footnote that must not be read.</span></p></div>
</div></div></body></html>"""
STRICT = "default-src 'none'; script-src 'none'; style-src 'none'; media-src 'none'; connect-src 'none'"


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        if self.path.startswith("/strict"):
            self.send_header("Content-Security-Policy", STRICT)
        self.end_headers()
        self.wfile.write(ARTICLE.encode())


def serve(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_address[1]


def extension_request(options):
    """What GM_xmlhttpRequest does, minus the browser extension."""
    request = urllib.request.Request(options["url"], method=options["method"], headers=options.get("headers") or {},
                                     data=options["data"].encode() if options.get("data") else None)
    try:
        with urllib.request.urlopen(request, timeout=60) as r:
            return {"status": r.status, "responseText": r.read().decode()}
    except urllib.error.HTTPError as e:
        return {"status": e.code, "responseText": e.read().decode()}


def main():
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp())
    shots.mkdir(parents=True, exist_ok=True)
    engine = ENGINES[os.environ.get("LECTERN_ENGINE", DEFAULT_ENGINE)]()
    port = serve(make_server(App(engine, store.History(), store.token()), 0))
    site = f"http://127.0.0.1:{serve(ThreadingHTTPServer(('127.0.0.1', 0), Site))}"
    server = f"http://127.0.0.1:{port}"
    script = urllib.request.urlopen(f"{server}/lectern.user.js").read().decode()
    storage, requests, tabs = {}, [], []

    def gm_open(_, url):
        tabs.append(url)

    def gm_get(_, key, default):
        return storage.get(key, default)

    def gm_set(_, key, value):
        storage[key] = value

    def gm_delete(_, key):
        storage.pop(key, None)

    def gm_xhr(_, options):
        requests.append(options["url"])
        return extension_request(options)

    shim = """
      window.GM_getValue = (k, d) => window.__get(k, d === undefined ? null : d);
      window.GM_setValue = (k, v) => window.__set(k, v);
      window.GM_deleteValue = (k) => window.__delete(k);
      window.GM_addStyle = () => { window.__usedAddStyle = true; };
      window.GM_openInTab = (u) => window.__open(u);
      window.GM_xmlhttpRequest = (o) => window.__xhr({method: o.method, url: o.url, headers: o.headers, data: o.data || null})
        .then(o.onload, o.onerror);
      window.__violations = [];
      addEventListener("securitypolicyviolation", (e) => window.__violations.push(e.violatedDirective));
      const attach = Element.prototype.attachShadow;   // let the test reach the closed control bar
      Element.prototype.attachShadow = function (o) { const root = attach.call(this, o); this.__shadow = root; return root; };
    """
    run_script = "if (window === top) addEventListener('DOMContentLoaded', () => {\n" + script + "\n});"
    failures = []

    def check(name, ok, detail=""):
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
        if not ok:
            failures.append(name)

    highlighted = """(name) => { const h = CSS.highlights.get(name); return h ? [...h].map(String).join("") : null; }"""

    def until(pg, expression, timeout=20):
        """page.wait_for_function uses eval, which the strict CSP forbids."""
        end = time.time() + timeout
        while not pg.evaluate(expression):
            if time.time() > end:
                raise TimeoutError(expression)
            time.sleep(0.05)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(viewport={"width": 1100, "height": 750})
        for name, fn in (("__get", gm_get), ("__set", gm_set), ("__delete", gm_delete), ("__xhr", gm_xhr), ("__open", gm_open)):
            context.expose_binding(name, fn)
        context.add_init_script(shim)
        context.add_init_script(run_script)
        errors = []
        context.on("page", lambda pg: pg.on("pageerror", lambda e: errors.append(str(e))))

        landing = context.new_page()
        landing.goto(f"{server}/#token={store.token()}")
        until(landing, "document.getElementById('status').textContent.includes('Nothing read')")
        check("history page signs in from the URL fragment", "token" not in landing.url)
        check("userscript pairs itself from the history page", storage.get("token") == store.token())
        until(landing, "document.getElementById('script').textContent.startsWith('✓')")
        check("history page reports the userscript is running", True)

        page = context.new_page()
        page.goto(f"{site}/strict")
        bar = lambda title: page.locator(f"#lectern-host button[title='{title}']")
        page.wait_for_selector("#lectern-host", state="attached")
        bar_js = "(sel) => document.getElementById('lectern-host').__shadow.querySelector(sel)"
        click = lambda title: page.evaluate_handle(bar_js, f"button[title='{title}']").as_element().click()
        click("Open Lectern")
        position = lambda: page.evaluate_handle(bar_js, "button[title='Play or pause (Alt+R)']").as_element().bounding_box()["x"]
        before_play = position()
        click("Play or pause (Alt+R)")
        until(page, "CSS.highlights.has('lectern-word')")
        check("buttons stay put as the status loads", position() == before_play, f"{before_play} -> {position()}")
        check("plays and highlights on a strict-CSP page", True)
        seen = []
        for _ in range(60):
            word = page.evaluate(highlighted, "lectern-word")
            if word and (not seen or seen[-1] != word):
                seen.append(word)
            time.sleep(0.05)
        # The stand-in request blocks this script while the server synthesizes, and the audio plays on, so a
        # slower model can be past any particular word or sentence by now: check order, not which ones.
        spoken_text = " ".join(page.inner_text("article").split())
        at = 0
        for word in seen:
            at = spoken_text.find(word, at)
            if at < 0:
                break
        check("word highlight advances in order", len(seen) > 2 and at >= 0, " ".join(seen[:8]))
        first_sentence = page.evaluate(highlighted, "lectern-sentence")
        until(page, f"![null, {json.dumps(first_sentence)}].includes((() => {{ const h = CSS.highlights.get('lectern-sentence'); return h ? [...h].map(String).join('') : null; }})())")
        check("advances sentence by sentence", True)
        until(page, "CSS.highlights.has('lectern-word')")
        page.screenshot(path=str(shots / "highlight.png"))
        bg = page.evaluate("getComputedStyle(document.querySelector('p'), '::highlight(lectern-word)').backgroundColor")
        check("highlight style applies despite style-src 'none'", bg == "rgb(255, 196, 0)", bg)
        check("no CSP violations", page.evaluate("window.__violations") == [], str(page.evaluate("window.__violations")))
        check("page DOM is not rewritten", page.evaluate("document.querySelectorAll('article span:not(.mw-editsection), article mark').length") == 0)

        # walk to the third paragraph, then stop
        for _ in range(12):
            text = page.evaluate(highlighted, "lectern-sentence") or ""
            if text.startswith("A third paragraph"):
                break
            click("Next sentence")
            time.sleep(0.15)
        time.sleep(1.5)
        spoken = page.evaluate(highlighted, "lectern-sentence")
        click("Stop")
        time.sleep(0.5)
        entry = store.History().list()[0]
        check("saves where you are", entry["anchor"] == spoken and entry["url"] == f"{site}/strict",
              f"{entry['anchor']!r} {entry['position']}/{entry['total']}")
        check("skips nav and footer", entry["total"] == 8, f"{entry['total']} sentences")

        # highlight offsets on the emoji sentence (server counts code points)
        click("Play or pause (Alt+R)")
        for _ in range(8):
            if (page.evaluate(highlighted, "lectern-sentence") or "").startswith("Dr. Ali"):
                break
            click("Previous sentence")
            time.sleep(0.15)
        until(page, "CSS.highlights.has('lectern-word')")
        words = []
        for _ in range(100):
            word = page.evaluate(highlighted, "lectern-word")
            if word and word not in words:
                words.append(word)
            if not (page.evaluate(highlighted, "lectern-sentence") or "").startswith("Dr. Ali"):
                break
            time.sleep(0.05)
        check("word offsets survive emoji and abbreviations", {"Ali's", "pages", "hour."} <= set(words), " ".join(words))
        click("Stop")

        # the other controls
        sentence = lambda: page.evaluate(highlighted, "lectern-sentence") or ""
        status_js = "document.getElementById('lectern-host').__shadow.querySelector('.status').textContent"
        click("Read from the sentence I click")
        page.mouse.click(*page.evaluate("""() => { const r = new Range(), t = document.querySelector('em').firstChild;
            r.selectNodeContents(t); const b = r.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; }"""))
        until(page, "CSS.highlights.has('lectern-word')")
        check("Pick starts at the clicked sentence", sentence().startswith("Please bring"), sentence())
        click("Play or pause (Alt+R)")
        time.sleep(0.3)
        frozen = page.evaluate(highlighted, "lectern-word")
        time.sleep(1.5)
        check("Pause holds the word", page.evaluate(highlighted, "lectern-word") == frozen, frozen)
        page.keyboard.press("Alt+r")
        time.sleep(1.5)
        check("Alt+R resumes", page.evaluate(highlighted, "lectern-word") != frozen)
        click("Highlight the sentence or the paragraph")
        check("paragraph mode highlights the whole paragraph", sentence().startswith("The library") and sentence().endswith("before then."), sentence())
        click("Highlight the sentence or the paragraph")
        before = len(requests)
        page.evaluate_handle(bar_js, "select[title='Speed']").as_element().select_option("1.5")
        until(page, "CSS.highlights.has('lectern-word')")
        check("speed change re-requests audio", len(requests) > before and storage.get("speed") == 1.5)
        page.evaluate("history.pushState({}, '', '/elsewhere')")
        click("Next sentence")
        check("in-page navigation stops reading", "Page changed" in page.evaluate(status_js), page.evaluate(status_js))
        page.evaluate("history.pushState({}, '', '/strict')")

        # leave the saved spot at the third paragraph again
        store.History().save({**entry})
        page.close()

        # a web page's own script cannot reach the server
        other = context.new_page()
        other.goto(f"{site}/open")
        result = other.evaluate("""async (u) => { const out = [];
            for (const init of [{}, {headers: {"X-Lectern-Token": "guess"}}, {method: "POST", mode: "no-cors", body: "{}"}]) {
              try { const r = await fetch(u + "/api/history", init); out.push(r.type === "opaque" ? "opaque" : r.status); }
              catch { out.push("blocked"); } }
            return out; }""", server)
        check("another site's script cannot read history", result[0] == "blocked" and result[1] == "blocked", str(result))
        other.close()

        landing.bring_to_front()
        landing.reload()
        landing.wait_for_selector("button[data-resume-id]")
        landing.screenshot(path=str(shots / "history.png"))
        with context.expect_page() as opened:
            landing.click("button[data-resume-id]")
        resumed = opened.value
        resumed.wait_for_load_state()
        until(resumed, "window.CSS.highlights.has('lectern-sentence')")
        at = resumed.evaluate(highlighted, "lectern-sentence")
        check("Resume opens a new window at the saved sentence", at == entry["anchor"], repr(at))
        time.sleep(1)
        status = resumed.evaluate("document.getElementById('lectern-host').__shadow.querySelector('.status').textContent")
        check("resumed window plays or asks for a click", status == "Press ▶ to continue" or "/" in status, status)
        resumed.screenshot(path=str(shots / "resumed.png"))

        # Google Docs: the editor only offers the reading view, which is read from the heading in the address
        context.route("https://docs.google.com/**", lambda route: route.fulfill(
            content_type="text/html", body=DOC_PAGE if "/mobilebasic" in route.request.url else "<canvas></canvas>"))
        editor = context.new_page()
        editor.goto("https://docs.google.com/document/u/1/d/abc_-123/edit?tab=t.0#heading=h.abc123")
        editor.wait_for_selector("#lectern-host", state="attached")
        editor.evaluate_handle(bar_js, "button[title='Open a reading view of this document (Alt+R)']").as_element().click()
        editor.wait_for_timeout(500)
        view_url = "https://docs.google.com/document/u/1/d/abc_-123/mobilebasic"
        check("the Google Docs editor opens the reading view", tabs[-1:] == [view_url], str(tabs[-1:]))
        view = context.new_page()
        view.goto(view_url)
        until(view, "window.CSS.highlights.has('lectern-sentence')")
        first = view.evaluate(highlighted, "lectern-sentence")
        check("reading starts at the heading named in the editor", first == "A second heading", repr(first))
        view.evaluate_handle(bar_js, "button[title='Previous sentence']").as_element().click()
        until(view, "[...CSS.highlights.get('lectern-sentence')].map(String).join('').startsWith('The first')")
        time.sleep(1)
        saved = store.History().list()[0]
        check("skips the title bar and footnotes", saved["total"] == 3 and saved["url"] == view_url,
              f"{saved['total']} sentences, {saved['url']}")
        view.close()
        editor.close()

        # local files: an HTML page, and a text file the browser shows as one <pre>
        folder = Path(tempfile.mkdtemp())
        (folder / "page.html").write_text(ARTICLE, encoding="utf-8")
        filler = "".join(f"Filler paragraph number {i} is here.\n\n" for i in range(60))
        (folder / "my notes.txt").write_text(
            "A heading without a period\n\nThis line is wrapped\nby hand. It has two sentences.\n\n"
            + filler + "The very last paragraph.\n", encoding="utf-8")
        storage["speed"] = 1   # normal speed for the local file checks
        local = context.new_page()
        play_button = "button[title='Play or pause (Alt+R)']"
        for name in ("page.html", "my notes.txt"):
            local.goto((folder / name).as_uri())
            local.wait_for_selector("#lectern-host", state="attached")
            local.keyboard.press("Alt+r")
            until(local, "CSS.highlights.has('lectern-word')")
            check(f"reads a local file: {name}", True)
            if name.endswith(".html"):
                local.evaluate_handle(bar_js, "button[title='Stop']").as_element().click()
        first = local.evaluate(highlighted, "lectern-sentence")
        check("a blank line ends a paragraph in a text file", first == "A heading without a period", repr(first))
        local.evaluate_handle(bar_js, "button[title='Next sentence']").as_element().click()
        until(local, "[...CSS.highlights.get('lectern-sentence')].map(String).join('').startsWith('This')")
        second = local.evaluate(highlighted, "lectern-sentence")
        check("a hand-wrapped line does not end a sentence", " ".join(second.split()) == "This line is wrapped by hand.", repr(second))
        local.evaluate_handle(bar_js, "button[title='Read from the sentence I click']").as_element().click()
        local.evaluate("scrollTo(0, document.body.scrollHeight)")
        local.mouse.click(*local.evaluate("""() => { const t = document.querySelector('pre').firstChild, r = new Range();
            const i = t.data.indexOf('very last'); r.setStart(t, i); r.setEnd(t, i + 4);
            const b = r.getBoundingClientRect(); return [b.x + b.width / 2, b.y + b.height / 2]; }"""))
        until(local, "CSS.highlights.has('lectern-word')")
        time.sleep(0.5)
        entry = store.History().list()[0]
        check("saves a local file with its name as title",
              entry["url"] == (folder / "my notes.txt").as_uri() and entry["title"] == "my notes.txt"
              and entry["anchor"] == "The very last paragraph.", f"{entry['url']} {entry['title']!r} {entry['anchor']!r}")
        local.evaluate_handle(bar_js, "button[title='Stop']").as_element().click()
        local.close()

        landing.bring_to_front()
        landing.reload()
        landing.wait_for_selector("button[data-resume-id]")
        landing.click(f"button[data-resume-url='{entry['url']}']")
        landing.wait_for_timeout(500)   # unlike sleep, this lets the stand-ins answer
        check("Resume asks the extension to open a local file", tabs[-1:] == [entry["url"]], str(tabs))
        resumed = context.new_page()
        resumed.goto(entry["url"])
        until(resumed, "window.CSS.highlights.has('lectern-sentence')")
        at = resumed.evaluate(highlighted, "lectern-sentence")
        in_view = resumed.evaluate("""() => { const b = [...CSS.highlights.get('lectern-sentence')][0].getBoundingClientRect();
            return b.top >= 0 && b.bottom <= innerHeight; }""")
        check("Resume finds the place in a local file and scrolls to it", at == entry["anchor"] and in_view, repr(at))
        check("no script errors", not errors, "; ".join(errors))
        browser.close()

    print(f"screenshots in {shots}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
