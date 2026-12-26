/* probe_helpers.js: what the other *_probes.js scripts share, apart from layout_probes.js.
 * ONE EXPRESSION, a function that returns the helpers. Read-only: it never changes the page.
 */
() => {
  "use strict";
  const clean = s => String(s || "").replace(/\s+/g, " ").trim();
  const style = el => getComputedStyle(el);

  /** Shown to a sighted person. Text kept for screen readers only (a 1px or clipped-away box) is not. */
  function shown(el) {
    const s = style(el);
    if (s.visibility !== "visible" || el.closest("[inert]")) return false;
    // The content of a closed <details> still has a size, but it is not painted.
    if (el.checkVisibility && !el.checkVisibility()) return false;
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

  return { clean, style, shown, selectorOf };
}
