(function () {
  "use strict";
  var root = document.documentElement;
  // Scripts run: pages can start in their scripted state (closed step rows,
  // tabs) with no flash. Without script they show everything, open.
  root.classList.add("js");
  var THEME = "stepper.theme";
  var SIDEBAR = "stepper.sidebar";
  var FOCUS = "stepper.focus";
  var LOG = "stepper.installLog";

  function read(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function write(key, value) {
    try { window.localStorage.setItem(key, value); } catch (e) { /* storage blocked: the choice lasts this page only */ }
  }
  function isDark() {
    var set = root.getAttribute("data-theme");
    if (set) { return set === "dark"; }
    return window.matchMedia("(prefers-color-scheme: dark)").matches;
  }

  // Before first paint: apply what was stored, so there is no flash.
  var theme = read(THEME);
  if (theme === "light" || theme === "dark") { root.setAttribute("data-theme", theme); }
  if (read(SIDEBAR) === "collapsed") { root.classList.add("sidebar-collapsed"); }

  document.addEventListener("DOMContentLoaded", function () {
    var themeButton = document.getElementById("theme-toggle");
    if (themeButton) {
      themeButton.setAttribute("aria-pressed", isDark() ? "true" : "false");
      themeButton.addEventListener("click", function () {
        var next = isDark() ? "light" : "dark";
        root.setAttribute("data-theme", next);
        write(THEME, next);
        themeButton.setAttribute("aria-pressed", next === "dark" ? "true" : "false");
      });
    }

    var sidebarButton = document.getElementById("sidebar-toggle");
    if (sidebarButton) {
      var sync = function () {
        var collapsed = root.classList.contains("sidebar-collapsed");
        sidebarButton.setAttribute("aria-expanded", collapsed ? "false" : "true");
        // The tooltip says what a click does next; the accessible name stays "Stepper sidebar".
        var tip = sidebarButton.getAttribute(collapsed ? "data-tip-closed" : "data-tip-open");
        if (tip) { sidebarButton.setAttribute("title", tip); }
      };
      sync();
      sidebarButton.addEventListener("click", function () {
        var collapsed = root.classList.toggle("sidebar-collapsed");
        write(SIDEBAR, collapsed ? "collapsed" : "expanded");
        sync();
      });
    }

    // A filter form submits when a control changes; without script the Apply button does it.
    // The reload drops focus, so the control is remembered and focused again on the next page.
    var forms = document.querySelectorAll("form[data-autosubmit]");
    Array.prototype.forEach.call(forms, function (form) {
      // A <select> fires change on every arrow key while it is closed: submitting then
      // reloads the page under the keyboard user (WCAG 3.2.2). A pointer pick submits at
      // once; a keyboard change waits for Enter or for leaving the control.
      var pointer = false, pending = null;
      form.addEventListener("pointerdown", function () { pointer = true; });
      form.addEventListener("keydown", function () { pointer = false; });
      form.addEventListener("keyup", function (event) {
        if (event.key === "Enter" && pending && pending === event.target) { go(pending); }
      });
      form.addEventListener("focusout", function (event) {
        if (pending && pending === event.target) { go(pending); }
      });
      function go(c) {
        pending = null;
        try { window.sessionStorage.setItem(FOCUS, c.name + "\n" + (c.type === "radio" ? c.value : "")); } catch (e) { /* no storage: focus is lost on reload */ }
        form.submit();
      }
      form.addEventListener("change", function (event) {
        var c = event.target;
        if (c.tagName === "SELECT" && !pointer) { pending = c; return; }
        go(c);
      });
      var saved = null;
      try { saved = window.sessionStorage.getItem(FOCUS); window.sessionStorage.removeItem(FOCUS); } catch (e) { saved = null; }
      if (saved) {
        var parts = saved.split("\n");
        var controls = form.querySelectorAll("[name]");
        Array.prototype.some.call(controls, function (c) {
          if (c.name === parts[0] && (c.type !== "radio" || c.value === parts[1])) { c.focus(); return true; }
          return false;
        });
      }
    });

    // The page reloads every 2 seconds during a browser install: a log opened then stays open.
    var log = document.querySelector("#install-log[data-reloads]");
    if (log) {
      try {
        if (window.sessionStorage.getItem(LOG) === "open") { log.open = true; }
        log.addEventListener("toggle", function () {
          window.sessionStorage.setItem(LOG, log.open ? "open" : "closed");
        });
      } catch (e) { /* no storage: the log closes on reload */ }
    }

    // A button marked aria-disabled stays focusable but does nothing.
    document.addEventListener("click", function (event) {
      var target = event.target.closest ? event.target.closest("[aria-disabled='true']") : null;
      if (target) {
        event.preventDefault();
        var note = document.getElementById("run-note");
        var why = document.getElementById(target.getAttribute("aria-describedby") || "");
        if (note && why) { note.textContent = why.textContent; }
      }
    });
  });
})();
