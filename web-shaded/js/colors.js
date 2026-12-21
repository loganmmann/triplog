export const PALETTE = [
  {name: "Raspberry", hex: "#e0457b"},
  {name: "Coral", hex: "#f2664f"},
  {name: "Tangerine", hex: "#f28c28"},
  {name: "Marigold", hex: "#e9b21c"},
  {name: "Emerald", hex: "#2fa35a"},
  {name: "Teal", hex: "#1aa39a"},
  {name: "Azure", hex: "#2e9bd6"},
  {name: "Blue", hex: "#3f6fd8"},
  {name: "Violet", hex: "#7a55d6"},
  {name: "Orchid", hex: "#b44fc4"},
  {name: "Magenta", hex: "#d6339a"},
];

export const CITY_COLORS = {kyoto: "#7a55d6", osaka: "#f28c28", tokyo: "#e0457b"};

const NEIGHBOR_DEGREES = 0.01;
const SIMILAR_DELTA_E = 31;
export const FILL_OPACITY = 0.71;
const LAND = [215, 228, 206];

export function colorForNewCity(boundary, features, assigned) {
  const neighborColors = features
    .filter(f => bordersNear(boundary, f.geometry))
    .map(f => assigned[f.properties.city_id])
    .filter(Boolean);
  const start = Math.max(-1, ...Object.values(assigned).map(hex => PALETTE.findIndex(p => p.hex === hex))) + 1;
  for (let i = 0; i < PALETTE.length; i++) {
    const {hex} = PALETTE[(start + i) % PALETTE.length];
    if (neighborColors.every(neighbor => deltaE(hex, neighbor) >= SIMILAR_DELTA_E)) return hex;
  }
  throw new Error("Every palette color matches or looks too much like a neighboring city's color.");
}

const rings = geometry => geometry.type === "Polygon" ? geometry.coordinates : geometry.coordinates.flat();
const bordersNear = (a, b) => rings(a).some(ringA => rings(b).some(ringB => ringsNear(ringA, ringB)));
const ringsNear = (a, b) => boxesNear(box(a), box(b)) && (verticesNear(a, b) || verticesNear(b, a));
const verticesNear = (points, ring) =>
  points.some(p => ring.some((end, i) => i > 0 && segmentDistance(p, ring[i - 1], end) <= NEIGHBOR_DEGREES));

function box(ring) {
  let w = Infinity, s = Infinity, e = -Infinity, n = -Infinity;
  for (const [lng, lat] of ring) { w = Math.min(w, lng); s = Math.min(s, lat); e = Math.max(e, lng); n = Math.max(n, lat); }
  return {w, s, e, n};
}
const boxesNear = (a, b) =>
  a.w - b.e <= NEIGHBOR_DEGREES && b.w - a.e <= NEIGHBOR_DEGREES && a.s - b.n <= NEIGHBOR_DEGREES && b.s - a.n <= NEIGHBOR_DEGREES;

function segmentDistance([x, y], [ax, ay], [bx, by]) {
  const dx = bx - ax, dy = by - ay, lengthSq = dx * dx + dy * dy;
  const t = lengthSq ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / lengthSq)) : 0;
  return Math.hypot(x - ax - t * dx, y - ay - t * dy);
}

const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
const overLand = hex => rgb(hex).map((c, i) => FILL_OPACITY * c + (1 - FILL_OPACITY) * LAND[i]);
function deltaE(a, b) {
  const labA = lab(overLand(a)), labB = lab(overLand(b));
  return Math.hypot(...labA.map((v, i) => v - labB[i]));
}

const linear = u => u <= 0.04045 ? u / 12.92 : ((u + 0.055) / 1.055) ** 2.4;
function lab(color) {
  const [r, g, b] = color.map(c => linear(c / 255));
  const f = v => v > 0.008856 ? Math.cbrt(v) : 7.787 * v + 16 / 116;
  const x = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047);
  const y = f(0.2126 * r + 0.7152 * g + 0.0722 * b);
  const z = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883);
  return [116 * y - 16, 500 * (x - y), 200 * (y - z)];
}
