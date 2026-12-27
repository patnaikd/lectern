"use strict";
// The token arrives in the URL fragment from `lectern open`. It is kept in this
// origin's localStorage, where the userscript also picks it up (pairing).
(() => {
  const fromHash = new URLSearchParams(location.hash.slice(1)).get("token");
  if (fromHash) {
    localStorage.setItem("lecternToken", fromHash);
    history.replaceState(null, "", location.pathname);
  }
})();

const statusLine = document.getElementById("status");
const list = document.getElementById("list");

async function api(path, options = {}) {
  const res = await fetch(path, { ...options, headers: { "X-Lectern-Token": localStorage.getItem("lecternToken") || "" } });
  if (res.status === 401) throw new Error("Not signed in. Run `lectern open` in a terminal.");
  if (!res.ok) throw new Error(`Server answered ${res.status}`);
  return res.json();
}

// Titles, URLs and text come from web pages: only ever set them as text.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function card(entry) {
  const percent = entry.total ? Math.round((100 * entry.position) / entry.total) : 0;
  const resume = el("button", { textContent: "Resume" });
  resume.dataset.resumeId = entry.id;   // read by the userscript before the window opens
  resume.dataset.resumeUrl = entry.url;
  resume.addEventListener("click", () => window.open(entry.url, "_blank", "noopener,noreferrer,width=1100,height=900"));
  const remove = el("button", { textContent: "Remove" });
  const item = el("li", {},
    el("h2", { textContent: entry.title || entry.url }),
    el("div", { className: "url", textContent: entry.url }),
    el("p", { className: "anchor", textContent: entry.anchor ? `“${entry.anchor}”` : "" }),
    el("progress", { max: 100, value: percent, title: `${percent}%` }),
    el("div", { className: "meta", textContent: `${percent}% · last read ${new Date(entry.updated * 1000).toLocaleString()}` }),
    el("div", {}, resume, remove));
  remove.addEventListener("click", async () => {
    if (!confirm("Remove this from your history?")) return;
    await api(`/api/history/${entry.id}`, { method: "DELETE" });
    load();
  });
  return item;
}

async function load() {
  try {
    const entries = await api("/api/history");
    list.replaceChildren(...entries.map(card));
    statusLine.textContent = entries.length ? "" : "Nothing read yet. Open an article and press play.";
  } catch (error) {
    list.replaceChildren();
    statusLine.textContent = error.message;
  }
}

// The userscript marks this page when it runs, so a broken install is visible here.
function reportScript() {
  const state = document.documentElement.dataset.lecternScript;
  document.getElementById("script").textContent =
    state === "paired" ? "✓ Userscript is running and paired. Controls appear on other pages, bottom right (not on this one)."
    : state === "unpaired" ? "Userscript is running but not paired. Run `lectern open` in a terminal."
    : "✗ Userscript is not running. Check that Tampermonkey has “Allow User Scripts” on and Lectern is enabled, then reload.";
}
new MutationObserver(reportScript).observe(document.documentElement, { attributeFilter: ["data-lectern-script"] });
setTimeout(reportScript, 1500);

load();
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
