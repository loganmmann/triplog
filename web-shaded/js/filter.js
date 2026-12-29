export const matchesFilters = (photo, time, subjects) =>
  (time === "all" || photo.time === time) &&
  (subjects.size === 0 || photo.subjects.some(s => subjects.has(s)));

export const visiblePhotos = (city, time, subjects) => city.photos.filter(p => matchesFilters(p, time, subjects));
