const $ = id => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
const SVG_NS = "http://www.w3.org/2000/svg";
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const reduced = matchMedia("(prefers-reduced-motion:reduce)");
const UNSPLASH = "https://unsplash.com/?utm_source=triplog&utm_medium=referral";

const TIMES = [["all", "All day", "t-all"], ["day", "Daylight", "t-day"], ["golden", "Golden hour", "t-golden"], ["night", "Night", "t-night"]];
const SUBJECTS = [["temples", "Temples & Shrines"], ["streets", "Streets"], ["nature", "Nature & Blossoms"], ["architecture", "Architecture"], ["people", "People"], ["food", "Food"]];

const stage = $("stage"), map = $("map"), pin = $("pin"), sheet = $("sheet");
const st = {cities: [], byId: {}, selected: null, hot: null, time: "all", subjects: new Set(), view: null, tween: null};
let W = 0, H = 0;

/* Equirectangular projection scaled by cos(latitude), in world units of 2000 per degree of latitude. */
const K = 2000, COS = Math.cos(35 * Math.PI / 180);
let lng0 = 0, lat1 = 0;
const project = (lng, lat) => [(lng - lng0) * COS * K, (lat1 - lat) * K];

function bboxOf(rings) {
  let a = Infinity, b = Infinity, c = -Infinity, d = -Infinity;
  for (const ring of rings) for (const [x, y] of ring) { a = Math.min(a, x); b = Math.min(b, y); c = Math.max(c, x); d = Math.max(d, y); }
  return [a, b, c, d];
}
const union = boxes => [Math.min(...boxes.map(b => b[0])), Math.min(...boxes.map(b => b[1])), Math.max(...boxes.map(b => b[2])), Math.max(...boxes.map(b => b[3]))];

/* ---------- view: a centre in world units and a scale in pixels per unit ---------- */
function viewFor(box, inset) {
  const freeW = W - inset.l - inset.r, freeH = H - inset.t - inset.b;
  const s = Math.min(freeW / (box[2] - box[0]), freeH / (box[3] - box[1]));
  const bx = (box[0] + box[2]) / 2, by = (box[1] + box[3]) / 2;
  return {s, cx: bx - (inset.l + freeW / 2 - W / 2) / s, cy: by - (inset.t + freeH / 2 - H / 2) / s};
}
const toScreen = ([x, y], v = st.view) => [(x - v.cx) * v.s + W / 2, (y - v.cy) * v.s + H / 2];
function overviewView() {
  const small = W < 900;
  return viewFor(st.overviewBox, {t: small ? 130 : 170, r: 40, b: 40, l: 40});
}
function cityView(city) {
  const small = W < 900;
  return viewFor(city.box, {t: small ? 120 : 150, r: 60, b: H * 0.46 + 24, l: 60});
}

function render() {
  const v = st.view;
  map.setAttribute("viewBox", `${v.cx - W / 2 / v.s} ${v.cy - H / 2 / v.s} ${W / v.s} ${H / v.s}`);
  for (const c of st.cities) {
    const [x, y] = toScreen(c.centre);
    c.label.style.transform = `translate(${x}px,${y}px) translate(-50%,-50%)`;
  }
  placePin();
  if (st.hot && !st.selected) placePreview(st.hot);
}

function fly(to, ms = 700) {
  const from = {...st.view};
  cancelAnimationFrame(st.tween);
  if (reduced.matches || ms === 0) { st.view = to; render(); map.classList.remove("moving"); return; }
  map.classList.add("moving");
  const t0 = performance.now();
  const tick = now => {
    const t = clamp((now - t0) / ms, 0, 1), e = t >= 1 ? 1 : 1 - Math.pow(2, -10 * t);
    st.view = {s: from.s * Math.pow(to.s / from.s, e), cx: from.cx + (to.cx - from.cx) * e, cy: from.cy + (to.cy - from.cy) * e};
    render();
    if (t < 1) st.tween = requestAnimationFrame(tick); else map.classList.remove("moving");
  };
  st.tween = requestAnimationFrame(tick);
}

/* ---------- cities ---------- */
function ringsToPath(rings) {
  return rings.map(r => "M" + r.map(p => project(p[0], p[1]).map(n => n.toFixed(1)).join(" ")).join("L") + "Z").join("");
}

function buildCity(c) {
  const rings = c.boundary.flatMap(polygon => polygon.map(ring => ring.map(([x, y]) => project(x, y))));
  c.box = bboxOf(rings);
  c.centre = project(c.center[0], c.center[1]);
  const g = document.createElementNS(SVG_NS, "g");
  g.setAttribute("class", "city");
  g.dataset.id = c.id;
  g.setAttribute("tabindex", "0");
  g.setAttribute("role", "button");
  g.setAttribute("aria-label", `${c.name}, ${c.photos.length} photos. Open collection.`);
  const d = ringsToPath(c.boundary.flatMap(polygon => polygon));
  for (const cls of ["shade", "hatch"]) {
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("class", cls);
    p.setAttribute("d", d);
    p.setAttribute("fill-rule", "evenodd");
    g.append(p);
  }
  g.addEventListener("pointerenter", () => hover(c));
  g.addEventListener("pointerleave", () => hover(null));
  g.addEventListener("focus", () => { if (g.matches(":focus-visible")) hover(c); });
  g.addEventListener("blur", () => hover(null));
  g.addEventListener("click", e => { e.stopPropagation(); select(c); });
  g.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(c); } });
  c.g = g;
  $("cities").append(g);

  c.label = el("div", "lab");
  c.label.append(el("b", null, c.name), el("span", null, c.nameJa));
  c.label.querySelector("span").lang = "ja";
  $("labels").append(c.label);
}

/* ---------- hover preview ---------- */
function hover(city) {
  st.hot = city;
  if (st.selected) return;
  for (const c of st.cities) { c.g.classList.toggle("hot", c === city); c.label.classList.toggle("hot", c === city); }
  const pv = $("preview");
  if (!city) { pv.classList.remove("on"); pv.setAttribute("aria-hidden", "true"); return; }
  $("pvName").textContent = city.name;
  $("pvCount").textContent = `${city.photos.length} photos`;
  const grid = $("pvGrid");
  grid.replaceChildren(...city.photos.slice(0, 4).map(p => {
    const span = el("span"), img = el("img");
    img.src = p.thumb || p.src;
    img.alt = "";
    img.decoding = "async";
    span.style.background = p.color || "";
    span.append(img);
    return span;
  }));
  placePreview(city);
  pv.classList.add("on");
  pv.setAttribute("aria-hidden", "false");
}
function placePreview(city) {
  const pv = $("preview"), [x, y] = toScreen(city.centre), w = pv.offsetWidth, h = pv.offsetHeight;
  const left = x > W * 0.6 ? x - 34 - w : x + 34;
  pv.style.left = clamp(left, 12, W - w - 12) + "px";
  pv.style.top = clamp(y - h / 2, 12, H - h - 12) + "px";
}

/* ---------- selection and the bottom sheet ---------- */
function select(city) {
  hover(null);
  st.selected = city;
  stage.classList.add("zoomed");
  map.classList.add("zoomed");
  for (const c of st.cities) { c.g.classList.toggle("on", c === city); c.label.classList.toggle("off", c === city); c.g.tabIndex = c === city ? -1 : 0; }
  $("shName").textContent = city.name;
  $("shJa").textContent = city.nameJa;
  $("shCount").textContent = `${city.photos.length} photos`;
  $("sub").hidden = true;
  fillPhotos(city);
  sheet.inert = false;
  sheet.classList.add("open");
  $("shName").focus({preventScroll: true});
  fly(cityView(city));
}

function back() {
  if (!st.selected) return;
  const from = st.selected;
  st.selected = null;
  showPin(null);
  stage.classList.remove("zoomed");
  map.classList.remove("zoomed");
  for (const c of st.cities) { c.g.classList.remove("on"); c.label.classList.remove("off"); c.g.tabIndex = 0; }
  $("sub").hidden = false;
  sheet.classList.remove("open");
  sheet.inert = true;
  fly(overviewView());
  from.g.focus({preventScroll: true});
}

const safeUrl = u => (typeof u === "string" && /^https:\/\//.test(u) ? u : null);
function link(text, href) {
  const url = safeUrl(href);
  if (!url) return document.createTextNode(text);
  const a = el("a", null, text);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function photoCard(p) {
  const fig = el("figure", "photo");
  const frame = link("", p.photoUrl);
  const holder = frame instanceof HTMLAnchorElement ? frame : el("span");
  holder.classList.add("frame");
  holder.style.background = p.color || "";
  const img = el("img");
  img.src = p.src;
  img.alt = p.caption || `Photo by ${p.photographer}`;
  img.loading = "lazy";
  img.decoding = "async";
  img.width = 400;
  img.height = Math.round(400 * p.height / p.width);
  holder.append(img);
  if (holder instanceof HTMLAnchorElement) holder.setAttribute("aria-label", `${img.alt}. Open the photo page on Unsplash.`);

  const cap = el("figcaption");
  const title = el("span", "cap");
  title.append(link(p.caption || "Photo", p.photoUrl));
  if (p.approximate) title.append(el("span", "ap", "Approx."));
  const credit = el("span");
  credit.append("Photo by ", link(p.photographer, p.photographerUrl), " on ", link("Unsplash", UNSPLASH));
  cap.append(title, credit);
  fig.append(holder, cap);

  const on = () => { fig.classList.add("on"); showPin(p); };
  const off = () => { fig.classList.remove("on"); showPin(null); };
  fig.addEventListener("pointerenter", on);
  fig.addEventListener("pointerleave", off);
  fig.addEventListener("focusin", on);
  fig.addEventListener("focusout", off);
  return fig;
}

function fillPhotos(city) {
  const box = $("photos");
  box.replaceChildren(...city.photos.map(photoCard));
  box.parentElement.scrollTop = 0;
}

/* ---------- the hovered photo's pin ---------- */
let pinned = null;
function showPin(photo) {
  pinned = photo;
  pin.hidden = !photo;
  pin.classList.toggle("approx", !!photo && photo.approximate);
  $("warn").hidden = !(photo && photo.approximate);
  placePin();
}
function placePin() {
  if (!pinned) return;
  const [x, y] = toScreen(project(pinned.lng, pinned.lat));
  pin.style.transform = `translate(${x}px,${y}px)`;
}

/* ---------- filters: present, not connected to photo tags yet ---------- */
function buildFilters(root, key) {
  const time = el("fieldset", "time");
  time.append(Object.assign(el("legend", "sr"), {textContent: "Time of day"}));
  for (const [v, label, icon] of TIMES) {
    const l = el("label");
    const input = el("input");
    input.type = "radio";
    input.name = `time-${key}`;
    input.value = v;
    input.checked = v === st.time;
    input.addEventListener("change", () => setTime(v));
    l.append(input);
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("class", "i");
    const use = document.createElementNS(SVG_NS, "use");
    use.setAttribute("href", `#${icon}`);
    svg.append(use);
    l.append(svg, label);
    time.append(l);
  }
  const cats = el("div", "cats");
  cats.setAttribute("role", "group");
  cats.setAttribute("aria-label", "Subject");
  for (const [v, label] of SUBJECTS) {
    const b = el("button", "cat", label);
    b.type = "button";
    b.dataset.k = v;
    b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => toggleSubject(v));
    cats.append(b);
  }
  root.append(time, cats);
}
function setTime(v) {
  st.time = v;
  for (const i of document.querySelectorAll(".time input")) i.checked = i.value === v;
}
function toggleSubject(v) {
  st.subjects.has(v) ? st.subjects.delete(v) : st.subjects.add(v);
  for (const b of document.querySelectorAll(`.cat[data-k="${v}"]`)) b.setAttribute("aria-pressed", String(st.subjects.has(v)));
}

/* ---------- start ---------- */
function size() {
  W = stage.clientWidth;
  H = stage.clientHeight;
}
async function start() {
  const res = await fetch("data/shaded.json");
  if (!res.ok) throw new Error(`data/shaded.json: HTTP ${res.status}. Run export_shaded_data.py first.`);
  st.cities = (await res.json()).cities;
  const all = st.cities.flatMap(c => c.boundary.flatMap(p => p[0]));
  lng0 = Math.min(...all.map(p => p[0]));
  lat1 = Math.max(...all.map(p => p[1]));
  for (const c of st.cities) { buildCity(c); st.byId[c.id] = c; }
  st.overviewBox = union(st.cities.map(c => c.box));
  buildFilters($("topFilters"), "top");
  const note = el("p", "note", "Time and subject filters are not connected to photo tags yet.");
  buildFilters($("sheetFilters"), "sheet");
  $("sheetFilters").append(note);
  size();
  st.view = overviewView();
  render();
}

addEventListener("resize", () => {
  size();
  st.view = st.selected ? cityView(st.selected) : overviewView();
  render();
});
map.addEventListener("click", back);
$("shBack").addEventListener("click", back);
$("shX").addEventListener("click", back);
addEventListener("keydown", e => { if (e.key === "Escape") back(); });

start().catch(err => {
  const p = el("p", "warn", err.message);
  stage.append(p);
  console.error(err);
});
