const polygons = geometry => geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates;

export const contains = (geometry, [x, y]) => polygons(geometry).some(rings => {
  let inside = false;
  for (const ring of rings) {
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i], [xj, yj] = ring[j];
      if ((yi > y) !== (yj > y) && x < xi + (xj - xi) * (y - yi) / (yj - yi)) inside = !inside;
    }
  }
  return inside;
});
