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
  const update = () => {
    pending = false;
    const root = document.documentElement;
    const onTrips = viewingTrips({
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
  update();
}
