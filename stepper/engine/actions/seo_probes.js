/* seo_probes.js: what assert_seo reads in the page. Read-only.
 * ONE EXPRESSION, a function of (options, helpers); see _probes.py.
 */
(options, helpers) => {
  "use strict";
  const { clean, style, shown, selectorOf } = helpers;
  const attr = (el, name) => (el.getAttribute(name) || "").trim();
  const links = [...document.querySelectorAll("link[rel]")];
  const rel = name => links.filter(l => l.relList.contains(name));
  const navigation = performance.getEntriesByType("navigation")[0];

  /** Why a crawler cannot follow this <a>, or "" when it can or when it is no link at all. */
  function dead(a) {
    if (a.hasAttribute("role") || a.hasAttribute("aria-current")) return "";
    const href = attr(a, "href");
    if (/^javascript:/i.test(href)) return "its address is JavaScript";
    if (href) return "";
    // An <a> with no address is an ordinary placeholder, unless it acts like a link.
    return a.hasAttribute("onclick") || style(a).cursor === "pointer" ? "it has no address" : "";
  }

  return {
    url: location.href,
    status: (navigation && navigation.responseStatus) || 0,
    user_agent: navigator.userAgent,
    title: clean(document.title),
    description: clean([...document.querySelectorAll('meta[name="description" i]')].map(m => m.content).join(" ")),
    robots: [...document.querySelectorAll('meta[name="robots" i], meta[name="googlebot" i]')]
      .map(m => [m.name.trim().toLowerCase(), m.content]),
    canonicals: rel("canonical").map(l => ({ href: attr(l, "href"), url: l.href, in_head: !!l.closest("head") })),
    languages: rel("alternate").filter(l => l.hasAttribute("hreflang"))
      .map(l => ({ lang: attr(l, "hreflang"), href: attr(l, "href"), url: l.href })),
    links: [...document.querySelectorAll("a")]
      .filter(a => !options.ignore.some(s => a.closest(s)))
      .map(a => ({ a, why: dead(a) })).filter(({ a, why }) => why && shown(a))
      .map(({ a, why }) => ({ selector: selectorOf(a), why,
                              text: clean(a.textContent || a.getAttribute("aria-label")).slice(0, 80) })),
  };
}
