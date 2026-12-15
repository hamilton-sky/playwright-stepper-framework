/* The run report: step rows that open in place, the Steps | Flow JSON tabs,
   and the screenshot rail whose thumbnails glow for the open step.

   Without script the page shows every step open and both panes, one under
   the other. shell.js marks <html class="js"> before the first paint, so the
   CSS keeps closed rows closed from the start and there is no flash. */
(function () {
  "use strict";
  var root = document.getElementById("run-body");
  if (!root) { return; }
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function $all(sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); }

  var current = null;
  var rail = root.querySelector(".rail");
  var list = root.querySelector(".rail-list");
  var wrap = root.querySelector("[data-codeview]");
  var code = wrap && window.StepperCode
    ? window.StepperCode.initCodeview(wrap, window.StepperCode.readData()) : null;
  var tabs = $all("[role=tab]", root);

  function row(n) { return root.querySelector('.step-row[data-step="' + n + '"]'); }
  function shots(n) { return $all('.shot-item[data-step="' + n + '"]', root); }
  function isFailed(n) { var r = row(n); return !!r && r.classList.contains("is-failed"); }

  // Every row starts closed once script runs.
  $all(".step-toggle", root).forEach(function (b) { b.setAttribute("aria-expanded", "false"); });

  function glow(n) {
    $all(".shot-item.is-linked", root).forEach(function (s) { s.classList.remove("is-linked", "is-fresh"); });
    if (n == null) { return; }
    var items = shots(n);
    items.forEach(function (s) { s.classList.add("is-linked", "is-fresh"); });
    // Bring them into the rail's own view: the rail scrolls, the page never does.
    if (items.length && list && getComputedStyle(rail).position === "sticky") {
      var top = items[0].offsetTop - list.offsetTop;
      var last = items[items.length - 1];
      var bottom = last.offsetTop + last.offsetHeight - list.offsetTop;
      if (top < list.scrollTop || bottom > list.scrollTop + list.clientHeight) {
        list.scrollTo({ top: Math.max(0, top - 40), behavior: reduce ? "auto" : "smooth" });
      }
    }
  }

  function setOpen(n, open, opts) {
    opts = opts || {};
    var r = row(n);
    if (!r) { return; }
    var btn = r.querySelector(".step-toggle");
    btn.setAttribute("aria-expanded", open ? "true" : "false");
    r.classList.toggle("is-open", open);
    var d = document.getElementById("step-" + n + "-detail");
    if (d) { d.classList.toggle("is-shown", open); }
    if (open) {
      current = n;
      glow(n);
      if (!opts.noHash) { history.replaceState(null, "", "#step-" + n); }
      if (opts.scroll) { r.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" }); }
      if (opts.focus) { btn.focus({ preventScroll: true }); }
    } else if (current === n) {
      current = null;
      glow(null);
      history.replaceState(null, "", location.pathname + location.search);
    }
  }

  function selectTab(which) {
    tabs.forEach(function (t) {
      var on = t.id === "tab-" + which;
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
      var pane = document.getElementById(t.getAttribute("aria-controls"));
      if (pane) { pane.classList.toggle("is-active", on); }
    });
  }

  root.addEventListener("click", function (e) {
    var t = e.target.closest("[role=tab]");
    if (t) { selectTab(t.id.replace("tab-", "")); return; }
    var g = e.target.closest("[data-goto-flow]");
    if (g && code) {
      e.preventDefault();
      var m = +g.getAttribute("data-goto-flow");
      selectTab("flow");
      code.showStep(m, isFailed(m));
      glow(m);
      history.replaceState(null, "", "#flow-step-" + m);
      return;
    }
    var r = e.target.closest(".step-row");
    if (r && !e.target.closest("a, form, .step-detail")) {
      var b = r.querySelector(".step-toggle");
      setOpen(+r.getAttribute("data-step"), b.getAttribute("aria-expanded") !== "true");
    }
  });

  // Links to a step from outside the table: the callout, the rail's chips, the flow's tags.
  document.addEventListener("click", function (e) {
    var a = e.target.closest("[data-open-step]");
    if (!a) { return; }
    var n = +a.getAttribute("data-open-step");
    if (!row(n)) { return; }
    e.preventDefault();
    selectTab("steps");
    setOpen(n, true, { scroll: true, focus: true });
  });

  var tablist = root.querySelector("[role=tablist]");
  if (tablist) {
    tablist.addEventListener("keydown", function (e) {
      var i = tabs.indexOf(document.activeElement);
      if (i < 0) { return; }
      var j = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1
        : e.key === "Home" ? 0 : e.key === "End" ? tabs.length - 1 : null;
      if (j == null) { return; }
      e.preventDefault();
      j = (j + tabs.length) % tabs.length;
      tabs[j].focus();
      selectTab(tabs[j].id.replace("tab-", ""));
    });
  }

  // Hover links: a row hints its screenshots, a screenshot hints its row.
  function hint(n, on) {
    if (!n) { return; }
    var r = row(n);
    if (r) { r.classList.toggle("is-hinted", on); }
    shots(n).forEach(function (s) { s.classList.toggle("is-hinted", on); });
  }
  ["mouseover", "focusin"].forEach(function (ev) {
    root.addEventListener(ev, function (e) {
      var x = e.target.closest(".shot-item, .step-row");
      if (x) { hint(+x.getAttribute("data-step"), true); }
    });
  });
  ["mouseout", "focusout"].forEach(function (ev) {
    root.addEventListener(ev, function (e) {
      var x = e.target.closest(".shot-item, .step-row");
      if (x && !x.contains(e.relatedTarget)) { hint(+x.getAttribute("data-step"), false); }
    });
  });

  function fromHash() {
    var m = /^#step-(\d+)$/.exec(location.hash);
    var f = /^#flow(?:-step-(\d+))?$/.exec(location.hash);
    if (m && row(+m[1])) {
      selectTab("steps");
      setOpen(+m[1], true, { scroll: true, noHash: true });
    } else if (f && code) {
      selectTab("flow");
      if (f[1]) { code.showStep(+f[1], isFailed(+f[1])); glow(+f[1]); }
    }
  }
  window.addEventListener("hashchange", fromHash);
  fromHash();
})();
