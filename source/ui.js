const $ = id => document.getElementById(id);
const ROW = 62;
const DONE = new Set(["saved", "existing"]);
const emptyList = () => ({ name: "", items: [], out: "", project: "", report: "", zip: null, phase: "ready" });
const lists = { file: emptyList(), text: emptyList() };
let tab = "file", filter = "all", home = "", keep = false, workers = 4;
let running = false, stopping = false, zipping = false, zipShare = 0, startedAt = 0, startedWith = 0, frame = 0, follow = false;
const list = () => lists[tab];
let importing = false, choosingHome = false;
const locked = () => running || zipping || importing || choosingHome;
const number = n => n.toLocaleString("en-GB");
const plural = (n, word) => `${number(n)} ${word}${n === 1 ? "" : "s"}`;
const size = b => b >= 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`;

function count(items) {
  const c = { all: items.length, done: 0, failed: 0, waiting: 0, bytes: 0, retry: 0 };
  for (const i of items) {
    if (DONE.has(i.status)) { c.done++; c.bytes += i.size || 0; }
    else if (i.status === "failed") { c.failed++; if (i.usable) c.retry++; }
    else c.waiting++;
  }
  return c;
}

function say(text) { $("message").textContent = text || ""; $("message").parentElement.hidden = !text; }

// ---------- drawing the window ----------

function draw() {
  const l = list(), c = count(l.items), has = c.all > 0, busy = locked();
  for (const t of ["file", "text"]) {
    $("tab-" + t).setAttribute("aria-selected", t === tab);
    $("tab-" + t).tabIndex = t === tab ? 0 : -1;
    $("tab-" + t).disabled = busy;
    $("panel-" + t).hidden = t !== tab;
  }
  $("panel-file").disabled = busy;
  $("panel-text").readOnly = busy;
  for (const b of document.querySelectorAll(".settings button")) b.disabled = busy;

  const file = lists.file;
  $("panel-file").classList.toggle("loaded", !!file.name);
  $("drop-title").textContent = importing ? "Reading file…" : file.name || "Drop a file here";
  $("drop-hint").textContent = importing ? "Looking for links" : file.name ? plural(file.items.length, "unique link") : "Excel, CSV or TXT";
  $("drop-title").title = file.name;
  $("browse").textContent = file.name ? "Replace file" : "Browse files";

  $("out").textContent = l.out.split("\\").slice(-2).join(" \\ ") || home.split("\\").slice(-2).join(" \\ ") || "PDF Downloader folder";
  $("out").title = l.out || home || "PDF Downloader in your user folder";
  $("keep").setAttribute("aria-checked", keep);
  for (const b of $("speed").children) {
    b.setAttribute("aria-checked", +b.textContent === workers);
    b.tabIndex = +b.textContent === workers ? 0 : -1;
  }

  const go = $("go"), todo = c.waiting + c.retry;
  go.classList.toggle("stop", running);
  go.disabled = running ? stopping : busy || (!todo && !c.done) || (tab === "text" && parsing);
  go.querySelector("use").setAttribute("href", running ? "#stop" : !todo && c.done ? "#folder" : "#download");
  go.querySelector("span").textContent = running ? (stopping ? "Stopping…" : "Stop downloads")
    : !has ? "Download PDFs"
    : !todo ? (c.done ? "Open folder" : "Nothing to download")
    : c.waiting && l.phase === "stopped" ? `Continue with ${number(todo)} left`
    : c.waiting ? `Download ${plural(todo, "PDF")}`
    : `Retry ${number(todo)} failed`;

  $("total").textContent = number(c.all);
  $("tools").hidden = !has;
  $("clear").hidden = busy;
  $("empty").hidden = has; $("loaded").hidden = !has;
  if (!has) {
    const looked = tab === "file" ? file.name : $("panel-text").value.trim();
    $("empty-title").textContent = looked ? "No links found" : "Your queue is empty";
    $("empty-text").textContent = looked
      ? "Links should look like https://www.example.com/file.pdf"
      : tab === "file" ? "Import a file or paste links to preview your PDFs before downloading."
      : "Paste PDF links to see them here. Repeated links are downloaded once.";
    return;
  }

  let title, sub;
  if (running) {
    title = `${number(c.done + c.failed)} of ${plural(c.all, "link")} checked`;
    const finished = c.done + c.failed - startedWith, elapsed = (Date.now() - startedAt) / 1000;
    const left = finished >= 10 && elapsed > 3 ? elapsed / finished * c.waiting : 0;
    sub = [stopping ? "Finishing up" : "Downloading", c.bytes ? size(c.bytes) : "",
      !stopping && left > 1 ? (left < 60 ? "less than a minute left" : `about ${Math.round(left / 60)} min left`) : ""];
  } else if (l.phase === "ready") {
    title = `${plural(c.waiting, "link")} ready`;
    sub = [`${plural(c.failed, "file")} missing a web address`];
  } else {
    title = l.phase === "stopped" && c.waiting ? `Stopped at ${number(c.done + c.failed)} of ${number(c.all)}`
      : c.failed ? `${number(c.done)} saved, ${number(c.failed)} failed`
      : c.all === 1 ? "PDF saved" : `All ${number(c.done)} PDFs saved`;
    sub = [c.bytes ? size(c.bytes) : "", l.zip ? `ZIP saved in ${l.zip.path.split("\\").at(-2)}`
      : c.failed && l.report ? "The report lists every problem" : ""];
  }
  $("title").textContent = title;
  document.querySelector(".summary").hidden = l.phase === "ready" && !c.failed;
  $("subtitle").textContent = sub.filter(Boolean).join("  ·  ");
  $("percent").hidden = $("map").hidden = l.phase === "ready";
  $("percent").textContent = Math.floor((c.done + c.failed) / c.all * 100) + "%";
  $("actions").hidden = running || l.phase === "ready" || (!l.report && !c.done);
  $("open-report").hidden = !l.report;
  $("open-folder").hidden = !todo && !!c.done;
  $("zip").hidden = !c.done;
  $("zip").disabled = busy || (tab === "text" && parsing);
  $("zip").querySelector("span").textContent = zipping ? `Zipping ${Math.floor(zipShare * 100)}%` : l.zip ? "Show ZIP" : "Save as ZIP";
  $("map").setAttribute("aria-valuemax", c.all);
  $("map").setAttribute("aria-valuenow", c.done + c.failed);

  if (filter !== "all" && !c[filter]) filter = "all";
  const focusedFilter = document.activeElement?.dataset.filter;
  $("filters").replaceChildren(...[["all", "All"], ["waiting", "Pending"], ["done", "Saved"], ["failed", "Failed"]]
    .map(([key, label]) => {
      const b = document.createElement("button");
      b.dataset.filter = key;
      b.disabled = !c[key];
      b.textContent = label;
      const total = document.createElement("span");
      total.textContent = number(c[key]);
      b.append(total);
      b.setAttribute("aria-pressed", filter === key);
      b.onclick = () => { follow = false; filter = key; $("list").scrollTop = 0; draw(); };
      return b;
    }));
  if (focusedFilter) $("filters").querySelector(`[data-filter="${focusedFilter}"]:enabled`)?.focus({ preventScroll: true });
  drawMap();
  if (running && follow && filter === "all" && !$("query").value) {
    const next = l.items.findIndex(i => i.status === "downloading" || i.status === "waiting");
    const before = Math.floor($("list").clientHeight / ROW / 2);
    if (next >= 0) $("list").scrollTop = Math.max(0, next - before) * ROW;
  }
  drawRows();
}

// One tile per link (or per small group of links when there are very many)
function drawMap() {
  const items = list().items, canvas = $("canvas"), width = $("map").clientWidth, ratio = devicePixelRatio || 1;
  if (!width || !items.length) return;
  const gap = 3, tall = 9, most = Math.max(1, Math.floor((width + gap) / 10));
  const rows = Math.min(5, Math.ceil(items.length / most)), columns = Math.min(most, Math.ceil(items.length / rows));
  const tiles = Math.min(items.length, rows * columns), height = rows * (tall + gap) - gap;
  canvas.width = width * ratio; canvas.height = height * ratio; canvas.style.height = height + "px";
  const g = canvas.getContext("2d"), css = getComputedStyle(document.documentElement);
  const color = name => css.getPropertyValue(name).trim();
  const colors = { done: color("--tile"), failed: color("--fail"), downloading: color("--active"), waiting: color("--cell") };
  g.scale(ratio, ratio);
  const wide = (width - gap * (columns - 1)) / columns;
  for (let t = 0; t < tiles; t++) {
    const from = Math.floor(t * items.length / tiles), to = Math.floor((t + 1) * items.length / tiles);
    let done = 0, failed = false, active = false;
    for (let i = from; i < to; i++) {
      const s = items[i].status;
      if (DONE.has(s)) done++; else if (s === "failed") failed = true; else if (s === "downloading") active = true;
    }
    g.fillStyle = failed ? colors.failed : done === to - from ? colors.done : active || done ? colors.downloading : colors.waiting;
    g.beginPath();
    g.roundRect((t % columns) * (wide + gap), Math.floor(t / columns) * (tall + gap), wide, tall, 2);
    g.fill();
  }
}

const TICK = '<svg viewBox="0 0 12 12"><path d="M2.5 6.5 5 9l4.5-5.5"/></svg>';
const CROSS = '<svg viewBox="0 0 12 12"><path d="m3 3 6 6M9 3 3 9"/></svg>';

// Only the rows on screen exist, so a list of thousands stays quick
function drawRows() {
  const l = list(), box = $("list"), match = i => filter === "done" ? DONE.has(i.status)
    : filter === "failed" ? i.status === "failed" : !DONE.has(i.status) && i.status !== "failed";
  const query = $("query").value.trim().toLowerCase();
  const filtered = filter === "all" ? l.items : l.items.filter(match);
  const shown = query ? filtered.filter(i => [i.url, i.file, i.problem, ...i.where].some(value =>
    value?.toLowerCase().includes(query))) : filtered;
  $("no-results").hidden = !!shown.length;
  $("rows").style.height = shown.length * ROW + "px";
  const first = Math.max(0, Math.floor(box.scrollTop / ROW) - 4), last = Math.min(shown.length, first + Math.ceil(box.clientHeight / ROW) + 9);
  const focused = document.activeElement?.dataset?.url;
  $("rows").replaceChildren(...shown.slice(first, last).map((item, n) => {
    const row = document.createElement("div"), done = DONE.has(item.status);
    row.className = "row " + item.status;
    row.style.top = (first + n) * ROW + "px";
    const mark = document.createElement("span");
    mark.className = "mark";
    mark.setAttribute("aria-hidden", "true");
    mark.innerHTML = done ? TICK : item.status === "failed" ? CROSS
      : `<svg><use href="#${item.status === "downloading" ? "download" : "link"}"/></svg>`;
    let plain = item.url;
    try { plain = decodeURI(item.url); } catch {}
    const text = document.createElement("div"), clickable = done || item.usable;
    text.className = "text";
    const name = document.createElement(clickable ? "button" : "span");
    name.className = "name";
    const tail = plain.split(/[?#]/)[0].split("/").pop();
    name.textContent = done ? item.file : /\.pdf$/i.test(tail) ? tail : plain.replace(/^https?:\/\//i, "");
    name.title = done ? "Open " + item.file : plain;
    if (clickable) {
      name.dataset.url = item.url;
      name.onclick = () => done ? call("open_path", l.out, item.file) : call("open_link", item.url);
    }
    const under = document.createElement("div");
    under.className = "sub";
    under.textContent = done ? plain : [plain.split("/")[2], item.where.join(", ")].filter(Boolean).join("  ·  ");
    under.title = plain;
    text.append(name, under);
    const state = document.createElement("div");
    state.className = "state";
    state.textContent = { saved: size(item.size || 0), existing: "Already saved", failed: item.problem, downloading: "Downloading", waiting: "Waiting" }[item.status];
    state.title = [item.problem, item.detail].filter(Boolean).join("\n");
    if (item.status === "saved") state.setAttribute("aria-label", "Saved " + state.textContent);
    row.append(mark, text, state);
    return row;
  }));
  if (focused) [...$("rows").querySelectorAll("[data-url]")].find(b => b.dataset.url === focused)?.focus({ preventScroll: true });
}

// ---------- talking to the app ----------

async function call(name, ...args) {
  try {
    const answer = await window.pywebview.api[name](...args);
    if (answer && answer.error) { say(answer.error); return null; }
    return answer;
  } catch (error) {
    say("Something went wrong: " + (error.message || error));
    return null;
  }
}

async function place(l) {
  const answer = l.items.length ? await call("project_folder", home, l.project, l.items.map(i => i.url)) : null;
  l.out = answer ? answer.out : "";
}

async function fill(l, answer) {
  const same = answer.items.length === l.items.length && answer.items.every((i, n) => i.url === l.items[n].url);
  if (same && l.items.length) {
    answer.items.forEach((item, index) => { l.items[index].where = item.where; });
    return;
  }
  l.items = answer.items.map(i => ({ ...i, file: "", size: 0, detail: "", status: i.usable ? "waiting" : "failed",
    problem: i.usable ? "" : "Not a full web address" }));
  l.report = ""; l.zip = null; l.phase = "ready";
  l.project = answer.project;
  await place(l);
  if (l === list()) resetView();
}

async function importFile(file) {
  if (locked()) return;
  importing = true;
  tab = "file";
  say(); draw();
  try {
    let answer;
    if (file) {
      const reader = new FileReader();
      const data = await new Promise((resolve, reject) => {
        reader.onload = () => resolve(reader.result.split(",")[1] || "");
        reader.onerror = reject;
        reader.readAsDataURL(file);
      });
      answer = await call("drop_file", file.name, data);
    } else {
      answer = await call("choose_file");
    }
    if (!answer) return;
    const l = emptyList();
    l.name = answer.name;
    await fill(l, answer);
    lists.file = l;
    resetView();
  } catch {
    say("This file can't be read. If it's open in Excel, close it and try again.");
  } finally {
    importing = false;
    draw();
  }
}

let typing = 0, reading = 0, parsing = false;
function readPasted() {
  clearTimeout(typing);
  const turn = ++reading;
  parsing = true;
  say();
  $("go").disabled = true;
  $("zip").disabled = true;
  typing = setTimeout(async () => {
    const answer = await call("read_text", $("panel-text").value);
    if (turn !== reading) return;
    if (answer) await fill(lists.text, answer);
    else lists.text = emptyList();
    if (turn !== reading) return;
    parsing = false;
    draw();
  }, 200);
}

// Anything that changes where files go makes earlier results out of date
function reset(l) {
  for (const i of l.items) if (i.usable) Object.assign(i, { status: "waiting", file: "", size: 0, problem: "", detail: "" });
  l.report = ""; l.zip = null; l.phase = "ready";
}

async function go() {
  const l = list(), c = count(l.items);
  if (running) { stopping = true; draw(); call("stop"); return; }
  if (!c.waiting && !c.retry) { call("open_path", l.out); return; }
  say();
  for (const i of l.items) if (i.status === "failed" && i.usable) Object.assign(i, { status: "waiting", problem: "", detail: "" });
  running = true; stopping = false; startedAt = Date.now();
  const begun = count(l.items);
  startedWith = begun.done + begun.failed;
  l.phase = "running"; l.zip = null; filter = "all"; follow = true; draw();
  const begin = await call("start", l.items, home, l.project, keep, workers);
  if (begin) {
    l.out = begin.out;
    if (stopping) call("stop");
  }
  else { running = false; l.phase = "ready"; draw(); return; }
  let cursor = 0;
  while (true) {
    const news = await call("poll", cursor);
    if (!news) { await new Promise(r => setTimeout(r, 500)); continue; }
    cursor += news.events.length;
    for (const [index, status, file, bytes, problem, detail] of news.events) Object.assign(l.items[index], { status, file, size: bytes, problem, detail });
    if (news.result) {
      l.report = news.result.report;
      if (news.result.error) say(news.result.error);
      break;
    }
    if (news.events.length) draw();
    await new Promise(r => setTimeout(r, 150));
  }
  l.phase = count(l.items).waiting ? "stopped" : "finished";
  running = stopping = false;
  if (follow) $("list").scrollTop = 0;
  draw();
}

async function zip() {
  const l = list();
  if (l.zip) { if (!await call("show_file", l.zip.path)) { l.zip = null; draw(); } return; }
  say(); zipping = true; zipShare = 0; draw();
  const watch = setInterval(async () => {
    const share = await window.pywebview.api.zip_progress();
    if (zipping) { zipShare = share; $("zip").querySelector("span").textContent = `Zipping ${Math.floor(share * 100)}%`; }
  }, 200);
  const made = await call("make_zip", l.out, l.items.filter(i => DONE.has(i.status)).map(i => i.file));
  clearInterval(watch);
  zipping = false; l.zip = made;
  if (made && made.missing) say(`${plural(made.missing, "PDF")} had been moved or deleted, so ${made.missing === 1 ? "it isn't" : "they aren't"} in the ZIP.`);
  draw();
}

// ---------- events ----------

for (const t of ["file", "text"]) $("tab-" + t).onclick = () => {
  tab = t; resetView(); say(); draw();
  if (t === "text") $("panel-text").focus();
};
document.querySelector("[role=tablist]").onkeydown = e => {
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  const next = $("tab-" + (tab === "file" ? "text" : "file"));
  next.click(); next.focus();
};
$("panel-file").onclick = () => importFile();
$("panel-text").oninput = readPasted;
// "Click here" cells copied from Excel carry their address only in the formatted copy
$("panel-text").onpaste = e => {
  if (locked() || /https?:\/\/|www\./i.test(e.clipboardData.getData("text/plain"))) return;
  const page = new DOMParser().parseFromString(e.clipboardData.getData("text/html"), "text/html");
  const links = [...page.querySelectorAll("a[href]")].map(a => a.getAttribute("href")).filter(h => /^https?:/i.test(h));
  if (!links.length) return;
  e.preventDefault();
  $("panel-text").setRangeText(links.join("\n") + "\n", $("panel-text").selectionStart, $("panel-text").selectionEnd, "end");
  readPasted();
};
$("change-out").onclick = async () => {
  choosingHome = true;
  draw();
  try {
    const picked = await call("choose_home", home);
    if (!picked || picked === home) return;
    home = picked;
    for (const l of Object.values(lists)) { reset(l); await place(l); }
  } finally {
    choosingHome = false;
    draw();
  }
};
$("keep").onclick = () => { keep = !keep; Object.values(lists).forEach(reset); draw(); };
for (const b of $("speed").children) b.onclick = () => { workers = +b.textContent; draw(); };
$("earlier").onclick = () => call("open_home", home);
$("go").onclick = go;
$("open-folder").onclick = () => call("open_path", list().out);
$("zip").onclick = zip;
$("open-report").onclick = () => call("open_path", list().report);
$("list").onscroll = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(drawRows); };
// The list follows the downloads until the person scrolls it themselves
for (const kind of ["wheel", "pointerdown", "keydown"]) $("list").addEventListener(kind, () => { follow = false; }, { passive: true });
addEventListener("resize", draw);
const systemTheme = matchMedia("(prefers-color-scheme: dark)");
let manualTheme = false;
function setTheme(dark) {
  document.documentElement.classList.toggle("dark", dark);
  const control = $("theme");
  control.querySelector("use").setAttribute("href", dark ? "#sun" : "#moon");
  control.title = dark ? "Switch to light mode" : "Switch to dark mode";
  control.setAttribute("aria-label", control.title);
  drawMap();
}

function resetView() {
  filter = "all";
  $("query").value = "";
  $("list").scrollTop = 0;
}

systemTheme.onchange = () => { if (!manualTheme) setTheme(systemTheme.matches); };
$("theme").onclick = () => { manualTheme = true; setTheme(!document.documentElement.classList.contains("dark")); };
$("help-button").onclick = () => $("guide").showModal();
$("dismiss").onclick = () => say();
$("query").oninput = () => { follow = false; $("list").scrollTop = 0; drawRows(); };
$("clear").onclick = () => {
  if (running || zipping) return;
  lists[tab] = emptyList();
  if (tab === "text") {
    clearTimeout(typing); reading++; parsing = false;
    $("panel-text").value = "";
  }
  resetView(); say(); draw();
  $("panel-" + tab).focus();
};
$("speed").onkeydown = e => {
  const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1, ArrowDown: 1 }[e.key];
  if (!step) return;
  e.preventDefault();
  const options = [...$("speed").children];
  const next = options[(options.indexOf(e.target) + step + options.length) % options.length];
  next.click(); next.focus();
};
setTheme(systemTheme.matches);

addEventListener("dragover", e => {
  if (![...e.dataTransfer.types].includes("Files")) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = locked() ? "none" : "copy";
  document.body.classList.toggle("dragging", !locked());
});
addEventListener("dragleave", e => { if (!e.relatedTarget) document.body.classList.remove("dragging"); });
addEventListener("drop", e => {
  document.body.classList.remove("dragging");
  const file = e.dataTransfer.files[0];
  if (!file) return;
  e.preventDefault();
  importFile(file);
});
draw();
