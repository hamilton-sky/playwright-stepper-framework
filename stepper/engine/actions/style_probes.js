/* style_probes.js: what `assert_style` (style.py) reads from the page.
 *
 * ONE EXPRESSION, a function: page.evaluate(`(${source})(${JSON.stringify({ignore: [...]})})`).
 * It measures and groups; style.py decides what breaks a rule. No dependencies, no network,
 * read-only: it never changes the page.
 *
 * -> { viewport: {width, height},
 *      text:    [{ font, size, count, examples }],         one per first font family + size
 *      spacing: [{ property, value, count, examples }],    property: margin | padding | gap
 *      edges:   [{ side, distance, count, examples }] }    text to the screen's left / right edge
 *    spacing is null in a browser that cannot tell `margin: auto` from a length.
 *    examples = up to 3 of { selector, text }.
 */
(opts) => {
  "use strict";
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "OPTION", "OPTGROUP", "BR", "WBR"]);
  const TEXT_FIELD = 'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=range])'
                   + ':not([type=color]):not([type=file]):not([type=image]), textarea, select';
  const round = n => Math.round(n * 10) / 10;
  const clean = s => String(s || "").replace(/\s+/g, " ").trim();
  const style = el => getComputedStyle(el);
  // As assert_layout does: a phone zooms out to fit a page that is too wide, and the screen is what a person sees.
  const width = Math.min(document.documentElement.clientWidth || innerWidth, screen.width || innerWidth);
  const height = Math.min(innerHeight, screen.height || innerHeight);

  /** Shown to a sighted person. Text kept for screen readers only (a 1px or clipped-away box) is not. */
  function shown(el) {
    const s = style(el);
    if (s.visibility !== "visible" || el.closest("[inert]")) return false;
    const box = el.getBoundingClientRect();
    if (box.right + scrollX <= 0 || box.bottom + scrollY <= 0) return false;
    for (let e = el; e && e !== document.body; e = e.parentElement) {
      const p = style(e), r = e.getBoundingClientRect();
      if (p.display === "none" || p.opacity === "0") return false;
      if (p.display !== "contents" && p.display !== "inline" && r.width <= 1 && r.height <= 1 && p.overflow !== "visible") return false;
      if (/^rect\((0|1)px,? (0|1)px,? (0|1)px,? (0|1)px\)$/.test(p.clip) || p.clipPath === "inset(50%)") return false;
    }
    return box.width > 0 && box.height > 0;
  }

  function selectorOf(el) {
    const parts = [];
    for (let e = el; e && parts.length < 4; e = e.parentElement) {
      const id = e.getAttribute("data-testid");
      if (id) { parts.unshift(`[data-testid="${id}"]`); break; }
      if (e.id && /^[A-Za-z][\w-]*$/.test(e.id)) { parts.unshift("#" + e.id); break; }
      const tag = e.tagName.toLowerCase();
      const names = [...e.classList].filter(c => /^[A-Za-z_-][\w-]*$/.test(c)).slice(0, 2);
      const twins = e.parentElement ? [...e.parentElement.children].filter(c => c.tagName === e.tagName) : [];
      parts.unshift(tag + names.map(c => "." + c).join("")
                    + (twins.length > 1 ? `:nth-of-type(${twins.indexOf(e) + 1})` : ""));
      if (tag === "body") break;
    }
    return parts.join(" > ");
  }

  const groups = { text: new Map(), spacing: new Map(), edges: new Map() };
  function add(kind, fields, el) {
    const key = JSON.stringify(fields);
    let g = groups[kind].get(key);
    if (!g) groups[kind].set(key, g = { ...fields, count: 0, examples: [] });
    g.count++;
    // A field's value is what a person typed, so only its selector is reported.
    if (g.examples.length < 3) {
      const field = el.matches("input, textarea, select");
      g.examples.push({ selector: selectorOf(el), text: field ? "" : clean(el.innerText).slice(0, 60) });
    }
  }

  const firstFamily = s => clean(s.fontFamily.split(",")[0]).replace(/^["']|["']$/g, "");

  /** The element's own text on screen, or null when it is scrolled or cut off inside a container. */
  function ownTextBox(el, nodes) {
    let left = Infinity, right = -Infinity;
    if (nodes.length) {
      const range = document.createRange();
      for (const n of nodes) {
        range.selectNodeContents(n);
        for (const r of range.getClientRects()) if (r.width) { left = Math.min(left, r.left); right = Math.max(right, r.right); }
      }
    } else ({ left, right } = el.getBoundingClientRect());
    if (left > right) return null;
    for (let p = el; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      const s = style(p);
      if (s.overflowX === "visible") continue;
      const r = p.getBoundingClientRect();
      if (/auto|scroll/.test(s.overflowX) && p.scrollWidth > p.clientWidth + 1) return null;
      if (left < r.left - 1 || right > r.right + 1) return null;
    }
    return { left: left + scrollX, right: right + scrollX };
  }

  const typed = "computedStyleMap" in Element.prototype;
  const SPACING = {
    margin: ["margin-top", "margin-right", "margin-bottom", "margin-left"],
    padding: ["padding-top", "padding-right", "padding-bottom", "padding-left"],
    gap: ["row-gap", "column-gap"],
  };

  for (const el of [document.body, ...document.body.querySelectorAll("*")]) {
    if (SKIP.has(el.tagName) || el.closest("svg") || opts.ignore.some(s => el.closest(s)) || !shown(el)) continue;

    const nodes = [...el.childNodes].filter(n => n.nodeType === 3 && clean(n.data));
    if (nodes.length || el.matches(TEXT_FIELD)) {
      const s = style(el);
      add("text", { font: firstFamily(s), size: round(parseFloat(s.fontSize)) }, el);
      const box = ownTextBox(el, nodes);
      if (box && box.right > 0 && box.left < width) {
        add("edges", { side: "left", distance: round(box.left) }, el);
        add("edges", { side: "right", distance: round(width - box.right) }, el);
      }
    }

    // A checkbox's or radio's margins are the browser's own.
    if (typed && !el.matches("input[type=checkbox], input[type=radio]")) {
      const map = el.computedStyleMap();
      for (const [property, names] of Object.entries(SPACING)) {
        const values = new Set();
        for (const name of names) {
          // `auto`, `normal` and percentages follow the screen, so only lengths are held to a step.
          const v = map.get(name);
          if (v && v.unit === "px" && v.value) values.add(round(Math.abs(v.value)));
        }
        for (const value of values) add("spacing", { property, value }, el);
      }
    }
  }

  const list = (kind, order) => [...groups[kind].values()].sort(order);
  return {
    viewport: { width, height },
    text: list("text", (a, b) => b.count - a.count),
    spacing: typed ? list("spacing", (a, b) => b.count - a.count) : null,
    edges: list("edges", (a, b) => a.distance - b.distance),
  };
}
