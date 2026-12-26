/* layout-probes.js: in-page layout checks shared by trial/screenshots.py, the stepper's `assert_layout`
 * action (stepper/engine/actions/layout_probes.js started as a copy) and, in Phase 2, the finish gate.
 *
 * This file is ONE EXPRESSION, an IIFE that returns the API, so a caller evaluates it as
 *     page.evaluate(`() => { const probes = ${source}; return probes.run(${JSON.stringify(opts)}); }`)
 * It also sets window.__layoutProbes. No dependencies, no network, read-only: it never changes the page.
 *
 * run(opts) -> { viewport: {width, height, phone}, rules: [...ran], violations: [Violation] }
 *   and offScreen, how many controls covered-control could not judge, when that rule ran
 *   opts.checks     rule names to run (default: all of RULES; EXTRA_RULES run only when named)
 *   opts.ignore     CSS selectors; an element inside a match is skipped
 *   opts.minTarget  smallest interactive target in CSS px (default 24, WCAG 2.5.8)
 *   opts.phoneMax   a viewport narrower than this is a phone (default 768, the kits' one breakpoint)
 * Violation = { rule, selector, text, rect: {x, y, width, height}, detail }
 */
(function () {
  "use strict";

  var RULES = [
    "page-hscroll", "offscreen", "clipped-text", "box-overflow", "overlap", "heading-lines", "heading-uuid",
    "table-cell", "target-size", "dialog-fits", "nav-landmark", "nav-link-name", "phone-nav",
    "no-permanent-drawer-on-phone",
  ];
  // Matters of the project's own design, or slow to be sure about: a flow asks for these by name.
  var EXTRA_RULES = ["row-heights", "covered-control", "cut-off-control", "controls-overlap"];
  var UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
  var TOL = 1;
  var SKIP_TAGS = { SCRIPT: 1, STYLE: 1, NOSCRIPT: 1, TEMPLATE: 1, HEAD: 1, META: 1, LINK: 1, TITLE: 1, BR: 1, WBR: 1 };
  var INTERACTIVE = 'a[href], button, [role="button"], [role="link"], [role="menuitem"], [role="tab"], summary, select, textarea, input:not([type="hidden"])';

  var CONTROL = 'button, [role="button"], select, textarea, input:not([type="hidden"]), a[href], summary';

  function cs(el) { return getComputedStyle(el); }
  function rectOf(el) { return el.getBoundingClientRect(); }
  function plainRect(r) {
    return { x: Math.round(r.left * 10) / 10, y: Math.round(r.top * 10) / 10, width: Math.round(r.width * 10) / 10, height: Math.round(r.height * 10) / 10 };
  }
  function clean(s) { return String(s == null ? "" : s).replace(/\s+/g, " ").trim(); }
  function snippet(el) { var t = clean(el.innerText || el.textContent); return t.length > 80 ? t.slice(0, 77) + "..." : t; }

  /** Rendered, not hidden, not inert, and larger than a 1px clip. */
  function isVisible(el) { return rendered(el, false); }
  function rendered(el, ignoreInert) {
    if (!el.isConnected) return false;
    var s = cs(el);
    if (s.display === "none" || s.visibility === "hidden" || s.visibility === "collapse") return false;
    if (!ignoreInert && el.closest("[inert]")) return false;
    // A native modal <dialog> makes the rest of the page inert without an [inert] attribute: nobody can reach it.
    if (!ignoreInert) {
      var modal = null;
      try { modal = document.querySelector("dialog:modal"); } catch (e) { modal = null; }
      if (modal && !modal.contains(el) && !el.contains(modal)) return false;
    }
    var r = rectOf(el);
    if (r.width < 2 && r.height < 2) return false;
    return true;
  }
  /** Not in the accessibility tree: aria-hidden anywhere above, or inert. */
  function inA11yTree(el) { return !el.closest('[aria-hidden="true"], [inert]'); }

  function selectorOf(el) {
    var parts = [];
    for (var cur = el, depth = 0; cur && cur.nodeType === 1 && depth < 5; cur = cur.parentElement, depth++) {
      var tid = cur.getAttribute("data-testid");
      if (tid) { parts.unshift('[data-testid="' + tid + '"]'); break; }
      if (cur.id && !/^[:\d]/.test(cur.id) && !/[:.]/.test(cur.id)) { parts.unshift("#" + cur.id); break; }
      var tag = cur.tagName.toLowerCase();
      if (tag === "html" || tag === "body") { parts.unshift(tag); break; }
      var cls = (typeof cur.className === "string" ? cur.className : "").split(/\s+/).filter(function (c) { return c && /^[A-Za-z_-][\w-]*$/.test(c); }).slice(0, 2);
      var seg = tag + (cls.length ? "." + cls.join(".") : "");
      var sibs = cur.parentElement ? Array.prototype.filter.call(cur.parentElement.children, function (c) { return c.tagName === cur.tagName; }) : [];
      if (sibs.length > 1) seg += ":nth-of-type(" + (sibs.indexOf(cur) + 1) + ")";
      parts.unshift(seg);
    }
    return parts.join(" > ");
  }

  function lineHeightPx(s) {
    var lh = parseFloat(s.lineHeight);
    if (isFinite(lh)) return lh;
    var fs = parseFloat(s.fontSize);
    return (isFinite(fs) ? fs : 16) * 1.2;
  }

  function clipsX(s) { return s.overflowX === "hidden" || s.overflowX === "clip"; }
  function scrolls(s) { return s.overflowX === "auto" || s.overflowX === "scroll"; }

  /** An ancestor (not html or body) that scrolls horizontally, so what is inside it may be wider than the page. */
  function inScrollContainer(el) {
    for (var p = el.parentElement; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      if (scrolls(cs(p))) return true;
    }
    return false;
  }
  /** An ancestor that clips or scrolls horizontally: the element cannot push the page wider. */
  function containedX(el) {
    for (var p = el.parentElement; p && p !== document.body && p !== document.documentElement; p = p.parentElement) {
      var s = cs(p);
      if (scrolls(s) || clipsX(s)) return true;
    }
    return false;
  }

  function accessibleName(el) {
    var a = el.getAttribute("aria-label");
    if (a && a.trim()) return clean(a);
    var by = el.getAttribute("aria-labelledby");
    if (by) {
      var t = by.split(/\s+/).map(function (id) { var n = document.getElementById(id); return n ? clean(n.textContent) : ""; }).join(" ").trim();
      if (t) return t;
    }
    var txt = clean(el.innerText);
    if (txt) return txt;
    var img = el.querySelector("img[alt], svg title, [aria-label]");
    if (img) return clean(img.getAttribute("alt") || img.getAttribute("aria-label") || img.textContent);
    var title = el.getAttribute("title");
    return title ? clean(title) : "";
  }

  function run(opts) {
    opts = opts || {};
    var checks = Array.isArray(opts.checks) && opts.checks.length ? opts.checks : RULES;
    var unknown = checks.filter(function (c) { return RULES.indexOf(c) < 0 && EXTRA_RULES.indexOf(c) < 0; });
    if (unknown.length) throw new Error("unknown layout rule(s): " + unknown.join(", ") + ". Rules: " + RULES.concat(EXTRA_RULES).join(", "));
    var ignore = Array.isArray(opts.ignore) ? opts.ignore : (opts.ignore ? [opts.ignore] : []);
    var minTarget = typeof opts.minTarget === "number" ? opts.minTarget : 24;
    var phoneMax = typeof opts.phoneMax === "number" ? opts.phoneMax : 768;
    var vw = document.documentElement.clientWidth || window.innerWidth;
    // A phone emulator zooms the layout viewport out to fit a page that is too wide, so innerHeight can be the whole
    // page; the screen is what a person sees.
    var vh = Math.min(window.innerHeight, (window.screen && window.screen.height) || window.innerHeight);
    var phone = vw < phoneMax;
    var on = {};
    checks.forEach(function (c) { on[c] = true; });
    var out = [];

    function ignored(el) {
      for (var i = 0; i < ignore.length; i++) { try { if (el.closest(ignore[i])) return true; } catch (e) { throw new Error("ignore: bad selector " + ignore[i]); } }
      return false;
    }
    function add(rule, el, detail) {
      out.push({ rule: rule, selector: selectorOf(el), text: snippet(el), rect: plainRect(rectOf(el)), detail: detail });
    }

    var all = Array.prototype.filter.call(document.body.querySelectorAll("*"), function (el) {
      return !SKIP_TAGS[el.tagName] && !(el instanceof SVGElement && el.tagName !== "svg") && !ignored(el);
    });
    var shown = all.filter(isVisible);

    // page-hscroll: the page itself scrolls sideways.
    if (on["page-hscroll"]) {
      var de = document.documentElement;
      var sw = Math.max(de.scrollWidth, document.body.scrollWidth);
      if (sw > de.clientWidth + TOL) {
        out.push({ rule: "page-hscroll", selector: "html", text: "", rect: { x: 0, y: 0, width: sw, height: de.scrollHeight },
          detail: "the page is " + sw + "px wide in a " + de.clientWidth + "px viewport" });
      }
    }

    // offscreen: a visible element outside the viewport sideways, with nothing above it that clips or scrolls.
    if (on["offscreen"]) {
      var off = shown.filter(function (el) {
        if (!inA11yTree(el)) return false;
        var r = rectOf(el);
        if (r.right <= vw + TOL && r.left >= -TOL) return false;
        return !containedX(el);
      });
      // Report the outermost offender: its children are off the page because it is.
      off.filter(function (el) { return !off.some(function (o) { return o !== el && o.contains(el); }); }).forEach(function (el) {
        var r = rectOf(el);
        add("offscreen", el, "spans " + Math.round(r.left) + ".." + Math.round(r.right) + "px of a " + vw + "px viewport");
      });
    }

    // clipped-text: overflow hides text, and nothing carries the full text as a tooltip.
    if (on["clipped-text"]) {
      shown.forEach(function (el) {
        var s = cs(el);
        var hides = clipsX(s) || s.overflowY === "hidden" || s.overflowY === "clip";
        if (!hides || !clean(el.textContent)) return;
        if (!(el.scrollWidth > el.clientWidth + TOL || el.scrollHeight > el.clientHeight + TOL)) return;
        if (el.clientWidth === 0 && el.clientHeight === 0) return;
        if (!clean(el.textContent)) return;
        var tip = el.closest("[title]");
        if (tip && clean(tip.getAttribute("title"))) return;
        // A title on an inner element that wraps the whole text (<h1><span title="...">) shows on hover just the same.
        var inner = el.querySelector("[title]");
        if (inner && clean(inner.getAttribute("title")) && clean(inner.textContent) === clean(el.textContent)) return;
        if (inScrollContainer(el) && !s.textOverflow.match(/ellipsis/) && !(s.webkitLineClamp && s.webkitLineClamp !== "none")) return;
        add("clipped-text", el, "text is cut off (scroll " + el.scrollWidth + "x" + el.scrollHeight + " in box " + el.clientWidth + "x" + el.clientHeight + ") and has no title tooltip");
      });
    }

    // box-overflow: content spills out of a box that does not clip it. The deepest box is the cause.
    if (on["box-overflow"]) {
      var spill = shown.filter(function (el) {
        var s = cs(el);
        if (s.display === "inline" || s.display === "contents") return false;
        if (s.overflowX !== "visible" || s.overflowY !== "visible") return false;
        if (el.clientWidth === 0) return false;
        return el.scrollWidth > el.clientWidth + TOL;
      });
      spill.filter(function (el) { return !spill.some(function (o) { return o !== el && el.contains(o); }); }).forEach(function (el) {
        add("box-overflow", el, "content is " + el.scrollWidth + "px wide in a " + el.clientWidth + "px box that does not clip or scroll it");
      });
    }

    // overlap: siblings laid out side by side that intersect by more than 1px each way.
    if (on["overlap"]) {
      var seen = {};
      shown.concat([document.body]).forEach(function (parent) {
        var kids = Array.prototype.filter.call(parent.children, function (k) {
          if (SKIP_TAGS[k.tagName] || ignored(k) || !isVisible(k)) return false;
          var s = cs(k);
          // Positioned boxes overlay by design: a sticky toolbar rides over the content scrolled under it.
          if (s.position === "absolute" || s.position === "fixed" || s.position === "sticky" || s.display === "inline" || s.display === "contents") return false;
          if (s.clip && s.clip !== "auto" && rectOf(k).width <= 1) return false;
          return clean(k.textContent) !== "" || k.matches(INTERACTIVE) || !!k.querySelector(INTERACTIVE);
        });
        if (kids.length < 2 || kids.length > 60) return;
        for (var i = 0; i < kids.length; i++) {
          for (var j = i + 1; j < kids.length; j++) {
            var a = rectOf(kids[i]), b = rectOf(kids[j]);
            var dx = Math.min(a.right, b.right) - Math.max(a.left, b.left);
            var dy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
            if (dx > TOL && dy > TOL) {
              var key = selectorOf(kids[i]) + "|" + selectorOf(kids[j]);
              if (seen[key]) continue;
              seen[key] = 1;
              add("overlap", kids[i], "overlaps " + selectorOf(kids[j]) + " by " + Math.round(dx) + "x" + Math.round(dy) + "px");
            }
          }
        }
      });
    }

    // heading-lines / heading-uuid: the h1 is readable and a record title, not an id.
    if (on["heading-lines"] || on["heading-uuid"]) {
      shown.filter(function (el) { return el.tagName === "H1"; }).forEach(function (h) {
        var s = cs(h);
        var lines = rectOf(h).height / lineHeightPx(s);
        if (on["heading-lines"] && lines > 3 + 0.2) add("heading-lines", h, "the h1 takes " + (Math.round(lines * 10) / 10) + " lines (at most 3)");
        if (on["heading-uuid"] && UUID.test(h.textContent)) add("heading-uuid", h, "the h1 shows an id; the resource needs a title field");
      });
    }

    // table-cell: a cell taller than 4 lines; a first-column word broken mid-word.
    if (on["table-cell"]) {
      var canvas = document.createElement("canvas").getContext("2d");
      shown.filter(function (el) { return el.tagName === "TD" || el.tagName === "TH"; }).forEach(function (c) {
        var s = cs(c);
        var lh = lineHeightPx(s);
        var padY = parseFloat(s.paddingTop) + parseFloat(s.paddingBottom);
        var lines = (rectOf(c).height - padY) / lh;
        if (lines > 4.2) { add("table-cell", c, "the cell is " + (Math.round(lines * 10) / 10) + " lines tall (at most 4)"); return; }
        var first = c.parentElement && c.parentElement.firstElementChild === c;
        if (!first || s.whiteSpace === "nowrap" || lines < 1.5) return;
        canvas.font = s.fontStyle + " " + s.fontWeight + " " + s.fontSize + " " + s.fontFamily;
        var room = c.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
        var words = clean(c.textContent).split(" ");
        var broken = words.filter(function (w) { return canvas.measureText(w).width > room + TOL; })[0];
        if (broken) add("table-cell", c, "the word \"" + broken.slice(0, 30) + (broken.length > 30 ? "..." : "") + "\" is broken mid-word in the first column");
      });
    }

    // target-size: interactive targets are big enough, or 24px and 8px clear of the next one.
    if (on["target-size"]) {
      var targets = shown.filter(function (el) {
        if (!el.matches(INTERACTIVE)) return false;
        if (el.tagName === "A" && cs(el).display === "inline") {
          var p = el.parentElement;
          if (p && clean(p.textContent) !== clean(el.textContent) && !p.matches("nav, li, td, th, button")) return false;
        }
        if (el.tagName === "INPUT" && /^(checkbox|radio)$/.test(el.type) && el.labels && el.labels.length) {
          return false;
        }
        return true;
      });
      // Distance from a point to a rect (0 inside it).
      var gap = function (x, y, q) { return Math.hypot(Math.max(q.left - x, 0, x - q.right), Math.max(q.top - y, 0, y - q.bottom)); };
      targets.forEach(function (el) {
        var r = rectOf(el);
        if (r.width >= minTarget - 0.5 && r.height >= minTarget - 0.5) return;
        var others = targets.filter(function (o) { return o !== el && !o.contains(el) && !el.contains(o); }).map(rectOf);
        if (minTarget <= 24) {
          // WCAG 2.5.8 spacing exception: a smaller target passes when the 24px circle on its centre meets no other target.
          var cx = (r.left + r.right) / 2, cy = (r.top + r.bottom) / 2;
          if (!others.some(function (q) { return gap(cx, cy, q) < 12; })) return;
        } else if (r.width >= 23.5 && r.height >= 23.5) {
          // A stricter policy (40 on a phone) still takes 24px targets that are 8px clear of the next one.
          if (!others.some(function (q) { return Math.max(q.left - r.right, r.left - q.right, q.top - r.bottom, r.top - q.bottom) < 8; })) return;
        }
        add("target-size", el, "the target is " + Math.round(r.width) + "x" + Math.round(r.height) + "px (at least " + minTarget + ", or smaller with clear space around it)");
      });
    }

    // dialog-fits: an open dialog and its buttons are inside the viewport.
    if (on["dialog-fits"]) {
      shown.filter(function (el) { return el.matches('[role="dialog"], [role="alertdialog"], dialog[open]'); }).forEach(function (d) {
        var r = rectOf(d);
        if (r.left < -TOL || r.top < -TOL || r.right > vw + TOL || r.bottom > vh + TOL) {
          add("dialog-fits", d, "the dialog spans " + Math.round(r.left) + "," + Math.round(r.top) + " to " + Math.round(r.right) + "," + Math.round(r.bottom) + " in a " + vw + "x" + vh + " viewport");
          return;
        }
        Array.prototype.filter.call(d.querySelectorAll("button"), isVisible).forEach(function (b) {
          var q = rectOf(b);
          if (q.bottom > vh + TOL || q.right > vw + TOL || q.top < -TOL || q.left < -TOL) add("dialog-fits", b, "a dialog button is outside the viewport");
        });
      });
    }

    // nav-landmark: a <nav> for the menu, every <nav> named when there are several, unique names, one <main>.
    // Several named navs are fine (WCAG allows them): a footer menu, a view switch, an outline.
    // An open modal dialog makes the rest of the page aria-hidden or inert; its landmarks are still there.
    var modalOpen = shown.some(function (el) { return el.matches('[role="dialog"][aria-modal="true"], [role="alertdialog"], dialog[open]'); });
    var navs = Array.prototype.filter.call(document.querySelectorAll('nav, [role="navigation"]'), function (n) {
      return cs(n).display !== "none" && (modalOpen || inA11yTree(n)) && !ignored(n);
    });
    var navName = function (n) { return clean(n.getAttribute("aria-label")) || (n.getAttribute("aria-labelledby") ? accessibleName(n) : ""); };
    var menus = navs.filter(function (n) { return !/pagination|breadcrumb|page|pager/i.test(navName(n)); });
    // The main menu is the one outside the page's content and footer, where there is one.
    var main = menus.filter(function (n) { return !n.closest('main, [role="main"], footer, [role="contentinfo"]'); });
    if (!main.length) main = menus;
    // On a phone the menu may be unmounted until a visible button with aria-expanded opens it.
    // A modal drawer makes the page behind it inert, the menu button included: that button still says the menu is open.
    var toggles = Array.prototype.filter.call(document.querySelectorAll("button[aria-expanded], [role=button][aria-expanded]"), function (t) { return rendered(t, true); });
    // The menu is open when a toggle says so and what it controls holds links: its nav is then expected, and its
    // links being visible is not a permanent drawer.
    var menuOpen = phone && toggles.some(function (t) {
      if (t.getAttribute("aria-expanded") !== "true") return false;
      var ctl = document.getElementById(t.getAttribute("aria-controls") || "");
      return (ctl && ctl.querySelector("a[href]")) || /menu|navigation/i.test(accessibleName(t));
    });
    if (on["nav-landmark"]) {
      if (menus.length === 0 && !(phone && !menuOpen && toggles.length)) {
        out.push({ rule: "nav-landmark", selector: "body", text: "", rect: plainRect(rectOf(document.body)),
          detail: "no <nav> landmark for the main menu" });
      }
      var names = {};
      navs.forEach(function (n) {
        var nm = navName(n);
        if (navs.length > 1 && !nm) add("nav-landmark", n, "with several <nav> landmarks each needs a name (aria-label or aria-labelledby)");
        else if (nm) { if (names[nm]) add("nav-landmark", n, "two <nav> landmarks are both named \"" + nm + "\""); names[nm] = 1; }
      });
      var mains = Array.prototype.filter.call(document.querySelectorAll('main, [role="main"]'), function (m) { return cs(m).display !== "none" && !ignored(m); });
      if (mains.length !== 1) {
        out.push({ rule: "nav-landmark", selector: "body", text: "", rect: plainRect(rectOf(document.body)),
          detail: mains.length === 0 ? "no <main> landmark" : mains.length + " <main> landmarks (exactly one)" });
      }
    }

    // nav-link-name: every link in a menu has an accessible name, rail or not.
    if (on["nav-link-name"]) {
      menus.forEach(function (n) {
        Array.prototype.filter.call(n.querySelectorAll("a[href], button"), function (a) { return cs(a).display !== "none"; }).forEach(function (a) {
          if (!accessibleName(a)) add("nav-link-name", a, "a menu link has no accessible name (text, aria-label or title)");
        });
      });
    }

    // phone-nav and no-permanent-drawer-on-phone: below the breakpoint the menu is behind a toggle.
    if (phone && !menuOpen && (on["phone-nav"] || on["no-permanent-drawer-on-phone"])) {
      var links = [];
      main.forEach(function (n) {
        Array.prototype.forEach.call(n.querySelectorAll("a[href]"), function (a) { if (isVisible(a) && inA11yTree(a)) links.push(a); });
      });
      var onScreen = links.filter(function (a) { var r = rectOf(a); return r.right > 0 && r.left < vw && r.bottom > 0 && r.top < vh; });
      if (on["phone-nav"]) {
        if (onScreen.length) add("phone-nav", onScreen[0], onScreen.length + " main-menu link(s) are visible on a " + vw + "px screen before any menu is opened");
        else if (main.length) {
          if (!toggles.length) out.push({ rule: "phone-nav", selector: "body", text: "", rect: plainRect(rectOf(document.body)), detail: "the menu is hidden on a phone but no visible button with aria-expanded opens it" });
        }
      }
      if (on["no-permanent-drawer-on-phone"]) {
        main.forEach(function (n) {
          var holder = n;
          for (var p = n; p && p !== document.body; p = p.parentElement) {
            var st = cs(p);
            if (st.position === "fixed" || st.position === "sticky" || st.position === "absolute" || p.tagName === "ASIDE" || /drawer|sidebar/i.test(typeof p.className === "string" ? p.className : "")) holder = p;
          }
          if (!isVisible(holder) || !inA11yTree(holder)) return;
          var r = rectOf(holder);
          var cover = Math.max(0, Math.min(r.right, vw) - Math.max(r.left, 0));
          if (cover >= vw * 0.2 && r.height >= vh * 0.5 && onScreen.length) add("no-permanent-drawer-on-phone", holder, "a permanent " + Math.round(cover) + "px side panel takes " + Math.round(cover / vw * 100) + "% of a " + vw + "px screen");
        });
      }
    }

    var extra = EXTRA_RULES.some(function (r) { return on[r]; });
    // Links in running text are words, not controls laid out in a box.
    var controls = !extra ? [] : shown.filter(function (el) {
      return el.matches(CONTROL) && cs(el).opacity !== "0" && !(el.tagName === "A" && cs(el).display === "inline");
    });

    // row-heights: boxed controls side by side in one container have one height.
    if (on["row-heights"]) {
      var boxed = controls.filter(function (el) {
        var s = cs(el);
        if (el.matches('textarea, summary, input[type="checkbox"], input[type="radio"], input[type="range"], input[type="image"]')) return false;
        if (s.position === "absolute" || s.position === "fixed") return false;
        var clear = /^(transparent|rgba\(.*, 0\))$/;
        return parseFloat(s.borderTopWidth) > 0 && s.borderTopStyle !== "none" && !clear.test(s.borderTopColor) || !clear.test(s.backgroundColor) || s.backgroundImage !== "none";
      });
      var rows = [];
      boxed.forEach(function (el) {
        // The wrapper that holds this control alone (a label and its field) stands for it in the row.
        var slot = el;
        while (slot.parentElement && slot.parentElement !== document.body
               && boxed.filter(function (o) { return slot.parentElement.contains(o); }).length === 1) slot = slot.parentElement;
        var r = rectOf(el), mid = (r.top + r.bottom) / 2;
        var row = rows.filter(function (w) {
          var f = rectOf(w.els[0]);
          return w.parent === slot.parentElement && ((mid > f.top && mid < f.bottom) || ((f.top + f.bottom) / 2 > r.top && (f.top + f.bottom) / 2 < r.bottom));
        })[0];
        if (row) row.els.push(el); else rows.push({ parent: slot.parentElement, els: [el] });
      });
      rows.forEach(function (row) {
        var heights = row.els.map(function (el) { return Math.round(rectOf(el).height * 10) / 10; });
        var votes = function (h) { return heights.filter(function (o) { return Math.abs(o - h) <= TOL; }).length; };
        var usual = heights.slice().sort(function (a, b) { return votes(b) - votes(a) || a - b; })[0];
        row.els.forEach(function (el, i) {
          if (Math.abs(heights[i] - usual) > TOL) add("row-heights", el, "the control is " + heights[i] + "px tall in a row of " + usual + "px controls");
        });
      });
    }

    // Where a control can be seen: its box, less what the containers around it clip or scroll away.
    var visibleBox = function (el, clipsOnly) {
      var r = rectOf(el), box = { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
      var fixed = cs(el).position === "fixed", placed = cs(el).position === "absolute";
      for (var p = el.parentElement; p && p !== document.body && p !== document.documentElement && !fixed; p = p.parentElement) {
        var s = cs(p);
        // An absolutely placed box is clipped only from its containing block up.
        if (!(placed && s.position === "static" && s.transform === "none")) {
          placed = s.position === "absolute";
          var q = rectOf(p);
          var cut = function (o) { return o === "hidden" || o === "clip" || (!clipsOnly && (o === "auto" || o === "scroll")); };
          if (clipsOnly && (/auto|scroll/.test(s.overflowX) || /auto|scroll/.test(s.overflowY))) return box;
          if (cut(s.overflowX)) { box.left = Math.max(box.left, q.left); box.right = Math.min(box.right, q.right); }
          if (cut(s.overflowY)) { box.top = Math.max(box.top, q.top); box.bottom = Math.min(box.bottom, q.bottom); }
        }
        fixed = s.position === "fixed";
      }
      return box;
    };

    // cut-off-control: a control with no scrolling to reach the rest of it. One that is wholly hidden is a closed
    // menu or a slide that is not showing.
    if (on["cut-off-control"]) {
      controls.forEach(function (el) {
        var r = rectOf(el), box = visibleBox(el, true);
        var w = box.right - box.left, h = box.bottom - box.top;
        if (w <= 2 || h <= 2) return;
        if (r.width - w > TOL || r.height - h > TOL) {
          add("cut-off-control", el, "only " + Math.round(w) + "x" + Math.round(h) + "px of the " + Math.round(r.width) + "x" + Math.round(r.height) + "px control shows");
          return;
        }
        var s = cs(el);
        if (clean(el.textContent) || !(clipsX(s) || s.overflowY === "hidden" || s.overflowY === "clip")) return;
        var icon = Array.prototype.filter.call(el.querySelectorAll("svg, img"), function (i) {
          var q = rectOf(i);
          return q.width && (q.left < r.left - TOL || q.right > r.right + TOL || q.top < r.top - TOL || q.bottom > r.bottom + TOL);
        })[0];
        if (icon) add("cut-off-control", el, "the control cuts off its icon");
      });
    }

    // covered-control: what a click on the control would really hit. Only what is on the screen now can be asked.
    var offScreen = 0;
    if (on["covered-control"]) {
      var openModal = shown.filter(function (el) { return el.matches('[aria-modal="true"], dialog[open]'); }).pop();
      controls.forEach(function (el) {
        if (cs(el).pointerEvents === "none" || (openModal && !openModal.contains(el))) return;
        var box = visibleBox(el, false), r = rectOf(el);
        if (box.right - box.left < r.width / 2 || box.bottom - box.top < r.height / 2) return;
        var points = [[0.5, 0.5], [0.2, 0.2], [0.8, 0.2], [0.2, 0.8], [0.8, 0.8]].map(function (f) {
          return [box.left + (box.right - box.left) * f[0], box.top + (box.bottom - box.top) * f[1]];
        });
        if (points.some(function (p) { return p[0] < 0 || p[1] < 0 || p[0] >= vw || p[1] >= vh; })) { offScreen++; return; }
        var over = points.map(function (p) {
          var hit = document.elementFromPoint(p[0], p[1]);
          if (!hit || hit === el || el.contains(hit) || hit.contains(el) || cs(hit).opacity === "0") return null;
          var label = hit.closest("label");
          if (label && label.control === el) return null;
          // A bar that stays put covers whatever is scrolled under it, and scrolling brings that out again.
          for (var h = hit; h && h !== document.body; h = h.parentElement) {
            if (/fixed|sticky/.test(cs(h).position) && !h.contains(el)) return null;
          }
          return hit;
        });
        var hits = over.filter(Boolean);
        if (over[0] || hits.length > 1) add("covered-control", el, "a click would land on " + selectorOf(hits[0]) + ", which covers it");
      });
    }

    // controls-overlap: two controls that touch the same pixels, however they were placed.
    if (on["controls-overlap"]) {
      controls.forEach(function (el, i) {
        controls.slice(i + 1).forEach(function (other) {
          if (el.contains(other) || other.contains(el)) return;
          // A small button inside a field (clear, show the password) belongs there.
          var field = [el, other].filter(function (e) { return e.matches("input, textarea, select"); })[0];
          var a = visibleBox(el, false), b = visibleBox(other, false);
          var dx = Math.min(a.right, b.right) - Math.max(a.left, b.left), dy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
          if (dx <= TOL || dy <= TOL) return;
          var inner = field === el ? b : a, outer = field === el ? a : b;
          if (field && inner.left >= outer.left - TOL && inner.right <= outer.right + TOL && inner.top >= outer.top - TOL && inner.bottom <= outer.bottom + TOL) return;
          var stays = function (e) { for (; e && e !== document.body; e = e.parentElement) if (/fixed|sticky/.test(cs(e).position)) return true; return false; };
          if (stays(el) !== stays(other)) return;
          add("controls-overlap", el, "overlaps " + selectorOf(other) + " by " + Math.round(dx) + "x" + Math.round(dy) + "px");
        });
      });
    }

    var report = { viewport: { width: vw, height: vh, phone: phone }, rules: checks.slice(), violations: out };
    if (on["covered-control"]) report.offScreen = offScreen;
    return report;
  }

  var api = { RULES: RULES, EXTRA_RULES: EXTRA_RULES, run: run };
  if (typeof window !== "undefined") window.__layoutProbes = api;
  return api;
})()
