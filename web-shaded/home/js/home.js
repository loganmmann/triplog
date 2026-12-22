import {columns} from "./columns.js";
import {initCover, loadSlides} from "./cover.js";
import {holdLanding, trackLandingIntent, wantsLanding} from "./landing.js";
import {initNav} from "./nav.js";
import {initThemeToggle} from "./theme.js";
import {loadTrips} from "./trips.js";

const TRIPS_URL = "trips/trips.json";
const PHOTOS = "trips/photos/";
const SLIDES_URL = "cover/slides.json";
const COVER_PHOTOS = "cover/photos/";
const LAYOUTS = [[matchMedia("(min-width: 1180px)"), 3], [matchMedia("(min-width: 600px)"), 2]];

const $ = id => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
};
const columnCount = () => LAYOUTS.find(([query]) => query.matches)?.[1] ?? 1;

function card(trip, eager) {
  const article = el("article", "card");
  article.tabIndex = 0;
  const frame = el("div", "ph");
  frame.style.aspectRatio = trip.shape;
  const img = el("img");
  img.src = PHOTOS + encodeURIComponent(trip.photo);
  img.alt = trip.title;
  img.loading = eager ? "eager" : "lazy";
  img.decoding = "async";
  frame.append(img);
  const cap = el("div", "cap");
  cap.append(el("h3", "t", trip.title), el("p", "d", trip.tagline), el("p", "s", trip.description));
  article.append(frame, cap);
  return article;
}

function layOut(cards) {
  $("grid").replaceChildren(...columns(cards, columnCount()).map(group => {
    const col = el("div", "col");
    col.append(...group);
    return col;
  }));
}

function showMapWhenReady(frame) {
  const check = () => frame.classList.toggle("ready", !!frame.contentDocument?.querySelector(".maplibregl-canvas"));
  check();
  frame.addEventListener("load", check);
}

async function showTrips() {
  const trips = await loadTrips(TRIPS_URL);
  $("count").textContent = `${trips.length} ${trips.length === 1 ? "trip" : "trips"}`;
  if (!trips.length) return $("grid").replaceChildren(el("p", "note", "No trips yet."));
  const cards = trips.map((trip, i) => card(trip, i < columnCount()));
  layOut(cards);
  for (const [query] of LAYOUTS) query.addEventListener("change", () => layOut(cards));
}

async function showCover() {
  const cover = $("cover");
  try {
    initCover({cover, slides: await loadSlides(SLIDES_URL), photosUrl: COVER_PHOTOS});
  } catch (err) {
    console.error(`Trip Log could not load ${SLIDES_URL}. ${err.message}`);
  }
}

initThemeToggle($("theme"));
const tripsSection = $("my-trips");
const nav = initNav({
  bar: $("topbar"),
  links: {cover: $("navCover"), work: $("navWork"), trip: $("navTrip")},
  cover: $("cover"),
  gallery: tripsSection,
  hero: $("trip-log"),
});
const landing = wantsLanding(location.hash, performance.getEntriesByType("navigation")[0]?.type);
if (landing) nav.pin("work");
const landingTarget = trackLandingIntent({
  targets: [[$("navWork"), tripsSection], [$("navTrip"), $("trip-log")]],
  initial: landing ? tripsSection : null,
});
showCover();
showMapWhenReady(document.querySelector(".band iframe"));
showTrips().catch(err => {
  $("grid").replaceChildren(el("p", "note", "The trips could not be loaded. Reload the page to try again."));
  console.error(`Trip Log could not load ${TRIPS_URL}. ${err.message}`);
}).finally(() => {
  const target = landingTarget();
  if (target) holdLanding(target);
});
