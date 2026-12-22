const POSITION = /^\d{1,3}% \d{1,3}%$/;

const SLIDE_MS = 7000;
const LABEL_FADE_MS = 450;

export function parseSlides(list) {
  if (!Array.isArray(list)) throw new Error("The file must hold a list of slides.");
  if (!list.length) throw new Error("The file has no slides.");
  return list.map((slide, i) => {
    for (const field of ["photo", "location"]) {
      if (typeof slide?.[field] !== "string" || !slide[field].trim()) throw new Error(`Slide ${i + 1} needs text in "${field}".`);
    }
    const {photo, location, position = "50% 50%"} = slide;
    if (!POSITION.test(position)) throw new Error(`Slide ${i + 1} has the position "${position}". Use a position like "50% 40%".`);
    return {photo, location, position};
  });
}

export async function loadSlides(url) {
  const res = await fetch(url, {cache: "no-cache"});
  if (!res.ok) throw new Error(`HTTP ${res.status}.`);
  return parseSlides(await res.json());
}

export function initCover({cover, slides, photosUrl}) {
  const track = cover.querySelector(".track");
  const label = cover.querySelector(".loc");
  const dotBox = cover.querySelector(".dots");
  const arrows = cover.querySelectorAll(".arr");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const images = slides.map(({photo, position}) => {
    const img = document.createElement("img");
    img.className = "slide";
    img.src = photosUrl + encodeURIComponent(photo);
    img.alt = "";
    img.decoding = "async";
    img.style.objectPosition = position;
    return img;
  });
  track.replaceChildren(...images);
  label.textContent = slides[0].location;
  label.hidden = false;
  if (slides.length < 2) return;

  const dots = slides.map(({location}, i) => {
    const dot = document.createElement("button");
    dot.type = "button";
    dot.setAttribute("aria-label", `Show photo ${i + 1} of ${slides.length}: ${location}`);
    dot.addEventListener("click", () => {
      go(i);
      restart();
    });
    return dot;
  });
  dotBox.replaceChildren(...dots);
  dotBox.hidden = false;
  for (const arrow of arrows) arrow.hidden = false;

  let index = 0;
  let labelTimer;
  let autoplay;
  const go = (next, fade = true) => {
    index = (next + slides.length) % slides.length;
    dots.forEach((dot, i) => {
      dot.classList.toggle("on", i === index);
      if (i === index) dot.setAttribute("aria-current", "true");
      else dot.removeAttribute("aria-current");
    });
    track.style.transform = `translateX(${-100 * index}%)`;
    clearTimeout(labelTimer);
    if (!fade) return;
    if (reduced.matches) {
      label.textContent = slides[index].location;
      label.style.opacity = 1;
      return;
    }
    label.style.opacity = 0;
    labelTimer = setTimeout(() => {
      label.textContent = slides[index].location;
      label.style.opacity = 1;
    }, LABEL_FADE_MS);
  };
  const restart = () => {
    clearInterval(autoplay);
    autoplay = setInterval(() => go(index + 1), SLIDE_MS);
  };
  cover.querySelector(".arr.l").addEventListener("click", () => {
    go(index - 1);
    restart();
  });
  cover.querySelector(".arr.r").addEventListener("click", () => {
    go(index + 1);
    restart();
  });
  go(0, false);
  restart();
}
