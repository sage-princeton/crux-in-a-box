/** Render the project's ordered page tree using OpenWiki's native navigation buttons. */
export function renderContents(contents, pages) {
  const nodes = new Map(pages.map(page => [page.id, page]));

  /** Build one navigation row or a labelled group containing its child rows. */
  function renderEntry([label, entry]) {
    const group = typeof entry === "object";
    const page = nodes.get(group ? entry.$page : entry);
    const children = group ? Object.entries(entry).filter(([key]) => key !== "$page") : [];
    if (!page && !children.length) return null;

    const row = document.createElement(page ? "button" : "div");
    row.textContent = label;
    if (page) {
      row.type = "button";
      row.className = "nav-item";
      row.dataset.id = page.id;
    }
    if (!group) return row;

    row.classList.add("sb-group-head");
    const section = document.createElement("section");
    section.className = "sb-group";
    section.setAttribute("aria-label", label);
    section.append(row, ...children.map(renderEntry).filter(Boolean));
    return section;
  }

  return Object.entries(contents).map(renderEntry).filter(Boolean);
}
