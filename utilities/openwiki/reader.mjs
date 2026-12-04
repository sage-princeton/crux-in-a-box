/** Build the ordered sidebar and place generated detail pages under their parent article. */
export function renderContents(contents, pages) {
  const nodes = new Map(pages.map(page => [page.id, page]));

  /** Collect configured article IDs so automatic discovery never duplicates a navigation entry. */
  function configuredPages(entry) {
    return typeof entry === "string" ? [entry] : Object.values(entry).flatMap(configuredPages);
  }

  const configured = new Set(configuredPages(contents));
  const childrenByParent = new Map();
  for (const page of pages.toSorted((a, b) => a.title.localeCompare(b.title))) {
    const split = page.id.lastIndexOf("/");
    if (split < 0 || configured.has(page.id) || page.id.endsWith("/index")) continue;
    const parent = page.id.slice(0, split);
    if (!childrenByParent.has(parent)) childrenByParent.set(parent, []);
    childrenByParent.get(parent).push([page.title, page.id]);
  }

  /** Render one article or labelled section, keeping configured children first. */
  function renderEntry([label, entry]) {
    const group = typeof entry === "object";
    const id = group ? entry.$page : entry;
    const page = nodes.get(id);
    const listed = group ? Object.entries(entry).filter(([key]) => key !== "$page") : [];
    const children = [...listed, ...(childrenByParent.get(id) ?? [])].map(renderEntry).filter(Boolean);
    if (!page && !children.length) return null;

    const row = document.createElement(page ? "button" : "div");
    row.textContent = label;
    if (page) {
      row.type = "button";
      row.className = "nav-item";
      row.dataset.id = page.id;
    }
    if (!children.length) return row;
    row.classList.add("sb-group-head");
    const section = document.createElement("section");
    section.className = "sb-group";
    section.setAttribute("aria-label", label);
    section.append(row, ...children);
    return section;
  }

  return Object.entries(contents).map(renderEntry).filter(Boolean);
}
