/**
 * Apply CRUX navigation to the pinned OpenWiki browser assets for live and exported
 * readers. npm ci supplies pristine assets. A repeated install refreshes the outline.
 */
import { readFile, writeFile } from "node:fs/promises";

const local = name => new URL(name, import.meta.url);
const assets = local("node_modules/openwiki/dist/visualize/");
const clientFile = new URL("client.js", assets);
const marker = "\n// CRUX reader assets\n";
const [client, renderer, contents, stylesheet] = await Promise.all([
  readFile(clientFile, "utf8"),
  readFile(local("reader.mjs"), "utf8"),
  readFile(local("contents.json"), "utf8"),
  readFile(new URL("styles.css", assets), "utf8"),
]);

/** Refuse an unknown upstream shape before writing either reader asset. */
function replaceOnce(source, original, replacement) {
  if (source.includes(replacement)) return source;
  if (source.split(original).length !== 2) throw new Error("Review the reader integration for this OpenWiki version");
  return source.replace(original, () => replacement);
}

let reader = client.split(marker)[0];
const sidebar = '    $("#sidebar").replaceChildren(...renderContents(cruxContents, graph.nodes));';
if (!reader.includes(sidebar)) {
  const nativeGroups = /(?<=function buildSidebar\(\) \{\n)[\s\S]*?    \$\("#sidebar"\)\.innerHTML = head \+ body;/u;
  const original = reader.match(nativeGroups)?.[0];
  if (!original) throw new Error("OpenWiki sidebar implementation changed");
  reader = replaceOnce(reader, original, sidebar);
}
reader = replaceOnce(reader, '"openwiki-graph-collapsed"', '"crux-openwiki-graph-collapsed"');
reader = replaceOnce(reader, 'localStorage.getItem(COLLAPSED_KEY) === "1"', 'localStorage.getItem(COLLAPSED_KEY) !== "0"');
const config = JSON.stringify(JSON.parse(contents));
await writeFile(clientFile, reader + marker + renderer + "\nconst cruxContents = " + config + ";\n");
await writeFile(new URL("styles.css", assets), stylesheet.split("/* CRUX reader */")[0] + `/* CRUX reader */
#sidebar { width: min(290px, 35vw); }
#sidebar .sb-group .sb-group { margin: 5px 0 6px 12px; }
#sidebar .sb-group > .nav-item:not(.sb-group-head) { padding-left: 18px; }
#sidebar .sb-group-head { font-size: 12px; text-transform: none; letter-spacing: normal; }
#sidebar .nav-item { white-space: normal; text-align: left; }
`);
