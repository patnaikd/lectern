// ==UserScript==
// @name         Lectern
// @namespace    lectern.local
// @version      0.1.3
// @description  Read pages aloud with a local TTS server, highlighting as it goes
// @match        http://*/*
// @match        https://*/*
// @match        file:///*
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_deleteValue
// @grant        GM_addStyle
// @grant        GM_openInTab
// @connect      127.0.0.1
// @noframes
// @run-at       document-idle
// @updateURL    http://127.0.0.1:__PORT__/lectern.user.js
// @downloadURL  http://127.0.0.1:__PORT__/lectern.user.js
// ==/UserScript==

// Audio is played with Web Audio from bytes fetched by GM_xmlhttpRequest, and text is
// highlighted with the CSS Custom Highlight API, so a page's CSP does not apply to
// either and the page's DOM is not rewritten.
(async function () {
  "use strict";
  const SERVER = "http://127.0.0.1:__PORT__";
  const PENDING_MS = 120000;

  // ---- on the Lectern history page: pair, and note which entry is being resumed ----
  if (location.origin === SERVER || location.origin === SERVER.replace("127.0.0.1", "localhost")) {
    const token = localStorage.getItem("lecternToken");
    if (token) await GM_setValue("token", token);
    document.documentElement.dataset.lecternScript = token ? "paired" : "unpaired";   // shown by the page
    document.addEventListener("click", (event) => {
      const button = event.isTrusted && event.target.closest("[data-resume-id]");
      if (!button) return;
      const url = button.dataset.resumeUrl;
      const saved = GM_setValue("pending", { id: Number(button.dataset.resumeId), url, at: Date.now() });
      if (!url.startsWith("file:")) return;
      event.stopPropagation();   // a web page may not open a local file, so the extension does
      Promise.resolve(saved).then(() => GM_openInTab(url, { active: true }));
    }, true);
    return;
  }

  // ---- server ----
  async function api(method, path, body) {
    const token = await GM_getValue("token", "");
    return new Promise((resolve, reject) => {
      GM_xmlhttpRequest({
        method,
        url: SERVER + path,
        anonymous: true,
        timeout: 60000,
        headers: { "X-Lectern-Token": token, ...(body ? { "Content-Type": "application/json" } : {}) },
        data: body ? JSON.stringify(body) : undefined,
        onload: (r) => {
          if (r.status === 401) return reject(new Error("Not paired: run `lectern open`"));
          if (r.status !== 200) return reject(new Error(`Server error ${r.status}`));
          try { resolve(JSON.parse(r.responseText)); } catch (e) { reject(e); }
        },
        onerror: () => reject(new Error("No server: run `lectern serve`")),
        ontimeout: () => reject(new Error("Server timed out")),
      });
    });
  }

  function pageKey(href) {
    const u = new URL(href);
    for (const k of [...u.searchParams.keys()]) if (k.startsWith("utm_")) u.searchParams.delete(k);
    if (!/^#[\/!]/.test(u.hash)) u.hash = "";   // keep only hash-router fragments
    return u.href;
  }

  // ---- reading the page ----
  const SKIP = [
    "nav,aside,footer,script,style,noscript,template,svg,math,button,select,textarea,input,pre",
    "[aria-hidden='true'],[contenteditable='true'],[role='navigation'],[role='complementary'],#lectern-host",
    "figcaption,.thumbcaption",                       // picture captions
    "table:has(th),.infobox,.navbox,.sidebar,.toc",   // data tables and boxes; layout tables stay readable
    ".mw-editsection,sup.reference,.catlinks",        // "[edit]", citation marks, category links
    ".reflist,.references,.refbegin,[role='doc-bibliography'],[role='doc-endnotes']",
  ].join(",");
  const ABBREVIATION = /\b(Dr|Mr|Mrs|Ms|Prof|St|vs|etc|e\.g|i\.e|No|Fig)\.\s*$/;
  const hasWord = (s) => /[\p{L}\p{N}]/u.test(s);
  // The browser shows a text file as one <pre>: read it, taking blank lines as paragraph breaks.
  const PLAIN_TEXT = ["text/plain", "text/markdown"].includes(document.contentType);
  const BLANK_LINE = /\n[^\S\n]*\n/y;

  function pickRoot() {
    let best = null;
    for (const el of document.querySelectorAll("article, main, [role='main']")) {
      if (!best || el.innerText.length > best.innerText.length) best = el;
    }
    return best && best.innerText.length > 400 ? best : document.body;
  }

  function extractBlocks() {
    const blocks = [];
    let current = null;
    const blockOf = (el) => {
      while (el.parentElement && /^(inline|contents|ruby)/.test(getComputedStyle(el).display)) el = el.parentElement;
      return el;
    };
    const add = (ch, node, offset) => {
      if (/\s/.test(ch)) {
        if (!current.text || current.text.endsWith(" ")) return;
        ch = " ";
      }
      current.text += ch;
      current.map.push([node, offset]);
    };
    const walker = document.createTreeWalker(pickRoot(), NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
      acceptNode: (n) => (n.nodeType === 1 && n.matches(SKIP) && !(PLAIN_TEXT && n.tagName === "PRE")
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (node.nodeType === 1) {
        if (node.tagName === "BR" && current && current.map.length) add(" ", ...current.map[current.map.length - 1]);
        continue;
      }
      const parent = node.parentElement;
      if (!parent || !parent.getClientRects().length || getComputedStyle(parent).visibility === "hidden") continue;
      const el = blockOf(parent);
      if (!current || current.el !== el) {
        if (!node.data.trim()) continue;
        current = { el, text: "", map: [] };
        blocks.push(current);
      }
      for (let i = 0; i < node.data.length; i++) {
        if (PLAIN_TEXT) {
          BLANK_LINE.lastIndex = i;
          if (current.text && BLANK_LINE.test(node.data)) current = { el, text: "", map: [] };
          if (!current.text && !/\s/.test(node.data[i]) && blocks[blocks.length - 1] !== current) blocks.push(current);
        }
        add(node.data[i], node, i);
      }
    }
    return blocks.filter((b) => hasWord(b.text));
  }

  function splitSentences(text) {
    const parts = [];
    const segmenter = new Intl.Segmenter(document.documentElement.lang || "en", { granularity: "sentence" });
    for (const { segment, index } of segmenter.segment(text)) {
      const last = parts[parts.length - 1];
      if (last && ABBREVIATION.test(text.slice(last[0], last[1]))) last[1] = index + segment.length;
      else parts.push([index, index + segment.length]);
    }
    const out = [];
    for (let [start, end] of parts) {
      while (end - start > 600) {   // keep requests short: break at a clause, else a space
        const head = text.slice(start, start + 600);
        let cut = Math.max(head.lastIndexOf("; "), head.lastIndexOf(", "), head.lastIndexOf(": "));
        if (cut < 200) cut = head.lastIndexOf(" ");
        cut = cut < 1 ? 600 : cut + 1;
        out.push([start, start + cut]);
        start += cut;
      }
      while (end > start && /\s/.test(text[end - 1])) end--;
      while (start < end && /\s/.test(text[start])) start++;
      if (end > start && hasWord(text.slice(start, end))) out.push([start, end]);
    }
    return out;
  }

  function extract() {
    const list = [];
    extractBlocks().forEach((block, b) => {
      splitSentences(block.text).forEach(([start, end], s) => {
        list.push({ block, b, s, start, end, text: block.text.slice(start, end) });
      });
    });
    return list;
  }

  function rangeOf(block, start, end) {
    const range = new Range();
    range.setStart(block.map[start][0], block.map[start][1]);
    range.setEnd(block.map[end - 1][0], block.map[end - 1][1] + 1);
    return range;
  }

  // ---- highlighting ----
  const HIGHLIGHT_CSS = `
    ::highlight(lectern-sentence) { background-color: rgba(255, 196, 0, .28); }
    ::highlight(lectern-word) { background-color: #ffc400; color: #000; }`;

  function addHighlightStyle() {
    try {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(HIGHLIGHT_CSS);
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
    } catch {
      GM_addStyle(HIGHLIGHT_CSS);
    }
  }

  function paint(name, range, priority = 0) {
    if (!window.CSS || !CSS.highlights) return;
    if (!range) return CSS.highlights.delete(name);
    const highlight = new Highlight(range);
    highlight.priority = priority;
    CSS.highlights.set(name, highlight);
  }

  function showSentence(item) {
    paint("lectern-word", null);
    paint("lectern-sentence", state.mode === "paragraph"
      ? rangeOf(item.block, 0, item.block.text.trimEnd().length)
      : rangeOf(item.block, item.start, item.end));
    const box = rangeOf(item.block, item.start, item.end).getBoundingClientRect();
    if (box.top < 60 || box.bottom > innerHeight - 100) reveal(item, "smooth");
  }

  function reveal(item, behavior) {
    // in a text file every block is the same <pre>, so scroll to the sentence itself
    if (!PLAIN_TEXT) return item.block.el.scrollIntoView({ block: "center", behavior });
    const box = rangeOf(item.block, item.start, item.end).getBoundingClientRect();
    scrollBy({ top: box.top + box.height / 2 - innerHeight / 2, behavior });
  }

  // ---- playback ----
  const state = {
    list: [], index: 0, playing: false, paused: false, run: 0, key: "",
    ctx: null, source: null, cache: new Map(),
    speed: await GM_getValue("speed", 1), voice: await GM_getValue("voice", ""),
    mode: await GM_getValue("mode", "sentence"),
  };

  function fetchSentence(i) {
    const { text } = state.list[i];
    const id = `${state.voice}|${state.speed}|${text}`;
    if (!state.cache.has(id)) {
      const request = api("POST", "/api/tts", { text, voice: state.voice || undefined, speed: state.speed });
      request.catch(() => state.cache.delete(id));
      state.cache.set(id, request);
      if (state.cache.size > 12) state.cache.delete(state.cache.keys().next().value);
    }
    return state.cache.get(id);
  }

  function toBuffer(pcm, rate) {
    const bytes = atob(pcm);
    const buffer = state.ctx.createBuffer(1, bytes.length / 2, rate);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < channel.length; i++) {
      const v = bytes.charCodeAt(2 * i) | (bytes.charCodeAt(2 * i + 1) << 8);
      channel[i] = (v > 32767 ? v - 65536 : v) / 32768;
    }
    return buffer;
  }

  function halt() {
    state.run++;   // makes every pending callback stale
    if (state.source) {
      state.source.onended = null;
      state.source.stop();
      state.source = null;
    }
  }

  function save(item) {
    api("POST", "/api/history", {
      url: state.key, title: document.title || fileName(), block: item.b, sentence: item.s,
      anchor: item.text, position: state.index + 1, total: state.list.length,
    }).catch((e) => status(e.message));
  }

  function fileName() {   // text files have no title
    const name = location.pathname.split("/").pop();
    try { return decodeURIComponent(name); } catch { return name; }
  }

  async function playFrom(index) {
    halt();
    if (pageKey(location.href) !== state.key) return stop("Page changed: press ▶ to read it");   // in-page navigation
    const run = state.run;
    state.index = Math.max(0, Math.min(index, state.list.length - 1));
    state.playing = true;
    state.paused = false;
    await state.ctx.resume();
    const item = state.list[state.index];
    if (!item.block.map[item.start][0].isConnected) return start(state.index);   // page re-rendered
    showSentence(item);
    render("Loading…");
    let data;
    try {
      data = await fetchSentence(state.index);
    } catch (e) {
      if (run === state.run) { state.playing = false; render(e.message); }
      return;
    }
    if (run !== state.run) return;
    for (let k = 1; k <= 2; k++) if (state.index + k < state.list.length) fetchSentence(state.index + k).catch(() => {});
    save(item);
    const next = () => {
      if (run !== state.run) return;
      if (state.index + 1 < state.list.length) playFrom(state.index + 1);
      else stop("Finished");
    };
    if (!data.pcm) return next();
    const source = state.ctx.createBufferSource();
    source.buffer = toBuffer(data.pcm, data.rate);
    source.connect(state.ctx.destination);
    source.onended = next;
    state.source = source;
    const startedAt = state.ctx.currentTime;
    source.start();
    render("");

    // server offsets count code points; JavaScript strings count UTF-16 units
    const units = [0];
    for (const ch of item.text) units.push(units[units.length - 1] + ch.length);
    let shown = -1;
    const tick = () => {
      if (run !== state.run) return;
      const t = state.ctx.currentTime - startedAt - (state.ctx.outputLatency || 0);
      let w = shown;
      while (w + 1 < data.words.length && data.words[w + 1].t0 <= t) w++;
      if (w !== shown) {
        shown = w;
        const word = data.words[w];
        paint("lectern-word", rangeOf(item.block, item.start + units[word.s], item.start + units[word.e]), 1);
      }
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }

  function prepare() {
    state.ctx = state.ctx || new AudioContext();
    state.key = pageKey(location.href);
    state.list = extract();
    return state.list.length > 0;
  }

  function selectionIndex(list) {
    const selection = getSelection();
    if (!selection || selection.isCollapsed) return 0;
    return Math.max(0, indexAt(list, selection.anchorNode, selection.anchorOffset));
  }

  function indexAt(list, node, offset) {
    return list.findIndex((item) => {
      const range = rangeOf(item.block, item.start, item.end);
      return range.isPointInRange(node, offset);
    });
  }

  function start(index) {
    halt();
    if (!prepare()) return render("Nothing readable on this page");
    playFrom(index ?? selectionIndex(state.list));
  }

  function toggle() {
    if (!state.playing) {
      // after a stop or a resume, carry on from the same place unless text is selected
      const same = state.list.length && state.key === pageKey(location.href) && getSelection().isCollapsed;
      state.ctx = state.ctx || new AudioContext();
      return same ? playFrom(state.index) : start();
    }
    if (state.paused) { state.paused = false; state.ctx.resume(); }
    else { state.paused = true; state.ctx.suspend(); }
    render("");
  }

  function step(delta) {
    if (state.list.length) playFrom(state.index + delta);
    else start();
  }

  function stop(message = "") {
    halt();
    state.playing = state.paused = false;
    paint("lectern-word", null);
    paint("lectern-sentence", null);
    render(message);
  }

  function pick() {
    render("Click the text to start from");
    addEventListener("click", function onClick(event) {
      if (!event.isTrusted || event.composedPath().includes(host)) return;
      removeEventListener("click", onClick, true);
      event.preventDefault();
      event.stopPropagation();
      const caret = document.caretPositionFromPoint
        ? document.caretPositionFromPoint(event.clientX, event.clientY)
        : null;
      const fallback = caret ? null : document.caretRangeFromPoint(event.clientX, event.clientY);
      const node = caret ? caret.offsetNode : fallback && fallback.startContainer;
      const offset = caret ? caret.offset : fallback && fallback.startOffset;
      halt();
      if (!node || !prepare()) return render("No text there");
      const i = indexAt(state.list, node, offset);
      if (i < 0) return render("No readable text there");
      playFrom(i);
    }, true);
  }

  // ---- floating bar ----
  const host = document.createElement("div");
  host.id = "lectern-host";
  const shadow = host.attachShadow({ mode: "closed" });   // page scripts cannot reach the controls
  const BAR_CSS = `
    :host { all: initial; }
    .bar { position: fixed; right: 16px; bottom: 16px; z-index: 2147483647; display: flex; gap: 4px; align-items: center;
      background: #1f2328; color: #f6f8fa; border-radius: 12px; padding: 6px 8px; font: 13px system-ui, sans-serif;
      box-shadow: 0 4px 16px rgba(0,0,0,.35); max-width: calc(100vw - 32px); flex-wrap: wrap; }
    button, select { font: inherit; color: inherit; background: #30363d; border: 0; border-radius: 8px; padding: 5px 9px; cursor: pointer; }
    button:hover { background: #484f58; }
    .status { padding: 0 6px; max-width: 240px; }
    select[title="Voice"] { width: 11em; }
    .mode { width: 7em; }
    .play { width: 3em; }
    .hidden { display: none; }`;

  function el(tag, props = {}) {
    return Object.assign(document.createElement(tag), props);
  }
  function button(label, title, action) {
    const b = el("button", { textContent: label, title, type: "button" });
    b.setAttribute("aria-label", title);
    b.addEventListener("click", (event) => { event.stopPropagation(); action(); });
    return b;
  }

  const bar = el("div", { className: "bar" });
  const open = button("🔊 Lectern", "Open Lectern", () => expand(true));
  const play = button("▶", "Play or pause (Alt+R)", toggle);
  const speed = el("select", { title: "Speed" });
  for (const v of [0.75, 1, 1.15, 1.3, 1.5, 1.75, 2]) speed.append(el("option", { value: v, textContent: `${v}×` }));
  speed.value = state.speed;
  const voice = el("select", { title: "Voice" });
  const mode = button("", "Highlight the sentence or the paragraph", () => {
    state.mode = state.mode === "sentence" ? "paragraph" : "sentence";
    GM_setValue("mode", state.mode);
    if (state.playing) paint("lectern-sentence", state.mode === "paragraph"
      ? rangeOf(state.list[state.index].block, 0, state.list[state.index].block.text.trimEnd().length)
      : rangeOf(state.list[state.index].block, state.list[state.index].start, state.list[state.index].end));
    render("");
  });
  mode.className = "mode";
  play.className = "play";   // fixed widths, so changing labels do not move anything
  const statusLine = el("span", { className: "status" });
  statusLine.setAttribute("role", "status");
  const controls = [
    statusLine, button("⏮", "Previous sentence", () => step(-1)), play,
    button("⏭", "Next sentence", () => step(1)),
    button("⏹", "Stop", () => stop()), speed, voice, mode,
    button("Pick", "Read from the sentence I click", pick),
    button("History", "Reading history", () => window.open(`${SERVER}/`, "_blank", "noopener")),
    button("✕", "Collapse", () => { stop(); expand(false); }),
  ];
  const restart = () => { state.cache.clear(); if (state.playing) playFrom(state.index); };
  speed.addEventListener("change", () => { state.speed = Number(speed.value); GM_setValue("speed", state.speed); restart(); });
  voice.addEventListener("change", () => { state.voice = voice.value; GM_setValue("voice", state.voice); restart(); });

  let voicesLoaded = false;
  async function loadVoices() {
    if (voicesLoaded) return;
    try {
      const config = await api("GET", "/api/config");
      voice.replaceChildren(...config.voices.map((v) => el("option", { value: v, textContent: v })));
      if (!config.voices.includes(state.voice)) state.voice = config.voice;
      voice.value = state.voice;
      voicesLoaded = true;
    } catch (e) {
      status(e.message);
    }
  }

  function status(text) { statusLine.textContent = text; }
  function render(message) {
    play.textContent = state.playing && !state.paused ? "⏸" : "▶";
    mode.textContent = state.mode === "sentence" ? "Sentence" : "Paragraph";
    status(message || (state.list.length && state.playing ? `${state.index + 1}/${state.list.length}` : ""));
  }
  function expand(yes) {
    bar.replaceChildren(...(yes ? controls : [open]));
    if (yes) loadVoices();
    GM_setValue("expanded", yes);
  }

  try {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(BAR_CSS);
    shadow.adoptedStyleSheets = [sheet];
  } catch {
    shadow.append(el("style", { textContent: BAR_CSS }));
  }
  shadow.append(bar);
  document.documentElement.append(host);
  addHighlightStyle();
  render("");
  expand(await GM_getValue("expanded", false));

  addEventListener("keydown", (event) => {
    if (event.isTrusted && event.altKey && !event.ctrlKey && !event.metaKey && event.code === "KeyR") {
      event.preventDefault();
      expand(true);
      toggle();
    }
  }, true);

  // ---- resume from the history page ----
  async function resume() {
    const pending = await GM_getValue("pending", null);
    if (!pending || Date.now() - pending.at > PENDING_MS || pageKey(pending.url) !== pageKey(location.href)) return;
    await GM_deleteValue("pending");
    let entry;
    try { entry = await api("GET", `/api/history/${pending.id}`); }
    catch (e) { expand(true); return status(e.message); }
    expand(true);
    status("Finding your place…");
    for (let attempt = 0; attempt < 20; attempt++) {   // wait for late-rendering pages
      const list = extract();
      let best = -1;
      list.forEach((item, i) => {
        if (item.text === entry.anchor && (best < 0 || Math.abs(i + 1 - entry.position) < Math.abs(best + 1 - entry.position))) best = i;
      });
      if (best < 0 && attempt === 19 && list.length) best = Math.min(entry.position - 1, list.length - 1);
      if (best >= 0) {
        Object.assign(state, { list, index: best, key: pageKey(location.href) });
        showSentence(list[best]);
        reveal(list[best]);
        // Browsers usually block sound until you interact with the new window.
        state.ctx = state.ctx || new AudioContext();
        await Promise.race([state.ctx.resume(), new Promise((r) => setTimeout(r, 300))]);
        if (state.ctx.state === "running") return playFrom(best);
        return status("Press ▶ to continue");
      }
      await new Promise((r) => setTimeout(r, 500));
    }
    status("Could not find your place");
  }
  resume();
})();
