export const TRIPS_HASH = "#my-trips";
export const USER_INPUT = ["wheel", "touchstart", "keydown", "pointerdown"];

export const BAR_HEIGHT = 72;

const SETTLE_MS = 600;

export function landingGap({tripsTop, scrollY, maxScroll, offset = 0}) {
  const target = Math.min(Math.max(scrollY + tripsTop - offset, 0), maxScroll);
  return target - scrollY;
}

export function wantsLanding(hash, navigationType) {
  return hash === TRIPS_HASH && navigationType === "navigate";
}

export function trackLandingIntent({targets, initial = null, input = window}) {
  let intent = initial;
  for (const [link, section] of targets) link.addEventListener("click", () => {
    intent = section;
  });
  for (const type of USER_INPUT) input.addEventListener(type, () => {
    intent = null;
  }, {passive: true});
  return () => intent;
}

export function holdLanding(section) {
  const root = document.documentElement;
  const align = () => {
    const gap = landingGap({
      tripsTop: section.getBoundingClientRect().top,
      scrollY: window.scrollY,
      maxScroll: root.scrollHeight - root.clientHeight,
      offset: BAR_HEIGHT,
    });
    if (Math.abs(gap) >= 1) window.scrollBy({top: gap, behavior: "instant"});
  };
  let idle;
  const resettle = () => {
    clearTimeout(idle);
    idle = setTimeout(stop, SETTLE_MS);
  };
  const observer = new ResizeObserver(() => {
    align();
    resettle();
  });
  function stop() {
    clearTimeout(idle);
    observer.disconnect();
    for (const type of [...USER_INPUT, "hashchange"]) removeEventListener(type, stop);
  }
  for (const type of [...USER_INPUT, "hashchange"]) addEventListener(type, stop, {passive: true});
  observer.observe(document.body);
  align();
  resettle();
}
