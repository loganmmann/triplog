import {CITY_COLORS, FILL_OPACITY, colorForNewCity} from "./colors.js";
import {visiblePhotos} from "./filter.js";
import {contains} from "./geo.js";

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
const MIN_CLICK_IN = 0.5;
const CLICK_IN_ZOOM_IN = 0.75;
const CITY_CLICK_IN_EXTRA = {kyoto: 1.25};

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
  const o = st.overview.zoom, z = city.shadeEnd;
  return z - 1 > o ? [[o, FILL_OPACITY], [z - 1, FILL_OPACITY / 3], [z, 0]] : [[o, FILL_OPACITY], [z, 0]];
}
const isShaded = (city, zoom) => zoom < shadeStops(city).at(-1)[0];
const hovered = ["boolean", ["feature-state", "hover"], false];
const byZoom = stops => ["interpolate", ["linear"], ["zoom"], ...stops.flat()];
const fillOpacity = city => byZoom(shadeStops(city));
const lineOpacity = city => city === st.selected ? 1 : byZoom(shadeStops(city).map(([zoom, opacity]) => [zoom, opacity / FILL_OPACITY]));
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
  if (!feature) return {...city, boundary: null, frameBounds: null, camera: null, label: null};
  const {part_is_far_island: far} = feature.properties;
  const near = feature.geometry.coordinates.filter((_, i) => !far[i]);
  const label = el("div", "lab");
  label.append(el("b", null, city.name));
  $("labels").append(label);
  return {...city, boundary: feature.geometry, frameBounds: boundsOf(near.flatMap(polygon => polygon[0])), camera: null, label};
}

const drawnCities = () => st.cities.filter(c => c.boundary);

function assignColors(boundaries) {
  const assigned = {...CITY_COLORS};
  const drawn = new Set(drawnCities().map(c => c.id));
  for (const c of st.cities) {
    if (c.id in assigned || !c.boundary) continue;
    const others = boundaries.features.filter(f => f.properties.city_id !== c.id && drawn.has(f.properties.city_id) && f.properties.city_id in assigned);
    assigned[c.id] = colorForNewCity(c.boundary, others, assigned);
  }
  return assigned;
}

function zoomInAround(camera, anchor, extra) {
  const a = maplibregl.MercatorCoordinate.fromLngLat(anchor), c = maplibregl.MercatorCoordinate.fromLngLat(camera.center), k = 2 ** -extra;
  const center = new maplibregl.MercatorCoordinate(a.x + (c.x - a.x) * k, a.y + (c.y - a.y) * k).toLngLat();
  return {center, zoom: camera.zoom + extra};
}

const embedded = document.documentElement.classList.contains("embed");
const fit = (bounds, padding) => map.cameraForBounds(bounds, {padding}) ?? map.cameraForBounds(bounds);
const cssNumber = (element, name) => parseFloat(getComputedStyle(element).getPropertyValue(name));
const cityTopInset = () => cssNumber(stage, "--top-inset");
const restSheetHeight = () => stage.clientHeight * cssNumber(document.documentElement, "--sheet-h") / 100;
const fullSheetHeight = () => stage.clientHeight - cityTopInset();
function fitCameras() {
  const small = innerWidth <= 900;
  st.overview = fit(boundsOf(drawnCities().flatMap(c => c.frameBounds)), {top: embedded ? 40 : small ? 130 : 170, right: 40, bottom: 40, left: 40});
  for (const c of drawnCities()) {
    const cam = fit(c.frameBounds, {top: cityTopInset(), right: 60, bottom: restSheetHeight() + 24, left: 60});
    const extra = Math.max(CLICK_IN_ZOOM_IN + (CITY_CLICK_IN_EXTRA[c.id] ?? 0), st.overview.zoom + MIN_CLICK_IN - cam.zoom);
    c.camera = zoomInAround(cam, c.center, extra);
    c.shadeEnd = c.camera.zoom;
  }
}

function addCityLayers(boundaries) {
  const colors = assignColors(boundaries);
  map.addSource("cities", {type: "geojson", data: boundaries, promoteId: "city_id"});
  for (const c of drawnCities()) {
    const filter = ["==", ["get", "city_id"], c.id];
    map.addLayer({id: shadeLayer(c), type: "fill", source: "cities", filter, paint: {"fill-color": colors[c.id], "fill-opacity": fillOpacity(c)}});
    map.addLayer({id: outlineLayer(c), type: "line", source: "cities", filter, layout: {"line-join": "round"}, paint: {
      "line-color": "#000000",
      "line-width": ["case", hovered, 1.5, 0.7],
      "line-opacity": lineOpacity(c),
    }});
  }
}

function paintCities() {
  for (const c of drawnCities()) {
    map.setPaintProperty(shadeLayer(c), "fill-opacity", fillOpacity(c));
    map.setPaintProperty(outlineLayer(c), "line-opacity", lineOpacity(c));
  }
}

function refit() {
  const zoom = map.getZoom();
  const open = drawnCities().filter(c => !isShaded(c, zoom));
  fitCameras();
  for (const c of open) c.shadeEnd = Math.max(Math.min(c.shadeEnd, zoom), st.overview.zoom + MIN_CLICK_IN);
  paintCities();
  placeOverlays();
}

function focusPoint() {
  if (!st.selected) return map.getCenter();
  const {clientWidth: w, clientHeight: h} = map.getContainer();
  return map.unproject([w / 2, (cityTopInset() + h - restSheetHeight()) / 2]);
}

function placeOverlays() {
  const zoom = map.getZoom();
  for (const c of drawnCities()) {
    const {x, y} = map.project(c.center);
    c.label.style.transform = `translate(${x}px,${y}px) translate(-50%,-50%)`;
    c.label.classList.toggle("off", !isShaded(c, zoom));
  }
  const focus = focusPoint().toArray();
  const city = drawnCities().find(c => contains(c.boundary, focus));
  place.textContent = city && !isShaded(city, zoom) ? city.name : OVERVIEW_TITLE;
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
  for (const c of drawnCities()) c.label.classList.toggle("hot", c === city);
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
  st.selected = city;
  paintCities();
  $("shName").textContent = city.name;
  fillPhotos(city);
  clearDragHeight();
  expandSheet(false);
  sheet.inert = false;
  sheet.classList.add("open");
  $("shName").focus({preventScroll: true});
  if (city.camera) map.flyTo(city.camera);
}

function back() {
  if (!st.selected) return;
  hover(null);
  st.selected = null;
  paintCities();
  showPin(null);
  const focusInSheet = sheet.contains(document.activeElement);
  endDrag();
  sheet.classList.remove("open");
  expandSheet(false);
  sheet.inert = true;
  if (focusInSheet) place.focus({preventScroll: true});
  map.flyTo(st.overview);
}

const grip = $("shGrip");
function expandSheet(full) {
  sheet.classList.toggle("full", full);
  grip.setAttribute("aria-expanded", String(full));
}
const toggleSheet = () => expandSheet(!sheet.classList.contains("full"));

let drag = null;
grip.addEventListener("pointerdown", e => {
  if (e.button !== 0) return;
  grip.setPointerCapture(e.pointerId);
  drag = {y: e.clientY, height: sheet.offsetHeight, moved: false};
});
grip.addEventListener("pointermove", e => {
  if (!drag || Math.abs(e.clientY - drag.y) < 4 && !drag.moved) return;
  drag.moved = true;
  stage.classList.add("dragging");
  const height = clamp(drag.height + drag.y - e.clientY, 0, fullSheetHeight());
  stage.style.setProperty("--sheet-h", `${height}px`);
});
function endDrag() {
  drag = null;
  stage.classList.remove("dragging");
}
const clearDragHeight = () => stage.style.removeProperty("--sheet-h");
grip.addEventListener("pointerup", () => {
  if (!drag) return;
  const {moved} = drag, height = sheet.offsetHeight;
  endDrag();
  if (!moved) return toggleSheet();
  const stops = [["closed", 0], ["rest", restSheetHeight()], ["full", fullSheetHeight()]];
  const [nearest] = stops.reduce((a, b) => Math.abs(b[1] - height) < Math.abs(a[1] - height) ? b : a);
  if (nearest === "closed") return back();
  clearDragHeight();
  expandSheet(nearest === "full");
});
grip.addEventListener("pointercancel", () => {
  if (!drag) return;
  endDrag();
  clearDragHeight();
});
addEventListener("dragstart", e => { if (drag) e.preventDefault(); });
sheet.addEventListener("transitionend", e => {
  if (e.target === sheet && e.propertyName === "transform" && !sheet.classList.contains("open")) clearDragHeight();
});
grip.addEventListener("click", e => { if (e.detail === 0) toggleSheet(); });
grip.addEventListener("keydown", e => {
  if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
  e.preventDefault();
  expandSheet(e.key === "ArrowUp");
});

function link(text, href) {
  if (!/^https:\/\//.test(href)) return document.createTextNode(text);
  const a = el("a", null, text);
  a.href = href;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function photoCard(p) {
  const fig = el("figure", "photo");
  const frame = link("", p.photoUrl);
  const linked = frame instanceof HTMLAnchorElement;
  const holder = linked ? frame : el("span");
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
  if (linked) holder.setAttribute("aria-label", `${img.alt}. Open the photo page on Unsplash.`);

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
  const approx = !!photo?.approximate;
  pin.classList.toggle("approx", approx);
  $("warn").hidden = !approx;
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

  const shadeLayers = drawnCities().map(shadeLayer);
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
