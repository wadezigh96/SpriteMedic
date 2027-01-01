// Off-by-one: page numbers are 1-based for callers.
function page(items, pageNo, perPage = 10) {
  const start = pageNo * perPage;
  return items.slice(start, start + perPage);
}
module.exports = { page };
