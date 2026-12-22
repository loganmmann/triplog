export const columns = (items, count) =>
  Array.from({length: count}, (_, column) => items.filter((_, i) => i % count === column));
