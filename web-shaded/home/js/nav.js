import {BAR_HEIGHT} from "./landing.js";

const COVER_SHARE = 0.5;
const TRIP_LINE = 0.45;
const SOLID_MARGIN = 80;
const SETTLE_MS = 150;
const MOVED_PX = 2;

export function activeSection({scrollY, coverHeight, heroTop, viewport}) {
  if (scrollY < coverHeight * COVER_SHARE) return "cover";
  return heroTop < viewport * TRIP_LINE ? "trip" : "work";
}

export function isSolid({scrollY, coverHeight}) {
  return scrollY > coverHeight - SOLID_MARGIN;
}

export function initNav({bar, links, cover, gallery, hero}) {
  const line = bar.querySelector(".ind");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let pinned = null;
  let settled = false;
  let anchorY = 0;
  let idle;
  let pending = false;
  let placed = false;
  let current = null;

  const place = key => {
    const link = links[key];
    if (!link.getClientRects().length) {
      line.style.opacity = 0;
      return;
    }
    const barBox = bar.getBoundingClientRect();
    const box = link.getBoundingClientRect();
    if (!placed) line.style.transition = "none";
    line.style.opacity = 1;
    line.style.left = `${box.left - barBox.left}px`;
    line.style.width = `${box.width}px`;
    line.style.top = `${box.bottom - barBox.top}px`;
    if (!placed) {
      placed = true;
      line.getBoundingClientRect();
      line.style.transition = "";
    }
  };
  const update = () => {
    pending = false;
    const coverHeight = cover.offsetHeight;
    bar.classList.toggle("solid", isSolid({scrollY: window.scrollY, coverHeight}));
    const key = pinned ?? activeSection({
      scrollY: window.scrollY,
      coverHeight,
      heroTop: hero.getBoundingClientRect().top,
      viewport: window.innerHeight,
    });
    if (key !== current) {
      current = key;
      for (const [name, link] of Object.entries(links)) {
        if (name === key) link.setAttribute("aria-current", "page");
        else link.removeAttribute("aria-current");
      }
    }
    place(key);
  };
  const schedule = () => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(update);
  };
  const settle = () => {
    clearTimeout(idle);
    idle = setTimeout(() => {
      settled = true;
      anchorY = window.scrollY;
    }, SETTLE_MS);
  };
  const pin = key => {
    pinned = key;
    settled = false;
    settle();
    schedule();
  };
  const onScroll = () => {
    if (pinned && settled && Math.abs(window.scrollY - anchorY) > MOVED_PX) pinned = null;
    else if (pinned && !settled) settle();
    schedule();
  };
  const scrollToTop = top => window.scrollTo({top, behavior: reduced.matches ? "instant" : "smooth"});
  const topOf = el => el.getBoundingClientRect().top + window.scrollY - BAR_HEIGHT;
  const startTabbingAt = section => {
    section.tabIndex = -1;
    section.focus({preventScroll: true});
  };
  const wire = (link, key, section, top) => link.addEventListener("click", event => {
    event.preventDefault();
    pin(key);
    scrollToTop(top());
    startTabbingAt(section);
  });
  wire(links.cover, "cover", cover, () => 0);
  wire(links.work, "work", gallery, () => topOf(gallery));
  wire(links.trip, "trip", hero, () => topOf(hero));
  wire(bar.querySelector(".nm"), "cover", cover, () => 0);

  addEventListener("scroll", onScroll, {passive: true});
  addEventListener("resize", schedule);
  new ResizeObserver(schedule).observe(document.body);
  document.fonts?.ready.then(schedule);
  update();
  return {pin};
}
