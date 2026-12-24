/* The JSON viewer: fold, Fold steps, Show a masked value, Copy.
   The page renders the lines (stepper/ui/jsonview.py) and embeds the flow as
   <script type="application/json" id="flow-data">; this file only reads the DOM.
   On the Flow page it also wires the step outline. steps.js uses
   window.StepperCode on the run page. */
(function () {
  "use strict";
  var MASK = "••••••••";
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  function readData() {
    var el = document.getElementById("flow-data");
    if (!el) { return null; }
    try { return JSON.parse(el.textContent); } catch (e) { return null; }
  }

  function at(data, path) {
    return path.reduce(function (o, k) { return o == null ? o : o[k]; }, data);
  }

  /* Show or hide one masked value. `data` is the object the path starts from. */
  function reveal(btn, data) {
    var sec = btn.closest(".secret");
    var path = JSON.parse(sec.getAttribute("data-path"));
    var real = at(data, path);
    if (typeof real !== "string") { return; }
    var on = btn.getAttribute("aria-pressed") !== "true";
    sec.querySelector("[data-mask]").textContent = on ? JSON.stringify(real) : '"' + MASK + '"';
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.setAttribute("aria-label", (on ? "Hide" : "Show") + " the " + path[path.length - 1] + " value");
    btn.querySelector("span").textContent = on ? "Hide" : "Show";
    btn.querySelector("use").setAttribute("href", on ? "#i-eye-off" : "#i-eye");
  }

  var toastTimer;
  function toast(msg) {
    var t = document.getElementById("toast");
    if (!t) { return; }
    t.textContent = "";
    t.hidden = false;
    window.requestAnimationFrame(function () { t.textContent = msg; });
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.hidden = true; }, 3600);
  }

  function initCodeview(wrap, data) {
    var pre = wrap.querySelector(".code");
    var rows = $all(".ln-row", pre);
    var cover = rows.map(function () { return 0; });

    function setFold(btn, open) {
      var i = +btn.closest(".ln-row").getAttribute("data-i");
      var end = +btn.getAttribute("data-end");
      if ((btn.getAttribute("aria-expanded") === "true") === open) { return; }
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      rows[i].querySelector(".fold-tail").hidden = open;
      for (var j = i + 1; j <= end; j++) {
        cover[j] += open ? -1 : 1;
        rows[j].hidden = cover[j] > 0;
      }
    }

    pre.addEventListener("click", function (e) {
      var f = e.target.closest(".fold");
      if (f) { setFold(f, f.getAttribute("aria-expanded") !== "true"); return; }
      var tail = e.target.closest(".folded");
      if (tail) { setFold(tail.closest(".ln-row").querySelector(".fold"), true); return; }
      var r = e.target.closest(".reveal");
      if (r && data) { reveal(r, data); }
    });

    var foldSteps = wrap.querySelector("[data-fold-steps]");
    if (foldSteps) {
      if (!pre.querySelector(".ln-row[id] > .gut .fold")) { foldSteps.hidden = true; }
      foldSteps.addEventListener("click", function () {
        var folding = foldSteps.getAttribute("aria-pressed") !== "true";
        $all(".ln-row[id] > .gut .fold", pre).forEach(function (b) { setFold(b, !folding); });
        foldSteps.setAttribute("aria-pressed", folding ? "true" : "false");
        foldSteps.textContent = folding ? "Unfold steps" : "Fold steps";
      });
    }

    var copy = wrap.querySelector("[data-copy]");
    if (copy) {
      if (!data) { copy.hidden = true; }
      copy.addEventListener("click", function () {
        var clone = JSON.parse(JSON.stringify(data)), masked = 0;
        $all(".secret[data-path]", pre).forEach(function (sec) {
          if (sec.querySelector(".reveal").getAttribute("aria-pressed") === "true") { return; }
          var path = JSON.parse(sec.getAttribute("data-path"));
          var o = at(clone, path.slice(0, -1));
          if (o) { o[path[path.length - 1]] = MASK; masked += 1; }
        });
        var text = JSON.stringify(clone, null, 2) + "\n";
        var lines = text.split("\n").length - 1;
        var msg = "Copied " + lines + " lines" + (masked
          ? ", " + masked + " secret" + (masked > 1 ? "s" : "") + " masked. Show a value first to copy it."
          : ".");
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(function () { toast(msg); },
            function () { toast("Could not copy: the browser refused the clipboard."); });
        } else {
          toast("Could not copy: this browser has no clipboard access here.");
        }
      });
    }

    return {
      /* Highlight step n's lines, unfold them and scroll the code to them. */
      showStep: function (n, failed) {
        rows.forEach(function (r) {
          var hit = +r.getAttribute("data-step") === n;
          r.classList.toggle("is-hit", hit);
          r.classList.toggle("is-failed-step", hit && !!failed);
        });
        var first = pre.querySelector('.ln-row[data-step="' + n + '"]');
        if (!first) { return; }
        var b = first.querySelector(".fold");
        if (b) { setFold(b, true); }
        // Measured against the panel itself: offsetTop counts from the page, not from here.
        pre.scrollTop += first.getBoundingClientRect().top - pre.getBoundingClientRect().top - 24;
        // The panel can be off screen too: on a phone it sits below the step list.
        var y = first.getBoundingClientRect().top;
        if (y < 0 || y > window.innerHeight * 0.8) {
          var target = pre.scrollHeight > pre.clientHeight ? wrap : first;
          target.scrollIntoView({ block: "start", behavior: reduce ? "auto" : "smooth" });
        }
      }
    };
  }

  function initFlowPage(root, data) {
    var code = initCodeview(root.querySelector("[data-codeview]"), data);
    var links = $all("[data-outline]", root);
    function go(n) {
      links.forEach(function (l) {
        l.setAttribute("aria-current", +l.getAttribute("data-outline") === n ? "true" : "false");
      });
      code.showStep(n);
    }
    root.addEventListener("click", function (e) {
      var a = e.target.closest("[data-outline], a.step-tag");
      if (!a) { return; }
      e.preventDefault();
      var n = +(a.getAttribute("data-outline") || a.getAttribute("href").replace("#flow-step-", ""));
      history.replaceState(null, "", "#flow-step-" + n);
      go(n);
    });
    var m = /^#flow-step-(\d+)$/.exec(location.hash);
    if (m) { go(+m[1]); }
  }

  window.StepperCode = { initCodeview: initCodeview, reveal: reveal, readData: readData, toast: toast };

  var page = document.getElementById("flow-page");
  if (page) {
    initFlowPage(page, readData());
    // The editor leaves a message here, then opens this page.
    try {
      var saved = window.sessionStorage.getItem("stepper.saved");
      window.sessionStorage.removeItem("stepper.saved");
      // The toast sits below this script in the page.
      if (saved) { document.addEventListener("DOMContentLoaded", function () { toast(saved); }); }
    } catch (e) { /* no storage: no message */ }
  }
})();
