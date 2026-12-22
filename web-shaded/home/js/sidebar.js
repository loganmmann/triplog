import {TRIPS_HASH, USER_INPUT} from "./landing.js";

const LINE_RATIO = 0.5;
const LINE_MAX = 450;
const BOTTOM_SLACK = 2;

export function viewingTrips({tripsTop, viewport, scrollY, pageHeight}) {
  const line = Math.min(viewport * LINE_RATIO, LINE_MAX);
  const atBottom = pageHeight > viewport && scrollY + viewport >= pageHeight - BOTTOM_SLACK;
  return tripsTop <= line || atBottom;
}

export function initSidebar({top, work, trips}) {
  let pending = false;
  let pinned = false;
  const setPinned = on => {
    if (pinned === on) return;
    pinned = on;
    schedule();
  };
  const update = () => {
    pending = false;
    const root = document.documentElement;
    const onTrips = pinned || viewingTrips({
      tripsTop: trips.getBoundingClientRect().top,
      viewport: root.clientHeight,
      scrollY: window.scrollY,
      pageHeight: root.scrollHeight,
    });
    for (const [item, on] of [[top, !onTrips], [work, onTrips]]) {
      item.classList.toggle("here", on);
      if (on) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    }
  };
  const schedule = () => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(update);
  };
  addEventListener("scroll", schedule, {passive: true});
  addEventListener("resize", schedule);
  new ResizeObserver(schedule).observe(document.body);
  work.addEventListener("click", () => setPinned(true));
  for (const type of USER_INPUT) addEventListener(type, event => {
    if (!work.contains(event.target)) setPinned(false);
  }, {passive: true});
  addEventListener("hashchange", () => setPinned(location.hash === TRIPS_HASH));
  update();
  return {pin: () => setPinned(true)};
}
