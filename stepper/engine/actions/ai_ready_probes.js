/* ai_ready_probes.js: what assert_ai_ready reads in the page. Read-only.
 * ONE EXPRESSION, a function of (options, helpers); see _probes.py.
 */
(options, helpers) => {
  "use strict";
  const { clean, style, shown, selectorOf } = helpers;
  const navigation = performance.getEntriesByType("navigation")[0];
  const ignored = el => options.ignore.some(s => el.closest(s));
  const SILENT = "script, style, template, noscript";
  // Not the page's subject: menus, controls and what a person typed.
  const ASIDE = "nav, button, select, textarea, option, [role=navigation], [aria-hidden=true]";
  const FRAME = "header, footer, aside, [role=banner], [role=contentinfo], [role=complementary], [role=dialog]";

  const main = [...document.querySelectorAll("main, [role=main]")].find(shown);
  const root = main || document.body;

  /** The text of each paragraph, heading, cell and so on, whole even when parts of it are bold or linked. */
  function blocks() {
    const found = new Map();
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node; (node = walker.nextNode());) {
      const el = node.parentElement;
      if (!node.data.trim() || el.closest(SILENT) || el.closest(ASIDE) || ignored(el)) continue;
      if (!main && el.closest(FRAME)) continue;
      // Not `shown`: text that fades in while scrolling is part of the page too.
      if (el.checkVisibility && !el.checkVisibility({ visibilityProperty: true })) continue;
      let box = el;
      while (box !== root && /^(inline|contents)/.test(style(box).display)) box = box.parentElement;
      found.set(box, (found.get(box) || "") + node.data);
    }
    return [...found].map(([el, text]) => ({ selector: selectorOf(el), text: clean(text) }));
  }

  /** All the text of the page, closed menus and accordions included. */
  function allText() {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const out = [document.title];
    for (let node; (node = walker.nextNode());) if (!node.parentElement.closest(SILENT)) out.push(node.data);
    return out.join(" ");
  }

  return {
    url: location.href,
    status: (navigation && navigation.responseStatus) || 0,
    user_agent: navigator.userAgent,
    root: selectorOf(root),
    blocks: blocks(),
    text: allText(),
    headings: [...document.querySelectorAll("h1, h2, h3, h4, h5, h6, [role=heading]")]
      .filter(h => !ignored(h) && shown(h) && clean(h.textContent))
      .map(h => ({ selector: selectorOf(h), text: clean(h.textContent).slice(0, 80),
                   level: Number(h.getAttribute("aria-level") || (/^H[1-6]$/.test(h.tagName) ? h.tagName[1] : 2)) })),
    data: [...document.querySelectorAll('script[type="application/ld+json" i]')].map(s => s.textContent),
  };
}
