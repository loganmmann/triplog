import {visiblePhotos} from "./filter.js";

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
const SVG_NS = "http://www.w3.org/2000/svg";
function icon(id) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", "i");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#${id}`);
  svg.append(use);
  return svg;
}
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const UNSPLASH = "https://unsplash.com/?utm_source=triplog&utm_medium=referral";
const STYLE_URL = "https://tiles.versatiles.org/assets/styles/muted/en.json";

const JAPAN_BOUNDS = [[122, 19.5], [155, 46]];
const JAPAN_MIN_ZOOM = 4;
const MAX_ZOOM = 17;
const OVERVIEW_TITLE = "Japan";
const SHADE = 0.82;
const MIN_CLICK_IN = 0.5;
const SHADE_COLORS = {kyoto: "#b4d3b9", osaka: "#a9cfc7", tokyo: "#9fc4cf"};
const OUTLINE = "#f6faf8", INK = "#2b1b3d";

const TIMES = [["all", "All day", "t-all"], ["daylight", "Daylight", "t-day"], ["golden_hour", "Golden hour", "t-golden"], ["night", "Night", "t-night"]];
const SUBJECTS = [["temples", "Temples & Shrines"], ["streets", "Streets"], ["nature", "Nature & Blossoms"], ["architecture", "Architecture"], ["people", "People"], ["food", "Food"]];

const stage = $("stage"), pin = $("pin"), sheet = $("sheet"), place = $("place"), cityIn = $("cityIn"), cityList = $("cityList");
const st = {cities: [], selected: null, hot: null, time: "all", subjects: new Set(), overview: null};

const map = new maplibregl.Map({
  container: "map",
  style: STYLE_URL,
  maxBounds: JAPAN_BOUNDS,
  minZoom: JAPAN_MIN_ZOOM,
  maxZoom: MAX_ZOOM,
  attributionControl: {compact: false, customAttribution: '<a href="https://maplibre.org/" target="_blank">MapLibre</a>'},
  dragRotate: false,
  touchPitch: false,
});
map.touchZoomRotate.disableRotation();
map.keyboard.disableRotation();
map.on("style.load", () => map.setProjection({type: "mercator"}));
const mapLoaded = map.once("load");

function shadeStops(city) {
  const o = st.overview.zoom, z = city.camera.zoom;
  return z - 1 > o ? [[o, SHADE], [z - 1, SHADE / 3], [z, 0]] : [[o, SHADE], [z, 0]];
}
const isShaded = (city, zoom) => zoom < shadeStops(city).at(-1)[0];
const hovered = ["boolean", ["feature-state", "hover"], false];
const selected = ["boolean", ["feature-state", "selected"], false];
const byZoom = (city, value) => ["interpolate", ["linear"], ["zoom"], ...shadeStops(city).flatMap(([zoom, opacity]) => [zoom, value(opacity)])];
const fillOpacity = city => byZoom(city, opacity => ["case", hovered, opacity / SHADE, opacity]);
const lineOpacity = city => byZoom(city, opacity => opacity / SHADE);
const shadeLayer = city => `shade-${city.id}`;
const outlineLayer = city => `outline-${city.id}`;
const setState = (city, state) => map.setFeatureState({source: "cities", id: city.id}, state);

function boundsOf(points) {
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  for (const [lng, lat] of points) { w = Math.min(w, lng); s = Math.min(s, lat); e = Math.max(e, lng); n = Math.max(n, lat); }
  return [[w, s], [e, n]];
}

function cityRecord(city, boundaries) {
  const feature = boundaries.features.find(f => f.properties.city_id === city.id);
  if (!feature) throw new Error(`data/city_boundaries.geojson has no boundary for ${city.name}.`);
  const {part_is_far_island: far} = feature.properties;
  const near = feature.geometry.coordinates.filter((_, i) => !far[i]);
  const label = el("div", "lab");
  const ja = el("span", null, city.nameJa);
  ja.lang = "ja";
  label.append(el("b", null, city.name), ja);
  $("labels").append(label);
  return {...city, frameBounds: boundsOf(near.flatMap(polygon => polygon[0])), camera: null, label};
}

const fit = (bounds, padding) => map.cameraForBounds(bounds, {padding}) ?? map.cameraForBounds(bounds);
function fitCameras() {
  const small = innerWidth <= 900;
  st.overview = fit(boundsOf(st.cities.flatMap(c => c.frameBounds)), {top: small ? 130 : 170, right: 40, bottom: 40, left: 40});
  for (const c of st.cities) {
    const cam = fit(c.frameBounds, {top: small ? 120 : 150, right: 60, bottom: sheet.offsetHeight + 24, left: 60});
    c.camera = {center: cam.center, zoom: Math.max(cam.zoom, st.overview.zoom + MIN_CLICK_IN)};
  }
}

function addCityLayers(boundaries) {
  map.addSource("cities", {type: "geojson", data: boundaries, promoteId: "city_id"});
  for (const c of st.cities) {
    const filter = ["==", ["get", "city_id"], c.id];
    map.addLayer({id: shadeLayer(c), type: "fill", source: "cities", filter, paint: {"fill-color": SHADE_COLORS[c.id], "fill-opacity": fillOpacity(c)}});
    map.addLayer({id: outlineLayer(c), type: "line", source: "cities", filter, layout: {"line-join": "round"}, paint: {
      "line-color": ["case", ["any", hovered, selected], INK, OUTLINE],
      "line-width": ["case", hovered, 2.5, 2],
      "line-opacity": lineOpacity(c),
    }});
  }
}

function refit() {
  fitCameras();
  for (const c of st.cities) {
    map.setPaintProperty(shadeLayer(c), "fill-opacity", fillOpacity(c));
    map.setPaintProperty(outlineLayer(c), "line-opacity", lineOpacity(c));
  }
  placeOverlays();
}

function placeOverlays() {
  const zoom = map.getZoom();
  for (const c of st.cities) {
    const {x, y} = map.project(c.center);
    c.label.style.transform = `translate(${x}px,${y}px) translate(-50%,-50%)`;
    c.label.classList.toggle("off", !isShaded(c, zoom));
  }
  if (st.hot && !isShaded(st.hot, zoom)) hover(null);
  placePin();
  if (st.hot && !st.selected) placePreview(st.hot);
}

const shadedCityIn = features => features
  .map(f => st.cities.find(c => c.id === f.properties.city_id))
  .find(c => isShaded(c, map.getZoom()));

const photoCount = n => `${n} ${n === 1 ? "photo" : "photos"}`;

function hover(city) {
  if (city === st.hot) return;
  if (st.hot) setState(st.hot, {hover: false});
  st.hot = city;
  if (city) setState(city, {hover: true});
  map.getCanvas().style.cursor = city ? "pointer" : "";
  for (const c of st.cities) c.label.classList.toggle("hot", c === city);
  showPreview(st.selected ? null : city);
}
function showPreview(city) {
  const pv = $("preview");
  pv.classList.toggle("on", !!city);
  pv.setAttribute("aria-hidden", String(!city));
  if (!city) return;
  $("pvName").textContent = city.name;
  const shown = visiblePhotos(city, st.time, st.subjects);
  $("pvCount").textContent = photoCount(shown.length);
  $("pvGrid").replaceChildren(...shown.slice(0, 4).map(p => {
    const span = el("span"), img = el("img");
    img.src = p.thumb || p.src;
    img.alt = "";
    img.decoding = "async";
    span.style.background = p.color || "";
    span.append(img);
    return span;
  }));
  placePreview(city);
}
function placePreview(city) {
  const pv = $("preview"), {x, y} = map.project(city.center), w = pv.offsetWidth, h = pv.offsetHeight;
  const W = stage.clientWidth, H = stage.clientHeight;
  const left = x > W * 0.6 ? x - 34 - w : x + 34;
  pv.style.left = clamp(left, 12, W - w - 12) + "px";
  pv.style.top = clamp(y - h / 2, 12, H - h - 12) + "px";
}

function select(city) {
  hover(null);
  if (st.selected) setState(st.selected, {selected: false});
  st.selected = city;
  setState(city, {selected: true});
  place.textContent = city.name;
  $("shName").textContent = city.name;
  $("shJa").textContent = city.nameJa;
  fillPhotos(city);
  sheet.inert = false;
  sheet.classList.add("open");
  $("shName").focus({preventScroll: true});
  map.flyTo(city.camera);
}

function back() {
  if (!st.selected) return;
  hover(null);
  setState(st.selected, {selected: false});
  st.selected = null;
  place.textContent = OVERVIEW_TITLE;
  showPin(null);
  const focusInSheet = sheet.contains(document.activeElement);
  sheet.classList.remove("open");
  sheet.inert = true;
  if (focusInSheet) place.focus({preventScroll: true});
  map.flyTo(st.overview);
}

const safeUrl = u => (u && /^https:\/\//.test(u) ? u : null);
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
  const box = $("photos"), shown = visiblePhotos(city, st.time, st.subjects);
  $("shCount").textContent = photoCount(shown.length);
  showPin(null);
  box.replaceChildren(...(shown.length ? shown.map(photoCard) : [el("p", "empty", "No photos match these filters.")]));
  box.parentElement.scrollTop = 0;
}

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
  const {x, y} = map.project([pinned.lng, pinned.lat]);
  pin.style.transform = `translate(${x}px,${y}px)`;
}

function buildFilters(root) {
  const time = el("fieldset", "time");
  time.append(el("legend", "sr", "Time of day"));
  for (const [v, label, iconId] of TIMES) {
    const l = el("label");
    const input = el("input");
    input.type = "radio";
    input.name = "time";
    input.value = v;
    input.checked = v === st.time;
    input.addEventListener("change", () => { st.time = v; fillPhotos(st.selected); });
    l.append(input, icon(iconId), label);
    time.append(l);
  }
  const cats = el("div", "cats");
  cats.setAttribute("role", "group");
  cats.setAttribute("aria-label", "Subject");
  for (const [v, label] of SUBJECTS) {
    const b = el("button", "cat", label);
    b.type = "button";
    b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => {
      if (st.subjects.has(v)) st.subjects.delete(v);
      else st.subjects.add(v);
      b.setAttribute("aria-pressed", String(st.subjects.has(v)));
      fillPhotos(st.selected);
    });
    cats.append(b);
  }
  root.append(time, cats);
}

const picker = {matches: [], options: [], active: -1};
function openList() {
  const typed = cityIn.value.trim().toLowerCase();
  picker.matches = st.cities.filter(c => c.name.toLowerCase().startsWith(typed));
  picker.options = picker.matches.map((c, i) => {
    const li = el("li", null, c.name);
    li.id = `city-option-${c.id}`;
    li.setAttribute("role", "option");
    if (c === st.selected) li.append(el("span", "sr", ", open now"), icon("check"));
    li.addEventListener("pointerdown", e => e.preventDefault());
    li.addEventListener("pointermove", () => highlight(i));
    li.addEventListener("click", () => choose(c));
    return li;
  });
  const none = el("li", "none", "No matching city.");
  none.setAttribute("role", "option");
  none.setAttribute("aria-disabled", "true");
  cityList.replaceChildren(...(picker.options.length ? picker.options : [none]));
  cityList.hidden = false;
  cityIn.setAttribute("aria-expanded", "true");
  highlight(typed && picker.matches.length ? 0 : -1);
}
function closeList() {
  cityList.hidden = true;
  cityIn.setAttribute("aria-expanded", "false");
  highlight(-1);
}
function highlight(i) {
  picker.active = i;
  picker.options.forEach((li, j) => li.setAttribute("aria-selected", String(j === i)));
  if (i < 0) cityIn.removeAttribute("aria-activedescendant");
  else cityIn.setAttribute("aria-activedescendant", picker.options[i].id);
}
function choose(city) {
  cityIn.value = "";
  closeList();
  select(city);
}
cityIn.addEventListener("focus", openList);
cityIn.addEventListener("input", openList);
cityIn.addEventListener("blur", closeList);
cityIn.addEventListener("keydown", e => {
  const n = picker.matches.length;
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (cityList.hidden) return openList();
    if (!n) return;
    const step = e.key === "ArrowDown" ? 1 : -1;
    highlight(picker.active < 0 ? (step > 0 ? 0 : n - 1) : (picker.active + step + n) % n);
  } else if (e.key === "Enter" && picker.active >= 0) {
    e.preventDefault();
    choose(picker.matches[picker.active]);
  } else if (e.key === "Escape" && !cityList.hidden) {
    e.stopPropagation();
    closeList();
  }
});

async function getJson(path) {
  const res = await fetch(path);
  if (!res.ok) throw new Error(`${path}: HTTP ${res.status}. Run export_shaded_data.py first.`);
  return res.json();
}

async function start() {
  const [shaded, boundaries] = await Promise.all([getJson("data/shaded.json"), getJson("data/city_boundaries.geojson")]);
  st.cities = shaded.cities.map(c => cityRecord(c, boundaries));
  fitCameras();
  map.jumpTo(st.overview);
  buildFilters($("sheetFilters"));
  await mapLoaded;
  addCityLayers(boundaries);
  placeOverlays();

  const shadeLayers = st.cities.map(shadeLayer);
  map.on("mousemove", shadeLayers, e => hover(shadedCityIn(e.features) ?? null));
  map.on("mouseleave", shadeLayers, () => hover(null));
  map.on("click", shadeLayers, e => {
    e.preventDefault();
    const city = shadedCityIn(e.features);
    if (city) select(city);
  });
  map.on("click", e => { if (!e.defaultPrevented) back(); });
  map.on("move", placeOverlays);
  map.on("resize", refit);
}

$("shBack").addEventListener("click", back);
$("shX").addEventListener("click", back);
addEventListener("keydown", e => { if (e.key === "Escape") back(); });

start().catch(err => {
  $("title").append(el("p", "warn", err.message));
  console.error(err);
});
