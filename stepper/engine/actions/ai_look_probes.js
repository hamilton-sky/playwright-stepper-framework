/* ai_look_probes.js: what `check_ai_look` (ai_look.py) reads from the page.
 *
 * ONE EXPRESSION, a function of the options and probe_helpers.js; _probes.py runs it.
 * It finds each sign; ai_look.py decides how much it counts and matches the wording.
 * No dependencies, no network, read-only: it never changes the page.
 *
 * -> { viewport: {width, height},
 *      signs: { <sign>: {count, examples} },    examples = up to 3 of { selector, text }
 *      text:  [{ selector, text }] }            every shown block of text, once
 */
(opts, helpers) => {
  "use strict";
  const { clean, style, shown, selectorOf } = helpers;
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "OPTION", "OPTGROUP", "BR", "WBR"]);
  const signs = {};
  // A field's value is what a person typed, so only its selector is reported.
  const wording = el => el.matches("input, textarea, select") ? "" : clean(el.innerText);
  function add(sign, el) {
    const s = signs[sign] ||= { count: 0, examples: [] };
    s.count++;
    if (s.examples.length < 3) s.examples.push({ selector: selectorOf(el), text: wording(el).slice(0, 60) });
  }

  // The canvas is never attached: it turns any CSS colour, oklch included, into red, green and blue.
  const pen = Object.assign(document.createElement("canvas"), { width: 1, height: 1 })
    .getContext("2d", { willReadFrequently: true });
  const known = new Map();
  function colour(css) {
    if (!known.has(css)) {
      pen.clearRect(0, 0, 1, 1);
      pen.fillStyle = "#000";
      pen.fillStyle = css;
      pen.fillRect(0, 0, 1, 1);
      const [r, g, b, a] = pen.getImageData(0, 0, 1, 1).data.map(Number);
      const max = Math.max(r, g, b), strength = (max - Math.min(r, g, b)) / 255;
      let hue = 0;
      if (strength) {
        const d = strength * 255;
        hue = 60 * (max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4);
      }
      known.set(css, { hue, strength, alpha: a / 255 });
    }
    return known.get(css);
  }
  const COLOUR = /(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\([^()]*\)|#[0-9a-f]{3,8}\b/gi;
  const coloured = (css, least) => { const c = colour(css); return c.alpha >= 0.1 && c.strength >= least; };
  const purple = css => coloured(css, 0.15) && colour(css).hue >= 236 && colour(css).hue <= 310;
  const gradientColours = s => /gradient\(/.test(s.backgroundImage) ? s.backgroundImage.match(COLOUR) || [] : [];

  // \p{Emoji_Presentation} leaves out (c), arrows and digits; flags belong to language menus.
  const EMOJI = /(?!\p{RI})(?:\p{Emoji_Presentation}|\p{Extended_Pictographic}\uFE0F)/u;
  const startsWithEmoji = t => t.search(EMOJI) === 0;
  const px = v => parseFloat(v) || 0;
  const boxed = s => px(s.borderTopLeftRadius) > 0 && (px(s.borderTopWidth) > 0 || s.boxShadow !== "none"
    || colour(s.backgroundColor).alpha > 0 || s.backgroundImage !== "none");
  const ownText = el => [...el.childNodes].filter(n => n.nodeType === 3).map(n => clean(n.data)).join(" ").trim();

  const pseudo = (el, which) => { const p = getComputedStyle(el, which); return p.content === "none" ? null : p; };
  const SIDES = ["Top", "Right", "Bottom", "Left"];
  const flat = side => side === "Top" || side === "Bottom";

  /** The side of the box a thin coloured strip lies along, given its size and its distance from each side. */
  function stripSide(box, width, height, gap, css) {
    if (!coloured(css, 0.15)) return null;
    return SIDES.find(side => (flat(side) ? height >= 2 && height <= 8 && width >= 0.8 * box.width
                                          : width >= 2 && width <= 8 && height >= 0.8 * box.height)
                              && Math.abs(gap[side]) <= 2) || null;
  }

  /**
   * A coloured line along one side of a rounded box, however it was drawn: a border, a hard inset
   * shadow, a ::before or ::after strip, or an empty child laid along the edge.
   */
  function hasSideLine(el, s, box) {
    if (box.width < 80 || box.height < 24) return false;
    if (!["TopLeft", "TopRight", "BottomLeft", "BottomRight"].some(c => px(s[`border${c}Radius`]) > 0)) return false;
    // Along the top or bottom, a tab, a button or a field has one too: only a card-sized box counts.
    const counts = side => side && (!flat(side) || box.height >= 60);

    for (const side of SIDES) {
      const rest = Math.max(...SIDES.filter(o => o !== side).map(o => px(s[`border${o}Width`])));
      if (counts(side) && px(s[`border${side}Width`]) >= 2 && rest <= 1
          && s[`border${side}Style`] !== "none" && coloured(s[`border${side}Color`], 0.15)) return true;
    }
    for (const one of s.boxShadow.split(/,(?![^(]*\))/)) {
      const [x, y, blur, spread] = (one.replace(COLOUR, "").match(/-?[\d.]+px/g) || []).map(px), c = one.match(COLOUR);
      if (!/inset/.test(one) || !c || blur > 1 || spread || !!x === !!y || Math.abs(x || y) < 2 || Math.abs(x || y) > 8) continue;
      if (counts(x > 0 ? "Left" : x < 0 ? "Right" : y > 0 ? "Top" : "Bottom") && coloured(c[0], 0.15)) return true;
    }
    const paint = l => gradientColours(l)[0] || l.backgroundColor;
    for (const l of [pseudo(el, "::before"), pseudo(el, "::after")]) {
      if (!l || l.position !== "absolute" || s.position === "static") continue;
      if (counts(stripSide(box, px(l.width), px(l.height), { Top: px(l.top), Right: px(l.right), Bottom: px(l.bottom), Left: px(l.left) }, paint(l)))) return true;
    }
    return [...el.children].some(c => {
      if (clean(c.textContent) || c.children.length || !shown(c)) return false;
      const r = c.getBoundingClientRect();
      return counts(stripSide(box, r.width, r.height,
        { Top: r.top - box.top, Right: box.right - r.right, Bottom: box.bottom - r.bottom, Left: r.left - box.left }, paint(style(c))));
    });
  }

  /** A rounded box that holds an icon, a heading and a line or two. An icon on a button is the button's. */
  function isIconCard(el) {
    if (!boxed(style(el)) && !(el.children.length === 1 && boxed(style(el.firstElementChild)))) return false;
    const heading = el.querySelector("h2, h3, h4, h5, h6"), text = clean(el.innerText);
    if (!heading || text.length > 300 || text.length <= clean(heading.innerText).length) return false;
    const icon = [...el.querySelectorAll("svg, img, i")].find(i => {
      const control = i.closest("button, a, label");
      return !control || control.contains(heading) || !el.contains(control);
    });
    return startsWithEmoji(text) || !!icon && icon.getBoundingClientRect().width <= 72;
  }

  const text = [], taken = new Set();
  for (const el of [document.documentElement, document.body, ...document.body.querySelectorAll("*")]) {
    if (SKIP.has(el.tagName) || el.closest("svg") || opts.ignore.some(q => el.closest(q)) || !shown(el)) continue;
    const s = style(el), box = el.getBoundingClientRect(), own = ownText(el);

    if (hasSideLine(el, s, box)) add("side_border", el);

    const clipped = (s.backgroundClip || s.webkitBackgroundClip || "").includes("text");
    if (clipped && new Set(gradientColours(s)).size > 1) add("gradient_text", el);
    const layers = [clipped ? null : s, pseudo(el, "::before"), pseudo(el, "::after")].filter(Boolean);
    if (box.width >= 40 && box.height >= 16
        && layers.some(l => { const c = gradientColours(l); return new Set(c).size > 1 && c.some(purple); })) add("purple_gradient", el);

    // Coloured, soft and wide: a glow. A grey shadow is just a shadow.
    if (s.boxShadow.split(/,(?![^(]*\))/).some(one => {
      const lengths = one.replace(COLOUR, "").match(/-?[\d.]+px/g) || [], c = one.match(COLOUR);
      return c && !/inset/.test(one) && px(lengths[2]) >= 16 && coloured(c[0], 0.25);
    })) add("glow", el);

    if (own && startsWithEmoji(own)
        && (!clean(own.replace(new RegExp(EMOJI.source, "gu"), "").replace(/[\u200D\uFE0F]/g, ""))
            || el.matches("h1, h2, h3, h4, h5, h6, button, a, li, summary"))) add("emoji_icons", el);

    const capitals = s.textTransform === "uppercase" || own === own.toUpperCase() && own !== own.toLowerCase();
    if (own.length >= 3 && own.length <= 40 && capitals && px(s.fontSize) <= 14
        && px(s.letterSpacing) >= 0.04 * px(s.fontSize) && !el.closest("th")) add("small_capital_labels", el);

    const cards = [...el.children].filter(c => shown(c) && isIconCard(c));
    if (cards.length >= 3) add("icon_card_grid", el);

    // An inline piece of a sentence is read with its sentence.
    if (own && el !== document.body) {
      if (!(s.display.startsWith("inline") && taken.has(el.parentElement))) text.push({ selector: selectorOf(el), text: wording(el) });
      taken.add(el);
    }
  }
  return { viewport: { width: innerWidth, height: innerHeight }, signs, text };
}
