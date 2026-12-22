const TEXT_FIELDS = ["photo", "title", "tagline", "description"];
const SHAPE = /^\d+\/\d+$/;

function parseTrip(trip, i) {
  for (const field of TEXT_FIELDS) {
    if (typeof trip?.[field] !== "string" || !trip[field].trim()) throw new Error(`Trip ${i + 1} needs text in "${field}".`);
  }
  const {photo, title, tagline, description, shape = "3/2"} = trip;
  if (!SHAPE.test(shape)) throw new Error(`${title} has the shape "${shape}". Use a shape like "4/3".`);
  return {photo, title, tagline, description, shape};
}

export async function loadTrips(url) {
  const res = await fetch(url, {cache: "no-cache"});
  if (!res.ok) throw new Error(`HTTP ${res.status}.`);
  const trips = await res.json();
  if (!Array.isArray(trips)) throw new Error("The file must hold a list of trips.");
  return trips.map(parseTrip);
}
